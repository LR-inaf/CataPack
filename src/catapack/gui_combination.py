"""Desktop recipe builder. All scientific operations delegate to the public API."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog, ttk

from astropy import units as u

from .associations import AssociationSet, CombinationError
from .catalog import SkyColumns
from .combination import CombinationRecipe, input_column_specs
from .io import read_catalog
from .matching import crossmatch
from .gui_help import help_tree, COMMON_HELP, hint, field_help
from .gui_complete import ExpressionCompleter
from .gui_roles import with_placeholders
from .parameters import field_text

# Form operations: the reduction each one wraps around the column list (None: written as is).
OPERATIONS = {"Expression": None, "First valid": None, "Mean": "AVE", "Weighted mean": "WAVE", "Median": "MEDIAN",
              "Scatter": "STDEV", "Mean error": "STERR", "Color (A−B)": None}


def describe_source(cat):
    path = cat.metadata.get("loaded_from") or cat.metadata.get("path")
    if not path:
        return None
    path = str(Path(path).resolve())
    roles = {"id_column": None if cat.metadata.get("generated_id") else cat.id_column,
             "sky": asdict(cat.sky) if cat.sky else None}
    if Path(path+".catapack.json").exists() or cat.metadata.get("loaded_from"):
        return {"path": path, "exported": True, "roles": roles}
    options = {"id_column": cat.metadata.get("import_id_column", roles["id_column"])}
    if "preserve_text" in cat.metadata:
        options["preserve_text"] = cat.metadata["preserve_text"]
    for key, value in (("format", cat.metadata.get("format")), ("names", cat.metadata.get("names")),
                       ("profile", cat.metadata.get("profile")), ("null_values", cat.metadata.get("null_values")),
                       ("hdu", cat.metadata.get("fits_hdu")), ("dataset", cat.metadata.get("hdf5_dataset"))):
        if value:
            options[key] = int(value) if key == "hdu" and str(value).isdigit() else value
    if "header" in cat.metadata:
        options["header"] = cat.metadata["header"]
    if cat.metadata.get("delimiter") is not None:
        options["delimiter"] = cat.metadata["delimiter"]
    # Text layout choices (including a column-names line found automatically) replay exactly.
    if cat.metadata.get("comment", "#") != "#":
        options["comment"] = cat.metadata["comment"]
    for key in ("header_line", "skip_lines"):
        if cat.metadata.get(key) is not None:
            options[key] = cat.metadata[key]
    if cat.metadata.get("skip_footer"):
        options["skip_footer"] = cat.metadata["skip_footer"]
    return {"path": path, "options": options, "roles": roles}


class CombinationWorkspace:
    def __init__(self, app, parent):
        self.app = app
        self.specs, self.extra_catalogs, self.reference_catalogs = [], {}, {}
        self.bound = self.loaded_recipe = self.result = None
        self.binding_boxes = []
        self.selection = tk.StringVar()
        self.join = tk.StringVar(value="reference")
        self.link_mode = tk.StringVar(value="Matching")
        self.info = tk.StringVar(value="Use loaded catalogs (a: reference, b: comparison), or open a complete recipe.")
        top = ttk.Frame(parent); top.pack(fill="x")
        for label, variable, values, width in (("Matching", self.link_mode, ["Matching", "Alignment", "Explicit IDs"], 23),
                                                ("Objects to retain", self.join, ["reference", "common", "outer"], 14)):
            frame = ttk.Frame(top); frame.pack(side="left", padx=(0, 12))
            ttk.Label(frame, text=label).pack(anchor="w")
            widget = ttk.Combobox(frame, textvariable=variable, values=values, state="readonly", width=width)
            widget.pack(); self.binding_boxes.append(widget)
        self.detail_columns = tk.BooleanVar(value=False)
        detail = ttk.Checkbutton(top, text="Detail columns", variable=self.detail_columns)
        detail.pack(side="left", padx=(0, 12), pady=(18, 0))
        hint(detail, "Off: the result holds object_id, each catalog's source ID (a.__id, b.__id …), your output "
                     "columns and their _ERR uncertainties. On: also each catalog's source row (a.__row …) and, "
                     "for every output, the statistics diagnostics: value, error, scatter, reduced chi², input/used/"
                     "rejected counts and which measurements were used. Saved with the recipe.", app)
        app._button(top, "Use current catalogs", self.use_current).pack(side="left", pady=(18, 0))
        app._button(top, "Add catalog…", self.add_catalog_dialog).pack(side="left", padx=8, pady=(18, 0))
        app._button(top, "Open recipe…", self.open_recipe).pack(side="right", pady=(18, 0))
        ttk.Label(parent, text="reference: every row of a · common: present in all · outer: include other objects; no transitive merging.",
                  wraplength=1050, style="Subtitle.TLabel").pack(anchor="w", pady=6)
        ttk.Label(parent, textvariable=self.info, wraplength=1050).pack(anchor="w", pady=(0, 5))

        # Reserve controls and status before allocating the resizable body.
        footer = ttk.Frame(parent); footer.pack(side="bottom", fill="x", pady=(9, 0))
        app._button(footer, "Preview", lambda: self.run(preview=True), style="Accent.TButton").pack(side="left")
        app._button(footer, "Calculate all", self.run).pack(side="left", padx=7)
        app._button(footer, "Save recipe…", self.save_recipe).pack(side="left")
        app._button(footer, "Export result…", self.export_result).pack(side="left", padx=7)
        app._button(footer, "Export blocks…", self.export_blocks).pack(side="left")
        settings = ttk.Frame(parent); settings.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Label(settings, text="Object filter (e.g. IN2 or a.mag < 20)").pack(side="left")
        self.filter_entry = ttk.Entry(settings, textvariable=self.selection, width=35)
        self.filter_entry.pack(side="left", padx=8, fill="x", expand=True)
        self.uncertainties = tk.StringVar()
        pairs_row = ttk.Frame(parent); pairs_row.pack(side="bottom", fill="x", pady=(8, 0))
        caption = ttk.Label(pairs_row, text="Uncertainties (measurement=uncertainty, …)")
        caption.pack(side="left")
        pairs = ttk.Entry(pairs_row, textvariable=self.uncertainties)
        pairs.pack(side="left", padx=8, fill="x", expand=True)
        text = ("Pairs measurement=uncertainty, separated by commas (e.g. I=eI, sharp=esharp), applied in every "
                "catalog that has both columns. Magnitudes with an Uncertainty in Column roles are paired "
                "automatically. Outputs whose measurements all have uncertainties gain a <name>_ERR column.")
        hint(caption, text, app); hint(pairs, text, app)
        self.batch = tk.StringVar(value=field_text("performance.rows_per_block"))
        self.memory = app.working_memory  # shared with Large catalogs and View → Working memory
        ttk.Label(settings, text="Objects/block").pack(side="left")
        ttk.Entry(settings, textvariable=self.batch, width=7).pack(side="left", padx=5)
        ttk.Label(settings, text="Working memory MiB*").pack(side="left")
        ttk.Entry(settings, textvariable=self.memory, width=6).pack(side="left", padx=5)
        note = ttk.Label(parent, text="* Target for temporary numeric arrays, not total RAM; blank for automatic, the same value as View → Working memory. A blank Objects/block is derived from it. Inputs and associations remain in memory. Preview examines the first 500 objects.",
                         wraplength=1050, style="Subtitle.TLabel")
        note.pack(side="bottom", anchor="w", pady=(5, 0))

        body = ttk.Panedwindow(parent, orient="horizontal"); body.pack(fill="both", expand=True)
        editor, preview = ttk.Frame(body, padding=(0, 0, 12, 0)), ttk.Frame(body)
        body.add(editor, weight=1); body.add(preview, weight=2)
        self.editor_tabs = ttk.Notebook(editor); self.editor_tabs.pack(fill="x")
        form_page, legacy, output_page = (ttk.Frame(self.editor_tabs, padding=8) for _ in range(3))
        self.editor_tabs.pack_forget(); self.editor_tabs.pack(fill="both", expand=True)
        self.editor_tabs.add(form_page, text="Build column"); self.editor_tabs.add(legacy, text="CataComb")
        self.editor_tabs.add(output_page, text="Output columns")
        self.form_actions = ttk.Frame(form_page); self.form_actions.pack(side="bottom", fill="x")
        scrollbox = ttk.Frame(form_page); scrollbox.pack(fill="both", expand=True)
        self.form_canvas = tk.Canvas(scrollbox, background=app.colors["bg"], highlightthickness=0, width=360)
        app.ui.scaled_width(self.form_canvas, 360)
        bar = ttk.Scrollbar(scrollbox, orient="vertical", command=self.form_canvas.yview)
        bar.pack(side="right", fill="y"); self.form_canvas.pack(side="left", fill="both", expand=True)
        self.form_canvas.configure(yscrollcommand=bar.set)
        form = ttk.Frame(self.form_canvas)
        item = self.form_canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda _: self.form_canvas.configure(scrollregion=self.form_canvas.bbox("all")))
        self.form_canvas.bind("<Configure>", lambda e: self.form_canvas.itemconfigure(item, width=e.width))
        self.values = {}
        def field(label, key, default="", choices=None):
            ttk.Label(form, text=label).pack(anchor="w", pady=(5, 1))
            v = tk.StringVar(value=default); self.values[key] = v
            w = ttk.Combobox(form, textvariable=v, values=choices) if choices is not None else ttk.Entry(form, textvariable=v)
            w.pack(fill="x")
            return w
        field("Output column name", "name", "result")
        field("Operation", "operation", "Expression", list(OPERATIONS))
        self.reference_box = field("Expression or column list (comma separated)", "values", "a.id")
        hint(self.reference_box, "Refer to columns as alias.column (a.mag). Type a. to list the columns of catalog a, @ for the bands declared in Column roles, "
                                 "{ for column names; the list narrows as you type. Tab or Enter inserts the "
                                 "highlighted entry, the arrows choose another, Esc closes the list.", app)
        row = ttk.Frame(form); row.pack(fill="x", pady=6)
        self.space = tk.StringVar(value=field_text("combine.space"))
        ttk.Label(row, text="Average in").pack(side="left")
        space = ttk.Combobox(row, textvariable=self.space, values=["magnitude", "flux"], state="readonly", width=11)
        space.pack(side="left", padx=5)
        hint(space, "flux: means of magnitudes are computed on relative fluxes 10^(-0.4 m) and converted back; "
                    "the zero point cancels. Other operations are unaffected.", app)
        self.sigma, self.minimum = tk.StringVar(value=field_text("combine.sigma")), tk.StringVar(value=field_text("combine.min_count"))
        row = ttk.Frame(form); row.pack(fill="x", pady=5)
        ttk.Label(row, text="Clipping σ (blank: none)").pack(side="left")
        ttk.Entry(row, textvariable=self.sigma, width=5).pack(side="left", padx=5)
        ttk.Label(row, text="Min. measurements").pack(side="left")
        ttk.Entry(row, textvariable=self.minimum, width=4).pack(side="left", padx=5)
        app._button(self.form_actions, "Add / update column", self.add_column).pack(fill="x", pady=(6, 0))
        inputs = app._button(self.form_actions, "Add input columns…", self.add_input_columns_dialog)
        inputs.pack(fill="x", pady=(6, 0))
        hint(inputs, "Copy columns of the input catalogs unchanged into the combined catalog, e.g. every column "
                     "of the reference next to your expressions. Reference columns keep their names; those of "
                     "catalog b, c … get the alias as suffix (mag_b). Objects to retain chooses the rows.", app)
        bands = app._button(self.form_actions, "Add band averages", self.add_band_averages)
        bands.pack(fill="x", pady=(6, 0))
        hint(bands, "Add one output column per Band / system label declared in Column roles: the weighted mean "
                    "WAVE(@band) of that band's magnitudes in every catalog, with its _ERR column when the "
                    "magnitudes have uncertainties. Average in, clipping and minimum measurements apply.", app)
        ttk.Label(legacy, text="Expressions separated by ;\nExample: ID; AVE(mag_[1-3]); a.mag-b.mag", wraplength=350).pack(anchor="w")
        self.legacy_expression, self.legacy_names = tk.StringVar(value="ID; N_PRESENT"), tk.StringVar(value="association_id; n_catalogs")
        expressions = ttk.Entry(legacy, textvariable=self.legacy_expression)
        expressions.pack(fill="x", pady=8)
        self.completers = [ExpressionCompleter(app, widget, self.completion_catalogs, self.session_bands)
                           for widget in (self.reference_box, expressions, self.filter_entry)]
        hint(expressions, "CataComb output expressions separated by semicolons. Example: ID; AVE(mag_[1-3]); a.mag-b.mag. Only the documented expression language is accepted, not Python code.", app)
        ttk.Label(legacy, text="Output names in the same order, separated by ;").pack(anchor="w")
        names = ttk.Entry(legacy, textvariable=self.legacy_names)
        names.pack(fill="x", pady=8)
        hint(names, "One unique output column name per expression, in the same order, separated by semicolons. Leave blank to generate names automatically.", app)
        app._button(legacy, "Import expressions", self.import_legacy).pack(fill="x")
        ttk.Label(legacy, text="Plain lists: first valid value. AVE/WAVE: measurements to combine. Statistics use symmetric clipping and valid uncertainties.", wraplength=350).pack(anchor="w", pady=12)
        row = ttk.Frame(output_page); row.pack(side="bottom", fill="x", pady=(5, 0))
        app._button(row, "Remove selected", self.remove_column).pack(side="left")
        table_box = ttk.Frame(output_page); table_box.pack(fill="both", expand=True)
        self.spec_table = ttk.Treeview(table_box, columns=("name", "expression"), show="headings", height=3)
        self.spec_table.heading("name", text="Column"); self.spec_table.heading("expression", text="Operation")
        self.spec_table.column("name", width=app.ui.px(110)); self.spec_table.column("expression", width=app.ui.px(210))
        specs_scroll = ttk.Scrollbar(table_box, orient="vertical", command=self.spec_table.yview)
        specs_scroll.pack(side="right", fill="y")
        self.spec_table.configure(yscrollcommand=specs_scroll.set)
        self.spec_table.pack(fill="both", expand=True, pady=(8, 0))
        self.spec_table.bind("<<TreeviewSelect>>", self.edit_column)
        ttk.Label(preview, text="PREVIEW AND RESULTS", style="Subtitle.TLabel").pack(anchor="w")
        self.preview_table = app._table(preview, paged=True)
        for widget,description in zip(self.binding_boxes,(
            "Matching uses the accepted result from the Matching tab, whether original sky, registered plane or an explicitly common native plane. Alignment uses accepted correspondences from the fitted geometric model, including pixel-only data. Explicit IDs joins exact external identifiers; these must be unique and have the same meaning across inputs, and generated local indices cannot identify stars across catalogs. Loaded recipes retain their verified associations until Use current catalogs is selected.",
            "reference retains every row of reference a, with missing values where secondary catalogs have no match. common retains only objects present in every catalog. outer also appends unmatched secondary sources as separate objects; it does not infer transitive links between different secondary catalogs. Each object has at most one row per input catalog.")):
            hint(widget,description,app)
        help_tree(parent, app, COMMON_HELP)
        for variable in (self.selection, self.join, self.link_mode, self.detail_columns):
            variable.trace_add("write", lambda *_: setattr(self, "result", None))

    def error(self, exc):
        self.app.last_error = str(exc)
        self.app.status.set(str(exc))

    def refresh_columns(self):
        self.spec_table.delete(*self.spec_table.get_children())
        for i, spec in enumerate(self.specs):
            self.spec_table.insert("", "end", iid=str(i), values=(spec["name"], spec.get("expression", "Photometry")))
        self.result = None
        self.editor_tabs.tab(2, text=f"Output columns ({len(self.specs)})")

    def edit_column(self, _=None):
        selected = self.spec_table.selection()
        if not selected:
            return
        spec = self.specs[int(selected[0])]
        self.values["name"].set(spec["name"])
        self.values["operation"].set("Expression")
        if "expression" in spec:
            self.values["values"].set(spec["expression"])
        else:
            # Photometry specs of older recipes are edited as the equivalent expression.
            config = spec["photometry"]
            values, errors = ",".join(config["values"]), ",".join(config.get("errors") or [])
            self.values["values"].set(f"WAVE({values}:{errors})" if errors else f"AVE({values})")
        options = spec.get("statistics", spec.get("photometry", {}))
        self.space.set(options.get("space", field_text("combine.space")))
        self.sigma.set("" if options.get("sigma") is None else str(options["sigma"]))
        self.minimum.set(str(options.get("min_count", 1)))

    def add_column(self):
        try:
            name, op, text = (self.values[k].get().strip() for k in ("name", "operation", "values"))
            options = self._statistics()
            expression = text
            if OPERATIONS.get(op):
                expression = f"{OPERATIONS[op]}({text})"
            elif op == "Color (A−B)":
                parts = text.split(",")
                if len(parts) != 2:
                    raise CombinationError("A color requires two comma-separated columns.")
                expression = f"({parts[0]})-({parts[1]})"
            spec = {"name": name, "expression": expression, "statistics": options}
            updated = [s for s in self.specs if s["name"] != name]+[spec]
            CombinationRecipe(updated)
            self.specs = updated
            self.refresh_columns()
        except (ValueError, TypeError) as exc:
            self.error(exc)

    def _statistics(self):
        options = {"sigma": float(self.sigma.get()) if self.sigma.get().strip() else None,
                   "min_count": int(self.minimum.get())}
        if self.space.get() == "flux":
            options["space"] = "flux"
        return options

    def session_bands(self):
        """Band / system labels declared in the Column roles of the catalogs being combined."""
        cats = self.bound.catalogs if self.bound else {a: c for a, (_, _, c) in self.session_aliases().items()}
        labels = []
        for cat in cats.values():
            roles = (cat.metadata.get("gui_column_roles") or {}) if cat is not None else {}
            label = str(roles.get("band", "")).strip()
            if label and roles.get("magnitude") and label.casefold() not in {x.casefold() for x in labels}:
                labels.append(label)
        return labels

    def add_band_averages(self):
        try:
            options = self._statistics()
        except ValueError as exc:
            self.error(exc); return
        labels = self.session_bands()
        if not labels:
            self.error("No catalog declares a Band / system label in Column roles."); return
        specs = list(self.specs)
        for label in labels:
            name = re.sub(r"\W+", "_", label).strip("_") or "band"
            selector = f"@{label}" if re.fullmatch(r"[A-Za-z0-9.]+(?:_[A-Za-z0-9.]+)*", label) else f"@`{label}`"
            specs = [s for s in specs if s["name"] != name]+[{"name": name, "expression": f"WAVE({selector})",
                                                              "statistics": dict(options)}]
        try:
            CombinationRecipe(specs)
        except (ValueError, TypeError) as exc:
            self.error(exc); return
        self.specs = specs
        self.refresh_columns()
        self.app.status.set(f"Band averages added: {', '.join(labels)}.")

    def input_columns(self, alias):
        """Columns of one catalog that can be copied (no generated row identifiers)."""
        catalog = self.completion_catalogs()[alias]
        generated = catalog.metadata.get("generated_id_column") if catalog.metadata.get("generated_id") else None
        return [c for c in catalog.table.columns if c != generated and not str(c).startswith("_catapack")]

    def add_input_columns_dialog(self):
        """Choose, catalog by catalog, input columns to copy into the combined catalog."""
        app = self.app
        catalogs = self.completion_catalogs()
        if not catalogs:
            self.error("Add catalogs first."); return None
        px = app.ui.px
        names = {a: row[0] for a, row in self.session_aliases().items()} if not self.bound else {}
        labels = {f"{alias} = {names.get(alias, alias)}": alias for alias in catalogs}
        selected = {alias: [] for alias in catalogs}
        window = tk.Toplevel(app.root); window.title("Add input columns"); window.transient(app.root)
        window.geometry(f"{px(560)}x{px(560)}"); window.minsize(px(420), px(380))
        window.configure(background=app.colors["bg"])
        box = ttk.Frame(window, padding=px(14)); box.pack(fill="both", expand=True)
        ttk.Label(box, text="Copy input columns unchanged into the combined catalog. Columns of the reference (a) "
                            "keep their names; the others get the catalog alias as suffix (mag → mag_b). Objects "
                            "to retain decides the rows: common keeps matched objects only.",
                  wraplength=px(520), justify="left").pack(anchor="w")
        top = ttk.Frame(box); top.pack(fill="x", pady=(px(10), px(6)))
        ttk.Label(top, text="Catalog").pack(side="left")
        current = tk.StringVar(value=next(iter(labels)))
        chooser = ttk.Combobox(top, textvariable=current, values=list(labels), state="readonly")
        chooser.pack(side="left", fill="x", expand=True, padx=(px(8), 0))
        footer = ttk.Frame(box); footer.pack(side="bottom", fill="x", pady=(px(8), 0))
        summary = tk.StringVar()
        ttk.Label(box, textvariable=summary, style="Subtitle.TLabel").pack(side="bottom", anchor="w", pady=(px(6), 0))
        frame = ttk.Frame(box); frame.pack(fill="both", expand=True)
        listbox = tk.Listbox(frame, selectmode="multiple", exportselection=False, activestyle="none",
                             background=app.colors["panel"], foreground=app.colors["fg"],
                             selectbackground=app.colors.get("accent", app.colors["surface"]),
                             highlightthickness=0, borderwidth=0)
        bar = ttk.Scrollbar(frame, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y"); listbox.pack(side="left", fill="both", expand=True)
        def alias():
            return labels[current.get()]
        def count():
            chosen = {a: c for a, c in selected.items() if c}
            summary.set(f"{sum(map(len, chosen.values()))} columns selected in {len(chosen)} catalogs."
                        if chosen else "No columns selected.")
        def show(_=None):
            columns = self.input_columns(alias())
            listbox.delete(0, "end")
            for i, column in enumerate(columns):
                listbox.insert("end", column)
                if column in selected[alias()]:
                    listbox.selection_set(i)
            count()
        def store(_=None):
            columns = self.input_columns(alias())
            selected[alias()] = [columns[i] for i in listbox.curselection()]
            count()
        def choose(every):
            listbox.selection_set(0, "end") if every else listbox.selection_clear(0, "end")
            store()
        def add():
            chosen = {a: c for a, c in selected.items() if c}
            if not chosen:
                summary.set("Select at least one column."); return
            specs = input_column_specs(chosen, catalogs, reference=next(iter(catalogs)), taken={s["name"] for s in self.specs})
            try:
                CombinationRecipe(self.specs+specs)
            except (ValueError, TypeError) as exc:
                summary.set(str(exc)); return
            self.specs = self.specs+specs
            self.refresh_columns()
            app.status.set(f"{len(specs)} input columns added to the recipe.")
            window.destroy()
        chooser.bind("<<ComboboxSelected>>", show)
        listbox.bind("<<ListboxSelect>>", store)
        for text, command in (("All", lambda: choose(True)), ("None", lambda: choose(False))):
            app._button(footer, text, command).pack(side="left", padx=(0, px(6)))
        app._button(footer, "Add columns", add, style="Accent.TButton").pack(side="right")
        window.chooser, window.listbox, window.select_all, window.add = chooser, listbox, lambda: choose(True), add
        window.show, window.store = show, store
        window.selected = selected
        show()
        return window

    def uncertainty_pairs(self):
        """{measurement: uncertainty} from the Uncertainties field (ValueError if malformed)."""
        pairs = {}
        for item in self.uncertainties.get().split(","):
            if not item.strip():
                continue
            value, sep, error = item.partition("=")
            if not sep or not value.strip() or not error.strip():
                raise CombinationError("Write uncertainties as measurement=uncertainty pairs, e.g. I=eI.")
            pairs[value.strip()] = error.strip()
        return pairs or None

    def remove_column(self):
        selected = self.spec_table.selection()
        if selected:
            del self.specs[int(selected[0])]
            self.refresh_columns()

    def import_legacy(self):
        try:
            names = [n.strip() for n in self.legacy_names.get().split(";")] if self.legacy_names.get().strip() else None
            recipe = CombinationRecipe.from_catacomb(self.legacy_expression.get(), names=names)
            self.specs = recipe.columns
            self.refresh_columns()
        except (ValueError, TypeError) as exc:
            self.error(exc)

    @staticmethod
    def alias(position):
        """a = reference; b … z = first 25 comparisons; then cat27, cat28, …"""
        return "a" if position == 0 else chr(ord("b")+position-1) if position <= 25 else f"cat{position+1}"

    def session_aliases(self):
        """{alias: (name, session entry or None, catalog)} for the reference and every comparison."""
        rows = self.app.session_catalogs() if self.app.left is not None else [("Reference", None, None), ("Comparison", None, self.app.right)]
        # The aliases of an opened job follow their catalogs; the others are named by position.
        sources = [self.app.reference_source, *(row[1].source if row[1] is not None else {} for row in rows[1:])]
        given = [source.get("alias") for source in sources]
        taken, result = {alias.casefold() for alias in given if alias}, {}
        for i, row in enumerate(rows):
            alias, position = given[i], i
            while not alias or alias in result:
                alias = self.alias(position)
                alias, position = None if alias in taken else alias, position+len(rows)
            result[alias] = row
        return result

    def describe_aliases(self):
        names = [f"{a} = {name}" for a, (name, _, _) in self.session_aliases().items()]
        return ", ".join(names[:8]) + (f", … ({len(names)} catalogs)" if len(names) > 8 else "")

    def use_current(self):
        self.bound = self.loaded_recipe = self.result = None
        self.extra_catalogs = {}
        for widget in self.binding_boxes:
            widget.configure(state="readonly")
        self.info.set(f"Current catalogs: {self.describe_aliases()}. Choose associations and objects to retain.")
        self.update_references()

    def completion_catalogs(self):
        """{alias: catalog} that expressions can refer to now."""
        if self.bound:
            return dict(self.bound.catalogs)
        cats = {a: cat for a, (_, _, cat) in self.session_aliases().items() if cat is not None}
        cats.update(self.extra_catalogs)
        return cats

    def update_references(self):
        if self.bound:
            cats = self.bound.catalogs
        else:
            cats = {a: cat for a, (_, _, cat) in self.session_aliases().items()}
            cats.update(self.extra_catalogs)
        self.reference_catalogs = {a: cat for a, cat in cats.items() if cat is not None}

    def recipe(self):
        return CombinationRecipe(self.specs, selection=self.selection.get().strip() or None,
                                 statistics=self.loaded_recipe.statistics if self.loaded_recipe else {"sigma": None, "min_count": 1},
                                 uncertainties=self.uncertainty_pairs(), detail_columns=bool(self.detail_columns.get()))

    def capture(self):
        recipe = self.recipe()
        options = {"batch_size": int(self.batch.get()) if self.batch.get().strip() else None,
                   "working_memory_mb": self.app.apply_working_memory(),
                   "cancel": self.app.cancel_event.is_set}
        if self.bound is not None:
            bound = self.bound
            # Join selection belongs to the saved binding; UI changes do not silently
            # rebuild a loaded association table against unrelated current catalogs.
            return recipe, lambda: bound, options
        if self.app.left is None or self.app.right is None:
            raise CombinationError("Add catalogs first, or open a complete recipe.")
        mode, join = self.link_mode.get(), self.join.get()
        session = self.session_aliases()
        reference = next(iter(session))
        cats, links, skipped, failed = {reference: self.app.left}, {}, [], []
        for alias, (name, entry, cat) in session.items():
            if alias == reference:
                continue
            if entry is not None and entry.align_error:  # left out of every step after the alignment, whatever the link
                failed.append(name); continue
            # Star topology: every comparison links to the reference through its own result.
            alignment = entry.alignment if entry is not None else self.app.alignment
            match = entry.result if entry is not None else self.app.result
            link = None if mode == "Explicit IDs" else alignment if mode == "Alignment" else match
            if mode != "Explicit IDs" and link is None:
                skipped.append(name); continue
            cats[alias] = cat
            if link is not None:
                links[alias] = link
        if len(cats) < 2 and len(failed) == len(session)-1:
            raise CombinationError(f"Every comparison is left out, because its alignment failed: {', '.join(failed)}.")
        if len(cats) < 2:
            raise CombinationError("Align the current catalogs first." if mode == "Alignment" else "Match the current catalogs first.")
        self.skipped, self.failed = skipped, failed
        cats.update(self.extra_catalogs)
        radius, policy = float(self.app.fields["radius"].get()), self.app.fields["policy"].get()
        extra = {"alpha": self.app._false_rate()} if policy == "probabilistic" else {}
        angular_radius=self.app.angular_match_radius() if self.extra_catalogs and self.app.left.sky is not None else None
        def build():
            if mode == "Explicit IDs":
                return AssociationSet.from_ids(cats, reference=reference, join=join)
            for alias, cat in cats.items():
                if alias == reference or alias in links:
                    continue
                if cats[reference].sky is None or cat.sky is None:
                    raise CombinationError(f"Additional catalog {alias} needs a common sky frame or explicit positional links through the Python API; pixel coordinates cannot be treated as RA/Dec.")
                links[alias] = crossmatch(cats[reference], cat, radius=angular_radius*u.arcsec, policy=policy,
                                         cancel=self.app.cancel_event.is_set, **extra)
            return AssociationSet.from_links(cats, links, reference=reference, join=join)
        return recipe, build, options

    def run(self, *, preview=False):
        try:
            recipe, build, options = self.capture()
        except (ValueError, TypeError) as exc:
            self.error(exc); return
        if preview:
            options["limit"] = 500
        signature = (recipe.to_dict(), self.join.get(), self.link_mode.get(), self.bound)
        skipped, failed = (list(self.skipped), list(self.failed)) if self.bound is None else ([], [])
        def operation():
            associations = build()
            return recipe.execute(associations, **options), associations
        def accept(value):
            result, associations = value
            try:
                unchanged = (self.recipe().to_dict() == signature[0] and self.join.get() == signature[1]
                             and self.link_mode.get() == signature[2] and self.bound is signature[3])
            except (ValueError, TypeError):
                unchanged = False
            if not unchanged:
                self.result = None
                self.info.set("Settings changed during calculation: run a new preview or Calculate all.")
                return
            self.result = None if preview else result
            scientific = [s["name"] for s in recipe.columns]
            self.app._show(self.preview_table, result.table[scientific+[c for c in result.table if c not in scientific]])
            self.info.set(f"{'Preview' if preview else 'Complete result'}: {len(result.table):,} objects · "
                          f"{len(associations.catalogs)} catalogs · join {associations.join}. "
                          f"{'Preview cannot be exported as a complete result.' if preview else 'Recipe and provenance are included in the export.'}"
                          + (f" Skipped (no {self.link_mode.get().lower()} result): {', '.join(skipped[:5])}{' …' if len(skipped) > 5 else ''}." if skipped else "")
                          + (f" Left out (alignment failed): {', '.join(failed[:5])}{' …' if len(failed) > 5 else ''}." if failed else "")
                          + (" Note: "+" ".join(result.catalog.metadata.get("warnings", [])) if result.catalog.metadata.get("warnings") else ""))
        self.app._start("Combining catalogs…", operation, accept)

    def save_recipe(self):
        try:
            recipe, build, _ = self.capture()
        except (ValueError, TypeError) as exc:
            self.error(exc); return
        path = filedialog.asksaveasfilename(parent=self.app.root, title="Save complete recipe", defaultextension=".json", filetypes=[("CataPack recipe", "*.json")])
        if not path:
            return
        def operation():
            associations = build()
            recipe.inspect(associations)
            sources = {a: describe_source(c) for a,c in associations.catalogs.items()}
            if any(s is None for s in sources.values()):
                sources = None
            return recipe.save(path, associations, sources=sources, overwrite=True)
        self.app._start("Saving recipe and associations…", operation,
                        lambda _: self.info.set("Recipe saved. Source contents are checked before reuse."))

    def open_recipe(self):
        path = filedialog.askopenfilename(parent=self.app.root, title="Open recipe", filetypes=[("CataPack recipe", "*.json")])
        if path:
            self.load_recipe(path)

    def load_recipe(self, path):
        def accept(value):
            recipe, bound = value
            self.loaded_recipe, self.bound = recipe, bound
            self.specs = recipe.columns
            self.selection.set(recipe.selection or "")
            self.detail_columns.set(recipe.detail_columns)
            self.uncertainties.set(", ".join(f"{k}={v}" for k, v in (recipe.uncertainties or {}).items()))
            self.refresh_columns()
            if bound:
                self.join.set(bound.join)
                for widget in self.binding_boxes:
                    widget.configure(state="disabled")
                self.info.set("Recipe verified · "+" · ".join(f"{a}: {len(c):,} sources" for a,c in bound.catalogs.items())+
                              ". To change associations: Use current catalogs.")
            else:
                for widget in self.binding_boxes:
                    widget.configure(state="readonly")
                self.info.set("Definition loaded. Current catalogs will be used.")
            self.update_references()
        self.app._start("Opening and verifying recipe…", lambda: CombinationRecipe.load(path), accept)

    def export_result(self):
        if not self.app._guard(self.result is not None, "Calculate all before exporting the complete result."):
            return
        result = self.result
        path = self.app._save_path("Export combined catalog")
        if path:
            self.app._start("Exporting combined catalog…", lambda: result.write(path, overwrite=True), lambda _: None)

    def export_blocks(self):
        try:
            recipe, build, options = self.capture()
        except (ValueError, TypeError) as exc:
            self.error(exc); return
        # A save-file chooser selects a NEW directory name, not an existing folder.
        path = filedialog.asksaveasfilename(parent=self.app.root, title="Name of a new folder for output blocks", defaultextension="")
        if path:
            self.app._start("Calculating and exporting Parquet blocks…",
                            lambda: recipe.write_dataset(build(), path, **options),
                            lambda s: self.info.set(f"Exported {s['objects_output']:,} objects in {len(s['parts'])} blocks."))

    def add_catalog_dialog(self):
        if self.bound is not None:
            self.error("Choose Use current catalogs before adding catalogs; loaded recipe associations are already defined.")
            return
        window = tk.Toplevel(self.app.root)
        window.title("Add a catalog to combination")
        window.geometry("620x420"); window.transient(self.app.root)
        box = ttk.Frame(window, padding=18); box.pack(fill="both", expand=True)
        ttk.Label(box, text="New sources are linked to a. Sky matching uses the radius and policy from the Matching tab.", wraplength=570).pack(anchor="w")
        fields = {}
        for label, key, default in (("Alias (e.g. c)", "alias", f"cat{len(self.extra_catalogs)+3}"),
                                    ("File", "path", ""),
                                    ("hugs profile or blank", "profile", ""), ("FITS HDU / HDF5 dataset (optional)", "selector", "")):
            ttk.Label(box, text=label).pack(anchor="w", pady=(5, 0))
            fields[key] = tk.StringVar(value=default)
            row = ttk.Frame(box); row.pack(fill="x")
            entry = ttk.Entry(row, textvariable=fields[key])
            entry.pack(side="left", fill="x", expand=True)
            hint(entry, COMMON_HELP.get(label, field_help(key)), self.app)
            if key == "path":
                def browse():
                    name = filedialog.askopenfilename(parent=window, title="Choose catalog")
                    if name: fields["path"].set(name)
                ttk.Button(row, text="Browse…", command=browse).pack(side="left", padx=6)
        def load():
            import re
            alias = fields["alias"].get().strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", alias) or alias in self.session_aliases() or alias in self.extra_catalogs:
                self.error("Choose a new alias using letters, digits and underscores."); return
            try:
                path = fields["path"].get().strip()
                options = {}
                if fields["profile"].get().strip(): options["profile"] = fields["profile"].get().strip()
                selector = fields["selector"].get().strip()
                if selector:
                    key = "dataset" if Path(path).suffix.lower() in (".h5", ".hdf5", ".hd5") else "hdu"
                    options[key] = int(selector) if key == "hdu" and selector.isdigit() else selector
            except (ValueError, TypeError) as exc:
                self.error(exc); return
            window.destroy()
            def accept(cat):
                self.bound = self.result = None
                self.extra_catalogs[alias] = cat
                self.info.set("Additional catalogs: "+" · ".join(f"{a}: {len(c):,}" for a,c in self.extra_catalogs.items()))
                self.update_references()
                self.app.column_editor.refresh()
                self.app.choose_columns()
            def read():
                return with_placeholders(read_catalog(path, **options))[0]
            self.app._start("Loading additional catalog…", read, accept)
        ttk.Button(box, text="Load catalog", command=load, style="Accent.TButton").pack(anchor="e", pady=12)
        help_tree(box, self.app, COMMON_HELP)
