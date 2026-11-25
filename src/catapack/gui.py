"""Desktop client of the public API, with worker threads and explicit exports."""
from __future__ import annotations

import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
import pandas as pd
from astropy import units as u

from . import (__version__, Catalog, CancelledError, SkyColumns, align, combine_matched_photometry,
               crossmatch, crossmatch_planar, project_sky, read_catalog, transform, write_catalog)
from .gui_theme import apply_theme, read_preferences, write_preferences, normalize_theme
from .gui_help import hint, field_help, help_tree, COMMON_HELP
from .gui_plots import CatalogWorkspace, ResidualWorkspace
from .gui_combination import CombinationWorkspace
from .gui_layout import InspectorWorkspace
from .gui_inspection import SelectedPair, display_number
from .gui_log import log, log_location, install_error_reporting
from .gui_scaling import UiScale, DEFAULT_TEXT_SIZE, TEXT_SIZES, enable_dpi_awareness, monitor_work_area


class CataPackApp:
    def __init__(self, root, *, paths=None, settings_path=None):
        self.root = root
        root.title(f"CataPack {__version__} · Astronomical catalogs")
        self.settings_path = settings_path
        self.preferences = read_preferences(settings_path)
        self.ui = UiScale(root, text_size=self.preferences.get("text_size", DEFAULT_TEXT_SIZE))
        px = self.ui.px
        root.geometry(f"{min(px(1280), root.winfo_screenwidth()-px(60))}x{min(px(760), root.winfo_screenheight()-px(110))}")
        root.minsize(min(px(1050), root.winfo_screenwidth()-px(40)), min(px(700), root.winfo_screenheight()-px(80)))
        saved_theme = normalize_theme(self.preferences.get("theme", "Dark"))
        self.theme_name = tk.StringVar(value=saved_theme if saved_theme in ("Dark", "Light") else "Dark")
        self.colors = apply_theme(root, self.theme_name.get(), self.ui)
        self.ui.on_change(self._scale_changed)
        self.left = self.right = self.result = self.alignment = self.photometry = None
        self.transformed = None
        self.alignment_reference_xy = None
        self.selected_pair = None
        self.match_rows, self.alignment_rows = {}, {}
        self.events, self.cancel_event = queue.Queue(), threading.Event()
        self.busy, self.last_error = False, None
        self.worker = None
        shell = ttk.Frame(root)
        shell.pack(fill="both", expand=True)
        # Workflow sidebar: numbered steps (and, below them, room for catalog lists).
        self.sidebar = ttk.Frame(shell, style="Sidebar.TFrame", padding=(14, 20, 12, 14))
        self.sidebar.pack(side="left", fill="y")
        ttk.Label(self.sidebar, text="CataPack", style="SidebarBrand.TLabel").pack(anchor="w", padx=(6, 0))
        ttk.Label(self.sidebar, text=f"Version {__version__}", style="SidebarMuted.TLabel").pack(anchor="w", padx=(6, 0), pady=(0, 18))
        ttk.Label(self.sidebar, text="WORKFLOW", style="SidebarSection.TLabel").pack(anchor="w", padx=(6, 0), pady=(0, 6))
        self.steps_frame = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        self.steps_frame.pack(fill="x")
        self.sidebar_extra = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        self.sidebar_extra.pack(fill="both", expand=True, pady=(18, 0))
        content = ttk.Frame(shell, padding=(24, 18, 24, 14))
        content.pack(side="left", fill="both", expand=True)
        header = ttk.Frame(content); header.pack(fill="x", pady=(0, 12))
        self.step_title, self.step_caption = tk.StringVar(), tk.StringVar()
        titles = ttk.Frame(header); titles.pack(side="left", fill="x", expand=True)
        ttk.Label(titles, textvariable=self.step_title, style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(titles, textvariable=self.step_caption, style="Subtitle.TLabel", wraplength=640).pack(anchor="w", pady=(2, 0))
        controls = ttk.Frame(header); controls.pack(side="right", anchor="n")
        documentation = ttk.Button(controls, text="Documentation", command=lambda:self.show_documentation("index"))
        documentation.pack(side="left", padx=(0, 12))
        hint(documentation,"Open the English offline manual in your browser. F1 opens help for the current tab or dialog. No connection is required.",self)
        ttk.Label(controls, text="Text", style="Subtitle.TLabel").pack(side="left", padx=(0, 4))
        self.text_size = tk.StringVar(value=self.ui.text_size)
        text_size = ttk.Combobox(controls, textvariable=self.text_size, values=list(TEXT_SIZES), state="readonly", width=6)
        text_size.pack(side="left", padx=(0, 12)); text_size.bind("<<ComboboxSelected>>", lambda _: self.change_text_size())
        hint(text_size, "Text size for the whole interface, tables and plots. Monitor scaling is applied automatically on top of this choice, which is saved locally.", self)
        ttk.Label(controls, text="Theme", style="Subtitle.TLabel").pack(side="left", padx=(0, 4))
        theme = ttk.Combobox(controls, textvariable=self.theme_name, values=["Dark", "Light"], state="readonly", width=7)
        theme.pack(side="left"); theme.bind("<<ComboboxSelected>>", lambda _: self.change_theme())
        hint(theme, "Switch between light and dark appearance. The choice is saved locally.", self)
        shell = content  # the footer below belongs to the content column
        self.tabs = ttk.Notebook(content, style="Steps.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        self.catalog_tab, self.visual_tab, self.match_tab, self.align_tab, self.residual_tab, self.photo_tab = [ttk.Frame(self.tabs, padding=14) for _ in range(6)]
        for tab, label in zip((self.catalog_tab, self.visual_tab, self.match_tab, self.align_tab, self.residual_tab, self.photo_tab),
                              ("Catalogs", "Fields & pairs", "Matching", "Alignment", "Residuals", "Photometry")):
            self.tabs.add(tab, text=label)
        self.fields, self.actions, self.column_boxes = {}, [], []
        self.import_options, self.import_paths = {}, {}
        self.role_info = tk.StringVar(value="Column roles are assigned in Catalogs after loading.")
        self._catalog_ui(paths)
        self._match_ui()
        self._align_ui()
        self._photo_ui()
        self.combination_tab = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(self.combination_tab, text="Combination")
        self.combinations = CombinationWorkspace(self, self.combination_tab)
        self.workspace = CatalogWorkspace(self, self.visual_tab)
        self.residuals = ResidualWorkspace(self, self.residual_tab)
        for name in ("point_limit", "marker_size"):
            value = self.preferences.get(name)
            if value is not None and str(value) in ({"10000", "30000", "100000"} if name == "point_limit" else {"2", "5", "10", "20"}):
                getattr(self.workspace, name).set(str(value))
        self.workspace.invert_ra.set(bool(self.preferences.get("invert_ra", True)))
        if self.preferences.get("field_aspect") in ("auto", "equal"):
            self.workspace.aspect.set(self.preferences["field_aspect"])
        if self.preferences.get("residual_aspect") in ("auto", "equal"):
            self.residuals.aspect.set(self.preferences["residual_aspect"])
        if self.preferences.get("residual_plot") in self.residuals.PLOTS:
            self.residuals.plot_kind.set(self.preferences["residual_plot"])
        footer = ttk.Frame(shell)
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        # Reserve the footer before allocating the expandable notebook.
        self.tabs.pack_forget()
        self.tabs.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="Choose and load the input catalogs to begin.")
        ttk.Label(footer, textvariable=self.status, wraplength=880).pack(side="left")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=130)
        self.progress.pack(side="right", padx=8)
        ttk.Button(footer, text="Cancel", command=self.cancel_event.set).pack(side="right")
        self.poll_job = self.root.after(80, self._poll)
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        help_tree(self.root, self, COMMON_HELP)
        workflow_help = {
            "Catalogs": "Start here: choose and load the reference and comparison files. Import setup / preview checks the file layout. After loading, Column roles assigns optional IDs, celestial or pixel coordinates, units and photometry once for the whole suite.",
            "Fields & pairs": "Inspect the catalogs visually and toggle layers. Use manual control pairs if you recognize the same stars in both catalogs. Display settings affect only the plot; spatial roles for fitting come from Catalogs. Left drag zooms, wheel zooms at the pointer, right drag pans; double-click or Home resets.",
            "Matching": "Search for stellar associations within a radius and resolve ambiguous neighbors. After alignment, Auto searches in the registered reference plane, including pixel-only inputs. Select a result row to highlight that pair in Fields & pairs and Residuals. Exports include all results, not only the preview.",
            "Alignment": "Transform the comparison into the reference coordinate system. First apply spatial roles in Catalogs. Choose an initialization method, tolerance and rejection rule, then align and inspect residuals and field coverage. Fitted pairs initialize a model; run Matching afterward for an independent association search. Save the model, transformed data or WCS separately.",
            "Residuals": "Check positional differences after matching or fitting. Choose the source result and one plot at a time. Patterns across the field can reveal remaining distortions; a low training RMS alone does not validate astrometry. Residuals include measurement errors and other effects and are not automatically proper motions.",
            "Photometry": "Combine the measurements of accepted matched pairs. Assign magnitude and uncertainty columns in Catalogs, run Matching, and confirm that the measurements refer to a comparable band and calibrated system. Different filters may define a color in Combination instead of an average.",
            "Combination": "Build a new catalog from positional associations and named input columns. Define output columns or CataComb expressions, preview, then Calculate all and Export result. Save recipe preserves the computation and source references; it does not bundle the source files.",
        }
        self.step_buttons = {}
        for number, tab in enumerate(self.tabs.tabs(), start=1):
            label = self.tabs.tab(tab, "text")
            row = ttk.Frame(self.steps_frame, style="Sidebar.TFrame"); row.pack(fill="x", pady=1)
            marker = ttk.Frame(row, style="StepMarker.TFrame", width=4); marker.pack(side="left", fill="y")
            button = ttk.Button(row, text=f"{number}   {label}", style="Step.TButton", takefocus=False,
                                command=lambda tab=tab: self.tabs.select(tab))
            button.pack(side="left", fill="x", expand=True)
            hint(button, workflow_help[label], self)
            self.step_buttons[str(tab)] = (button, marker)
        hint(self.tabs, "Follow the workflow from Catalogs through alignment, matching and diagnostics to photometry or catalog combination. Hover over a step in the sidebar for its purpose and prerequisites.", self)
        self._sync_steps()
        from .documentation import bind_documentation
        bind_documentation(root,None,self)

    def show_documentation(self, topic=None):
        """Open the manual, or the contextual topic when invoked with F1."""
        from .documentation import open_documentation
        if topic is None:
            label=self.tabs.tab(self.tabs.select(),"text")
            topic={"Catalogs":"roles" if self.catalog_setup.select()==str(self.roles_page) else "catalogs",
                   "Fields & pairs":"fields","Matching":"matching","Alignment":"alignment",
                   "Residuals":"residuals","Photometry":"photometry","Combination":"combination"}.get(label,"index")
        try:
            open_documentation(topic)
        except (RuntimeError,ValueError) as exc:
            messagebox.showerror("Documentation",str(exc),parent=self.root)

    def _button(self, parent, text, command, **kwargs):
        button = ttk.Button(parent, text=text, command=command, **kwargs)
        self.actions.append(button)
        if text in COMMON_HELP: hint(button, COMMON_HELP[text], self)
        return button

    def _entry(self, parent, label, name, default="", width=16, choices=None):
        box = ttk.Frame(parent)
        caption = ttk.Label(box, text=label)
        caption.pack(anchor="w", pady=(0, 4))
        hint(caption, field_help(name), self)
        variable = tk.StringVar(value=default)
        self.fields[name] = variable
        widget = ttk.Entry(box, textvariable=variable, width=width) if choices is None else ttk.Combobox(box, textvariable=variable, values=choices, width=width, state="readonly")
        widget.pack(fill="x")
        hint(widget, field_help(name), self)
        return box, widget

    def _table(self, parent):
        box = ttk.Frame(parent)
        box.pack(fill="both", expand=True, pady=(10, 0))
        table = ttk.Treeview(box, show="headings", height=10)
        vertical, horizontal = ttk.Scrollbar(box, orient="vertical", command=table.yview), ttk.Scrollbar(box, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        box.rowconfigure(0, weight=1); box.columnconfigure(0, weight=1)
        table.grid(row=0, column=0, sticky="nsew"); vertical.grid(row=0, column=1, sticky="ns"); horizontal.grid(row=1, column=0, sticky="ew")
        return table

    @staticmethod
    def _show(table, data, *, unit=None):
        table.delete(*table.get_children())
        columns = [str(c) for c in data.columns]
        table["columns"] = columns
        rows = []
        for row in data.head(150).itertuples(index=False, name=None):
            values = []
            for col, value in zip(columns, row):
                if pd.isna(value): values.append("—")
                elif isinstance(value, (float, np.floating)):
                    shown_unit = "arcsec" if col == "separation_arcsec" else unit
                    values.append(display_number(value, shown_unit) if shown_unit else f"{value:.6g}")
                else: values.append(str(value))
            rows.append(values)
        # Size columns from the header and the first previewed values in the current font,
        # so larger text sizes and high-DPI monitors do not truncate them.
        ui = getattr(table.winfo_toplevel(), "_catapack_ui", None)
        px = ui.px if ui is not None else (lambda value: value)
        body = ui.fonts["CataPackBody"] if ui is not None else None
        heading = ui.fonts["CataPackTableHeading"] if ui is not None else None
        for index, col in enumerate(columns):
            table.heading(col, text=col)
            if body is None:
                width = 220 if col.lower() == "id" or col.lower().endswith("_id") else 135
            else:
                sample = max((body.measure(values[index]) for values in rows[:40]), default=0)
                width = min(px(320), max(px(70), heading.measure(col)+px(22), sample+px(18)))
            table.column(col, width=width, stretch=False)
        return [table.insert("", "end", values=values) for values in rows]

    def _catalog_ui(self, paths):
        self.catalog_info = tk.StringVar(value="CSV, TSV, FITS, Parquet, HDF5 and HUGS text. Input files are preserved.")
        self.catalog_layout = InspectorWorkspace(self.catalog_tab, self.colors)
        self.catalog_layout.pack(fill="both", expand=True)
        sidebar, main = self.catalog_layout.inspector, self.catalog_layout.main
        self.catalog_setup = ttk.Notebook(sidebar.body)
        self.catalog_setup.pack(fill="both", expand=True)
        self.import_page, self.roles_page = ttk.Frame(self.catalog_setup), ttk.Frame(self.catalog_setup)
        self.catalog_setup.add(self.import_page, text="Import")
        self.catalog_setup.add(self.roles_page, text="Column roles", state="disabled")
        title=ttk.Label(self.import_page, text="IMPORT SETTINGS", style="Subtitle.TLabel")
        title.pack(anchor="w", pady=(0, 8));hint(title,"Choose the file, format profile and table/dataset here. Import preserves original columns and does not require IDs, coordinates or photometry; assign those roles after loading.",self)
        defaults = paths or ("", "")
        for side, title, default in zip(("left", "right"), ("Reference catalog", "Comparison catalog"), defaults):
            frame = ttk.LabelFrame(self.import_page, text=title, padding=8)
            frame.pack(fill="x", pady=(0, 10))
            hint(frame, ("Reference: the catalog whose spatial coordinate system the other catalog will be transformed into. Choose the astrometrized catalog here for pixel-to-sky registration. " if side == "left" else "Comparison: the catalog to transform into the reference system. It may contain only detector X/Y; RA/Dec are not required for import or pixel registration. ")+"Select the file, inspect its import settings if needed, then load both catalogs. Hover over labels or controls for help.", self)
            line = ttk.Frame(frame); line.pack(fill="x")
            caption=ttk.Label(line,text="File");caption.pack(side="left");hint(caption,field_help("path"),self)
            self._button(line, "Browse…", lambda s=side: self._browse(s)).pack(side="right")
            path = tk.StringVar(value=str(default))
            self.fields[side+"_path"] = path
            entry = ttk.Entry(frame, textvariable=path, width=1)
            entry.pack(fill="x", pady=(3, 7)); hint(entry, field_help("path"), self)
            entry.xview_moveto(1)
            options = [("Profile", "profile", "auto", ["auto", "hugs"]),
                       ("HDU / dataset", "selector", "", None)]
            for label, key, val, choices in options:
                row = ttk.Frame(frame); row.pack(fill="x", pady=3)
                row.columnconfigure(1, weight=1)
                caption=ttk.Label(row,text=label,width=15)
                caption.grid(row=0,column=0,sticky="w",padx=(0,5));hint(caption,field_help(side+"_"+key),self)
                variable = tk.StringVar(value=val); self.fields[side+"_"+key] = variable
                widget = ttk.Entry(row, textvariable=variable, width=1) if choices is None else ttk.Combobox(row, textvariable=variable, values=choices, width=1)
                widget.grid(row=0, column=1, sticky="ew")
                hint(widget, field_help(side+"_"+key), self)
            self._button(frame, f"Export {'reference' if side == 'left' else 'comparison'}…", lambda s=side: self.export_catalog(s)).pack(fill="x", pady=(6, 0))
            preview = self._button(frame, "Import setup / preview...", lambda s=side: self.configure_import(s))
            preview.pack(fill="x", pady=(6, 0))
            hint(preview, "Inspect a small sample before loading. Override the text separator or header and review renamed columns without modifying the input file.", self)
            if Path(str(default)).name == "hugs_cat.txt":
                self.fields[side+"_profile"].set("hugs")
        self._button(sidebar.footer, "Load catalogs", self.load_catalogs, style="Accent.TButton").pack(fill="x")
        self._button(sidebar.footer, "Large catalogs / disk workflow…", self.open_large_catalogs).pack(fill="x", pady=(5,0))
        ttk.Label(self.import_page, text="Load first. Column roles then becomes available here for spatial coordinates, photometry and optional IDs.", wraplength=270, style="Subtitle.TLabel").pack(anchor="w", pady=5)
        from .gui_columns import ColumnRoleEditor
        self.column_editor = ColumnRoleEditor(self, self.roles_page)
        def setup_help():
            try:
                tab=self.catalog_setup.index(f"@{self.catalog_setup.winfo_pointerx()-self.catalog_setup.winfo_rootx()},{self.catalog_setup.winfo_pointery()-self.catalog_setup.winfo_rooty()}")
            except tk.TclError:return "Import files first, then assign their column roles."
            return ("Import: choose files and parsing options, inspect a bounded preview, then load both catalogs. No ID or coordinate mapping is required at this stage." if tab==0 else
                    "Column roles: available after importing. Assign external IDs (optional), sky/native coordinates and units, photometry and sampling priorities here once. Apply changes to update the suite and clear stale analysis results.")
        hint(self.catalog_setup,setup_help,self)
        ttk.Label(main, text="Inspect loaded catalogs", style="Heading.TLabel").pack(anchor="w")
        info = ttk.Label(main, textvariable=self.catalog_info, wraplength=600)
        info.pack(anchor="w", pady=(3, 7))
        main.bind("<Configure>", lambda event: info.configure(wraplength=max(240, event.width-15)), add="+")
        previews = ttk.Panedwindow(main, orient="vertical")
        previews.pack(fill="both", expand=True)
        self.catalog_previews = previews
        self.catalog_tables = {}
        for side, title in (("left", "Reference preview · first 150 rows"), ("right", "Comparison preview · first 150 rows")):
            panel = ttk.LabelFrame(previews, text=title, padding=5)
            previews.add(panel, weight=1)
            self.catalog_tables[side] = self._table(panel)
            hint(self.catalog_tables[side], "Preview of the loaded input. Scroll horizontally to inspect its columns. IDs are shown exactly; this table does not edit or filter the analysis data.", self)
        sidebar.install_bindings()

    def _browse(self, side):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a catalog", filetypes=[("Catalogs", "*.csv *.tsv *.fits *.fit *.parquet *.h5 *.hdf5 *.hd5 *.txt *.dat *.cat* *.v1"), ("All files", "*.*")])
        if path:
            self.fields[side+"_path"].set(path)
            self.fields[side+"_profile"].set("hugs" if Path(path).name == "hugs_cat.txt" else "auto")

    def open_large_catalogs(self):
        from .gui_large import LargeCatalogDialog
        return LargeCatalogDialog(self)

    def configure_import(self, side):
        from .gui_import import configure_import
        return configure_import(self, side)

    def catalog_import_options(self, side):
        path = self.fields[side+"_path"].get().strip()
        return dict(self.import_options.get(side, {})) if self.import_paths.get(side) == path else {}

    def _match_ui(self):
        controls = ttk.Frame(self.match_tab); controls.pack(fill="x")
        self.match_mode=tk.StringVar(value="Auto")
        self.match_unit=tk.StringVar(value="arcsec")
        self.match_radii={"arcsec":"0.3","pixel":"1.0"}
        self.match_context=tk.StringVar(value="Automatic: original ICRS positions, or the registered plane after alignment.")
        box=ttk.Frame(controls);box.pack(side="left",padx=(0,14))
        label=ttk.Label(box,text="Coordinate frame");label.pack(anchor="w",pady=(0,4))
        mode=ttk.Combobox(box,textvariable=self.match_mode,values=["Auto","Original sky","Aligned plane","Native plane"],state="readonly",width=18)
        mode.pack();mode.bind("<<ComboboxSelected>>",lambda _:self.refresh_match_frame())
        explanation="Auto uses registered coordinates after alignment; otherwise it uses original ICRS positions when both catalogs have them. Aligned plane searches the comparison transformed into the reference plane, in arcseconds (TAN) or native units (e.g. pixel). Original sky compares the input RA/Dec before fitting. Native plane is an explicit declaration that assigned X/Y already share one coordinate system; it applies no transformation. Radius units are shown and remembered separately for each unit."
        hint(mode,explanation,self);hint(label,explanation,self)
        box,_=self._entry(controls,"Radius","radius","0.3");box.pack(side="left",padx=(0,14))
        self.radius_caption=box.winfo_children()[0]
        self.radius_caption.configure(text="Radius [arcsec]")
        box,_=self._entry(controls,"Policy","policy","unique",choices=["unique","greedy","all"]);box.pack(side="left",padx=(0,14))
        self._button(controls, "Find matches", self.match, style="Accent.TButton").pack(side="left", pady=(20, 0))
        self._button(controls, "Export results…", self.export_matches).pack(side="left", padx=10, pady=(20, 0))
        ttk.Label(self.match_tab, text="unique: isolated pairs · greedy: one pair per source, by distance · all: every candidate", wraplength=1040).pack(anchor="w", pady=(14, 8))
        ttk.Label(self.match_tab,textvariable=self.match_context,wraplength=1040).pack(anchor="w",pady=(0,5))
        self.match_info = tk.StringVar(value="Ambiguous candidates remain available. Matching does not impose photometric band constraints.")
        ttk.Label(self.match_tab, textvariable=self.match_info, wraplength=1040).pack(anchor="w")
        self.match_table = self._table(self.match_tab)
        self.match_table.bind("<<TreeviewSelect>>", lambda _: self._inspect_table_pair("Matching"))

    def _align_ui(self):
        ttk.Label(self.align_tab, text="Transform the comparison into the spatial reference assigned in Catalogs. Sky references use a TAN plane in arcseconds; native references use their declared plane units.", wraplength=1040).pack(anchor="w")
        for key, default in (("moving_x", "x"), ("moving_y", "y"), ("reference_x", "x"), ("reference_y", "y"),
                             ("moving_priority", ""), ("reference_priority", "")):
            self.fields[key] = tk.StringVar(value=default)
        summary = ttk.Label(self.align_tab, textvariable=self.role_info, wraplength=1000)
        summary.pack(anchor="w", pady=(8, 3)); hint(summary, COMMON_HELP["Column roles"], self)
        self._button(self.align_tab, "Edit column roles in Catalogs", self.choose_columns).pack(anchor="w", pady=(0,8))
        row = ttk.Frame(self.align_tab); row.pack(fill="x")
        self.tan = tk.BooleanVar(value=True)
        for label, key, default in (("Plane tolerance", "tolerance", "0.2"), ("Polynomial degree", "degree", "1"), ("Sample stars", "sample", "80")):
            box, _ = self._entry(row, label, key, default, width=12)
            box.pack(side="left", padx=(0, 12))
        row = ttk.Frame(self.align_tab); row.pack(fill="x", pady=12)
        for label, key, default, choices in (("Initialization", "strategy", "triangles", ["triangles", "local", "auto"]),
                                             ("Outlier rejection", "rejection", "clip", ["clip", "ransac"])):
            box, _ = self._entry(row, label, key, default, width=12, choices=choices)
            box.pack(side="left", padx=(0, 8))
        self._button(row, "Align catalogs", self.align_catalogs, style="Accent.TButton").pack(side="left")
        self._button(row, "Save model…", self.export_model).pack(side="left", padx=10)
        self._button(row, "Export transformed coordinates…", lambda: self.export_catalog("transformed")).pack(side="left")
        self._button(row, "Solve / export WCS…", self.solve_wcs_dialog).pack(side="left", padx=8)
        self.align_info = tk.StringVar(value="Requires sufficient overlap and an initial geometry close to a similarity. Results include residuals and convergence.")
        alignment_summary = ttk.Label(self.align_tab, textvariable=self.align_info, wraplength=1040)
        alignment_summary.pack(anchor="w")
        hint(alignment_summary, "RMS describes the fitted pairs only. Stable means iteration convergence, not independent astrometric validation. Extrapolated stars lie outside the fitted-pair hull. Full precision remains in exports.", self)
        self.align_table = self._table(self.align_tab)
        self.align_table.bind("<<TreeviewSelect>>", lambda _: self._inspect_table_pair("Alignment"))

    def _photo_ui(self):
        ttk.Label(self.photo_tab, text="Combine measurements of accepted pairs. Both columns must represent comparable photometric measurements.", wraplength=1040).pack(anchor="w")
        for key in ("left_mag", "left_error", "right_mag", "right_error"):
            self.fields[key] = tk.StringVar()
        ttk.Label(self.photo_tab, textvariable=self.role_info, wraplength=1000).pack(anchor="w", pady=8)
        self._button(self.photo_tab, "Edit column roles in Catalogs", self.choose_columns).pack(anchor="w", pady=(0,8))
        row = ttk.Frame(self.photo_tab); row.pack(fill="x")
        for label, key, default, choices in (("Average in", "space", "magnitude", ["magnitude", "flux"]),
                                              ("Clipping σ (blank: none)", "sigma", "", None),
                                              ("Minimum valid measurements", "min_count", "2", None)):
            box, _ = self._entry(row, label, key, default, width=20, choices=choices); box.pack(side="left", padx=(0, 14))
        self.same_band = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.photo_tab, text="The selected measurements are comparable in the same band and photometric system.", variable=self.same_band).pack(anchor="w", pady=12)
        row = ttk.Frame(self.photo_tab); row.pack(fill="x")
        self._button(row, "Combine photometry", self.combine, style="Accent.TButton").pack(side="left")
        self._button(row, "Export photometry…", self.export_photometry).pack(side="left", padx=10)
        self.photo_info = tk.StringVar(value="Missing, zero and negative uncertainties are excluded from weights. The minimum count is enforced after clipping.")
        ttk.Label(self.photo_tab, textvariable=self.photo_info, wraplength=1040).pack(anchor="w", pady=(12, 0))
        self.photo_table = self._table(self.photo_tab)

    def _start(self, name, operation, accept):
        if self.busy:
            return
        self.busy, self.last_error = True, None
        self.active_operation=name
        self.cancel_event.clear()
        self.status.set(name)
        for button in self.actions:
            button.state(["disabled"])
        self.column_editor.set_busy(True)
        self.progress.start(12)
        def worker():
            try:
                result = operation()
                # Completed work (e.g. a written file) is reported truthfully even
                # if Cancel was pressed after the last cancellation checkpoint.
                self.events.put(("success", accept, (result, self.cancel_event.is_set())))
            except Exception as exc:
                if not isinstance(exc, CancelledError):
                    log.error("%s failed", name, exc_info=exc)
                self.events.put(("error", None, exc))
        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()

    def _poll(self):
        try:
            kind, accept, value = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.progress.stop()
            for button in self.actions:
                button.state(["!disabled"])
            if kind == "success":
                value, late_cancel = value
                try:
                    self.status.set("Completed before the cancellation took effect." if late_cancel else
                                    "Completed · table previews: up to 150 rows.")
                    accept(value)
                except Exception as exc:
                    log.error("Applying the result of %s failed", self.active_operation, exc_info=exc)
                    self.last_error = str(exc); self.status.set(f"{exc} · details: {log_location()}")
            else:
                self.last_error = str(value)
                self.status.set("Cancelled." if isinstance(value, CancelledError) else
                                f"Operation failed: {value or type(value).__name__} · details: {log_location()}")
                if getattr(self,"active_operation","") in ("Aligning catalogs…","Calibrating catalog WCS…"):
                    self.align_info.set(("Cancelled: " if isinstance(value,CancelledError) else "Failed: ")+str(value)+
                                        (" Previous alignment remains available." if self.alignment is not None else ""))
        self.column_editor.set_busy(self.busy)
        self.poll_job = self.root.after(80, self._poll)

    def _guard(self, condition, message):
        if not condition:
            self.last_error = message
            self.status.set(message)
            return False
        return True

    def load_catalogs(self):
        configs = []
        for side in ("left", "right"):
            get = lambda key: self.fields[side+"_"+key].get().strip()
            path, selector = get("path"), get("selector")
            options = self.catalog_import_options(side)
            if get("profile") == "hugs": options["profile"] = "hugs"
            if selector:
                if Path(path).suffix.lower() in (".h5", ".hd5", ".hdf5"):
                    options["dataset"] = selector
                else:
                    options["hdu"] = int(selector) if selector.isdigit() else selector
            configs.append((path, options))
        def operation():
            catalogs = []
            for path, options in configs:
                if self.cancel_event.is_set(): raise CancelledError("Loading cancelled.")
                catalogs.append(read_catalog(path, **options))
            return catalogs
        self._start("Loading catalogs...", operation, self._accept_catalogs)

    def _accept_catalogs(self, catalogs):
        self.selected_pair = None
        self.match_rows, self.alignment_rows = {}, {}
        self.left, self.right = catalogs
        self.result = self.alignment = self.photometry = self.transformed = None
        self.astrometry = None
        self.same_band.set(False)
        self.alignment_reference_xy = None
        for table in (self.match_table, self.align_table, self.photo_table):
            table.delete(*table.get_children())
        self.match_info.set("New catalogs loaded: run matching again.")
        self.align_info.set("New catalogs loaded: run alignment again.")
        self.photo_info.set("Combination uses associations from the current comparison.")
        self.catalog_info.set(f"Reference: {len(self.left):,} sources · Comparison: {len(self.right):,} sources · Repeated IDs: {self.left.summary()['duplicate_id_rows']} / {self.right.summary()['duplicate_id_rows']}")
        renamed = sum(sum(m["original"] != m["name"] for m in cat.metadata.get("column_name_mapping", [])) for cat in catalogs)
        if renamed:
            self.catalog_info.set(self.catalog_info.get()+f" · {renamed} column name(s) renamed; see Import setup / preview.")
        self.refresh_catalog_previews()
        for widget, side in self.column_boxes:
            widget["values"] = [""] + list(getattr(self, side).table.columns)
        self.sync_role_bindings()
        self.refresh_match_frame()
        self.column_editor.refresh()
        self.catalog_setup.tab(self.roles_page, state="normal")
        self.catalog_setup.select(self.roles_page)
        self.workspace.reset_catalogs()
        self.combinations.use_current()
        self.residuals.data = None
        self.residuals.render(empty=True)

    def choose_columns(self):
        from .gui_columns import choose_columns
        return choose_columns(self)

    def sync_role_bindings(self):
        from .gui_roles import ColumnRoles
        descriptions=[]
        for side, prefix in (("left","reference"),("right","moving")):
            cat=getattr(self,side)
            if cat is None: continue
            roles=ColumnRoles.from_catalog(cat)
            columns=(cat.sky.ra,cat.sky.dec) if roles.spatial=="Sky" and cat.sky else (roles.x,roles.y)
            self.fields[prefix+"_x"].set(columns[0]); self.fields[prefix+"_y"].set(columns[1])
            self.fields[prefix+"_priority"].set(roles.priority)
            self.fields[side+"_mag"].set(roles.magnitude); self.fields[side+"_error"].set(roles.error)
            descriptions.append(("Reference: " if side=="left" else "Comparison: ")+roles.description(cat))
            if side=="left": self.tan.set(roles.spatial=="Sky")
        self.role_info.set("\n".join(descriptions))

    def matching_frame(self):
        mode=self.match_mode.get()
        if mode=="Auto":
            mode="Aligned plane" if self.alignment is not None and self.transformed is not None else "Original sky"
        if mode=="Aligned plane":return mode,self.alignment.model.unit if self.alignment is not None else "pixel"
        if mode=="Native plane":
            from .gui_roles import ColumnRoles
            return mode,ColumnRoles.from_catalog(self.left).unit if self.left is not None else "pixel"
        return mode,"arcsec"

    def refresh_match_frame(self):
        mode,unit=self.matching_frame()
        old=self.match_unit.get()
        if old!=unit:
            self.match_radii[old]=self.fields["radius"].get()
            default="1.0"
            try:default=str((.3*u.arcsec).to_value(u.Unit(unit)))
            except (ValueError,u.UnitConversionError):pass
            self.fields["radius"].set(self.match_radii.get(unit,default))
        self.match_unit.set(unit);self.radius_caption.configure(text=f"Radius [{unit}]")
        self.match_context.set(f"Next search: {mode} · distances in {unit}."+
            (" Requires a current alignment." if mode=="Aligned plane" and self.alignment is None else ""))

    def angular_match_radius(self):
        """Snapshot an angular search radius on the GUI thread, never reinterpret pixels."""
        try:
            unit=u.Unit(self.match_unit.get())
        except ValueError:unit=None
        if unit is not None and unit.is_equivalent(u.arcsec):
            return float((float(self.fields["radius"].get())*unit).to_value(u.arcsec))
        return float(self.match_radii.get("arcsec",".3"))

    def match(self):
        if not self._guard(self.left is not None and self.right is not None,"Load both catalogs first."):return
        self.refresh_match_frame();mode,unit=self.matching_frame()
        try:
            radius,policy=float(self.fields["radius"].get()),self.fields["policy"].get()
            if mode=="Original sky":
                if not self._guard(self.left.sky is not None and self.right.sky is not None,
                    "Original sky requires RA/Dec on both inputs. Align first and use Auto / Aligned plane, or explicitly select an already common Native plane."):return
                options=None
            elif mode=="Aligned plane":
                if not self._guard(self.alignment is not None and self.transformed is not None and self.alignment_reference_xy is not None,
                                   "Run automatic or manual alignment first."):return
                options=dict(left_xy=self.alignment_reference_xy,
                             right_xy=self.transformed.table[["x_aligned","y_aligned"]].to_numpy(float,na_value=np.nan),
                             left_columns=(self.fields["reference_x"].get(),self.fields["reference_y"].get()),
                             right_columns=(self.fields["moving_x"].get(),self.fields["moving_y"].get()),
                             context={"frame":"aligned","model":self.alignment.model.to_dict(),
                                      "manual_alignment":self.transformed.metadata.get("manual_alignment")})
            else:
                from .gui_roles import ColumnRoles
                a,b=ColumnRoles.from_catalog(self.left),ColumnRoles.from_catalog(self.right)
                if not a.x or not a.y or not b.x or not b.y:raise ValueError("Assign native X/Y in Catalogs → Column roles.")
                if a.unit!=b.unit:raise ValueError("Native-plane inputs must have the same declared unit. Register them first if their coordinate systems differ.")
                options=dict(left_columns=(a.x,a.y),right_columns=(b.x,b.y),context={"frame":"native"})
        except (ValueError,KeyError) as exc:self.status.set(str(exc));return
        def accept(result):
            self.selected_pair=None;self.residuals.draw_selection()
            for table in (self.match_table,self.align_table):
                if table.selection():table.selection_remove(*table.selection())
            self.result,self.photometry=result,None;self.combinations.result=None
            s=result.summary();key="median_distance" if result.distance_column=="distance" else "median_separation_arcsec"
            self.match_info.set(f"{mode}: {s['candidate_pairs']:,} candidates · {s['accepted_pairs']:,} accepted · {s['ambiguous_candidate_pairs']:,} ambiguous · median {display_number(s[key],unit)} {unit}")
            items=self._show(self.match_table,result.candidates,unit=unit)
            self.match_rows={item:(int(row.left_index),int(row.right_index),bool(row.accepted),float(result.candidates[result.distance_column].iloc[i]))
                             for i,(item,row) in enumerate(zip(items,result.candidates.head(150).itertuples()))}
            self.residuals.source.set("Matching");self.workspace.pair_source.set("Matching")
            self.workspace.render()
            if self.tabs.select()==str(self.residual_tab):self.residuals.render()
        def operation():
            if options is None:return crossmatch(self.left,self.right,radius=radius*u.arcsec,policy=policy,cancel=self.cancel_event.is_set)
            return crossmatch_planar(self.left,self.right,radius=radius,unit=unit,policy=policy,
                                     invalid="exclude",cancel=self.cancel_event.is_set,**options)
        self._start("Finding matches…",operation,accept)

    def align_catalogs(self):
        if not self._guard(self.left is not None and self.right is not None, "Load both catalogs first."): return
        from .gui_roles import ColumnRoles
        if not self._guard(all(ColumnRoles.from_catalog(c).spatial != "None" for c in (self.left,self.right)),
                           "Assign a spatial reference for both catalogs in Catalogs → Column roles before alignment."):
            self.choose_columns();return
        try:
            columns = (self.fields["moving_x"].get(), self.fields["moving_y"].get())
            reference_columns = (self.fields["reference_x"].get(), self.fields["reference_y"].get())
            moving_priority = self.fields["moving_priority"].get()
            reference_priority = self.fields["reference_priority"].get()
            use_tan = self.tan.get()
            reference_is_sky = self.left.sky is not None and reference_columns == (self.left.sky.ra, self.left.sky.dec)
            moving_is_sky = self.right.sky is not None and columns == (self.right.sky.ra, self.right.sky.dec)
            sky_seeded = moving_is_sky and (use_tan or reference_is_sky)
            seed_radius = self.angular_match_radius() if sky_seeded else None
            from .gui_roles import ColumnRoles
            native_unit = (self.left.sky.ra_unit if reference_is_sky and self.left.sky.ra_unit == self.left.sky.dec_unit else "native") if reference_is_sky else ColumnRoles.from_catalog(self.left).unit
            if not all(columns) or not all(reference_columns):
                self.status.set("Assign spatial references in Catalogs → Column roles first.")
                self.choose_columns(); return
            options = dict(tolerance=float(self.fields["tolerance"].get()), degree=int(self.fields["degree"].get()),
                           max_stars=int(self.fields["sample"].get()), unit="arcsec" if use_tan else native_unit,
                           max_trials=3000, cancel=self.cancel_event.is_set,
                           strategy=self.fields["strategy"].get(), rejection=self.fields["rejection"].get())
        except ValueError:
            self.status.set("Check tolerance, degree and sample size."); return
        def operation():
            from .registration import register_catalogs
            registered = register_catalogs(self.right, self.left, moving_columns=columns,
                reference_columns=reference_columns, reference_sky=use_tan,
                sky_seed_radius=seed_radius*u.arcsec if sky_seeded else None,
                moving_priority=ColumnRoles.from_catalog(self.right).priority_values(self.right,moving_priority) if not sky_seeded else None,
                reference_priority=ColumnRoles.from_catalog(self.left).priority_values(self.left,reference_priority) if not sky_seeded else None,
                **options)
            result, catalog = registered.alignment, registered.catalog
            reference = project_sky(self.left)[0] if use_tan else self.left.table[list(reference_columns)].to_numpy(float)
            if result.model.degree > 1:
                from scipy.spatial import Delaunay
                moving = self.right.table[list(columns)].to_numpy(float)
                normalized = (moving-result.model.center)/result.model.scale
                hull = Delaunay(normalized[result.pairs.moving_index.to_numpy()])
                catalog.metadata["alignment_extrapolated_rows"] = int((hull.find_simplex(normalized) < 0).sum())
            catalog.metadata["alignment_initialization"] = result.initialization
            return result, catalog, reference
        def accept(value):
            result, catalog, reference = value
            specs = None
            try:
                current = self.workspace._read_views()
                matching_reference = (use_tan and current["left"].plane is not None) or (not use_tan and current["left"].columns == reference_columns)
                matching_moving = current["right"].mode == "Columns" and current["right"].columns == columns
                if matching_reference and matching_moving: specs = {side: v.spec() for side, v in current.items()}
            except (ValueError, KeyError): pass
            self.accept_alignment(result, catalog, reference, specs=specs,
                                  plot_reference={"mode": "TAN" if use_tan else "Columns", "columns": list(reference_columns), "unit": options["unit"]})
        self._start("Aligning catalogs…", operation, accept)

    def solve_wcs_dialog(self):
        if not self._guard(self.left is not None and self.right is not None and self.left.sky is not None,
                           "Load a comparison catalog and declare the reference sky columns first."): return
        from .gui_roles import ColumnRoles
        roles=ColumnRoles.from_catalog(self.right)
        if not roles.x or not roles.y:
            self.status.set("Assign native X/Y columns in Catalogs → Column roles before WCS calibration.")
            self.choose_columns();return
        dialog = tk.Toplevel(self.root); dialog.title("Catalog WCS calibration")
        origin, sip, threshold = tk.StringVar(value=""), tk.StringVar(value="None"), tk.StringVar(value="")
        for label, var, values in (("Pixel origin (required)", origin, ["0", "1"]),
                                   ("SIP degree", sip, ["None", "2", "3", "4", "5"]),
                                   ("Validation p95 limit [arcsec; optional]", threshold, None)):
            row = ttk.Frame(dialog, padding=8); row.pack(fill="x")
            ttk.Label(row, text=label).pack(side="left")
            widget = ttk.Combobox(row, textvariable=var, values=values, state="readonly", width=12) if values else ttk.Entry(row, textvariable=var, width=12)
            widget.pack(side="right")
        ttk.Label(dialog, padding=8, text="Uses the selected comparison X/Y columns and reference sky roles.\n20% spatial holdout; no epoch correction. Outputs go to a new folder.").pack()
        def run():
            try:
                pixel_origin = int(origin.get())
                degree = None if sip.get() == "None" else int(sip.get())
                limit = float(threshold.get()) if threshold.get().strip() else None
                tolerance = float(self.fields["tolerance"].get())
                max_stars = int(self.fields["sample"].get())
                columns = (roles.x,roles.y)
            except ValueError:
                messagebox.showerror("WCS settings", "Declare the pixel origin and check numeric settings.", parent=dialog); return
            target = filedialog.asksaveasfilename(parent=dialog, title="New WCS result folder", initialfile="wcs-solution")
            if not target: return
            strategy = self.fields["strategy"].get()
            moving_priority = self.fields["moving_priority"].get()
            reference_priority = self.fields["reference_priority"].get()
            try:
                mp = roles.priority_values(self.right,moving_priority)
                rp = ColumnRoles.from_catalog(self.left).priority_values(self.left,reference_priority)
            except ValueError as exc:
                messagebox.showerror("WCS settings", f"Sampling priority: {exc}", parent=dialog); return
            dialog.destroy()
            def work():
                from .astrometry import solve_wcs
                solution = solve_wcs(self.right, self.left, pixel_origin=pixel_origin, moving_columns=columns,
                    sip_degree=degree, validation_threshold=limit, tolerance=tolerance, strategy=strategy,
                    moving_priority=mp,reference_priority=rp,
                    max_stars=max_stars, cancel=self.cancel_event.is_set)
                solution.write(target)
                write_catalog(solution.transform(self.right), Path(target)/"calibrated.parquet")
                return solution
            def accept(solution):
                self.astrometry = solution
                v = solution.validation
                self.align_info.set(f"WCS exported: {target} · {len(solution.pairs):,} pairs · holdout p95: " +
                    (f"{v['p95_arcsec']:.6f} arcsec" if v['available'] else "unavailable") +
                    f" · threshold accepted: {v['accepted']}")
            self._start("Calibrating catalog WCS…", work, accept)
        ttk.Button(dialog, text="Solve and export", command=run).pack(pady=10)
        help_tree(dialog,self,COMMON_HELP)
        from .documentation import bind_documentation
        bind_documentation(dialog,"wcs",self)

    def accept_alignment(self, result, catalog, reference, *, specs=None, plot_reference=None):
        self.selected_pair = None
        self.residuals.draw_selection()
        for table in (self.match_table, self.align_table):
            if table.selection(): table.selection_remove(*table.selection())
        if self.result is not None and self.result.config.get("context",{}).get("frame")=="aligned":
            self.result=self.photometry=None;self.match_rows={};self.match_table.delete(*self.match_table.get_children())
            self.photo_table.delete(*self.photo_table.get_children())
            self.photo_info.set("Alignment updated: rerun matching and photometry.")
            self.match_info.set("Alignment updated: run matching again in the new registered plane.")
        self.alignment, self.transformed = result, catalog
        self.refresh_match_frame()
        self.combinations.result = None
        if catalog.sky and catalog.sky.ra == "ra_aligned":
            catalog.metadata["units"] = {**catalog.metadata.get("units", {}), "ra_aligned": "deg", "dec_aligned": "deg"}
        self.alignment_reference_xy = reference
        self.workspace.last_fit_specs = specs
        self.workspace.alignment_reference_spec = plot_reference or (specs or {}).get("left")
        s = result.summary()
        self.align_info.set(f"{s['pairs']:,} pairs · RMS X/Y {display_number(s['rms_x'], s['unit'])} / {display_number(s['rms_y'], s['unit'])} {s['unit']} · stable: {'yes' if s['converged'] else 'no'} · {s['initialization']}")
        extrapolated = catalog.metadata.get("alignment_extrapolated_rows", 0)
        if extrapolated:
            self.align_info.set(self.align_info.get()+f" · {extrapolated:,} extrapolated")
        items = self._show(self.align_table, result.pairs, unit=result.model.unit)
        self.alignment_rows = {item: (int(row.reference_index), int(row.moving_index), True, None)
                               for item, row in zip(items, result.pairs.head(150).itertuples())}
        self.residuals.source.set("Alignment")
        self.workspace.pair_source.set("Alignment")
        self.workspace.render()
        if self.tabs.select() == str(self.residual_tab): self.residuals.render()

    def _inspect_table_pair(self, source):
        if self.busy: return
        table, rows = (self.match_table, self.match_rows) if source in ("Matching","Sky match") else (self.align_table, self.alignment_rows)
        selected = table.selection()
        if selected and selected[0] in rows:
            other = self.align_table if source in ("Matching","Sky match") else self.match_table
            if other.selection(): other.selection_remove(*other.selection())
            a, b, accepted, separation = rows[selected[0]]
            self.selected_pair = SelectedPair(a, b, source, accepted, separation)
            self.workspace.pair_source.set(source)
            self.residuals.source.set(source)
            self.workspace._refresh_visible()
            self.workspace.reveal_selection()
            self.residuals.render()
            self.residuals.reveal_selection()

    def clear_pair_selection(self):
        self.selected_pair = None
        self.match_table.selection_remove(*self.match_table.selection())
        self.align_table.selection_remove(*self.align_table.selection())
        self.workspace._refresh_visible()
        self.residuals.draw_selection()
        self.residuals.canvas.draw_idle()

    STEP_CAPTIONS = {
        "Catalogs": "Load the input catalogs and assign their column roles once for the whole workflow.",
        "Fields & pairs": "Inspect the fields visually and confirm manual control pairs.",
        "Matching": "Associate sources within a radius and review ambiguous neighbours.",
        "Alignment": "Transform the comparison into the reference coordinate system.",
        "Residuals": "Check positional differences after matching or fitting.",
        "Photometry": "Combine comparable magnitudes of associated sources.",
        "Combination": "Build a new catalog from associations, named columns and expressions.",
    }

    def _sync_steps(self):
        """Highlight the active workflow step and show its title in the page header."""
        current = self.tabs.select()
        for tab, (button, marker) in getattr(self, "step_buttons", {}).items():
            active = tab == current
            button.configure(style="StepActive.TButton" if active else "Step.TButton")
            marker.configure(style="StepMarkerActive.TFrame" if active else "StepMarker.TFrame")
        if current:
            label = self.tabs.tab(current, "text")
            self.step_title.set(f"{self.tabs.index(current)+1}  ·  {label}")
            self.step_caption.set(self.STEP_CAPTIONS.get(label, ""))

    def change_text_size(self):
        if self.ui.set_text_size(self.text_size.get()):
            self._save_preferences()

    def _tab_changed(self, _=None):
        self._sync_steps()
        if self.busy: return
        if hasattr(self, "workspace") and self.tabs.select() == str(self.visual_tab):
            # A failed render must not discard manual controls; reset only for new catalogs.
            if self.left is not None and self.workspace.catalog_key != self.workspace.current_key(): self.workspace.reset_catalogs()
            else: self.workspace.render()
        if hasattr(self, "combinations") and self.tabs.select() == str(self.combination_tab):
            self.combinations.update_references()
        if hasattr(self, "residuals") and self.tabs.select() == str(self.residual_tab):
            if self.alignment is not None or self.result is not None: self.residuals.render()

    def _scale_changed(self, ui):
        """Monitor DPI or text size changed: restyle, resize limits and plots."""
        self.colors = apply_theme(self.root, self.theme_name.get(), ui)
        area = monitor_work_area(self.root)
        screen_w, screen_h = ((area[2]-area[0], area[3]-area[1]) if area else
                              (self.root.winfo_screenwidth(), self.root.winfo_screenheight()))
        self.root.minsize(min(ui.px(1050), screen_w-ui.px(40)), min(ui.px(700), screen_h-ui.px(80)))
        for owner in (getattr(self, "workspace", None), getattr(self, "residuals", None)):
            canvas = getattr(owner, "canvas", None)
            if canvas is not None:
                try:
                    if canvas.get_tk_widget().winfo_ismapped():
                        canvas._update_device_pixel_ratio()
                    else:  # hidden plots resize when shown; only record the new ratio
                        canvas._set_device_pixel_ratio(round(ui.dpi/96, 2))
                except (AttributeError, tk.TclError): pass
        if hasattr(self, "workspace") and not self.busy:
            self.workspace.theme_changed()
            if self.residuals.data is not None: self.residuals.render()
            else: self.residuals.theme_changed()

    def change_theme(self):
        self.colors = apply_theme(self.root, self.theme_name.get(), self.ui)
        self.catalog_layout.inspector.theme_changed(self.colors)
        self.workspace.layout.inspector.theme_changed(self.colors)
        if hasattr(self, "combinations"):
            self.combinations.form_canvas.configure(background=self.colors["bg"])
        if hasattr(self, "workspace"):
            self.workspace.theme_changed()
            if self.residuals.data is not None: self.residuals.render()
            else: self.residuals.theme_changed()
        self._save_preferences()

    def _save_preferences(self):
        preferences = {"theme": self.theme_name.get(), "point_limit": self.workspace.point_limit.get(),
                       "field_aspect": self.workspace.aspect.get(),
                       "marker_size": self.workspace.marker_size.get(), "invert_ra": self.workspace.invert_ra.get(),
                       "residual_aspect": self.residuals.aspect.get(), "residual_plot": self.residuals.plot_kind.get(),
                       "text_size": self.ui.text_size}
        try: write_preferences(self.settings_path, preferences)
        except OSError as exc:
            if hasattr(self, "status"): self.status.set(f"Preferences apply to this session; saving failed: {exc}")

    def combine(self):
        if not self._guard(self.result is not None, "Run matching first."): return
        if not self._guard(self.same_band.get(), "Confirm that the selected measurements are photometrically comparable."): return
        try:
            options = {key: self.fields[key].get().strip() or None for key in ("left_error", "right_error")}
            options.update(left_column=self.fields["left_mag"].get(), right_column=self.fields["right_mag"].get(),
                           space=self.fields["space"].get(), min_count=int(self.fields["min_count"].get()),
                           sigma=float(self.fields["sigma"].get()) if self.fields["sigma"].get().strip() else None)
        except ValueError:
            self.status.set("Check sigma and minimum measurement count."); return
        def accept(value):
            self.photometry = value
            self.photo_info.set(f"{int(value.table.valid.sum()):,} valid results out of {len(value.table):,} pairs · average in {value.config['space']}")
            self._show(self.photo_table, value.table)
        self._start("Combining photometry…", lambda: combine_matched_photometry(self.result, **options), accept)

    def _save_path(self, title):
        return filedialog.asksaveasfilename(parent=self.root, title=title, defaultextension=".parquet",
                    filetypes=[("Parquet", "*.parquet"), ("FITS", "*.fits"), ("HDF5", "*.h5"), ("CSV", "*.csv"), ("TSV", "*.tsv")])

    def export_catalog(self, name):
        catalog = getattr(self, name)
        if not self._guard(catalog is not None, "No catalog available for this export."): return
        path = self._save_path("Export catalog")
        if path: self._start("Exporting…", lambda: write_catalog(catalog, path, overwrite=True), lambda _: None)

    def export_matches(self):
        if not self._guard(self.result is not None, "Run matching first."): return
        directory = filedialog.askdirectory(parent=self.root, title="Results folder")
        if directory: self._start("Exporting matches…", lambda: self.result.write(directory), lambda _: None)

    def export_model(self):
        if not self._guard(self.alignment is not None, "Run alignment first."): return
        path = filedialog.asksaveasfilename(parent=self.root, title="Save model", defaultextension=".json", filetypes=[("CataPack model", "*.json")])
        if path: self._start("Saving model…", lambda: self.alignment.model.save(path, overwrite=True), lambda _: None)

    def export_photometry(self):
        if not self._guard(self.photometry is not None, "Combine measurements first."): return
        path = self._save_path("Export photometry")
        if path:
            frame = self.photometry.table.copy()
            frame.insert(0, "result_id", np.arange(len(frame)).astype(str))
            catalog = Catalog.from_dataframe(frame, id_column="result_id", metadata={"photometry": self.photometry.config,
                       "units": {c: "mag" for c in ("value", "error", "scatter")}, "matching": self.result.config,
                       "left_source": self.left.source_id, "right_source": self.right.source_id})
            self._start("Exporting photometry…", lambda: write_catalog(catalog, path, overwrite=True), lambda _: None)

    def _close(self):
        if self.busy and not messagebox.askyesno("CataPack", f"{self.active_operation} is still running. "
                "Cancel it and close? Completed exports are kept; an interrupted step is not saved.", parent=self.root):
            return
        self.cancel_event.set()
        if getattr(self, "poll_job", None):
            self.root.after_cancel(self.poll_job)
        self._save_preferences()
        self.workspace.close()
        self.residuals.close()
        self.root.destroy()

    def refresh_catalog_previews(self):
        for side, table in self.catalog_tables.items():
            catalog = getattr(self, side)
            if catalog is not None:
                self._show(table, catalog.table)
            else:
                table.delete(*table.get_children())


def main(*, demo=False):
    # Must precede the first window so every monitor renders at its own DPI.
    enable_dpi_awareness()
    root = tk.Tk()
    paths = None
    if demo:
        paths = (Path.cwd()/"47Tuc_200.csv", Path.cwd()/"hugs_cat.txt")
    app = CataPackApp(root, paths=paths, settings_path=Path.cwd()/".catapack-ui.json")
    install_error_reporting(root, app)
    root.mainloop()


if __name__ == "__main__":
    main()
