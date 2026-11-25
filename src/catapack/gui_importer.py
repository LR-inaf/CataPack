"""Single import window: several files, read settings per file, one set of column roles.

The first file of a new session becomes the reference; later imports add
comparisons. Roles typed here are applied to every imported file whose
columns allow it; the others keep their detected roles and are reported, to
be adjusted afterwards in Catalogs → Column roles ("copy + exceptions").
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

import numpy as np

from .catalog import SkyColumns
from .errors import CatalogError
from .gui_help import hint, field_help, help_tree, COMMON_HELP
from .gui_roles import ColumnRoles, format_values, suggest_sentinels
from .gui_session import catalog_name

DETECTED = "Detected from the first file"
ROLE_FIELDS = [
    ("Identity", [("External ID (blank: row index)", "id_column")]),
    ("Spatial reference", [("Use for alignment", "spatial"), ("Right ascension", "ra"), ("Declination", "dec"),
                           ("RA unit", "ra_unit"), ("Dec unit", "dec_unit"), ("Position epoch", "epoch"),
                           ("Native X column", "x"), ("Native Y column", "y"), ("Native plane unit", "unit")]),
    ("Photometry", [("Magnitude", "magnitude"), ("Uncertainty (optional)", "error"),
                    ("Sampling priority (optional)", "priority"), ("Ignore priority values", "priority_exclude"),
                    ("Band / system label", "band")]),
]
FREE_TEXT = ("epoch", "unit", "priority_exclude", "band")


def role_values(catalog):
    """Form values describing a catalog's ID, sky and GUI roles."""
    roles = ColumnRoles.from_catalog(catalog)
    sky = catalog.sky
    return {**asdict(roles), "id_column": "" if catalog.metadata.get("generated_id") else catalog.id_column,
            "ra": sky.ra if sky else "", "dec": sky.dec if sky else "",
            "ra_unit": sky.ra_unit if sky else "deg", "dec_unit": sky.dec_unit if sky else "deg",
            "epoch": (sky.epoch or "") if sky else ""}


def apply_role_values(catalog, values):
    """Return catalog with the form roles; CatalogError when its columns do not allow them."""
    values = {k: str(v).strip() for k, v in values.items()}
    if bool(values["ra"]) != bool(values["dec"]):
        raise CatalogError("select both RA and Dec, or neither")
    for name in ("id_column", "ra", "dec"):
        if values[name] and values[name] not in catalog.table:
            raise CatalogError(f"missing column {values[name]!r}")
    sky = (SkyColumns(values["ra"], values["dec"], "icrs", ra_unit=values["ra_unit"] or "deg",
                      dec_unit=values["dec_unit"] or "deg", epoch=values["epoch"] or None) if values["ra"] else None)
    updated = catalog.with_columns(id_column=values["id_column"] or None, sky=sky)
    roles = ColumnRoles(**{k: values[k] for k in ColumnRoles.__dataclass_fields__})
    if roles.spatial == "Sky" and sky is None:
        roles = ColumnRoles(**{**asdict(roles), "spatial": "XY" if roles.x and roles.y else "None"})
    return roles.apply(updated)


def with_sentinels(catalog):
    """Pre-fill Ignore priority values with repeated missing-value markers; return (catalog, note)."""
    roles = ColumnRoles.from_catalog(catalog)
    column = roles.sampling
    if not column or roles.priority_exclude.strip() or column not in catalog.table:
        return catalog, None
    found = suggest_sentinels(catalog.table[column].to_numpy(float, na_value=np.nan))
    if not found:
        return catalog, None
    roles = ColumnRoles(**{**asdict(roles), "priority_exclude": format_values(found)})
    return roles.apply(catalog), f"{column}: ignoring {format_values(found)} for initialization sampling"


class ImportDialog:
    """Modal window: choose files, check how they are read, assign roles once."""

    def __init__(self, app, paths=()):
        self.app, self.files, self.columns = app, [], []
        px = app.ui.px
        self.window = window = tk.Toplevel(app.root)
        window.title("Import catalogs"); window.transient(app.root)
        window.geometry(f"{px(980)}x{px(660)}"); window.minsize(px(780), px(520))
        window.configure(background=app.colors["bg"])
        outer = ttk.Frame(window, padding=px(16)); outer.pack(fill="both", expand=True)
        new_session = app.left is None
        intro = ("Choose the catalogs to import. The first file becomes the reference; the others are comparisons. "
                 "Right-click a catalog in the sidebar later to make another one the reference."
                 if new_session else
                 "The files are added to the session as comparison catalogs of the current reference.")
        ttk.Label(outer, text=intro, wraplength=900, style="Subtitle.TLabel").pack(anchor="w", pady=(0, px(10)))
        footer = ttk.Frame(outer); footer.pack(side="bottom", fill="x", pady=(px(10), 0))
        self.status = tk.StringVar(value="")
        ttk.Label(footer, textvariable=self.status, wraplength=560).pack(side="left")
        self.import_button = ttk.Button(footer, text="Import", style="Accent.TButton", command=self.run)
        self.import_button.pack(side="right")
        ttk.Button(footer, text="Cancel", command=window.destroy).pack(side="right", padx=px(8))
        body = ttk.Panedwindow(outer, orient="horizontal"); body.pack(fill="both", expand=True)
        left, right = ttk.Frame(body, padding=(0, 0, px(10), 0)), ttk.Frame(body)
        body.add(left, weight=1); body.add(right, weight=1)
        self._files_panel(left)
        self._roles_panel(right)
        help_tree(window, app, COMMON_HELP)
        from .documentation import bind_documentation
        bind_documentation(window, "catalogs", app)
        if paths:
            self.add_paths(paths)
        window.grab_set()

    # -- files ---------------------------------------------------------------
    def _files_panel(self, parent):
        app, px = self.app, self.app.ui.px
        box = ttk.LabelFrame(parent, text="Files", padding=px(8)); box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(box, columns=("role", "read"), show="tree headings", height=8, selectmode="browse")
        self.tree.heading("#0", text="File"); self.tree.heading("role", text="Role"); self.tree.heading("read", text="Read as")
        self.tree.column("#0", width=px(200)); self.tree.column("role", width=px(90), stretch=False)
        self.tree.column("read", width=px(110), stretch=False)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self._show_selected())
        hint(self.tree, "Files to import, in order. The first becomes the reference of a new session. Select a file to change how it is read.", app)
        row = ttk.Frame(box); row.pack(fill="x", pady=(px(6), 0))
        for text, command, tip in (
                ("Add files…", self.browse, "Choose one or more catalog files (CSV, TSV, text, FITS, Parquet, HDF5)."),
                ("Remove", self.remove, "Remove the selected file from this import."),
                ("Move up", lambda: self.move(-1), "Move the selected file up; the first file becomes the reference."),
                ("Move down", lambda: self.move(1), "Move the selected file down.")):
            button = ttk.Button(row, text=text, command=command, width=1)
            button.pack(side="left", fill="x", expand=True, padx=(0, px(4)))
            hint(button, tip, app)
        settings = ttk.LabelFrame(parent, text="Selected file", padding=px(8)); settings.pack(fill="x", pady=(px(10), 0))
        self.profile, self.selector = tk.StringVar(value="auto"), tk.StringVar()
        for label, variable, choices, key in (("Profile", self.profile, ["auto", "hugs"], "profile"),
                                              ("HDU / dataset", self.selector, None, "selector")):
            line = ttk.Frame(settings); line.pack(fill="x", pady=px(2)); line.columnconfigure(1, weight=1)
            caption = ttk.Label(line, text=label, width=15); caption.grid(row=0, column=0, sticky="w")
            widget = (ttk.Combobox(line, textvariable=variable, values=choices, state="readonly", width=1) if choices
                      else ttk.Entry(line, textvariable=variable, width=1))
            widget.grid(row=0, column=1, sticky="ew")
            hint(caption, field_help(key), app); hint(widget, field_help(key), app)
        self.profile.trace_add("write", lambda *_: self._store_selected())
        self.selector.trace_add("write", lambda *_: self._store_selected())
        preview = ttk.Button(settings, text="Setup / preview…", command=self.preview)
        preview.pack(fill="x", pady=(px(6), 0))
        hint(preview, "Inspect a sample of the selected file and override the text separator or header if detection needs adjusting. Input files are never modified.", app)

    def add_paths(self, paths):
        known = {f["path"] for f in self.files}
        for path in paths:
            path = str(path)
            if path and path not in known:
                self.files.append({"path": path, "profile": "hugs" if Path(path).name == "hugs_cat.txt" else "auto",
                                   "selector": "", "options": {}})
                known.add(path)
        self._refresh_files()
        self._load_columns()

    def browse(self):
        from .gui import CATALOG_TYPES
        paths = filedialog.askopenfilenames(parent=self.window, title="Choose catalogs", filetypes=CATALOG_TYPES)
        if paths:
            self.add_paths(paths)

    def remove(self):
        index = self._selected_index()
        if index is not None:
            del self.files[index]
            self._refresh_files(); self._load_columns()

    def move(self, step):
        index = self._selected_index()
        if index is None or not 0 <= index+step < len(self.files):
            return
        self.files[index], self.files[index+step] = self.files[index+step], self.files[index]
        self._refresh_files(select=index+step); self._load_columns()

    def _selected_index(self):
        selected = self.tree.selection()
        return int(selected[0]) if selected else None

    def _refresh_files(self, select=None):
        self.tree.delete(*self.tree.get_children())
        new_session = self.app.left is None
        for index, record in enumerate(self.files):
            role = ("reference" if index == 0 else "comparison") if new_session else "comparison"
            read = record["profile"] if record["profile"] != "auto" else (
                "custom text" if record["options"] else "auto")
            if record["selector"]:
                read += f" · {record['selector']}"
            self.tree.insert("", "end", iid=str(index), text=catalog_name(record["path"]), values=(role, read))
        if self.files:
            self.tree.selection_set(str(select if select is not None else len(self.files)-1))
        self.status.set(f"{len(self.files)} file{'s' if len(self.files) != 1 else ''} selected." if self.files else
                        "Add one or more catalog files.")

    def _show_selected(self):
        index = self._selected_index()
        if index is None:
            return
        record = self.files[index]
        self._loading = True
        self.profile.set(record["profile"]); self.selector.set(record["selector"])
        self._loading = False

    def _store_selected(self):
        index = self._selected_index()
        if index is None or getattr(self, "_loading", False):
            return
        record = self.files[index]
        if (record["profile"], record["selector"]) != (self.profile.get(), self.selector.get().strip()):
            record["profile"], record["selector"] = self.profile.get(), self.selector.get().strip()
            record["options"] = {}
            self._refresh_files(select=index)
            if index == 0:
                self._load_columns()

    def options(self, record):
        options = dict(record["options"])
        options.update(self.app._catalog_options(record["path"], record["profile"], record["selector"]))
        return options

    def preview(self):
        index = self._selected_index()
        if index is None:
            self.status.set("Select a file first."); return
        record = self.files[index]
        from .gui_import import configure_import_record
        def applied(options):
            record["options"] = options
            self._refresh_files(select=index)
            if index == 0:
                self._load_columns()
        configure_import_record(self.app, record, applied, parent=self.window)

    # -- roles ---------------------------------------------------------------
    def _roles_panel(self, parent):
        app, px = self.app, self.app.ui.px
        top = ttk.Frame(parent); top.pack(fill="x")
        caption = ttk.Label(top, text="Start from"); caption.pack(side="left", padx=(0, px(6)))
        sources = [DETECTED] + [name for name, _, cat in app.session_catalogs() if cat is not None] if app.left is not None else [DETECTED]
        self.source = tk.StringVar(value=DETECTED)
        start = ttk.Combobox(top, textvariable=self.source, values=sources, state="readonly", width=1)
        start.pack(side="left", fill="x", expand=True)
        start.bind("<<ComboboxSelected>>", lambda _: self._fill_roles())
        text = ("Prefill the column roles from the first file's detected columns, or copy the roles of a catalog "
                "already loaded. The roles below are applied to every imported file whose columns allow them.")
        hint(caption, text, app); hint(start, text, app)
        canvas_box = ttk.LabelFrame(parent, text="Column roles for every file in this import", padding=px(8))
        canvas_box.pack(fill="both", expand=True, pady=(px(8), 0))
        canvas = tk.Canvas(canvas_box, highlightthickness=0, background=app.colors["bg"])
        bar = ttk.Scrollbar(canvas_box, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y"); canvas.pack(side="left", fill="both", expand=True)
        form = ttk.Frame(canvas)
        item = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
        canvas.bind("<MouseWheel>", lambda event: canvas.yview_scroll(int(-event.delta/120), "units"))
        self.values, self.combos = {}, {}
        for title, items in ROLE_FIELDS:
            group = ttk.LabelFrame(form, text=title, padding=px(5)); group.pack(fill="x", pady=px(3))
            for label, name in items:
                row = ttk.Frame(group); row.pack(fill="x", pady=px(2)); row.columnconfigure(1, weight=1)
                caption = ttk.Label(row, text=label, width=24); caption.grid(row=0, column=0, sticky="w", padx=(0, px(4)))
                self.values[name] = tk.StringVar()
                if name in FREE_TEXT:
                    widget = ttk.Entry(row, textvariable=self.values[name], width=1)
                else:
                    widget = ttk.Combobox(row, textvariable=self.values[name], state="readonly", width=1)
                    self.combos[name] = widget
                widget.grid(row=0, column=1, sticky="ew")
                description = field_help({"id_column": "id", "magnitude": "mag"}.get(name, name))
                hint(widget, description, app); hint(caption, description, app)
        ttk.Label(form, text="Catalogs whose columns differ keep their detected roles and are listed after the import; "
                             "adjust them in Catalogs → Column roles.", wraplength=380, style="Subtitle.TLabel").pack(anchor="w", pady=px(6))
        self._fill_roles()

    def _load_columns(self):
        """Read the header/sample of the first file to offer its columns (fast, bounded)."""
        self.columns = []
        if self.files:
            from .io import preview_catalog
            record = self.files[0]
            try:
                result = preview_catalog(record["path"], limit=5, **self.options(record))
                generated = result["metadata"].get("generated_id_column")
                self.columns = [c for c in result["columns"] if c != generated]
                self._sample = result["preview"]
            except (CatalogError, ValueError, OSError) as exc:
                self.status.set(f"{catalog_name(record['path'])}: {exc}")
        choices = {"spatial": ["None", "Sky", "XY"],
                   "ra_unit": ["deg", "hourangle", "rad", "arcsec"], "dec_unit": ["deg", "rad", "arcsec"]}
        for name, widget in self.combos.items():
            widget["values"] = choices.get(name, ["", *self.columns])
        if self.source.get() == DETECTED:
            self._fill_roles()

    def _fill_roles(self):
        if self.source.get() == DETECTED:
            values = self._detected()
        else:
            catalog = next((cat for name, _, cat in self.app.session_catalogs() if name == self.source.get()), None)
            values = role_values(catalog) if catalog is not None else self._detected()
        for name, variable in self.values.items():
            variable.set(values.get(name, ""))

    def _detected(self):
        names = set(self.columns)
        x, y = ("x", "y") if {"x", "y"} <= names else ("", "")
        ra = next((c for c in ("ra", "RA", "ra_deg", "RAJ2000") if c in names), "")
        dec = next((c for c in ("dec", "DEC", "Dec", "dec_deg", "DEJ2000") if c in names), "")
        mag = next((c for c in ("phot_g_mean_mag", "F606W_mag", "mag", "magnitude", "gmag") if c in names), "")
        spatial = "Sky" if ra and dec else "XY" if x else "None"
        return {"id_column": "", "spatial": spatial, "ra": ra if dec else "", "dec": dec if ra else "",
                "ra_unit": "deg", "dec_unit": "deg", "epoch": "", "x": x, "y": y, "unit": "pixel",
                "magnitude": mag, "error": "", "priority": "", "priority_exclude": "", "band": ""}

    # -- import --------------------------------------------------------------
    def run(self):
        app = self.app
        if app.busy:
            return
        new_session = app.left is None
        if not self.files:
            self.status.set("Add at least one catalog file."); return
        if new_session and len(self.files) < 2:
            self.status.set("Choose at least two catalogs: the first becomes the reference, the others comparisons."); return
        missing = [f["path"] for f in self.files if not Path(f["path"]).is_file()]
        if missing:
            self.status.set("File not found: " + "; ".join(missing[:3])); return
        values = {name: variable.get() for name, variable in self.values.items()}
        if bool(values["ra"].strip()) != bool(values["dec"].strip()):
            self.status.set("Select both RA and Dec, or leave both blank."); return
        configs = [(f["path"], self.options(f)) for f in self.files]
        def operation():
            from .io import read_catalog
            from .errors import CancelledError
            loaded, notes = [], []
            for path, options in configs:
                if app.cancel_event.is_set():
                    raise CancelledError("Import cancelled.")
                catalog = read_catalog(path, **options)
                try:
                    catalog = apply_role_values(catalog, values)
                except (CatalogError, ValueError, KeyError) as exc:
                    notes.append(f"{catalog_name(path)}: detected roles kept ({exc})")
                catalog, note = with_sentinels(catalog)
                if note:
                    notes.append(f"{catalog_name(path)}: {note}")
                loaded.append((path, options, catalog))
            return loaded, notes
        def accept(value):
            loaded, notes = value
            app.import_loaded(loaded, notes, new_session=new_session)
        if self.window.winfo_exists():
            self.window.destroy()
        app._start("Importing catalogs…", operation, accept)
