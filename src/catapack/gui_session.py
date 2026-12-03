"""Multi-catalog session for the desktop client: one reference, N comparisons.

The analysis tabs keep working on one pair at a time: ``app.left`` is the
reference and ``app.right`` the selected comparison. Each comparison keeps its
own alignment, matches, manual controls and WCS here, so switching the selected
comparison restores its state instead of recomputing it. "Run all" actions
iterate the same per-pair operations over every comparison (star topology:
every comparison is linked directly to the reference).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .errors import CatalogError
from .gui_help import hint
from .gui_roles import ColumnRoles

# Per-comparison analysis state mirrored by the app attributes of the same name.
STATE = ("alignment", "transformed", "alignment_reference_xy", "result", "astrometry")


@dataclass
class CatalogEntry:
    """A loaded catalog with its source description and, for comparisons, its analysis state."""
    name: str
    catalog: object
    source: dict = field(default_factory=dict)
    alignment: object = None
    transformed: object = None
    alignment_reference_xy: object = None
    result: object = None
    astrometry: object = None
    controls: object = None
    last_fit_specs: object = None
    alignment_reference_spec: object = None
    error: str | None = None

    def clear_results(self):
        for name in STATE:
            setattr(self, name, None)
        self.last_fit_specs = self.alignment_reference_spec = None
        self.error = None

    def status(self):
        if self.error:
            return "failed"
        return f"{'A' if self.alignment is not None else '·'} {'M' if self.result is not None else '·'}"


def unique_name(name, taken):
    """Return name, or name (2), name (3)… when it is already used in the session."""
    base, number, candidate = name, 2, name
    while candidate in taken:
        candidate = f"{base} ({number})"; number += 1
    return candidate


def elide_middle(text, width, measure):
    """Shorten text with a middle ellipsis so measure(text) fits width (keeps the distinctive end)."""
    if measure(text) <= width:
        return text
    head, tail = len(text)//2, len(text)-len(text)//2
    while head > 1 and measure(text[:head]+"…"+text[-tail:]) > width:
        if head >= tail: head -= 1
        else: tail -= 1
    return text[:head]+"…"+text[-tail:]


def catalog_name(path):
    return Path(str(path)).name or "catalog"


def spatial_columns(catalog):
    """Spatial fit columns and sampling-priority column declared by a catalog's roles."""
    roles = ColumnRoles.from_catalog(catalog)
    if roles.spatial == "Sky" and catalog.sky is not None:
        columns = (catalog.sky.ra, catalog.sky.dec)
    else:
        columns = (roles.x, roles.y)
    return columns, roles.sampling, roles


def copy_roles(template, target):
    """Apply template's ID, sky and GUI roles to target; CatalogError if columns differ."""
    roles = ColumnRoles.from_catalog(template)
    id_column = None if template.metadata.get("generated_id") else template.id_column
    if id_column is not None and id_column not in target.table:
        raise CatalogError(f"missing ID column {id_column!r}")
    sky = template.sky
    if sky is not None and not {sky.ra, sky.dec} <= set(target.table):
        raise CatalogError(f"missing sky columns {sky.ra!r}/{sky.dec!r}")
    updated = target.with_columns(id_column=id_column, sky=replace(sky) if sky is not None else None)
    return roles.apply(updated)


class CatalogList:
    """Sidebar list of the session catalogs with per-comparison status."""

    def __init__(self, app, parent):
        self.app = app
        header = ttk.Frame(parent, style="Sidebar.TFrame"); header.pack(fill="x")
        caption = ttk.Label(header, text="CATALOGS", style="SidebarSection.TLabel")
        caption.pack(side="left", padx=(6, 0), pady=(0, 6))
        hint(caption, "★ is the reference. Select a comparison to work on it in every step; A = aligned, M = matched, failed = last Run all error. Run all buttons in Alignment and Matching process every comparison.", app)
        self.count = tk.StringVar(value="")
        ttk.Label(header, textvariable=self.count, style="SidebarMuted.TLabel").pack(side="right")
        buttons = ttk.Frame(parent, style="Sidebar.TFrame"); buttons.pack(side="bottom", fill="x", pady=(6, 0))
        box = ttk.Frame(parent, style="Sidebar.TFrame"); box.pack(fill="both", expand=True)
        px = app.ui.px
        # Short by default; the list expands into the free sidebar height.
        self.tree = ttk.Treeview(box, columns=("status",), show="tree", selectmode="browse", height=3,
                                 style="Catalogs.Treeview")
        self.tree.column("#0", width=px(118), minwidth=px(60), stretch=True)
        self.tree.column("status", width=px(42), anchor="e", stretch=False)
        bar = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.pack(side="left", fill="both", expand=True); bar.pack(side="right", fill="y")
        # Names are shortened to the column width: redo it when the sidebar is resized.
        self._width = None
        def resized(event):
            if event.width != self._width:
                self._width = event.width
                self.tree.column("#0", width=max(px(60), event.width-px(46)))
                self.tree.after_idle(lambda: self.refresh(keep_selection=True))
        self.tree.bind("<Configure>", resized, add="+")
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        for sequence in ("<Button-3>", "<Button-2>" if app.root.tk.call("tk", "windowingsystem") == "aqua" else "<Shift-F10>"):
            self.tree.bind(sequence, self._context_menu)
        hint(self.tree, self._describe_row, app)
        add = app._button(buttons, "Add…", app.open_import, width=1)
        add.pack(side="left", fill="x", expand=True, padx=(0, 3))
        hint(add, "Open the import window to add catalogs (several files at once, with their column roles; Start from can copy the roles of a loaded catalog).", app)
        remove = app._button(buttons, "Remove", app.remove_comparison, width=1)
        remove.pack(side="left", fill="x", expand=True, padx=(3, 0))
        hint(remove, "Remove the selected catalog and its results from the session. Removing the reference makes the first comparison the reference; removing the last comparison keeps the reference so you can add others.", app)
        self._updating = False
        self.refresh()

    def refresh(self, *, keep_selection=False):
        """Rebuild the rows. keep_selection keeps the selected row when only the names' width changed."""
        app = self.app
        self._updating = True
        selected = self.tree.selection() if keep_selection else ()
        try:
            self.tree.delete(*self.tree.get_children())
            self.tree.tag_configure("failed", foreground=app.colors["selected"])
            self.tree.tag_configure("reference", foreground=app.colors["muted"])
            self.tree.tag_configure("active", font="CataPackStepActive")
            if app.left is None:
                self.count.set("")
                return
            font = app.ui.fonts["CataPackBody"]
            width = max(40, int(self.tree.column("#0", "width"))-app.ui.px(12))
            bold = app.ui.fonts["CataPackStepActive"]
            fit = lambda text, active=False: elide_middle(text, width, (bold if active else font).measure)
            self.tree.insert("", "end", iid="ref", text=fit(f"★ {app.reference_name or 'Reference'}"),
                             values=("ref",), tags=("reference",))
            for index, entry in enumerate(app.comparisons):
                tags = (("failed",) if entry.error else ()) + (("active",) if index == app.active else ())
                self.tree.insert("", "end", iid=f"c{index}", text=fit(entry.name, index == app.active),
                                 values=(entry.status(),), tags=tags)
            self.count.set(f"{len(app.comparisons)+1}")
            if selected and self.tree.exists(selected[0]):
                self.tree.selection_set(selected[0]); self.tree.see(selected[0])
            elif app.comparisons:
                self.tree.selection_set(f"c{app.active}"); self.tree.see(f"c{app.active}")
        finally:
            self._updating = False

    def _context_menu(self, event):
        """Right-click: make reference, column roles, export, remove."""
        app = self.app
        row = self.tree.identify_row(event.y) if event.y else (self.tree.selection() or ("",))[0]
        if not row or app.busy:
            return
        menu = tk.Menu(self.tree, tearoff=False)
        if row == "ref":
            menu.add_command(label="Column roles…", command=lambda: app.edit_roles("left"))
            menu.add_command(label="Export catalog…", command=lambda: app.export_catalog("left"))
            menu.add_separator()
            menu.add_command(label="Remove from session", command=lambda: app.remove_catalog("ref"))
        else:
            index = int(row[1:])
            if index != app.active:
                app.select_comparison(index)
            menu.add_command(label="Make this the reference", command=lambda: app.make_reference(index))
            menu.add_separator()
            menu.add_command(label="Column roles…", command=lambda: app.edit_roles("right"))
            menu.add_command(label="Export catalog…", command=lambda: app.export_catalog("right"))
            menu.add_separator()
            menu.add_command(label="Remove from session", command=lambda: app.remove_catalog(f"c{index}"))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        self.menu = menu
        return "break"

    def _describe_row(self):
        """Hover text: full name, state and last error of the row under the pointer."""
        general = ("Session catalogs. The selected comparison drives Fields, Alignment, Matching, Residuals and pair "
                   "photometry; its results are kept when you switch.")
        try:
            row = self.tree.identify_row(self.tree.winfo_pointery()-self.tree.winfo_rooty())
        except tk.TclError:
            return general
        app = self.app
        if row == "ref":
            return f"Reference: {app.reference_name} · {len(app.left):,} sources. Every comparison is aligned and matched to it."
        if row.startswith("c") and row[1:].isdigit() and int(row[1:]) < len(app.comparisons):
            entry = app.comparisons[int(row[1:])]
            state = [f"{len(entry.catalog):,} sources",
                     "aligned" if entry.alignment is not None else "not aligned",
                     "matched" if entry.result is not None else "not matched"]
            band = ColumnRoles.from_catalog(entry.catalog).band
            if band:
                state.append(f"band {band}")
            return f"{entry.name} · " + " · ".join(state) + (f"\nLast error: {entry.error}" if entry.error else "")
        return general

    def _selected(self, _=None):
        if self._updating:
            return
        selected = self.tree.selection()
        if not selected:
            return
        if selected[0] == "ref":
            # The reference is not an analysis target: keep it selected for Remove /
            # the context menu; the active comparison stays marked in bold.
            return
        index = int(selected[0][1:])
        if index != self.app.active:
            self.app.select_comparison(index)
