"""Desktop client of the public API, with worker threads and explicit exports."""
from __future__ import annotations

import json
from pathlib import Path
import queue
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
import pandas as pd
from astropy import units as u

from . import (__version__, Catalog, CancelledError, SkyColumns, align,
               crossmatch, crossmatch_planar, project_sky, read_catalog, transform, write_catalog)
from .gui_theme import THEMES, apply_theme, read_preferences, write_preferences, normalize_theme
from .gui_table import Pager
from .gui_help import hint, field_help, help_tree, COMMON_HELP
from .gui_plots import CatalogWorkspace, ResidualWorkspace
from .gui_combination import CombinationWorkspace
from .gui_layout import InspectorWorkspace
from .gui_inspection import SelectedPair, display_number
from .gui_log import log, log_location, install_error_reporting
from .gui_roles import with_placeholders
from .gui_session import CatalogEntry, CatalogList, STATE, catalog_name, copy_roles, spatial_columns, unique_name
from .alignment import MAX_DEGREE
from .tuning import DEFAULT_MAX_DEGREE
from .parameters import field_text, parameter
from .resources import (automatic_working_memory_mb, available_memory_mb, resolve_working_memory,
                        set_working_memory)
from .gui_scaling import (UiScale, DEFAULT_TEXT_SIZE, TEXT_SIZES, enable_dpi_awareness, frame_rect,
                          monitor_work_area, saved_placement, set_frame_rect)


MATCH_RADII = {"arcsec": "0.3", "pixel": "1.0"}  # default search radius per distance unit
CATALOG_TYPES = [("Catalogs", "*.csv *.tsv *.fits *.fit *.parquet *.h5 *.hdf5 *.hd5 *.txt *.dat *.cat* *.v1"), ("All files", "*.*")]


class CataPackApp:
    def __init__(self, root, *, paths=None, settings_path=None):
        self.root = root
        root.title(f"CataPack {__version__} · Astronomical catalogs")
        self.settings_path = settings_path
        self.preferences = read_preferences(settings_path)
        # Reopen where the window was last closed, on that monitor and at its DPI.
        placement = saved_placement(root, self.preferences.get("window"))
        self.ui = UiScale(root, text_size=self.preferences.get("text_size", DEFAULT_TEXT_SIZE),
                          dpi=placement.dpi if placement else None)
        self.window_geometry = None
        self._place_window(placement)
        root.bind("<Configure>", self._window_moved, add="+")
        saved_theme = normalize_theme(self.preferences.get("theme", "Dark"))
        self.theme_name = tk.StringVar(value=saved_theme if saved_theme in THEMES else "Dark")
        self.colors = apply_theme(root, self.theme_name.get(), self.ui)
        self.ui.on_change(self._scale_changed)
        self.left = self.right = self.result = self.alignment = None
        # Session: one reference (left) and N comparisons; right is the selected one.
        self.reference_name, self.reference_source, self.comparisons, self.active = "", {}, [], 0
        self.pending_comparisons = []
        self.transformed = None
        self.alignment_reference_xy = None
        self.selected_pair = None
        self.match_rows, self.alignment_rows = {}, {}
        self.events, self.cancel_event = queue.Queue(), threading.Event()
        self.busy, self.last_error = False, None
        self.worker = None
        # The sidebar and the pages share a draggable divider; the sidebar width is remembered.
        shell = self.shell = ttk.Panedwindow(root, orient="horizontal")
        shell.pack(fill="both", expand=True)
        # Workflow sidebar: numbered steps (and, below them, room for catalog lists).
        self.sidebar = ttk.Frame(shell, style="Sidebar.TFrame", padding=(14, 20, 12, 14))
        shell.add(self.sidebar, weight=0)
        self.brand = ttk.Label(self.sidebar, style="SidebarBrand.TLabel")
        self.brand.pack(anchor="w", padx=(6, 0), pady=(0, 6))
        self._apply_icons()
        ttk.Label(self.sidebar, text=f"Version {__version__}", style="SidebarMuted.TLabel").pack(anchor="w", padx=(6, 0), pady=(0, 18))
        ttk.Label(self.sidebar, text="WORKFLOW", style="SidebarSection.TLabel").pack(anchor="w", padx=(6, 0), pady=(0, 6))
        self.steps_frame = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        self.steps_frame.pack(fill="x")
        self.sidebar_extra = ttk.Frame(self.sidebar, style="Sidebar.TFrame")
        self.sidebar_extra.pack(fill="both", expand=True, pady=(18, 0))
        content = ttk.Frame(shell, padding=(24, 18, 24, 14))
        shell.add(content, weight=1)
        self._restore_sidebar_width()
        header = ttk.Frame(content); header.pack(fill="x", pady=(0, 12))
        self.step_title, self.step_caption = tk.StringVar(), tk.StringVar()
        titles = ttk.Frame(header); titles.pack(side="left", fill="x", expand=True)
        ttk.Label(titles, textvariable=self.step_title, style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(titles, textvariable=self.step_caption, style="Subtitle.TLabel", wraplength=640).pack(anchor="w", pady=(2, 0))
        # Appearance and documentation live in the menu bar (View, Help).
        self.text_size = tk.StringVar(value=self.ui.text_size)
        # One working memory for every phase (blank: automatic), shared by Large catalogs and Combination.
        self.working_memory = tk.StringVar(value=str(self.preferences.get("working_memory_mb") or ""))
        self.apply_working_memory(quiet=True)
        self.working_memory.trace_add("write", lambda *_: self.apply_working_memory(quiet=True))
        shell = content  # the footer below belongs to the content column
        self.tabs = ttk.Notebook(content, style="Steps.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        self.catalog_tab, self.visual_tab, self.match_tab, self.align_tab, self.residual_tab = [ttk.Frame(self.tabs, padding=14) for _ in range(5)]
        # Workflow order: registration precedes the association search in the registered plane.
        for tab, label in zip((self.catalog_tab, self.visual_tab, self.align_tab, self.match_tab, self.residual_tab),
                              ("Catalogs", "Fields & pairs", "Alignment", "Matching", "Residuals")):
            self.tabs.add(tab, text=label)
        self.fields, self.actions, self.column_boxes = {}, [], []
        self.field_defaults = {}
        self.import_options, self.import_paths = {}, {}
        self.role_info = tk.StringVar(value="Column roles are assigned in Catalogs after loading.")
        self._catalog_ui(paths)
        self._match_ui()
        self._align_ui()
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
        self.root.protocol("WM_DELETE_WINDOW", self.request_close)
        help_tree(self.root, self, COMMON_HELP)
        workflow_help = {
            "Catalogs": "Start here: choose and load the reference and comparison files. Import setup / preview checks the file layout. After loading, Column roles assigns optional IDs, celestial or pixel coordinates, units and photometry once for the whole suite.",
            "Fields & pairs": "Inspect the catalogs visually and toggle layers. Use manual control pairs if you recognize the same stars in both catalogs. Display settings affect only the plot; spatial roles for fitting come from Catalogs. Left drag zooms, wheel zooms at the pointer, right drag pans; double-click or Home resets.",
            "Matching": "Search for stellar associations within a radius and resolve ambiguous neighbors. After alignment, Auto searches in the registered reference plane, including pixel-only inputs. Select a result row to highlight that pair in Fields & pairs and Residuals. Exports include all results, not only the preview.",
            "Alignment": "Transform the comparison into the reference coordinate system. First apply spatial roles in Catalogs. Choose an initialization method, tolerance and rejection rule, then align and inspect residuals and field coverage. Fitted pairs initialize a model; run Matching afterward for an independent association search. Save the model, transformed data or WCS separately.",
            "Residuals": "Check positional differences after matching or fitting. Choose the source result and one plot at a time. Patterns across the field can reveal remaining distortions; a low training RMS alone does not validate astrometry. Residuals include measurement errors and other effects and are not automatically proper motions.",
            "Combination": "Build a new catalog from positional associations: averages of magnitudes by band (Add band averages), colours, any expression over named input columns, with propagated uncertainties. Preview, then Calculate all and Export result. Save recipe preserves the computation and source references; it does not bundle the source files.",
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
        hint(self.tabs, "Follow the workflow from Catalogs through alignment, matching and diagnostics to the combined catalog. Hover over a step in the sidebar for its purpose and prerequisites.", self)
        self._sync_steps()
        self.catalog_list = CatalogList(self, self.sidebar_extra)
        self._build_menu()
        # Wide explanatory labels follow their page width at every text size.
        from .gui_scaling import wrap_to_container
        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)
        for tab in self.tabs.tabs():
            for widget in walk(self.root.nametowidget(tab)):
                if widget.winfo_class() == "TLabel" and int(float(str(widget.cget("wraplength")) or 0)) >= 800:
                    wrap_to_container(widget)
        from .documentation import bind_documentation
        bind_documentation(root,None,self)

    def show_documentation(self, topic=None):
        """Open the manual, or the contextual topic when invoked with F1."""
        from .documentation import open_documentation
        if topic is None:
            label=self.tabs.tab(self.tabs.select(),"text")
            topic={"Catalogs":"roles" if self.roles_page.winfo_manager() else "catalogs",
                   "Fields & pairs":"fields","Matching":"matching","Alignment":"alignment",
                   "Residuals":"residuals","Combination":"combination"}.get(label,"index")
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
        self.field_defaults[name] = default
        widget = ttk.Entry(box, textvariable=variable, width=width) if choices is None else ttk.Combobox(box, textvariable=variable, values=choices, width=width, state="readonly")
        widget.pack(fill="x")
        hint(widget, field_help(name), self)
        return box, widget

    def _table(self, parent, *, paged=False):
        """A Treeview with scrollbars; paged=True adds sorting, Find and pages over every row (table.pager)."""
        box = ttk.Frame(parent)
        box.pack(fill="both", expand=True, pady=(10, 0))
        table = ttk.Treeview(box, show="headings", height=10)
        vertical, horizontal = ttk.Scrollbar(box, orient="vertical", command=table.yview), ttk.Scrollbar(box, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        box.rowconfigure(0, weight=1); box.columnconfigure(0, weight=1)
        table.grid(row=0, column=0, sticky="nsew"); vertical.grid(row=0, column=1, sticky="ns"); horizontal.grid(row=1, column=0, sticky="ew")
        if paged:
            table.pager = Pager(table, box, self._fill, self)
        return table

    @classmethod
    def _show(cls, table, data, *, unit=None):
        """Show data: every row, in pages, on a paged table; otherwise the first 150 rows."""
        pager = getattr(table, "pager", None)
        if pager is not None:
            return pager.load(data, unit=unit)
        return cls._fill(table, data.head(150), unit=unit)

    @staticmethod
    def _fill(table, data, *, unit=None, size=True):
        """Replace the rows of table with data; size=False keeps the column widths when the columns are unchanged."""
        table.delete(*table.get_children())
        columns = [str(c) for c in data.columns]
        if not size and list(table["columns"]) == columns:
            size = None
        else:
            table["columns"] = columns
        rows = []
        for row in data.itertuples(index=False, name=None):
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
        for index, col in enumerate(columns if size is not None else ()):
            table.heading(col, text=col)
            if body is None:
                width = 220 if col.lower() == "id" or col.lower().endswith("_id") else 135
            else:
                sample = max((body.measure(values[index]) for values in rows[:40]), default=0)
                width = min(px(320), max(px(70), heading.measure(col)+px(22), sample+px(18)))
            table.column(col, width=width, stretch=False)
        return [table.insert("", "end", values=values) for values in rows]

    def _show_setup(self, page):
        """Show the start note or the column roles in the Catalogs inspector."""
        for other in (self.import_page, self.roles_page):
            if other is not page:
                other.pack_forget()
        page.pack(fill="both", expand=True)

    def _catalog_ui(self, paths):
        self.catalog_info = tk.StringVar(value="CSV, TSV, TXT, FITS, Parquet and HDF5. Input files are preserved.")
        self.catalog_layout = InspectorWorkspace(self.catalog_tab, self.colors)
        self.catalog_layout.pack(fill="both", expand=True)
        sidebar, main = self.catalog_layout.inspector, self.catalog_layout.main
        # One panel: a short start note until catalogs are loaded, then the column roles.
        # Adding files lives in the sidebar footer, the catalog list and the File menu.
        self.catalog_setup = ttk.Frame(sidebar.body)
        self.catalog_setup.pack(fill="both", expand=True)
        self.import_page, self.roles_page = ttk.Frame(self.catalog_setup), ttk.Frame(self.catalog_setup)
        # Programmatic import fields (no widgets): used by load_catalogs(), the paths
        # argument and scripts; the GUI imports through the single Import window.
        defaults = paths or ("", "")
        for side, default in zip(("left", "right"), defaults):
            self.fields[side+"_path"] = tk.StringVar(value=str(default))
            self.fields[side+"_profile"] = tk.StringVar(value="hugs" if Path(str(default)).name == "hugs_cat.txt" else "auto")
            self.fields[side+"_selector"] = tk.StringVar(value="")
        self.pending_info = tk.StringVar(value="")
        ttk.Label(self.import_page, text="Column roles", style="Heading.TLabel").pack(anchor="w", pady=(4, 6))
        ttk.Label(self.import_page, wraplength=270, text=(
            "No catalogs yet. Add catalogs… (below, in the sidebar or Ctrl+O) opens the import window: choose one or "
            "more files, check how they are read and assign their column roles once for all of them. The first "
            "catalog of a session becomes the reference.")).pack(anchor="w", pady=(0, 10))
        ttk.Label(self.import_page, wraplength=270, style="Subtitle.TLabel", text=(
            "Once loaded, the column roles appear here. Right-click a catalog in the sidebar to make it the "
            "reference, edit its column roles, export it or remove it.")).pack(anchor="w")
        self._button(sidebar.footer, "Add catalogs…", self.open_import, style="Accent.TButton").pack(fill="x")
        self._button(sidebar.footer, "Large catalogs / disk workflow…", self.open_large_catalogs).pack(fill="x", pady=(5,0))
        from .gui_columns import ColumnRoleEditor
        self.column_editor = ColumnRoleEditor(self, self.roles_page)
        self._show_setup(self.import_page)
        def setup_help():
            if not self.roles_page.winfo_manager():
                return "Import files first (Add catalogs…), then assign their column roles here."
            return "Column roles: assign external IDs (optional), sky/native coordinates and units, photometry and sampling priorities here once. Apply changes to update the suite and clear stale analysis results."
        hint(self.catalog_setup,setup_help,self)
        heading = ttk.Frame(main); heading.pack(fill="x")
        ttk.Label(heading, text="Inspect loaded catalogs", style="Heading.TLabel").pack(side="left")
        duplicates = self._button(heading, "Check duplicates", self.check_duplicates)
        duplicates.pack(side="right")
        hint(duplicates, "Look for the same source written twice in the reference and the selected comparison catalog: pairs closer than 5% of the mean source separation, flagged as probable duplicates when their magnitude (and error) values are identical. Values ignored in Column roles (e.g. 0 or 99.999) never count as identical. Nothing is changed.", self)
        info = ttk.Label(main, textvariable=self.catalog_info, wraplength=600)
        info.pack(anchor="w", pady=(3, 7))
        info._catapack_dynamic_wrap = True  # follows the panel width, not the UI scale
        main.bind("<Configure>", lambda event: info.configure(wraplength=max(240, event.width-15)), add="+")
        previews = ttk.Panedwindow(main, orient="vertical")
        previews.pack(fill="both", expand=True)
        self.catalog_previews = previews
        self.catalog_tables = {}
        for side, title in (("left", "Reference catalog"), ("right", "Comparison catalog")):
            panel = ttk.LabelFrame(previews, text=title, padding=5)
            previews.add(panel, weight=1)
            self.catalog_tables[side] = self._table(panel, paged=True)
            hint(self.catalog_tables[side], "Every row of the loaded input, in pages. Click a column heading to sort by it (again to reverse); use Find to jump to an ID. IDs are shown exactly; sorting changes only this view, not the analysis data or exports.", self)
        sidebar.install_bindings()

    def _browse(self, side):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a catalog", filetypes=CATALOG_TYPES)
        if path:
            self.fields[side+"_path"].set(path)
            self.fields[side+"_profile"].set("hugs" if Path(path).name == "hugs_cat.txt" else "auto")

    def choose_more_comparisons(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="Choose more comparison catalogs", filetypes=CATALOG_TYPES)
        self.pending_comparisons += [str(p) for p in paths or () if str(p) not in self.pending_comparisons]
        self._update_pending_info()

    def clear_more_comparisons(self):
        self.pending_comparisons = []
        self._update_pending_info()

    def _update_pending_info(self):
        names = [catalog_name(p) for p in self.pending_comparisons]
        self.pending_info.set("None selected." if not names else
                              f"{len(names)} file{'s' if len(names) != 1 else ''}: " + ", ".join(names[:6]) + (" …" if len(names) > 6 else ""))

    def open_import(self, paths=()):
        """Open the single import window (several files, one set of column roles)."""
        if self.busy:
            self.status.set("Wait for the current operation to finish."); return None
        from .gui_importer import ImportDialog
        return ImportDialog(self, paths)

    def import_loaded(self, loaded, notes=(), *, new_session=None):
        """Add imported (path, options, catalog) triples: a new session or more comparisons."""
        names = [catalog_name(path) for path, _, _ in loaded]
        sources = [{"path": path, "options": options} for path, options, _ in loaded]
        catalogs = [catalog for _, _, catalog in loaded]
        if self.left is None:
            self._accept_catalogs(catalogs, names=names, sources=sources)
            message = f"Imported {len(catalogs)} catalogs: reference {self.reference_name}, {len(catalogs)-1} comparison(s)."
        else:
            self._stash_active()
            taken = {self.reference_name, *(e.name for e in self.comparisons)}
            for name, source, catalog in zip(names, sources, catalogs):
                unique = unique_name(name, taken); taken.add(unique)
                self.comparisons.append(CatalogEntry(unique, catalog, source))
            if self.right is None:  # reference-only session: the first addition becomes the selected comparison
                self.active, self.right = 0, self.comparisons[0].catalog
                self._install_session(clear=False)
            else:
                self.catalog_list.refresh(); self._update_catalog_info()
                self.combinations.update_references(); self.column_editor.set_busy(self.busy)
            message = f"Added {len(catalogs)} comparison catalog{'s' if len(catalogs) != 1 else ''}."
        if notes:
            message += " " + "; ".join(list(notes)[:4]) + (" …" if len(notes) > 4 else "") + "."
        self.status.set(message)

    def make_reference(self, index):
        """Swap a comparison with the reference; every result relative to the old one is cleared."""
        if self.busy or not 0 <= index < len(self.comparisons):
            return
        self._stash_active()
        entry = self.comparisons[index]
        if any(e.alignment is not None or e.result is not None or e.astrometry is not None for e in self.comparisons):
            if not messagebox.askokcancel("Make reference",
                    f"Make {entry.name} the reference?\n\nAlignments, matches and WCS solutions are relative to the "
                    "reference and will be cleared for every comparison.", parent=self.root):
                return
        previous = CatalogEntry(self.reference_name, self.left, self.reference_source)
        self.reference_name, self.reference_source, self.left = entry.name, entry.source, entry.catalog
        self.comparisons[index] = previous
        self.active, self.right = index, previous.catalog
        self._install_session(clear=True)
        self.status.set(f"{entry.name} is now the reference and {previous.name} a comparison. Align and match again.")

    def edit_roles(self, side):
        """Show Catalogs → Column roles on the reference or the selected comparison page."""
        frame = self.choose_columns()
        try:
            self.column_editor.notebook.select(0 if side == "left" else 1)
        except tk.TclError:
            pass
        return frame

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
        self.match_radii=dict(MATCH_RADII)
        self.match_context=tk.StringVar(value="Automatic: original ICRS positions, or the registered plane after alignment.")
        box=ttk.Frame(controls);box.pack(side="left",padx=(0,14))
        label=ttk.Label(box,text="Coordinate frame");label.pack(anchor="w",pady=(0,4))
        mode=ttk.Combobox(box,textvariable=self.match_mode,values=["Auto","Original sky","Aligned plane","Native plane"],state="readonly",width=18)
        mode.pack();mode.bind("<<ComboboxSelected>>",lambda _:self.refresh_match_frame())
        explanation="Auto uses registered coordinates after alignment; otherwise it uses original ICRS positions when both catalogs have them. Aligned plane searches the comparison transformed into the reference plane, in arcseconds (TAN) or native units (e.g. pixel). Original sky compares the input RA/Dec before fitting. Native plane is an explicit declaration that assigned X/Y already share one coordinate system; it applies no transformation. Radius units are shown and remembered separately for each unit."
        hint(mode,explanation,self);hint(label,explanation,self)
        box,_=self._entry(controls,"Radius","radius",field_text("match.radius_arcsec"));box.pack(side="left",padx=(0,14))
        self.radius_caption=box.winfo_children()[0]
        self.radius_caption.configure(text="Radius [arcsec]")
        box,_=self._entry(controls,"Policy","policy",field_text("match.policy"),choices=list(parameter("match.policy").choices));box.pack(side="left",padx=(0,14))
        box,_=self._entry(controls,"False matches [%]","false_rate",field_text("match.false_matches"),width=8);box.pack(side="left",padx=(0,14))
        optimal = self._button(controls, "Optimal parameters", self.optimal_matching)
        optimal.pack(side="left", padx=(0, 8), pady=(20, 0))
        hint(optimal, "Fit a model of true and chance neighbors to these two catalogs in the current frame: the scatter of true pairs (with heavy tails if needed, and by comparison magnitude when a magnitude is assigned), the local density of unrelated sources and the fraction of reference sources with a counterpart. Sets the search radius and the probabilistic policy, and reports how many pairs are accepted at several false-match levels and a null test on a shifted catalog. Nothing is matched until Find matches.", self)
        self._button(controls, "Find matches", self.match, style="Accent.TButton").pack(side="left", pady=(20, 0))
        every = self._button(controls, "Match all", self.match_all)
        every.pack(side="left", padx=(8, 0), pady=(20, 0))
        hint(every, "Match every comparison catalog to the reference with this frame, radius and policy. Auto uses each catalog's own alignment when it has one. Failures are listed and marked in the sidebar; the other catalogs continue.", self)
        self._button(controls, "Export results…", self.export_matches).pack(side="left", padx=10, pady=(20, 0))
        reset = self._button(controls, "Reset fields", self.reset_matching_fields)
        reset.pack(side="left", pady=(20, 0))
        hint(reset, "Restore the default frame (Auto), radii (0.3 arcsec, 1 pixel), policy (unique) and false matches (1%). Results are kept.", self)
        ttk.Label(self.match_tab, text="unique: isolated pairs · greedy: one pair per source, by distance · all: every candidate · probabilistic: pairs accepted at the stated fraction of false matches", wraplength=1040).pack(anchor="w", pady=(14, 8))
        ttk.Label(self.match_tab,textvariable=self.match_context,wraplength=1040).pack(anchor="w",pady=(0,5))
        self.match_info = tk.StringVar(value="Ambiguous candidates remain available. Matching does not impose photometric band constraints.")
        ttk.Label(self.match_tab, textvariable=self.match_info, wraplength=1040).pack(anchor="w")
        self.match_table = self._table(self.match_tab, paged=True)
        self.match_table.pager.on_render = self._index_match_rows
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
        for label, key, default in (("Initial search tolerance", "initial_tolerance", field_text("align.initial_tolerance")),
                                    ("Fit tolerance", "tolerance", field_text("align.tolerance")),
                                    ("Polynomial degree", "degree", field_text("align.degree")),
                                    ("Sample stars", "sample", field_text("align.max_stars"))):
            box, _ = self._entry(row, label, key, default, width=12)
            box.pack(side="left", padx=(0, 12))
        box, _ = self._entry(row, "Auto-align up to degree", "auto_max_degree", str(DEFAULT_MAX_DEGREE), width=6,
                             choices=[str(d) for d in range(1, MAX_DEGREE+1)])
        box.pack(side="left", padx=(0, 12))
        row = ttk.Frame(self.align_tab); row.pack(fill="x", pady=(12, 6))
        for label, key, default, choices in (("Initialization", "strategy", field_text("align.strategy"), ["triangles", "local", "auto"]),
                                             ("Outlier rejection", "rejection", field_text("align.rejection"),
                                              list(parameter("align.rejection").choices))):
            box, _ = self._entry(row, label, key, default, width=12, choices=choices)
            box.pack(side="left", padx=(0, 8))
        auto = self._button(row, "Auto-align", lambda: self.align_catalogs(auto=True), style="Accent.TButton")
        auto.pack(side="left", pady=(20, 0))
        hint(auto, "Two passes: find a robust registration (enlarging the star sample if needed), then choose degree, tolerance and outlier rejection from the data and align again. The chosen settings are written into these fields and kept with this comparison. Auto-align starts from the Initial search tolerance (or, if blank, the Fit tolerance) and sets the Fit tolerance from the measured residuals.", self)
        self._button(row, "Align catalogs", self.align_catalogs).pack(side="left", padx=(8, 0), pady=(20, 0))
        auto_all = self._button(row, "Auto-align all", lambda: self.align_all(auto=True))
        auto_all.pack(side="left", padx=(8, 0), pady=(20, 0))
        hint(auto_all, "Run Auto-align on every comparison catalog with its own column roles; each catalog keeps its own chosen settings. Failures are listed and marked in the sidebar; the other catalogs continue.", self)
        every = self._button(row, "Align all", self.align_all)
        every.pack(side="left", padx=(8, 0), pady=(20, 0))
        hint(every, "Align every comparison catalog to the reference with these settings and each catalog's own column roles. Failures are listed and marked in the sidebar; the other catalogs continue.", self)
        row = ttk.Frame(self.align_tab); row.pack(fill="x", pady=(0, 10))
        self._button(row, "Save model…", self.export_model).pack(side="left")
        self._button(row, "Export transformed coordinates…", lambda: self.export_catalog("transformed")).pack(side="left", padx=8)
        self._button(row, "Solve / export WCS…", self.solve_wcs_dialog).pack(side="left")
        reset = self._button(row, "Reset fields", self.reset_alignment_fields)
        reset.pack(side="left", padx=8)
        hint(reset, "Restore the default tolerance, degree, sample size, initialization and outlier rejection. Results and column roles are kept.", self)
        self.align_info = tk.StringVar(value="Requires sufficient overlap and an initial geometry close to a similarity. Results include residuals and convergence.")
        alignment_summary = ttk.Label(self.align_tab, textvariable=self.align_info, wraplength=1040)
        alignment_summary.pack(anchor="w")
        hint(alignment_summary, "RMS describes the fitted pairs only. Stable means iteration convergence, not independent astrometric validation. Extrapolated stars lie outside the fitted-pair hull. Full precision remains in exports.", self)
        self.align_table = self._table(self.align_tab, paged=True)
        self.align_table.pager.on_render = self._index_alignment_rows
        self.align_table.bind("<<TreeviewSelect>>", lambda _: self._inspect_table_pair("Alignment"))

    def _start(self, name, operation, accept):
        if self.busy:
            return
        self.busy, self.last_error = True, None
        self.active_operation=name
        self.cancel_event.clear()
        self.status.set(name)
        # Buttons of closed dialogs are dropped: they no longer exist.
        self.actions = [button for button in self.actions if button.winfo_exists()]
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
            self.actions = [button for button in self.actions if button.winfo_exists()]
            for button in self.actions:
                button.state(["!disabled"])
            if kind == "success":
                value, late_cancel = value
                try:
                    self.status.set("Completed before the cancellation took effect." if late_cancel else
                                    "Completed.")
                    accept(value)
                except Exception as exc:
                    log.error("Applying the result of %s failed", self.active_operation, exc_info=exc)
                    self.last_error = str(exc); self.status.set(f"{exc} · details: {log_location()}")
            else:
                self.last_error = str(value)
                if not isinstance(value, CancelledError):
                    # The status line points to the log for details: write them there.
                    log.warning("%s failed: %s", getattr(self, "active_operation", "Operation"), value,
                                exc_info=value if isinstance(value, BaseException) else None)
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
        # The single Comparison field is optional when More comparison catalogs are chosen.
        if not configs[1][0]:
            configs.pop(1)
        configs += [(path, self._catalog_options(path)) for path in self.pending_comparisons]
        if not self._guard(bool(configs[0][0]), "Choose the reference catalog file (Reference catalog → Browse…)."): return
        if not self._guard(len(configs) >= 2, "Choose at least one comparison catalog: Comparison catalog → Browse…, or More comparison catalogs → Add files…."): return
        missing = [p for p, _ in configs if not Path(p).is_file()]
        if not self._guard(not missing, "File not found: " + "; ".join(missing[:3]) + (" …" if len(missing) > 3 else "")): return
        def operation():
            catalogs, masked = [], []
            for path, options in configs:
                if self.cancel_event.is_set(): raise CancelledError("Loading cancelled.")
                catalog, notes = with_placeholders(read_catalog(path, **options))
                catalogs.append(catalog); masked += [f"{catalog_name(path)}: {note}" for note in notes]
            return catalogs, masked
        def accept(value):
            catalogs, masked = value
            self._accept_catalogs(catalogs, names=[catalog_name(p) for p, _ in configs],
                                  sources=[{"path": p, "options": o} for p, o in configs])
            self.pending_comparisons = []; self._update_pending_info()
            if masked:
                self.status.set("Catalogs loaded. " + "; ".join(masked[:4]) + (" …" if len(masked) > 4 else "") + ".")
        self._start("Loading catalogs...", operation, accept)

    def _accept_catalogs(self, catalogs, *, names=None, sources=None):
        """Start a new session: catalogs[0] is the reference, the others comparisons."""
        if len(catalogs) < 2:
            raise ValueError("Load a reference and at least one comparison catalog.")
        names = list(names or [])
        names += [cat.metadata.get("path") and catalog_name(cat.metadata["path"]) or f"Catalog {i+1}"
                  for i, cat in enumerate(catalogs[len(names):], start=len(names))]
        sources = list(sources or [{} for _ in catalogs])
        taken = set()
        def name_for(i):
            value = unique_name(names[i], taken); taken.add(value); return value
        self.reference_name, self.reference_source = name_for(0), sources[0]
        self.comparisons = [CatalogEntry(name_for(i), cat, sources[i]) for i, cat in enumerate(catalogs[1:], start=1)]
        self.active = 0
        self.left, self.right = catalogs[0], catalogs[1]
        self._install_session(clear=True)

    def _install_session(self, *, clear):
        """Refresh every view for the reference and the selected comparison."""
        self.selected_pair = None
        self.match_rows, self.alignment_rows = {}, {}
        if clear:
            self.result = self.alignment = self.transformed = None
            self.astrometry = None
            self.alignment_reference_xy = None
            for entry in self.comparisons:
                entry.clear_results(); entry.controls = None
        for table in (self.match_table, self.align_table):
            table.pager.clear()
        self.match_info.set("New catalogs loaded: run matching again.")
        self.align_info.set("New catalogs loaded: run alignment again.")
        self._update_catalog_info()
        self.refresh_catalog_previews()
        for widget, side in self.column_boxes:
            widget["values"] = [""] + list(getattr(self, side).table.columns)
        self.sync_role_bindings()
        self.refresh_match_frame()
        self.column_editor.refresh()
        self._show_setup(self.roles_page)
        self.workspace.reset_catalogs()
        self.combinations.use_current()
        self.residuals.data = None
        self.residuals.render(empty=True)
        self.catalog_list.refresh()

    # -- multi-catalog session ------------------------------------------------
    def _update_catalog_info(self):
        if self.left is None or self.right is None:
            return
        count = len(self.comparisons) or 1
        selected = (f"selected comparison {self.comparisons[self.active].name}: " if self.comparisons else "Comparison: ")
        text = (f"Reference: {len(self.left):,} sources · {count} comparison catalog{'s' if count != 1 else ''} · "
                f"{selected}{len(self.right):,} sources · Repeated IDs: "
                f"{self.left.summary()['duplicate_id_rows']} / {self.right.summary()['duplicate_id_rows']}")
        catalogs = [self.left, *(e.catalog for e in self.comparisons)] if self.comparisons else [self.left, self.right]
        renamed = sum(sum(m["original"] != m["name"] for m in cat.metadata.get("column_name_mapping", [])) for cat in catalogs)
        if renamed:
            text += f" · {renamed} column name(s) renamed; see Import setup / preview."
        mismatched = [catalog_name(cat.metadata.get("path") or "catalog") for cat in catalogs
                      if cat.metadata.get("names_mismatch")]
        if mismatched:
            text += (f" · {', '.join(mismatched)}: the names line does not match the data, so the columns are "
                     "named column_1, column_2, …; type the names in Import setup / preview → Column names.")
        self.catalog_info.set(text)

    def _stash_active(self):
        """Store the selected comparison's catalog and analysis state in the session."""
        if not self.comparisons:
            return
        entry = self.comparisons[self.active]
        entry.catalog = self.right
        for name in STATE:
            setattr(entry, name, getattr(self, name, None))
        entry.controls = self.workspace.controls
        entry.last_fit_specs = self.workspace.last_fit_specs
        entry.alignment_reference_spec = self.workspace.alignment_reference_spec

    def select_comparison(self, index):
        """Make another comparison the analysis target, restoring its own results."""
        if self.busy or not 0 <= index < len(self.comparisons):
            self.catalog_list.refresh(); return
        if index == self.active:
            return
        self._stash_active()
        self.active = index
        entry = self.comparisons[index]
        self.right = entry.catalog
        for name in STATE:
            setattr(self, name, getattr(entry, name))
        self._restore_views(entry)
        self.status.set(f"Selected comparison: {entry.name}" + (f" · last error: {entry.error}" if entry.error else ""))

    def _restore_views(self, entry):
        self.selected_pair = None
        self.match_rows, self.alignment_rows = {}, {}
        for table in (self.match_table, self.align_table):
            table.pager.clear()
        self._update_catalog_info()
        self.refresh_catalog_previews()
        for widget, side in self.column_boxes:
            widget["values"] = [""] + list(getattr(self, side).table.columns)
        self.sync_role_bindings()
        if self.column_editor.signature != self.column_editor.current_signature():
            self.column_editor.refresh()
        self.workspace.reset_catalogs(controls=entry.controls)
        self.workspace.last_fit_specs = entry.last_fit_specs
        self.workspace.alignment_reference_spec = entry.alignment_reference_spec
        if self.alignment is not None:
            self._show_alignment(self.alignment, self.transformed)
            if self._show_auto_settings(self.alignment, announce=False):
                self.align_info.set(self.align_info.get() + " · Fields show this catalog's Auto-align settings.")
        else:
            self.align_info.set("This comparison is not aligned yet.")
        self.refresh_match_frame()
        if self.result is not None:
            self._show_match(self.result)
        else:
            self.match_info.set("This comparison has no matching result yet.")
        self.combinations.result = None
        self.workspace.pair_source.set("Alignment" if self.alignment is not None and self.result is None else
                                       "Matching" if self.result is not None else "Manual")
        self.workspace.render()
        self.residuals.data = None
        if self.tabs.select() == str(self.residual_tab) and (self.alignment is not None or self.result is not None):
            self.residuals.render()
        else:
            self.residuals.render(empty=True)
        self.catalog_list.refresh()

    def _catalog_options(self, path, profile="auto", selector=""):
        options = {}
        if profile == "hugs" or Path(path).name == "hugs_cat.txt":
            options["profile"] = "hugs"
        if selector:
            key = "dataset" if Path(path).suffix.lower() in (".h5", ".hd5", ".hdf5") else "hdu"
            options[key] = int(selector) if key == "hdu" and selector.isdigit() else selector
        return options

    def add_catalogs(self, paths=None):
        """Add comparison catalogs to the loaded session, copying the selected comparison's roles."""
        if not self._guard(self.left is not None and self.right is not None,
                           "Load a reference and a comparison first; then add more comparisons here."): return
        if paths is None:
            paths = filedialog.askopenfilenames(parent=self.root, title="Add comparison catalogs", filetypes=CATALOG_TYPES)
        paths = [str(p) for p in paths or ()]
        if not paths: return
        template = self.right
        def operation():
            loaded = []
            for path in paths:
                if self.cancel_event.is_set(): raise CancelledError("Loading cancelled.")
                loaded.append((path, read_catalog(path, **self._catalog_options(path))))
            return loaded
        def accept(loaded):
            self._stash_active()
            taken = {self.reference_name, *(e.name for e in self.comparisons)}
            skipped, masked = [], []
            for path, cat in loaded:
                try:
                    cat = copy_roles(template, cat)
                except (ValueError, KeyError) as exc:
                    skipped.append(f"{catalog_name(path)} ({exc})")
                cat, notes = with_placeholders(cat)
                masked += [f"{catalog_name(path)}: {note}" for note in notes]
                name = unique_name(catalog_name(path), taken); taken.add(name)
                self.comparisons.append(CatalogEntry(name, cat, {"path": path, "options": self._catalog_options(path)}))
            self.catalog_list.refresh(); self._update_catalog_info()
            self.combinations.update_references()
            message = f"Added {len(loaded)} comparison catalog{'s' if len(loaded) != 1 else ''}; roles copied from {self.comparisons[self.active].name}."
            if skipped:
                message += " Assign roles individually for: " + "; ".join(skipped[:4]) + (" …" if len(skipped) > 4 else "")
            if masked:
                message += " " + "; ".join(masked[:4]) + (" …" if len(masked) > 4 else "") + "."
            self.status.set(message)
        self._start("Adding catalogs…", operation, accept)

    def remove_comparison(self):
        """Remove the catalog selected in the sidebar (kept name for the API)."""
        return self.remove_catalog()

    def remove_catalog(self, row=None, *, confirm=True):
        """Remove the selected sidebar catalog: "ref" or "c<index>".

        Removing the reference promotes the first comparison (results relative to
        the old reference are cleared); removing the last comparison leaves a
        reference-only session to which comparisons can be added again.
        """
        if self.busy or self.left is None:
            return
        if row is None:
            selected = self.catalog_list.tree.selection()
            row = selected[0] if selected else (f"c{self.active}" if self.comparisons else "ref")
        self._stash_active()
        if row == "ref":
            if confirm and not messagebox.askokcancel("Remove reference", (
                    f"Remove the reference {self.reference_name} from the session?\n\n" +
                    (f"{self.comparisons[0].name} becomes the reference; alignments, matches and WCS solutions "
                     "are cleared for every comparison." if self.comparisons else
                     "The session becomes empty.")), parent=self.root):
                return
            removed = self.reference_name
            if not self.comparisons:
                self._clear_session()
            else:
                promoted = self.comparisons.pop(0)
                self.reference_name, self.reference_source, self.left = promoted.name, promoted.source, promoted.catalog
                if self.comparisons:
                    self.active, self.right = 0, self.comparisons[0].catalog
                    self._install_session(clear=True)
                else:
                    self._reference_only()
            self.status.set(f"Removed {removed}." + (f" {self.reference_name} is now the reference." if self.left is not None else ""))
            return
        index = int(row[1:])
        if not 0 <= index < len(self.comparisons):
            return
        removed = self.comparisons.pop(index)
        if not self.comparisons:
            self._reference_only()
        else:
            if index < self.active or self.active >= len(self.comparisons):
                self.active = max(0, self.active-1) if index < self.active else len(self.comparisons)-1
            entry = self.comparisons[self.active]
            self.right = entry.catalog
            for name in STATE:
                setattr(self, name, getattr(entry, name))
            self._restore_views(entry)
        self.combinations.update_references()
        self.status.set(f"Removed {removed.name} from the session." +
                        (" Add comparison catalogs to continue (Add…)." if not self.comparisons else ""))

    def _reset_views(self):
        self.selected_pair = None
        self.match_rows, self.alignment_rows = {}, {}
        for name in STATE:
            setattr(self, name, None)
        for table in (self.match_table, self.align_table):
            table.pager.clear()
        self.refresh_catalog_previews()
        self.sync_role_bindings()
        self.column_editor.refresh()
        self.workspace.catalog_key = self.workspace.current_key()
        self.workspace.render(empty=True)
        self.residuals.data = None
        self.residuals.render(empty=True)
        self.combinations.use_current()
        self.catalog_list.refresh()

    def _reference_only(self):
        """Session with a reference and no comparison yet (after removing the last one)."""
        self.comparisons, self.active, self.right = [], 0, None
        self._reset_views()
        self.catalog_info.set(f"Reference: {len(self.left):,} sources · no comparison catalog. Use Add… to add comparisons.")
        self.match_info.set("Add a comparison catalog first.")
        self.align_info.set("Add a comparison catalog first.")

    def _clear_session(self):
        self.left = self.right = None
        self.reference_name, self.reference_source, self.comparisons, self.active = "", {}, [], 0
        self._reset_views()
        self._show_setup(self.import_page)
        self.catalog_info.set("CSV, TSV, TXT, FITS, Parquet and HDF5. Input files are preserved.")

    def _roles_applied(self, left, right, copied=None):
        """Install re-roled catalogs, clearing only the results they invalidate."""
        if not self.comparisons:
            self._accept_catalogs([left, right]); return
        def signature(cat):
            return (repr(cat.sky), cat.id_column, repr(cat.metadata.get("gui_column_roles")))
        reference_changed = signature(left) != signature(self.left)
        self._stash_active()
        for index, catalog in (copied or {}).items():
            entry = self.comparisons[index]
            if signature(catalog) != signature(entry.catalog):
                entry.clear_results(); entry.controls = None
            entry.catalog = catalog
        active = self.comparisons[self.active]
        active.catalog = right
        active.clear_results(); active.controls = None
        if reference_changed:
            for entry in self.comparisons:
                entry.clear_results(); entry.controls = None
        self.left, self.right = left, right
        for name in STATE:
            setattr(self, name, None)
        self._install_session(clear=False)

    def session_catalogs(self):
        """Return [(name, entry or None, catalog)] for the reference and every comparison."""
        self._stash_active()
        if not self.comparisons:
            return [(self.reference_name or "Reference", None, self.left), ("Comparison", None, self.right)]
        return [(self.reference_name or "Reference", None, self.left), *((e.name, e, e.catalog) for e in self.comparisons)]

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
            self.fields[prefix+"_priority"].set(roles.sampling)
            descriptions.append(("Reference: " if side=="left" else "Comparison: ")+roles.description(cat))
            if side=="left": self.tan.set(roles.spatial=="Sky")
        self.role_info.set("\n".join(descriptions))

    ALIGNMENT_FIELDS = ("tolerance", "initial_tolerance", "degree", "sample", "strategy", "rejection", "auto_max_degree")

    def reset_alignment_fields(self):
        """Restore the Alignment settings to their defaults (results and roles are kept)."""
        for key in self.ALIGNMENT_FIELDS:
            self.fields[key].set(self.field_defaults[key])
        self.status.set("Alignment settings restored to their defaults.")

    def reset_matching_fields(self):
        """Restore the Matching frame, per-unit radii and policy to their defaults (results are kept)."""
        self.match_mode.set("Auto")
        self.match_radii = dict(MATCH_RADII)
        self.fields["policy"].set(self.field_defaults["policy"])
        self.fields["false_rate"].set(self.field_defaults["false_rate"])
        mode, unit = self.matching_frame()
        default = MATCH_RADII.get(unit)
        if default is None:
            try: default = f"{(.3*u.arcsec).to_value(u.Unit(unit)):g}"
            except (ValueError, u.UnitConversionError): default = "1.0"
        self.fields["radius"].set(default)
        self.match_unit.set(unit)
        self.refresh_match_frame()
        self.status.set("Matching settings restored to their defaults.")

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

    @staticmethod
    def duplicate_report(catalog, *, xy=None, radius=None, unit=None):
        """Close pairs in one catalog with identical magnitude/error values (sentinels ignored).

        Positions default to the catalog's spatial roles (sky: TAN arcsec); the radius
        defaults to 5% of the mean separation of its sources."""
        from .duplicates import find_duplicates
        from .gui_roles import ColumnRoles
        from .probabilistic import Footprint
        roles = ColumnRoles.from_catalog(catalog)
        if xy is None:
            columns, _, _ = spatial_columns(catalog)
            if roles.spatial == "Sky" and catalog.sky is not None:
                xy, unit = project_sky(catalog)[0], "arcsec"
            elif columns[0] and columns[1]:
                xy, unit = catalog.table[list(columns)].to_numpy(float, na_value=np.nan), roles.unit
            else:
                raise ValueError("Assign sky or X/Y columns in Column roles first.")
        good = np.isfinite(xy).all(axis=1)
        if radius is None:
            if good.sum() < 3:
                raise ValueError("Too few positions to look for duplicates.")
            radius = .05*float(np.sqrt(Footprint(xy[good]).area/good.sum()))
        names = [c for c in dict.fromkeys((roles.magnitude, roles.error)) if c and c in catalog.table]
        values = None
        if names:
            values = np.array(catalog.table[names].apply(pd.to_numeric, errors="coerce").to_numpy(float), copy=True)
            excluded = roles.excluded_priorities()
            if excluded:
                values[np.isin(values, excluded)] = np.nan
        return find_duplicates(xy, radius=radius, unit=unit or "pixel", measurements=values, names=names)

    def check_duplicates(self):
        """Look for duplicate detections in the reference and the selected comparison catalog."""
        catalogs = [(self.reference_name, self.left)] + ([(self.comparisons[self.active].name, self.right)]
                                                          if self.comparisons and self.right is not None else [])
        catalogs = [(name, cat) for name, cat in catalogs if cat is not None]
        if not self._guard(bool(catalogs), "Load catalogs first."): return
        def operation():
            return [(name, cat, self.duplicate_report(cat)) for name, cat in catalogs]
        def accept(reports):
            self.catalog_info.set(" · ".join(f"{name}: {report.describe()}" for name, _, report in reports))
            self._duplicates_dialog(reports)
        self._start("Looking for duplicate detections…", operation, accept)

    def _duplicates_dialog(self, reports):
        dialog = tk.Toplevel(self.root); dialog.title("Duplicate detections")
        dialog.transient(self.root)
        frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True)
        for name, catalog, report in reports:
            ttk.Label(frame, text=f"{name}: {report.describe()}", wraplength=self.ui.px(760)).pack(anchor="w", pady=(0, 4))
            probable = report.probable
            if not len(probable):
                continue
            ids = catalog.table[catalog.id_column].astype(str).to_numpy()
            table = pd.DataFrame({"first_id": ids[probable.first_index], "second_id": ids[probable.second_index],
                                  "first_row": catalog.source_rows[probable.first_index],
                                  "second_row": catalog.source_rows[probable.second_index],
                                  "separation": probable.separation})
            for column in report.measurements:
                table[column] = catalog.table[column].to_numpy()[probable.first_index]
            self._show(self._table(frame), table, unit=report.unit)
        ttk.Label(frame, style="Subtitle.TLabel", wraplength=self.ui.px(760), text=(
            "Probable duplicates are pairs closer than the radius whose magnitude (and error) values are identical: the "
            "same source written twice. Nothing is removed; filter them in the catalog if needed. Close pairs without "
            "identical values may be real neighbors or blends; compare their number with the chance expectation.")
                  ).pack(anchor="w", pady=(8, 0))
        self._button(frame, "Close", dialog.destroy).pack(anchor="e", pady=(8, 0))

    def _false_rate(self):
        """Expected false-match fraction from the False matches [%] field."""
        alpha = float(self.fields["false_rate"].get())/100
        if not 0 < alpha < 1:
            raise ValueError("False matches must be between 0 and 100%.")
        return alpha

    @staticmethod
    def _probabilistic_options(comparison, alignment=None, *, reference=None, mode="Original sky", transformed=None):
        """Model inputs from the roles: magnitudes, declared positional errors and, after alignment, a starting σ."""
        from .gui_roles import ColumnRoles
        options = {}
        if reference is not None:
            options.update(CataPackApp._declared_position_errors(reference, comparison, alignment, mode, transformed))
            if mode == "Aligned plane" and alignment is not None:
                options["rounding"] = CataPackApp._aligned_rounding(reference, alignment)
        roles = ColumnRoles.from_catalog(comparison)
        if roles.magnitude and roles.magnitude in comparison.table:
            magnitude = pd.to_numeric(comparison.table[roles.magnitude], errors="coerce").to_numpy(float)
            if np.isfinite(magnitude).sum() >= 50:
                options["comparison_mag"] = magnitude
        if alignment is not None and len(alignment.pairs) >= 6:
            residual = alignment.pairs[["residual_x", "residual_y"]].to_numpy(float)
            sigma = 1.4826*np.median(np.abs(residual-np.median(residual, axis=0)), axis=0)
            if np.isfinite(sigma).all() and sigma.max() > 0:
                options["sigma"] = float(sigma.max())
        return options

    @staticmethod
    def _aligned_rounding(reference, alignment):
        """Rounding covariance of coordinates stored on a grid (e.g. float32), in the aligned plane.

        Original-sky and native-plane matching detect it themselves; registered arrays cannot,
        so the reference grid (TAN arcsec or native units) and the comparison grid carried
        through the alignment model are added here."""
        from .gui_roles import ColumnRoles
        from .probabilistic import coordinate_step, rounding_covariance, sky_rounding
        model = alignment.model
        if model.reference_plane is not None and reference.sky is not None:
            total = sky_rounding(np.column_stack(reference.coordinates_deg()))
        else:
            roles = ColumnRoles.from_catalog(reference)
            columns = [c for c in (roles.x, roles.y) if c and c in reference.table]
            total = (rounding_covariance(*(coordinate_step(reference.table[c].to_numpy(float, na_value=np.nan)) for c in columns))
                     if len(columns) == 2 else np.zeros(3))
        if alignment.moving_xy is not None:
            xy = alignment.moving_xy
            total = total+rounding_covariance(coordinate_step(xy[:, 0]), coordinate_step(xy[:, 1]), model.apply, xy)
        return total

    @staticmethod
    def _declared_position_errors(reference, comparison, alignment, mode, transformed=None):
        """reference_cov / comparison_cov in the matching plane from the positional-uncertainty roles."""
        from .gui_roles import ColumnRoles
        from .probabilistic import propagate_covariance
        ref_roles, cmp_roles = ColumnRoles.from_catalog(reference), ColumnRoles.from_catalog(comparison)
        if not ref_roles.pos_err_form and not cmp_roles.pos_err_form:
            return {}
        dec = lambda cat: cat.coordinates_deg()[1] if cat.sky is not None else None
        if mode == "Original sky":
            return {"reference_cov": ref_roles.position_errors(reference, "arcsec", dec_deg=dec(reference)),
                    "comparison_cov": cmp_roles.position_errors(comparison, "arcsec", dec_deg=dec(comparison))}
        if mode == "Native plane":
            return {"reference_cov": ref_roles.position_errors(reference, ref_roles.unit),
                    "comparison_cov": cmp_roles.position_errors(comparison, ref_roles.unit)}
        if alignment is None:
            raise ValueError("Run automatic or manual alignment first.")
        model = alignment.model
        if model.reference_plane is None and model.unit != ref_roles.unit:
            raise ValueError("Positional uncertainties need a TAN or native X/Y reference plane, not raw RA/Dec degrees.")
        result = {"reference_cov": ref_roles.position_errors(reference, model.unit, dec_deg=dec(reference))}
        if cmp_roles.pos_err_form:
            view = ((transformed.metadata.get("manual_alignment") or {}).get("views", {}).get("right")
                    if transformed is not None else None)
            if cmp_roles.spatial == "Sky" and comparison.sky is not None:
                # Errors are east/north on the sky: go through sky → model input → reference plane,
                # where the model input is a TAN view (manual) or the raw RA/Dec columns in their units.
                ra, dec = comparison.coordinates_deg()
                cov = cmp_roles.position_errors(comparison, "arcsec", dec_deg=dec)
                scale = np.column_stack([1/(3600*np.cos(np.deg2rad(dec))), np.full(len(dec), 1/3600)])
                cov = np.column_stack([cov[:, 0]*scale[:, 0]**2, cov[:, 1]*scale[:, 1]**2, cov[:, 2]*scale[:, 0]*scale[:, 1]])
                if view and view.get("mode") == "TAN" and view.get("plane"):
                    from .alignment import TangentPlane
                    plane = TangentPlane(view["plane"]["ra_deg"], view["plane"]["dec_deg"])
                    to_input = lambda p: plane.project(p[:, 0], p[:, 1])
                else:
                    to_ra = (1*u.deg).to_value(u.Unit(comparison.sky.ra_unit))
                    to_dec = (1*u.deg).to_value(u.Unit(comparison.sky.dec_unit))
                    to_input = lambda p: np.column_stack([p[:, 0]*to_ra, p[:, 1]*to_dec])
                result["comparison_cov"] = propagate_covariance(cov, lambda p: model.apply(to_input(p)),
                                                                np.column_stack([ra, dec]))
            else:
                xy = alignment.moving_xy
                if xy is None:
                    columns, _, _ = spatial_columns(comparison)
                    xy = comparison.table[list(columns)].to_numpy(float, na_value=np.nan)
                cov = cmp_roles.position_errors(comparison, cmp_roles.unit)
                result["comparison_cov"] = propagate_covariance(cov, model.apply, xy)
        return result

    def optimal_matching(self):
        """Fit the probabilistic model in the current frame; set radius and policy; report."""
        if not self._guard(self.left is not None and self.right is not None, "Load both catalogs first."): return
        self.fields["policy"].set("probabilistic")
        self.match(optimal=True)

    def _report_optimal(self, result, null, duplicates):
        model, unit = result.model, result.distance_unit
        s = model.summary()
        curve = model.acceptance_curve((.001, .01, .03))
        self.match_radii[unit] = f"{model.radius:.4g}"
        self.fields["radius"].set(f"{model.radius:.4g}")
        tails = "Gaussian" if s["tail_nu"] is None else f"heavy tails (Student-t ν = {s['tail_nu']:g})"
        by_mag = (" · σ by comparison magnitude " + " / ".join(display_number(v, unit) for v in s["tau_by_magnitude"])
                  if len(s["tau_by_magnitude"]) > 1 else "")
        levels = " · ".join(f"{row.alpha:.1%}: {row.accepted:,} pairs (≈{row.expected_false:.1f} false)" for row in curve.itertuples())
        text = (f"Optimal parameters ({self._match_frame_of(result)[0]}): true-pair scatter σ ≈ {display_number(model.sigma, unit)} {unit}, "
                f"{tails}{by_mag} · {s['prior']:.0%} of reference sources in the comparison footprint have a counterpart · "
                f"search radius {display_number(model.radius, unit)} {unit} (set above) · accepted at {levels} · "
                f"null test at {null['alpha']:.1%}: ≈{null['null_accepted']:.1f} chance pairs (model {null['model_expected_false']:.1f})")
        if duplicates is not None and duplicates.measurements:
            text += (f" · comparison catalog: {int(duplicates.pairs.identical.sum()):,} probable duplicates within the search "
                     f"radius (identical {', '.join(duplicates.measurements)}; Catalogs → Check duplicates lists them)")
        if s["warnings"]:
            text += " · Notes: " + " ".join(s["warnings"])
        self.match_info.set(text+" · Press Find matches to apply.")
        self.status.set("Optimal matching parameters set: policy probabilistic and the fitted search radius.")

    def angular_match_radius(self):
        """Snapshot an angular search radius on the GUI thread, never reinterpret pixels."""
        try:
            unit=u.Unit(self.match_unit.get())
        except ValueError:unit=None
        if unit is not None and unit.is_equivalent(u.arcsec):
            return float((float(self.fields["radius"].get())*unit).to_value(u.arcsec))
        return float(self.match_radii.get("arcsec",".3"))

    def match(self, optimal=False):
        if not self._guard(self.left is not None and self.right is not None,"Load both catalogs first."):return
        self.refresh_match_frame();mode,unit=self.matching_frame()
        try:
            radius,policy=float(self.fields["radius"].get()),self.fields["policy"].get()
            extra={}
            if policy=="probabilistic":
                extra=dict(alpha=self._false_rate(),probabilistic=self._probabilistic_options(
                    self.right,self.alignment if mode=="Aligned plane" else None,reference=self.left,mode=mode,
                    transformed=self.transformed))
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
        except (ValueError,KeyError) as exc:self.status.set(str(exc));return  # CatalogError is a ValueError
        def accept(result):
            if optimal:
                self._report_optimal(*result);return
            self.selected_pair=None;self.residuals.draw_selection()
            for table in (self.match_table,self.align_table):
                if table.selection():table.selection_remove(*table.selection())
            self.result=result;self.combinations.result=None
            if self.comparisons: self.comparisons[self.active].error=None
            self._show_match(result)
            self._stash_active()
            self.catalog_list.refresh()
            self.residuals.source.set("Matching");self.workspace.pair_source.set("Matching")
            self.workspace.render()
            if self.tabs.select()==str(self.residual_tab):self.residuals.render()
        comparison=self.right
        def operation():
            if options is None:
                result=crossmatch(self.left,comparison,radius=radius*u.arcsec,policy=policy,cancel=self.cancel_event.is_set,
                                  **(dict(extra,invalid="exclude") if extra else {}))
            else:
                result=crossmatch_planar(self.left,comparison,radius=radius,unit=unit,policy=policy,
                                         invalid="exclude",cancel=self.cancel_event.is_set,**options,**extra)
            if not optimal:return result
            # Duplicates within the search radius create ambiguities: count them in the matching plane.
            duplicates=self.duplicate_report(comparison,xy=result.model._geometry.cmp_plane,
                                             radius=result.model.radius,unit=result.distance_unit)
            return result,result.model.null_test(result.config["alpha"]),duplicates
        self._start("Fitting the match model…" if optimal else "Finding matches…",operation,accept)

    @staticmethod
    def _match_frame_of(result):
        frame = result.config.get("context", {}).get("frame") if result.config.get("metric") == "planar" else None
        return {"aligned": "Aligned plane", "native": "Native plane"}.get(frame, "Original sky"), result.distance_unit

    def _show_match(self, result):
        mode, unit = self._match_frame_of(result)
        s=result.summary();key="median_distance" if result.distance_column=="distance" else "median_separation_arcsec"
        self.match_info.set(f"{mode}: {s['candidate_pairs']:,} candidates · {s['accepted_pairs']:,} accepted · {s['ambiguous_candidate_pairs']:,} ambiguous · median {display_number(s[key],unit)} {unit}")
        if result.config.get("policy")=="probabilistic":
            c=result.config
            self.match_info.set(self.match_info.get()+f" · probabilistic at {c['alpha']:.1%} false matches: "
                f"≈{c['expected_false_matches']:.1f} expected false · P ≥ {c['probability_threshold']:.3f} · "
                f"σ ≈ {display_number(result.model.sigma,unit)} {unit} · search radius {display_number(c.get('radius',c.get('radius_arcsec')),unit)} {unit}")
        candidates=result.candidates
        accepted=candidates["accepted"].to_numpy(dtype=bool)
        filters={"All candidates":None,"Accepted":accepted,"Not accepted":~accepted}
        if "ambiguous" in candidates:
            filters["Ambiguous"]=candidates["ambiguous"].to_numpy(dtype=bool)
        self.match_distance_column=result.distance_column
        self.match_table.pager.load(candidates,unit=unit,filters=filters,id_column="left_id")

    def _index_match_rows(self, pager, items):
        """Pairs behind the match-table rows on screen, for selecting them in the plots."""
        data, column = pager.model.data, getattr(self, "match_distance_column", None)
        self.match_rows = {item: (int(data["left_index"].iat[p]), int(data["right_index"].iat[p]), bool(data["accepted"].iat[p]),
                                  float(data[column].iat[p]) if column in data else None)
                           for item, p in pager.positions.items()}

    def _index_alignment_rows(self, pager, items):
        data = pager.model.data
        self.alignment_rows = {item: (int(data["reference_index"].iat[p]), int(data["moving_index"].iat[p]), True, None)
                               for item, p in pager.positions.items()}

    def _show_alignment(self, result, catalog):
        s = result.summary()
        self.align_info.set(f"{s['pairs']:,} pairs · RMS X/Y {display_number(s['rms_x'], s['unit'])} / {display_number(s['rms_y'], s['unit'])} {s['unit']} · stable: {'yes' if s['converged'] else 'no'} · {s['initialization']}")
        extrapolated = catalog.metadata.get("alignment_extrapolated_rows", 0) if catalog is not None else 0
        if extrapolated:
            self.align_info.set(self.align_info.get()+f" · {extrapolated:,} extrapolated")
        self.align_table.pager.load(self._alignment_display(result.pairs), unit=result.model.unit, id_column="reference_id")

    def _alignment_display(self, pairs):
        """Alignment pairs with the two catalog IDs in front, so Find can locate a star."""
        shown = pairs.copy()
        for name, catalog, column in (("comparison_id", self.right, "moving_index"), ("reference_id", self.left, "reference_index")):
            if catalog is None or name in shown or not len(shown) or shown[column].max() >= len(catalog):
                continue
            shown.insert(0, name, catalog.table[catalog.id_column].iloc[shown[column].to_numpy()].astype(str).to_numpy())
        return shown

    def align_catalogs(self, auto=False):
        if not self._guard(self.left is not None and self.right is not None, "Load both catalogs first."): return
        from .gui_roles import ColumnRoles
        if not self._guard(all(ColumnRoles.from_catalog(c).spatial != "None" for c in (self.left,self.right)),
                           "Assign a spatial reference for both catalogs in Catalogs → Column roles before alignment."):
            self.choose_columns();return
        try:
            settings = self._alignment_settings()
        except ValueError:
            self.status.set("Check tolerance, degree and sample size."); return
        columns = (self.fields["moving_x"].get(), self.fields["moving_y"].get())
        moving_priority = self.fields["moving_priority"].get()
        reference_columns, use_tan, options = settings["reference_columns"], settings["use_tan"], settings["options"]
        if not all(columns) or not all(reference_columns):
            self.status.set("Assign spatial references in Catalogs → Column roles first.")
            self.choose_columns(); return
        moving_catalog = self.right
        def operation():
            return self._align_pair(moving_catalog, columns, moving_priority, settings, auto=auto)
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
            if auto:
                self._show_auto_settings(result)
        self._start("Auto-aligning catalogs…" if auto else "Aligning catalogs…", operation, accept)

    def _show_auto_settings(self, result, *, announce=True):
        """Write an Auto-align result's chosen settings into the fields and summarise them."""
        auto = result.diagnostics.get("auto_align") if result is not None else None
        if not auto:
            return False
        chosen, unit = auto["settings"], result.model.unit
        for key, value in (("tolerance", chosen["tolerance"]), ("initial_tolerance", chosen["initial_tolerance"]),
                           ("degree", chosen["degree"]), ("sample", chosen["max_stars"] or self.fields["sample"].get()),
                           ("strategy", chosen["strategy"] if chosen["strategy"] in ("triangles", "local", "auto") else "auto"),
                           ("rejection", chosen["rejection"])):
            self.fields[key].set(f"{value:.4g}" if isinstance(value, float) else str(value))
        if announce:
            notes = auto["warnings"]
            self.align_info.set(
                f"Auto-align: degree {chosen['degree']} · tolerance {chosen['tolerance']:.3g} {unit} "
                f"(σ ≈ {max(auto['sigma']):.3g}) · initial {chosen['initial_tolerance']:.3g} · {len(result.pairs):,} pairs · "
                f"{auto['degree_reason']}" + (f" · Notes: {' '.join(notes)}" if notes else ""))
        return True

    def _alignment_settings(self):
        """Snapshot reference-side alignment settings on the Tk thread (ValueError if invalid)."""
        from .gui_roles import ColumnRoles
        reference_columns = (self.fields["reference_x"].get(), self.fields["reference_y"].get())
        use_tan = self.tan.get()
        reference_is_sky = self.left.sky is not None and reference_columns == (self.left.sky.ra, self.left.sky.dec)
        native_unit = (self.left.sky.ra_unit if reference_is_sky and self.left.sky.ra_unit == self.left.sky.dec_unit else "native") if reference_is_sky else ColumnRoles.from_catalog(self.left).unit
        options = dict(tolerance=float(self.fields["tolerance"].get()), degree=int(self.fields["degree"].get()),
                       max_stars=int(self.fields["sample"].get()), unit="arcsec" if use_tan else native_unit,
                       max_trials=3000, cancel=self.cancel_event.is_set,
                       strategy=self.fields["strategy"].get(), rejection=self.fields["rejection"].get())
        initial = self.fields["initial_tolerance"].get().strip()
        if initial:
            options["initial_tolerance"] = float(initial)
        try:
            seed_radius = self.angular_match_radius()
        except ValueError:
            seed_radius = None
        return {"reference": self.left, "max_degree": int(self.fields["auto_max_degree"].get()), "reference_columns": reference_columns, "use_tan": use_tan,
                "reference_is_sky": reference_is_sky, "reference_priority": self.fields["reference_priority"].get(),
                "seed_radius": seed_radius, "options": options}

    def _align_pair(self, moving, columns, moving_priority, settings, auto=False):
        """Register one comparison into the reference (worker thread). Returns (result, catalog, reference_xy).

        auto=True runs the two-pass Auto-align: the plane (or initial search) tolerance
        is the initial radius; the chosen settings are in result.diagnostics["auto_align"]."""
        from .gui_roles import ColumnRoles
        from .registration import register_catalogs
        reference = settings["reference"]
        reference_columns, use_tan = settings["reference_columns"], settings["use_tan"]
        moving_is_sky = moving.sky is not None and tuple(columns) == (moving.sky.ra, moving.sky.dec)
        sky_seeded = moving_is_sky and (use_tan or settings["reference_is_sky"])
        if sky_seeded and settings["seed_radius"] is None:
            raise ValueError("Check the Matching radius used for sky seeds.")
        options = settings["options"]
        if auto:
            # Auto-align starts from a generous radius: the explicit initial tolerance, else the plane
            # tolerance, but never below the radius that found the sky seeds (both in arcsec on TAN).
            initial = options.get("initial_tolerance", options["tolerance"])
            if sky_seeded and use_tan and "initial_tolerance" not in options:
                initial = max(initial, settings["seed_radius"])
            options = dict(options, tolerance=initial)
        registered = register_catalogs(moving, reference, moving_columns=columns,
            reference_columns=reference_columns, reference_sky=use_tan,
            sky_seed_radius=settings["seed_radius"]*u.arcsec if sky_seeded else None,
            moving_priority=ColumnRoles.from_catalog(moving).priority_values(moving, moving_priority) if not sky_seeded else None,
            reference_priority=ColumnRoles.from_catalog(reference).priority_values(reference, settings["reference_priority"]) if not sky_seeded else None,
            **options, auto_align=auto, max_degree=settings["max_degree"])
        result, catalog = registered.alignment, registered.catalog
        reference_xy = project_sky(reference)[0] if use_tan else reference.table[list(reference_columns)].to_numpy(float)
        if result.model.degree > 1:
            # Rows outside the fitted pairs' hull: polynomial terms are extrapolated there.
            points = moving.table[list(columns)].to_numpy(float, na_value=np.nan)
            catalog.metadata["alignment_extrapolated_rows"] = int(result.model.outside_domain(points).sum())
        catalog.metadata["alignment_initialization"] = result.initialization
        return result, catalog, reference_xy

    def _run_all(self, title, job, accept_entry, finish):
        """Run job(entry) for every comparison in one worker; failures are recorded, not fatal."""
        if not self._guard(self.left is not None and len(self.comparisons) >= 1, "Load a reference and comparison catalogs first."): return
        self._stash_active()
        entries = list(enumerate(self.comparisons))
        def operation():
            outcomes = []
            for index, entry in entries:
                if self.cancel_event.is_set():
                    outcomes.append((index, CancelledError("Cancelled before this catalog."))); continue
                try:
                    outcomes.append((index, job(entry)))
                except CancelledError as exc:
                    outcomes.append((index, exc))
                except Exception as exc:  # recorded per catalog and summarised
                    log.info("%s failed for %s: %s", title, entry.name, exc)
                    outcomes.append((index, exc))
            return outcomes
        def accept(outcomes):
            done, failed, cancelled = [], [], 0
            for index, value in outcomes:
                entry = self.comparisons[index]
                if isinstance(value, CancelledError):
                    cancelled += 1
                elif isinstance(value, Exception):
                    entry.error = f"{title}: {value}"; failed.append(f"{entry.name}: {value}")
                else:
                    entry.error = None; accept_entry(index, entry, value); done.append(entry.name)
            summary = f"{title}: {len(done)}/{len(outcomes)} catalogs completed"
            if failed: summary += f" · {len(failed)} failed (marked in the sidebar): " + "; ".join(failed[:3]) + (" …" if len(failed) > 3 else "")
            if cancelled: summary += f" · {cancelled} cancelled"
            finish(summary)
            self.catalog_list.refresh()
            self.status.set(summary)
            if failed:
                self.last_error = summary
        self._start(f"{title}…", operation, accept)

    def align_all(self, auto=False):
        """Align (or Auto-align) every comparison to the reference with the current settings."""
        from .gui_roles import ColumnRoles
        if not self._guard(self.left is not None and self.comparisons, "Load a reference and comparison catalogs first."): return
        if not self._guard(ColumnRoles.from_catalog(self.left).spatial != "None",
                           "Assign a spatial reference for the reference catalog in Catalogs → Column roles."):
            self.choose_columns(); return
        try:
            settings = self._alignment_settings()
        except ValueError:
            self.status.set("Check tolerance, degree and sample size."); return
        plot_reference = {"mode": "TAN" if settings["use_tan"] else "Columns",
                          "columns": list(settings["reference_columns"]), "unit": settings["options"]["unit"]}
        def job(entry):
            columns, priority, roles = spatial_columns(entry.catalog)
            if roles.spatial == "None" or not all(columns):
                raise ValueError("no spatial reference assigned in Column roles")
            return self._align_pair(entry.catalog, columns, priority, settings, auto=auto)
        def accept_entry(index, entry, value):
            result, catalog, reference_xy = value
            if entry.result is not None and entry.result.config.get("context", {}).get("frame") == "aligned":
                entry.result = None
            entry.alignment, entry.transformed, entry.alignment_reference_xy = result, catalog, reference_xy
            entry.last_fit_specs, entry.alignment_reference_spec = None, plot_reference
            if catalog.sky and catalog.sky.ra == "ra_aligned":
                catalog.metadata["units"] = {**catalog.metadata.get("units", {}), "ra_aligned": "deg", "dec_aligned": "deg"}
        def finish(summary):
            entry = self.comparisons[self.active]
            for name in STATE:
                setattr(self, name, getattr(entry, name))
            self._restore_views(entry)
            self.align_info.set(summary + (f" · selected: {self.align_info.get()}" if entry.alignment is not None else ""))
        self._run_all("Auto-align all" if auto else "Align all", job, accept_entry, finish)

    def match_all(self):
        """Match every comparison to the reference; Auto uses each catalog's own alignment."""
        if not self._guard(self.left is not None and self.comparisons, "Load a reference and comparison catalogs first."): return
        self.refresh_match_frame()
        try:
            current_unit = self.match_unit.get()
            radii = {**self.match_radii, current_unit: self.fields["radius"].get()}
            requested, policy = self.match_mode.get(), self.fields["policy"].get()
            alpha = self._false_rate() if policy == "probabilistic" else None
            reference_columns = (self.fields["reference_x"].get(), self.fields["reference_y"].get())
        except (ValueError, KeyError) as exc:
            self.status.set(str(exc)); return
        reference = self.left
        def radius_for(unit):
            text = radii.get(unit)
            if text is None:
                try: return float((.3*u.arcsec).to_value(u.Unit(unit)))
                except (ValueError, u.UnitConversionError): return 1.
            return float(text)
        def job(entry):
            from .gui_roles import ColumnRoles
            moving = entry.catalog
            mode = requested
            if mode == "Auto":
                mode = "Aligned plane" if entry.alignment is not None and entry.transformed is not None else "Original sky"
            extra = {} if alpha is None else dict(alpha=alpha, probabilistic=self._probabilistic_options(
                moving, entry.alignment if mode == "Aligned plane" else None, reference=reference, mode=mode,
                transformed=entry.transformed))
            if mode == "Original sky":
                if reference.sky is None or moving.sky is None:
                    raise ValueError("needs RA/Dec on both catalogs, or an alignment")
                return mode, crossmatch(reference, moving, radius=radius_for("arcsec")*u.arcsec, policy=policy,
                                        cancel=self.cancel_event.is_set, **(dict(extra, invalid="exclude") if extra else {}))
            if mode == "Aligned plane":
                if entry.alignment is None or entry.transformed is None or entry.alignment_reference_xy is None:
                    raise ValueError("not aligned yet")
                unit = entry.alignment.model.unit
                columns, _, _ = spatial_columns(moving)
                return mode, crossmatch_planar(reference, moving, radius=radius_for(unit), unit=unit, policy=policy,
                    invalid="exclude", cancel=self.cancel_event.is_set, left_xy=entry.alignment_reference_xy,
                    right_xy=entry.transformed.table[["x_aligned", "y_aligned"]].to_numpy(float, na_value=np.nan),
                    left_columns=reference_columns, right_columns=columns,
                    context={"frame": "aligned", "model": entry.alignment.model.to_dict(),
                             "manual_alignment": entry.transformed.metadata.get("manual_alignment")}, **extra)
            a, b = ColumnRoles.from_catalog(reference), ColumnRoles.from_catalog(moving)
            if not a.x or not a.y or not b.x or not b.y: raise ValueError("native X/Y not assigned")
            if a.unit != b.unit: raise ValueError("native-plane units differ; register first")
            return mode, crossmatch_planar(reference, moving, radius=radius_for(a.unit), unit=a.unit, policy=policy,
                invalid="exclude", cancel=self.cancel_event.is_set, left_columns=(a.x, a.y), right_columns=(b.x, b.y),
                context={"frame": "native"}, **extra)
        def accept_entry(index, entry, value):
            entry.result = value[1]
        def finish(summary):
            entry = self.comparisons[self.active]
            for name in STATE:
                setattr(self, name, getattr(entry, name))
            self._restore_views(entry)
            self.match_info.set(summary + (f" · selected: {self.match_info.get()}" if entry.result is not None else ""))
        self._run_all("Match all", job, accept_entry, finish)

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
            self.result=None;self.match_table.pager.clear()
            self.match_info.set("Alignment updated: run matching again in the new registered plane.")
        self.alignment, self.transformed = result, catalog
        self.refresh_match_frame()
        self.combinations.result = None
        if catalog.sky and catalog.sky.ra == "ra_aligned":
            catalog.metadata["units"] = {**catalog.metadata.get("units", {}), "ra_aligned": "deg", "dec_aligned": "deg"}
        self.alignment_reference_xy = reference
        self.workspace.last_fit_specs = specs
        self.workspace.alignment_reference_spec = plot_reference or (specs or {}).get("left")
        if self.comparisons: self.comparisons[self.active].error = None
        self._show_alignment(result, catalog)
        self._stash_active()  # the sidebar status reads the session entry
        self.catalog_list.refresh()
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
        "Combination": "Combine magnitudes and other columns of associated sources into a new catalog.",
    }

    def _build_menu(self):
        """Native File / View / Help menu bar with keyboard shortcuts."""
        bar = tk.Menu(self.root)
        file = tk.Menu(bar, tearoff=False)
        file.add_command(label="Add catalogs…", accelerator="Ctrl+O", command=self.open_import)
        file.add_command(label="Large catalogs / disk workflow…", command=self.open_large_catalogs)
        file.add_separator()
        file.add_command(label="Open combination recipe…", command=lambda: self.combinations.open_recipe())
        file.add_command(label="Save combination recipe…", command=lambda: self.combinations.save_recipe())
        file.add_separator()
        export = tk.Menu(file, tearoff=False)
        export.add_command(label="Reference catalog…", command=lambda: self.export_catalog("left"))
        export.add_command(label="Selected comparison catalog…", command=lambda: self.export_catalog("right"))
        export.add_command(label="Transformed coordinates…", command=lambda: self.export_catalog("transformed"))
        export.add_separator()
        export.add_command(label="Alignment model…", command=self.export_model)
        export.add_command(label="Matching results…", command=self.export_matches)
        export.add_command(label="Matched catalog…", command=self.export_matched_catalog)
        export.add_command(label="Fields plot…", command=lambda: self.workspace.export())
        file.add_cascade(label="Export", menu=export)
        file.add_separator()
        file.add_command(label="Exit", accelerator="Alt+F4", command=self.request_close)
        bar.add_cascade(label="File", menu=file, underline=0)
        view = tk.Menu(bar, tearoff=False)
        steps = tk.Menu(view, tearoff=False)
        for number, tab in enumerate(self.tabs.tabs(), start=1):
            steps.add_command(label=f"{number}  {self.tabs.tab(tab, 'text')}", accelerator=f"Ctrl+{number}",
                              command=lambda tab=tab: self.tabs.select(tab))
            self.root.bind(f"<Control-Key-{number}>", lambda _, tab=tab: self.tabs.select(tab))
        view.add_cascade(label="Go to step", menu=steps)
        view.add_separator()
        theme = tk.Menu(view, tearoff=False)
        for name in THEMES:
            theme.add_radiobutton(label=name, value=name, variable=self.theme_name, command=self.change_theme)
        view.add_cascade(label="Theme", menu=theme)
        size = tk.Menu(view, tearoff=False)
        for label in TEXT_SIZES:
            size.add_radiobutton(label=label, value=label, variable=self.text_size, command=self.change_text_size)
        view.add_cascade(label="Text size", menu=size)
        view.add_separator()
        view.add_command(label="Working memory…", command=self.working_memory_dialog)
        bar.add_cascade(label="View", menu=view, underline=0)
        help_menu = tk.Menu(bar, tearoff=False)
        help_menu.add_command(label="Help for this step", accelerator="F1", command=lambda: self.show_documentation())
        help_menu.add_command(label="Manual", command=lambda: self.show_documentation("index"))
        help_menu.add_command(label="Getting started", command=lambda: self.show_documentation("quickstart"))
        help_menu.add_separator()
        help_menu.add_command(label="Open log folder", command=self.open_log_folder)
        help_menu.add_separator()
        help_menu.add_command(label="About CataPack", command=self.show_about)
        bar.add_cascade(label="Help", menu=help_menu, underline=0)
        self.root.configure(menu=bar)
        self.root.bind("<Control-o>", lambda _: self.open_import())
        self.menu_bar = bar
        self.menus = {"file": file, "export": export, "view": view, "help": help_menu}

    def open_log_folder(self):
        from .gui_log import log_location, _log_directory
        folder = Path(log_location()).parent if Path(log_location()).is_file() else _log_directory()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            import os, subprocess, sys
            if sys.platform == "win32":
                os.startfile(folder)  # noqa: S606 — opens Explorer on a local folder
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])
        except OSError as exc:
            self.status.set(f"Log folder: {folder} ({exc})")

    def show_about(self):
        messagebox.showinfo("About CataPack", f"CataPack {__version__}\n\n"
            "Astronomical catalog registration, matching, photometry and combination.\n\n"
            "Original CataPack: Paolo Montegriffo, 2001–2006 INAF — Osservatorio Astronomico di Bologna.\n"
            "Python modernization: Luca Rosignoli and contributors.\n\n"
            "Licensed under GPL-2.0-or-later. Beta: validate associations and WCS before scientific use.",
            parent=self.root)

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

    def apply_working_memory(self, quiet=False):
        """Use the working-memory setting in every phase; return the MiB in use (None if quiet and invalid)."""
        text = self.working_memory.get().strip()
        try:
            set_working_memory(float(text) if text else None)
        except ValueError as exc:
            if quiet:
                return None
            raise ValueError(f"Working memory: {str(exc).split(': ', 1)[-1]}") from None
        return resolve_working_memory()

    def working_memory_dialog(self):
        """View → Working memory: one value for reading, matching, alignment and combination."""
        dialog = tk.Toplevel(self.root); dialog.title("Working memory"); dialog.transient(self.root)
        value = tk.StringVar(value=self.working_memory.get())
        frame = ttk.Frame(dialog, padding=12); frame.pack(fill="both", expand=True)
        available, automatic = available_memory_mb(), automatic_working_memory_mb()
        text = ("Memory for the blocks of every step: reading, matching, alignment and combination. "
                f"Leave it blank for automatic: {automatic:,.0f} MiB on this computer"
                + (f", one eighth of {available/1024:,.1f} GiB" if available else "")
                + ". More memory means fewer, larger blocks: faster on a computer with RAM to spare. "
                  "Results do not change.")
        ttk.Label(frame, text=text, wraplength=self.ui.px(420), justify="left").pack(anchor="w")
        row = ttk.Frame(frame); row.pack(fill="x", pady=(10, 0))
        ttk.Label(row, text="Working memory [MiB]").pack(side="left")
        entry = ttk.Entry(row, textvariable=value, width=10); entry.pack(side="left", padx=8)
        entry.focus_set()
        def accept(_=None):
            old = self.working_memory.get()
            self.working_memory.set(value.get().strip())
            try:
                memory = self.apply_working_memory()
            except ValueError as exc:
                self.working_memory.set(old)
                messagebox.showerror("Working memory", str(exc), parent=dialog); return
            self._save_preferences(); dialog.destroy()
            self.status.set(f"Working memory: {memory:,.0f} MiB" + ("" if value.get().strip() else " (automatic)") + ".")
        buttons = ttk.Frame(frame); buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        ttk.Button(buttons, text="OK", command=accept, style="Accent.TButton").pack(side="right", padx=(0, 8))
        dialog.bind("<Return>", accept); dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.accept = accept
        return dialog

    def change_text_size(self):
        if self.ui.set_text_size(self.text_size.get()):
            self._save_preferences()

    def _tab_changed(self, _=None):
        self._sync_steps()
        if self.busy: return
        if hasattr(self, "workspace") and self.tabs.select() == str(self.visual_tab):
            # A failed render must not discard manual controls; reset only for new catalogs.
            if self.left is not None and self.right is not None and self.workspace.catalog_key != self.workspace.current_key(): self.workspace.reset_catalogs()
            else: self.workspace.render()
        if hasattr(self, "combinations") and self.tabs.select() == str(self.combination_tab):
            self.combinations.update_references()
        if hasattr(self, "residuals") and self.tabs.select() == str(self.residual_tab):
            if self.alignment is not None or self.result is not None: self.residuals.render()

    def _apply_icons(self):
        """Window/taskbar icon and the sidebar mark, at the current UI scale."""
        from .gui_assets import mark_image, window_icons
        try:
            self._icon_images = window_icons(self.root)
            self.root.iconphoto(True, *self._icon_images)
            self._brand_image = mark_image(self.root, self.ui.px(46))
            self.brand.configure(image=self._brand_image, text="")
        except (tk.TclError, OSError):  # assets missing from a partial install: keep the text brand
            self.brand.configure(text="CataPack")

    def _scale_changed(self, ui):
        """Monitor DPI or text size changed: restyle, resize limits and plots."""
        self.colors = apply_theme(self.root, self.theme_name.get(), ui)
        if hasattr(self, "brand"):
            self._apply_icons()
        self._limit_size(monitor_work_area(self.root))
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

    def _limit_size(self, area=None):
        """Minimum window size at the current scale, within the monitor's work area."""
        px = self.ui.px
        screen_w, screen_h = ((area[2]-area[0], area[3]-area[1]) if area else
                              (self.root.winfo_screenwidth(), self.root.winfo_screenheight()))
        self.root.minsize(min(px(1050), screen_w-px(40)), min(px(700), screen_h-px(80)))

    def _place_window(self, placement):
        """Open at the saved placement, or at the default size on the primary monitor."""
        root, px = self.root, self.ui.px
        self._pending_frame = None
        if placement is None:
            root.geometry(f"{min(px(1280), root.winfo_screenwidth()-px(60))}x{min(px(760), root.winfo_screenheight()-px(110))}")
            self._limit_size()
            return
        width, height = placement.width, placement.height
        if placement.frame:
            # Saved with its frame: open close to it, then set the exact rectangle once shown,
            # because Tk sizes the frame for the primary monitor's DPI.
            scale = self.ui.dpi/96
            width, height = width-int(16*scale), height-int(60*scale)
            self._pending_frame = placement
        self._limit_size(placement.area)
        min_w, min_h = root.minsize()
        root.minsize(min(min_w, width), min(min_h, height))
        root.geometry(f"{width}x{height}+{placement.x}+{placement.y}")
        if placement.maximized:
            root.after_idle(self._maximize)

    def _maximize(self):
        try:
            self.root.wm_state("zoomed")
        except tk.TclError:
            try:  # X11 window managers
                self.root.attributes("-zoomed", True)
            except tk.TclError:
                pass

    @staticmethod
    def _parse_geometry(text):
        """Tk geometry "WxH+X+Y" as (x, y, width, height), or None."""
        match = re.fullmatch(r"(\d+)x(\d+)\+?(-?\d+)\+?(-?\d+)", text.replace("+-", "-"))
        if match is None:
            return None
        width, height, x, y = (int(value) for value in match.groups())
        return x, y, width, height

    def _window_rect(self):
        """(x, y, width, height, frame): the frame rectangle on Windows, else Tk's geometry."""
        rect = frame_rect(self.root)
        if rect is not None:
            return rect+(True,)
        geometry = self._parse_geometry(self.root.wm_geometry())
        return geometry+(False,) if geometry is not None else None

    def _window_moved(self, event):
        """Remember the last position and size of the window while it is shown normally."""
        if event.widget is not self.root:
            return
        try:
            if self.root.wm_state() != "normal" or not self.root.winfo_viewable():
                return
            pending, self._pending_frame = self._pending_frame, None
            if pending is not None and set_frame_rect(self.root, pending.x, pending.y, pending.width, pending.height):
                return
            rect = self._window_rect()
        except tk.TclError:
            return
        if rect is not None and rect[2] > 1 and rect[3] > 1:
            self.window_geometry = rect[:4]+(self.ui.dpi, rect[4])

    def _window_preference(self):
        """Saved placement: the last normal rectangle, and whether the window is maximized."""
        if self.window_geometry is None:
            return self.preferences.get("window")
        x, y, width, height, dpi, frame = self.window_geometry
        try:
            maximized = self.root.wm_state() == "zoomed"
            current = self._window_rect() if maximized else None
        except tk.TclError:
            maximized, current = False, None
        if current is not None:
            # Maximized on another monitor than the normal rectangle: reopen maximized there.
            cx, cy, cw, ch, frame = current
            if not (cx <= x+width//2 <= cx+cw and cy <= y+height//2 <= cy+ch):
                x, y, width, height = cx, cy, cw, ch
        return {"x": x, "y": y, "width": width, "height": height, "dpi": dpi, "frame": frame, "maximized": maximized}

    SIDEBAR_WIDTH = (150, 640)  # limits, in 96-DPI pixels

    def _restore_sidebar_width(self):
        """Apply the saved sidebar width once the window has its size; keep it within limits."""
        saved = self.preferences.get("sidebar_width")
        low, high = self.SIDEBAR_WIDTH
        def apply(_event=None):
            if self.shell.winfo_width() < self.ui.px(low+300):
                return
            self.shell.unbind("<Configure>")
            if isinstance(saved, (int, float)) and low <= saved <= high:
                self.shell.sashpos(0, self.ui.px(saved))
        self.shell.bind("<Configure>", apply)

    def sidebar_width(self):
        """Current sidebar width in 96-DPI pixels, within the allowed limits."""
        low, high = self.SIDEBAR_WIDTH
        return int(min(high, max(low, round(self.shell.sashpos(0)/self.ui.factor))))

    def _save_preferences(self):
        preferences = {"sidebar_width": self.sidebar_width(), "theme": self.theme_name.get(), "point_limit": self.workspace.point_limit.get(),
                       "field_aspect": self.workspace.aspect.get(),
                       "marker_size": self.workspace.marker_size.get(), "invert_ra": self.workspace.invert_ra.get(),
                       "residual_aspect": self.residuals.aspect.get(), "residual_plot": self.residuals.plot_kind.get(),
                       "text_size": self.ui.text_size, "working_memory_mb": self.working_memory.get().strip()}
        window = self._window_preference()
        if window is not None:
            preferences["window"] = window
        try: write_preferences(self.settings_path, preferences)
        except OSError as exc:
            if hasattr(self, "status"): self.status.set(f"Preferences apply to this session; saving failed: {exc}")

    def _save_path(self, title):
        return filedialog.asksaveasfilename(parent=self.root, title=title, defaultextension=".parquet",
                    filetypes=[("Parquet", "*.parquet"), ("FITS", "*.fits"), ("HDF5", "*.h5"), ("CSV", "*.csv"), ("TSV", "*.tsv"),
                               ("Plain text", "*.txt")])

    def export_catalog(self, name):
        catalog = getattr(self, name)
        if not self._guard(catalog is not None, "No catalog available for this export."): return
        path = self._save_path("Export catalog")
        if path: self._start("Exporting…", lambda: write_catalog(catalog, path, overwrite=True), lambda _: None)

    def export_matches(self, format=None):
        """Write candidates, matches and unmatched rows to a folder; None asks for the format first."""
        if not self._guard(self.result is not None, "Run matching first."): return
        if format is None:
            return self._results_format_dialog()
        directory = filedialog.askdirectory(parent=self.root, title="Results folder")
        if directory:
            result = self.result
            self._start("Exporting matches…", lambda: result.write(directory, format=format), lambda _: None)

    def _results_format_dialog(self):
        """Choose CSV or plain text for the match result tables, then the folder."""
        dialog = tk.Toplevel(self.root); dialog.title("Export results"); dialog.transient(self.root)
        dialog.configure(background=self.colors["bg"])
        self.results_format_dialog = dialog
        frame = ttk.Frame(dialog, padding=self.ui.px(16)); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="File format", style="Heading.TLabel").pack(anchor="w", pady=(0, self.ui.px(6)))
        if getattr(self, "results_format_choice", None) is None:
            self.results_format_choice = tk.StringVar(self.root, value="csv")
        choice = dialog.choice = self.results_format_choice
        for value, label, text in (
                ("csv", "CSV (.csv)", "Comma-separated values, for spreadsheets, pandas and TOPCAT."),
                ("txt", "Plain text (.txt)", ("Space-aligned columns under a '#' header line, readable by eye and by "
                                              "astropy, TOPCAT and numpy.loadtxt. Missing numbers are written as nan."))):
            ttk.Radiobutton(frame, text=label, value=value, variable=choice).pack(anchor="w", pady=(self.ui.px(6), 0))
            ttk.Label(frame, text=text, style="Subtitle.TLabel", wraplength=self.ui.px(520)
                      ).pack(anchor="w", padx=(self.ui.px(28), 0))
        ttk.Label(frame, text="The folder receives candidates, matches, unmatched_left and unmatched_right "
                              "with every row, plus manifest.json.", wraplength=self.ui.px(520)
                  ).pack(anchor="w", pady=(self.ui.px(12), 0))
        buttons = ttk.Frame(frame); buttons.pack(anchor="e", pady=(self.ui.px(14), 0))
        def accept():
            format = choice.get(); dialog.destroy()
            self.export_matches(format=format)
        dialog.accept = accept
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        ttk.Button(buttons, text="Choose folder…", command=accept).pack(side="right", padx=(0, self.ui.px(8)))
        return dialog

    def export_matched_catalog(self, rows=None):
        """Every reference column and every comparison column with the alias suffix, one row per object.

        rows is common, reference or outer (as in Combination); None asks first."""
        if not self._guard(self.result is not None, "Run matching first."): return
        if rows is None:
            return self._matched_rows_dialog()
        suffix = "_"+self.combinations.alias(self.active+1)
        path = self._save_path("Export matched catalog")
        if path:
            result = self.result
            def done(catalog):
                self.status.set(f"Matched catalog exported ({rows}): {len(catalog.table):,} rows, "
                                f"{len(result.matches):,} pairs, comparison columns with suffix {suffix}.")
            def operation():
                catalog = result.matched_catalog(suffix=suffix, rows=rows)
                write_catalog(catalog, path, overwrite=True)
                return catalog
            self._start("Exporting matched catalog…", operation, done)

    def _matched_rows_dialog(self):
        """Choose which rows the matched catalog keeps, then ask for the file."""
        result = self.result
        pairs = result.matches
        one_to_one = not (pairs["left_index"].duplicated().any() or pairs["right_index"].duplicated().any())
        n_left, n_pairs = len(result.left), len(pairs)
        n_right_only = len(result.right) - pairs["right_index"].nunique()
        choices = (("common", f"common · {n_pairs:,} rows", "Only stars matched in both catalogs, one row per pair."),
                   ("reference", f"reference · {n_left:,} rows",
                    "Every reference star; comparison columns are empty where no match was accepted."),
                   ("outer", f"outer · {n_left+n_right_only:,} rows",
                    "Every reference star, plus each unmatched comparison star as a row of its own."))
        dialog = tk.Toplevel(self.root); dialog.title("Export matched catalog"); dialog.transient(self.root)
        dialog.configure(background=self.colors["bg"])
        self.matched_rows_dialog = dialog
        frame = ttk.Frame(dialog, padding=self.ui.px(16)); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Rows to keep", style="Heading.TLabel").pack(anchor="w", pady=(0, self.ui.px(6)))
        # Kept on the app: a Tk variable collected from a worker thread raises in Tcl.
        if getattr(self, "matched_rows_choice", None) is None:
            self.matched_rows_choice = tk.StringVar(self.root)
        choice = dialog.choice = self.matched_rows_choice
        choice.set("common")
        for value, label, text in choices:
            button = ttk.Radiobutton(frame, text=label, value=value, variable=choice)
            button.pack(anchor="w", pady=(self.ui.px(6), 0))
            if value != "common" and not one_to_one:
                button.state(["disabled"])
            ttk.Label(frame, text=text, style="Subtitle.TLabel", wraplength=self.ui.px(560)
                      ).pack(anchor="w", padx=(self.ui.px(28), 0))
        note = ("A match_status column (matched, reference_only, comparison_only) marks each row; "
                "distance and probability are empty for unmatched rows." if one_to_one else
                "The 'all' policy links some stars to several others, so only common rows can be exported. "
                "Match with unique, greedy or probabilistic to keep unmatched stars.")
        ttk.Label(frame, text=note, wraplength=self.ui.px(560)).pack(anchor="w", pady=(self.ui.px(12), 0))
        buttons = ttk.Frame(frame); buttons.pack(anchor="e", pady=(self.ui.px(14), 0))
        def accept():
            rows = choice.get(); dialog.destroy()
            self.export_matched_catalog(rows=rows)
        dialog.accept = accept
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        ttk.Button(buttons, text="Export…", command=accept).pack(side="right", padx=(0, self.ui.px(8)))
        return dialog

    def export_model(self):
        if not self._guard(self.alignment is not None, "Run alignment first."): return
        path = filedialog.asksaveasfilename(parent=self.root, title="Save model", defaultextension=".json", filetypes=[("CataPack model", "*.json")])
        if path: self._start("Saving model…", lambda: self.alignment.model.save(path, overwrite=True), lambda _: None)

    def request_close(self):
        """Window X, Alt+F4 and File → Exit: ask before closing (a running step asks its own question)."""
        if not self.busy and not messagebox.askokcancel(
                "Close CataPack", "Are you sure you want to close CataPack?\n\nResults that were not exported or "
                "saved are lost.", icon="warning", parent=self.root):
            return
        self._close()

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
                table.pager.load(catalog.table, id_column=catalog.id_column)
            else:
                table.pager.clear()


def main(*, demo=False):
    # Must precede the first window so every monitor renders at its own DPI.
    enable_dpi_awareness()
    from .gui_assets import set_app_id
    set_app_id()
    root = tk.Tk()
    paths = None
    if demo:
        paths = (Path.cwd()/"47Tuc_200.csv", Path.cwd()/"hugs_cat.txt")
    app = CataPackApp(root, paths=paths, settings_path=Path.cwd()/".catapack-ui.json")
    install_error_reporting(root, app)
    root.mainloop()


if __name__ == "__main__":
    main()
