"""Interactive catalog maps, manual control points and residual diagnostics.

The rendering limit only affects visible artists, never analysis inputs. After
zoom, the visible subset is resampled from the whole catalog. Picking selects
an actually rendered star within a screen-space radius, retaining its source row.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

import numpy as np
import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from .gui_navigation import MouseNavigation, GESTURES
from .gui_help import hint
from .gui_roles import ColumnRoles
from .gui_layout import InspectorWorkspace
from .gui_inspection import display_number, pair_caption, selection_box, clear_artists, reveal_points
from matplotlib.figure import Figure

from .alignment import MAX_DEGREE, AlignmentError, TangentPlane
from .catalog import Catalog, SkyColumns
from .manual import ControlPairs, align_from_pairs
from .tuning import DEFAULT_MAX_DEGREE, distortion_map, select_degree


@dataclass
class CatalogView:
    display: np.ndarray
    fit: np.ndarray
    xlabel: str
    ylabel: str
    unit: str
    mode: str
    plane: TangentPlane | None = None
    columns: tuple[str, str] | None = None

    def spec(self):
        return {"mode": self.mode, "columns": list(self.columns) if self.columns else None, "unit": self.unit,
                "plane": {"ra_deg": self.plane.ra_deg, "dec_deg": self.plane.dec_deg} if self.plane else None}


def normalize_mode(mode):
    return "Columns" if mode == "Colonne" else mode


def make_view(catalog, mode, *, columns=("x", "y"), unit="pixel", plane=None):
    mode = normalize_mode(mode)
    if mode == "Columns":
        if not all(c and c in catalog.table for c in columns):
            raise AlignmentError("Assign native X/Y or celestial coordinates in Catalogs → Column roles.")
        xy = catalog.table[list(columns)].to_numpy(dtype=float, na_value=np.nan)
        return CatalogView(xy, xy.copy(), f"{columns[0]} [{unit}]", f"{columns[1]} [{unit}]", unit, mode, columns=columns)
    ra, dec = catalog.coordinates_deg()
    ra = np.mod(ra, 360.)  # periodic RA, consistent with matching
    valid = np.isfinite(ra) & np.isfinite(dec) & (dec >= -90) & (dec <= 90)
    if not valid.any():
        raise AlignmentError("No valid celestial coordinates to display.")
    if plane is None:
        angles = np.deg2rad(ra[valid])
        center = np.rad2deg(np.arctan2(np.sin(angles).mean(), np.cos(angles).mean())) % 360
        plane = TangentPlane(float(center), float(np.median(dec[valid])))
    projected = np.full((len(catalog), 2), np.nan)
    cos_distance = (np.sin(np.deg2rad(plane.dec_deg))*np.sin(np.deg2rad(dec)) +
                    np.cos(np.deg2rad(plane.dec_deg))*np.cos(np.deg2rad(dec))*np.cos(np.deg2rad(ra-plane.ra_deg)))
    projectable = valid & (cos_distance > 0)
    if projectable.any(): projected[projectable] = plane.project(ra[projectable], dec[projectable])
    if mode == "RA/Dec":
        unwrapped = plane.ra_deg + (ra-plane.ra_deg+180) % 360-180
        display = np.column_stack([unwrapped, dec])
        display[~valid] = np.nan
        return CatalogView(display, projected, "RA [°; continuous around field centre]", "Dec [°]", "arcsec", mode, plane)
    if mode != "TAN":
        raise AlignmentError("Choose RA/Dec, TAN or Columns.")
    if not projectable.any():
        raise AlignmentError("No source in the selected TAN hemisphere. Use RA/Dec or an overlapping field.")
    return CatalogView(projected.copy(), projected, "ξ [arcsec]", "η [arcsec]", "arcsec", mode, plane)


def side_colorbar(figure, ax, mappable):
    """Colour bar attached to the axes: it follows an equal aspect and stays inside the layout."""
    return figure.colorbar(mappable, cax=ax.inset_axes([1.02, 0, .035, 1]))


def draw_theme(figure, canvas, colors, scale=1.):
    """Apply colors and the user text size (``scale``) to every axes of a figure."""
    figure.set_facecolor(colors["bg"])
    for ax in [*figure.axes, *(child for parent in figure.axes for child in parent.child_axes)]:
        ax.set_facecolor(colors["panel"])
        ax.tick_params(colors=colors["muted"], labelsize=8.5*scale)
        ax.xaxis.label.set_color(colors["fg"]); ax.yaxis.label.set_color(colors["fg"])
        ax.xaxis.label.set_fontsize(10*scale); ax.yaxis.label.set_fontsize(10*scale)
        ax.title.set_color(colors["fg"])
        for spine in ax.spines.values(): spine.set_color(colors["line"])
        for text in ax.texts: text.set_color(colors["fg"])
        ax.grid(True, color=colors["line"], alpha=.3, linewidth=.5)
    canvas.get_tk_widget().configure(background=colors["bg"])
    canvas.draw_idle()


class CatalogWorkspace:
    def __init__(self, app, parent):
        self.app, self.parent = app, parent
        self.catalog_key = None
        self.controls = ControlPairs()
        self.pending = {"left": None, "right": None}
        self.views, self.clouds, self.rendered, self.plot_points = {}, {}, {}, {}
        self.annotations, self.inspected_pair = [], None
        self.selection_artists = []
        self.drawing, self.refresh_job = False, None
        self.last_fit_specs = self.alignment_reference_spec = None
        self.mode, self.x, self.y, self.column_boxes = {}, {}, {}, []
        self.selection_enabled = tk.BooleanVar(value=False)
        self.pick_catalog = tk.StringVar(value="Reference")
        self.overlay = tk.BooleanVar(value=True)
        self.visible = {side: tk.BooleanVar(value=True) for side in ("left", "right", "pairs")}
        self.pair_source = tk.StringVar(value="Manual")
        self.display_mode = tk.StringVar(value="RA/Dec")
        self.invert_ra = tk.BooleanVar(value=True)
        self.point_limit, self.marker_size = tk.StringVar(value="30000"), tk.StringVar(value="5")
        self.aspect = tk.StringVar(value="equal")
        self.degree, self.tolerance, self.unit = tk.StringVar(value="1"), tk.StringVar(value="0.2"), tk.StringVar(value="pixel")
        self.refine = tk.BooleanVar(value=False)
        self.layout = InspectorWorkspace(parent, app.colors)
        self.layout.pack(fill="both", expand=True)
        sidebar, plot_frame = self.layout.inspector, self.layout.main
        display_box = ttk.LabelFrame(sidebar.body, text="Display & layers", padding=8)
        display_box.pack(fill="x", pady=(0, 9))
        def setting(box, label, variable, values, explanation, command):
            row = ttk.Frame(box); row.pack(fill="x", pady=3)
            row.columnconfigure(1, weight=1)
            ttk.Label(row, text=label, width=14).grid(row=0, column=0, sticky="w", padx=(0, 5))
            widget = ttk.Combobox(row, textvariable=variable, values=values, state="readonly", width=1)
            widget.grid(row=0, column=1, sticky="ew")
            widget.bind("<<ComboboxSelected>>", command)
            hint(widget, explanation, app)
            return widget
        setting(display_box, "Display plane", self.display_mode, ["RA/Dec", "TAN", "Columns"],
                "Shared display plane. Sky views use the same centre; native views require compatible reference coordinates.", self._display_changed)
        setting(display_box, "Aspect", self.aspect, ["equal", "auto"],
                "equal uses the same spacing per displayed X/Y unit; auto fills the plot. In RA/Dec the units are degrees; use TAN for tangent-plane geometry. Changing aspect preserves zoom and data.", lambda _: self.set_aspect())
        for side, label in (("left", "Reference"), ("right", "Comparison"), ("pairs", "Pairs")):
            widget = ttk.Checkbutton(display_box, text=label, variable=self.visible[side], command=self._refresh_visible)
            widget.pack(anchor="w", pady=2)
            hint(widget, "Show or hide this layer without changing associations, analysis data or the current zoom.", app)
        self.show_all = tk.BooleanVar(value=False)
        others = ttk.Checkbutton(display_box, text="All comparisons", variable=self.show_all, command=self.render)
        others.pack(anchor="w", pady=2)
        hint(others, "Also overlay every other comparison of the session in its own colour (aligned when it has a usable alignment). Picking, pairs and residuals still refer to the selected comparison.", app)
        aligned = ttk.Checkbutton(display_box, text="Apply alignment", variable=self.overlay, command=self.render)
        aligned.pack(anchor="w", pady=2)
        hint(aligned, "Display the transformed comparison when an alignment exists in the displayed reference plane.", app)
        invert = ttk.Checkbutton(display_box, text="RA leftwards", variable=self.invert_ra, command=self.render)
        invert.pack(anchor="w", pady=2)
        hint(invert, "Reverse the horizontal direction in celestial views; detector views retain native orientation.", app)
        for label, variable, values, explanation in (
            ("Pairs from", self.pair_source, ["Manual", "Matching", "Alignment"], "Manual shows confirmed controls. Matching shows accepted pairs from the chosen sky/native/registered search. Alignment shows pairs used by the geometric fit. All are drawn in the selected display frame; switching layers does not change associations."),
            ("Points / layer", self.point_limit, [10000, 30000, 100000], "Drawing cap inside the visible area. Zoom queries all loaded rows; matching and fitting use the full data."),
            ("Marker size", self.marker_size, [2, 5, 10, 20], "Size of plotted star markers in square display points.")):
            setting(display_box, label, variable, values, explanation, lambda _: self._refresh_visible())
        app._button(display_box, "Export plot…", self.export).pack(fill="x", pady=(6, 0))
        app._button(display_box, "Clear highlight", app.clear_pair_selection).pack(fill="x", pady=(4, 0))
        fit_roles = ttk.LabelFrame(sidebar.body, text="Assigned spatial references", padding=8)
        fit_roles.pack(fill="x", pady=(0,9))
        for side in ("left", "right"):
            prefix = "reference" if side == "left" else "moving"
            self.mode[side] = tk.StringVar(value="Columns")
            self.x[side], self.y[side] = app.fields[prefix+"_x"], app.fields[prefix+"_y"]
        roles_label = sidebar.label(fit_roles, textvariable=app.role_info)
        roles_label.pack(anchor="w")
        hint(roles_label, "Column assignments are shared by automatic and manual alignment. Change them once in Catalogs → Column roles. Display plane changes only the plotted projection, not the fit inputs.", app)
        app._button(fit_roles, "Edit column roles in Catalogs", app.choose_columns).pack(fill="x", pady=5)
        pair_frame = ttk.LabelFrame(sidebar.body, text="Control pairs", padding=8)
        pair_frame.pack(fill="x", pady=(0, 9))
        by_id = app._button(pair_frame, "Add by ID…", self.identity_dialog)
        by_id.pack(fill="x")
        hint(by_id, "Confirm known sources by exact ID or original row, including unregistered pixel/sky inputs.", app)
        sidebar.label(pair_frame, text="Short click: select a star. Drag: zoom.").pack(anchor="w", pady=(5, 3))
        manual = ttk.Checkbutton(pair_frame, text="Enable manual selection", variable=self.selection_enabled)
        manual.pack(anchor="w")
        hint(manual, "Short clicks pick from the active catalog; a left drag always zooms. Hidden layers cannot be picked.", app)
        for side in ("Reference", "Comparison"):
            button = ttk.Radiobutton(pair_frame, text=side, value=side, variable=self.pick_catalog)
            button.pack(anchor="w", pady=1)
            hint(button, "Catalog supplying the next star. Selection automatically switches to the partner.", app)
        self.pair_info = tk.StringVar(value="No manual pair selected.")
        sidebar.label(pair_frame, textvariable=self.pair_info).pack(anchor="w", pady=5)
        table_frame = ttk.Frame(pair_frame); table_frame.pack(fill="x")
        self.tree = ttk.Treeview(table_frame, columns=("n", "ref", "mov"), show="headings", height=5, selectmode="browse")
        for c, label, width in (("n", "#", 25), ("ref", "Reference", 90), ("mov", "Comparison", 90)):
            self.tree.heading(c, text=label); self.tree.column(c, width=app.ui.px(width), stretch=c != "n")
        scrollbar = ttk.Scrollbar(table_frame, command=self.tree.yview)
        scrollbar.pack(side="right", fill="y"); self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._pair_selected)
        buttons = ttk.Frame(pair_frame); buttons.pack(fill="x", pady=5)
        app._button(buttons, "Remove", self.remove_selected).pack(side="left")
        app._button(buttons, "Clear", self.clear).pack(side="left", padx=5)
        row = ttk.Frame(pair_frame); row.pack(fill="x")
        app._button(row, "Save pairs…", self.save_pairs).pack(side="left")
        app._button(row, "Load…", self.load_pairs).pack(side="left", padx=5)
        fit = ttk.LabelFrame(sidebar.body, text="Manual fit", padding=8); fit.pack(fill="x", pady=(0, 9))
        setting(fit, "Degree", self.degree, list(range(1, MAX_DEGREE+1)),
                "Polynomial degree. An affine fit needs 3 non-collinear controls; use extra well-spread stars for validation.", lambda _: None)
        row = ttk.Frame(fit); row.pack(fill="x", pady=3); row.columnconfigure(1, weight=1)
        ttk.Label(row, text="Plane unit", width=14).grid(row=0, column=0, sticky="w", padx=(0, 5))
        self.unit_entry = ttk.Label(row, textvariable=self.unit, width=1)
        self.unit_entry.grid(row=0, column=1, sticky="ew")
        hint(self.unit_entry, "Declared reference plane unit, usually pixel. Celestial fits use TAN arcseconds.", app)
        refine = ttk.Checkbutton(fit, text="Refine with other stars", variable=self.refine)
        refine.pack(anchor="w", pady=5)
        hint(refine, "Add nearby sources after fitting confirmed controls, without silently replacing or dropping those controls.", app)
        row = ttk.Frame(fit); row.pack(fill="x", pady=3); row.columnconfigure(1, weight=1)
        ttk.Label(row, text="Tolerance", width=14).grid(row=0, column=0, sticky="w", padx=(0, 5))
        tolerance = ttk.Entry(row, textvariable=self.tolerance, width=1); tolerance.grid(row=0, column=1, sticky="ew")
        hint(tolerance, "Refinement search radius in reference-plane units; manual anchors remain confirmed.", app)
        app._button(sidebar.footer, "Align from pairs", self.fit_manual, style="Accent.TButton").pack(fill="x")
        self.info = tk.StringVar(value="Load catalogs to inspect their common field.")
        info = ttk.Label(plot_frame, textvariable=self.info, wraplength=600)
        info.pack(side="bottom", anchor="w", pady=(4, 0))
        gestures = ttk.Label(plot_frame, text=GESTURES, style="Subtitle.TLabel", wraplength=600)
        gestures.pack(side="bottom", anchor="w")
        info._catapack_dynamic_wrap = gestures._catapack_dynamic_wrap = True  # follow the plot width
        def wrap(event):
            width = max(240, event.width-15)
            info.configure(wraplength=width); gestures.configure(wraplength=width)
        plot_frame.bind("<Configure>", wrap, add="+")
        self.figure = Figure(figsize=(8, 5), dpi=100, layout="constrained")
        self.ax = self.figure.subplots()
        self.canvas = FigureCanvasTkAgg(self.figure, master=plot_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.navigation = MouseNavigation(self.canvas, [self.ax], click=self._click, enabled=lambda: not app.busy)
        sidebar.install_bindings()
        self.render(empty=True)


    def reset_catalogs(self, *, controls=None):
        """Prepare the field view for the current pair; ``controls`` restores saved manual pairs."""
        self.catalog_key = self.current_key()
        self.controls = controls if controls is not None else ControlPairs(); self.pending = {"left": None, "right": None}
        self.inspected_pair = self.last_fit_specs = self.alignment_reference_spec = None
        self.pair_source.set("Manual"); self.pick_catalog.set("Reference")
        from .gui_roles import ColumnRoles
        self.app.sync_role_bindings()
        for side in ("left", "right"):
            cat = getattr(self.app, side)
            roles = ColumnRoles.from_catalog(cat)
            self.mode[side].set("TAN" if roles.spatial == "Sky" else "Columns")
        self.unit.set("arcsec" if ColumnRoles.from_catalog(self.app.left).spatial == "Sky" else ColumnRoles.from_catalog(self.app.left).unit)
        self.display_mode.set("RA/Dec" if self.app.left.sky else "Columns")
        for combo, side in self.column_boxes: combo["values"] = list(getattr(self.app, side).table.columns)
        self._update_pairs(); self.render()

    def _display_changed(self, _=None):
        self.render()

    def _read_views(self):
        result = {}
        for side in ("left", "right"):
            result[side] = make_view(getattr(self.app, side), self.mode[side].get(),
                                    columns=(self.x[side].get(), self.y[side].get()),
                                    unit=ColumnRoles.from_catalog(getattr(self.app,side)).unit,
                                    plane=result["left"].plane if side == "right" and "left" in result else None)
        return result

    def _display_points(self):
        mode = self.display_mode.get()
        if mode in ("RA/Dec", "TAN"):
            reference = make_view(self.app.left, mode)
        else:
            from .gui_roles import ColumnRoles
            roles = ColumnRoles.from_catalog(self.app.left)
            if roles.x and roles.y:
                reference = make_view(self.app.left, "Columns", columns=(roles.x, roles.y), unit=roles.unit)
            else:
                # A celestial-only reference has no native plane: show the comparison
                # in its own columns, with no reference points in this frame.
                other = ColumnRoles.from_catalog(self.app.right)
                if not (other.x and other.y):
                    raise AlignmentError("Assign native X/Y or celestial coordinates in Catalogs → Column roles.")
                reference = CatalogView(np.full((len(self.app.left), 2), np.nan), np.full((len(self.app.left), 2), np.nan),
                                        f"{other.x} [{other.unit}]", f"{other.y} [{other.unit}]", other.unit, "Columns")
        spec = self.alignment_reference_spec or (self.last_fit_specs or {}).get("left", {})
        points, aligned, note = self._comparison_points(mode, reference, self.app.right,
                                                        self.app.transformed, self.app.alignment, spec)
        if mode not in ("RA/Dec", "TAN") and reference.columns is None:
            note = ("The reference has only celestial coordinates, so it has no points in Columns: the comparison is "
                    "shown in its own native columns. Use RA/Dec or TAN to see both.")
        self.plot_points = {"left": reference.display, "right": points}
        self.comparison_aligned, self.display_note = aligned, note
        # Other session comparisons, overlaid on request with the same rules.
        self.other_points = []
        if self.show_all.get():
            for index, entry in enumerate(getattr(self.app, "comparisons", [])):
                if index == self.app.active:
                    continue
                other_spec = entry.alignment_reference_spec or (entry.last_fit_specs or {}).get("left", {})
                try:
                    other, other_aligned, _ = self._comparison_points(mode, reference, entry.catalog, entry.transformed,
                                                                      entry.alignment, other_spec)
                except (ValueError, KeyError):
                    continue
                if np.isfinite(other).all(axis=1).any():
                    self.other_points.append((entry.name + ("" if other_aligned else " (native)"), other))
        return reference

    def _comparison_points(self, mode, reference, catalog, transformed, alignment, spec):
        """Display positions of one comparison in the reference display frame: (points, aligned, note)."""
        transformed = transformed if self.overlay.get() and alignment is not None else None
        if mode in ("RA/Dec", "TAN"):
            usable = transformed is not None and transformed.sky is not None and (
                transformed.metadata.get("aligned_sky") or alignment.model.reference_plane is not None)
            candidate = transformed if usable else catalog
            if candidate.sky is None:
                return (np.full((len(catalog), 2), np.nan), False,
                        "Comparison has no sky positions in this frame; align it first or use compatible native columns.")
            return make_view(candidate, mode, plane=reference.plane).display, candidate is transformed, ""
        from .gui_roles import ColumnRoles
        roles = ColumnRoles.from_catalog(catalog)
        if roles.x and roles.y:
            points = make_view(catalog, "Columns", columns=(roles.x, roles.y), unit=roles.unit).display
        else:
            points = np.full((len(catalog), 2), np.nan)
        aligned = (transformed is not None and alignment.model.reference_plane is None and
                   tuple((spec or {}).get("columns") or ()) == reference.columns and alignment.model.unit == reference.unit)
        note = ""
        if aligned:
            points = transformed.table[["x_aligned", "y_aligned"]].to_numpy(float, na_value=np.nan)
        elif not (roles.x and roles.y):
            points = np.full((len(catalog), 2), np.nan)
            note = "Comparison inputs are celestial; align into this native reference plane before overlaying them."
        elif transformed is not None:
            note = "Alignment uses another reference plane; showing native comparison coordinates."
        else:
            note = "Native positions are unregistered; shared axes do not imply calibrated astrometry."
        return points, aligned, note

    OTHER_COLORS = ("#9b7bd8", "#4cb37a", "#d4a017", "#e06c75", "#56b6c2", "#c678dd", "#98c379", "#d19a66")

    def _draw_other_comparisons(self):
        """Static, capped overlay of the other session comparisons (not used for picking)."""
        self.other_handles = []
        if not self.other_points:
            return
        cap = max(500, int(self.point_limit.get()) // max(1, len(self.other_points)))
        size = float(self.marker_size.get())
        for number, (name, points) in enumerate(self.other_points):
            finite = np.flatnonzero(np.isfinite(points).all(axis=1))
            shown = finite[np.linspace(0, len(finite) - 1, cap, dtype=int)] if len(finite) > cap else finite
            color = self.OTHER_COLORS[number % len(self.OTHER_COLORS)]
            self.ax.scatter(*points[shown].T, s=size, marker="s", facecolors="none", edgecolors=color,
                            alpha=.55, linewidths=.6, rasterized=True, zorder=1)
            self.other_handles.append(Line2D([], [], linestyle="none", marker="s", color=color,
                                             markerfacecolor="none", label=name))

    def current_key(self):
        """Identity of the loaded catalog objects; a new load produces a new key."""
        return (id(self.app.left), id(self.app.right))

    def render(self, *, empty=False):
        try:
            return self._render(empty=empty)
        finally:
            # An unexpected error must not leave navigation/resampling disabled.
            self.drawing = False

    def _render(self, *, empty=False):
        if getattr(self.app, "busy", False): return
        for combo, side in self.column_boxes:
            combo.state(["!disabled"] if normalize_mode(self.mode[side].get()) == "Columns" else ["disabled"])
        self.unit_entry.state(["!disabled"] if normalize_mode(self.mode["left"].get()) == "Columns" else ["disabled"])
        self.drawing = True
        self.views, self.plot_points, self.clouds, self.rendered = {}, {}, {}, {}
        self.other_points, self.other_handles = [], []
        self.annotations = []
        self.ax.clear()
        try:
            if not empty and self.app.left is not None and self.app.right is not None:
                self.views = self._read_views()
                reference = self._display_points()
                if int(self.point_limit.get()) < 1 or float(self.marker_size.get()) <= 0:
                    raise ValueError("Point cap and marker size must be positive.")
                finite = [p[np.isfinite(p).all(axis=1)] for p in [*self.plot_points.values(), *(o for _, o in self.other_points)]]
                points = np.concatenate(finite)
                if not len(points): raise AlignmentError("No finite points in the selected display frame.")
                low, high = points.min(axis=0), points.max(axis=0)
                pad = np.maximum((high-low)*.04, 1e-6)
                self.ax.set_xlim(low[0]-pad[0], high[0]+pad[0]); self.ax.set_ylim(low[1]-pad[1], high[1]+pad[1])
                self.ax.set_xlabel(reference.xlabel); self.ax.set_ylabel(reference.ylabel)
                self.ax.set_aspect(self.aspect.get(), adjustable="box")
                if reference.mode != "Columns" and self.invert_ra.get(): self.ax.invert_xaxis()
                self.ax.set_title(f"Catalog overlay · {self.display_mode.get()}", fontsize=self.app.ui.pt(11))
                self.clouds["left"] = self.ax.scatter([], [], s=5, c=self.app.colors["left"], marker="o", alpha=.65, linewidths=0, rasterized=True)
                self.clouds["right"] = self.ax.scatter([], [], s=9, facecolors="none", edgecolors=self.app.colors["right"], marker="^", alpha=.7, linewidths=.7, rasterized=True)
                self._draw_other_comparisons()
            else:
                self.ax.text(.5, .5, "Load catalogs to inspect their common field", transform=self.ax.transAxes, ha="center")
        except (ValueError, KeyError) as exc:
            self.views, self.plot_points, self.clouds, self.rendered = {}, {}, {}, {}
            self.ax.clear(); self.ax.text(.5, .5, str(exc), transform=self.ax.transAxes, ha="center", wrap=True)
            self.info.set(str(exc)); self.app.status.set(str(exc))
        self.pair_lines = LineCollection([], colors=self.app.colors["selected"], linewidths=.7, alpha=.6, zorder=3)
        self.ax.add_collection(self.pair_lines)
        self.pair_dots = self.ax.scatter([], [], s=4, marker="x", c=self.app.colors["selected"], linewidths=.5, alpha=.45, zorder=4)
        self.ax.callbacks.connect("xlim_changed", self._schedule_visible)
        self.ax.callbacks.connect("ylim_changed", self._schedule_visible)
        self.navigation.rebuild()
        self.drawing = False
        self._refresh_visible(); self.theme_changed()

    def set_aspect(self):
        if self.aspect.get() not in ("auto", "equal"):
            return
        self.ax.set_aspect(self.aspect.get(), adjustable="box")
        self.canvas.draw_idle()
        self.app._save_preferences()

    def _schedule_visible(self, _):
        if self.drawing: return
        if self.refresh_job: self.parent.after_cancel(self.refresh_job)
        self.refresh_job = self.parent.after(100, self._refresh_visible)

    def _refresh_visible(self):
        if self.refresh_job:
            try: self.parent.after_cancel(self.refresh_job)
            except tk.TclError: pass
        self.refresh_job = None
        pieces = []
        x0, x1 = sorted(self.ax.get_xlim()); y0, y1 = sorted(self.ax.get_ylim())
        limit, size = int(self.point_limit.get()), float(self.marker_size.get())
        for side, artist in self.clouds.items():
            points = self.plot_points[side]
            visible = np.flatnonzero(np.isfinite(points).all(axis=1) & (points[:, 0]>=x0) & (points[:, 0]<=x1) & (points[:, 1]>=y0) & (points[:, 1]<=y1))
            shown = visible[np.linspace(0, len(visible)-1, limit, dtype=int)] if len(visible)>limit else visible
            self.rendered[side] = shown if self.visible[side].get() else np.empty(0, dtype=int)
            artist.set_offsets(points[shown]); artist.set_sizes([size*(1.8 if side == "right" else 1)])
            artist.set_visible(self.visible[side].get())
            pieces.append(f"{'Reference' if side == 'left' else 'Comparison'}: {len(self.rendered[side]):,}/{len(visible):,}")
        self._draw_pairs(x0, x1, y0, y1)
        self._draw_controls()
        self.draw_selection()
        if pieces:
            self.info.set(" · ".join(pieces)+f" · Pairs drawn: {self.drawn_pairs:,} (cap 3,000). "+self.display_note)
            handles = []
            for side, marker, label in (("left", "o", "Reference"), ("right", "^", "Comparison (aligned)" if self.comparison_aligned else "Comparison (native)")):
                if self.visible[side].get():
                    handles.append(Line2D([], [], linestyle="none", marker=marker, color=self.app.colors[side], markerfacecolor=self.app.colors[side] if side == "left" else "none", label=label))
            if self.visible["pairs"].get(): handles.append(Line2D([], [], color=self.app.colors["selected"], marker="x", label=f"Pairs: {self.pair_source.get()}"))
            others = getattr(self, "other_handles", [])
            handles += others[:6]
            if len(others) > 6:
                handles.append(Line2D([], [], linestyle="none", label=f"+{len(others)-6} more comparisons"))
            legend = self.ax.get_legend()
            if legend: legend.remove()
            if handles:
                self.ax.legend(handles=handles, loc="upper right", fontsize=self.app.ui.pt(8), facecolor=self.app.colors["panel"], edgecolor=self.app.colors["line"], labelcolor=self.app.colors["fg"])
        self.canvas.draw_idle()

    def draw_selection(self):
        clear_artists(self.selection_artists)
        pair = self.app.selected_pair
        if pair is None or not self.plot_points:
            return
        points = np.array([self.plot_points["left"][pair.reference], self.plot_points["right"][pair.comparison]])
        color = self.app.colors["selected"]
        for point, marker in zip(points, ("s", "o")):
            if np.isfinite(point).all():
                self.selection_artists.append(self.ax.scatter(*point, s=170, marker=marker, facecolors="none", edgecolors=color, linewidths=2, zorder=12))
        text = pair_caption(self.app)
        if np.isfinite(points).all():
            self.selection_artists.extend(self.ax.plot(*points.T, color=color, linestyle="--", linewidth=1.5, zorder=11))
        else:
            text += "\nOne position is unavailable in this display plane."
        if pair.separation is not None:
            unit=self.app.result.distance_unit if self.app.result is not None else "arcsec"
            text += "\nMatch distance: "+display_number(pair.separation,unit)+" "+unit
        elif self.app.alignment is not None and pair.source == "Alignment":
            rows = self.app.alignment.pairs
            row = rows.loc[(rows.reference_index == pair.reference) & (rows.moving_index == pair.comparison)]
            if len(row):
                unit = self.app.alignment.model.unit
                text += f"\nAlignment delta X/Y: {display_number(row.residual_x.iloc[0], unit)} / {display_number(row.residual_y.iloc[0], unit)} {unit}"
        if self.comparison_aligned:
            text += "\nField: aligned comparison"
        self.selection_artists.append(selection_box(self.ax, text, self.app.colors, self.app.ui.text_factor))

    def reveal_selection(self):
        pair = self.app.selected_pair
        if pair is not None and self.plot_points:
            reveal_points(self.ax, [self.plot_points["left"][pair.reference], self.plot_points["right"][pair.comparison]])
            self.canvas.draw_idle()

    def _pair_indices(self):
        if self.pair_source.get() in ("Matching","Sky match") and self.app.result is not None:
            return self.app.result.matches[["left_index", "right_index"]].to_numpy(dtype=int)
        if self.pair_source.get() == "Alignment" and self.app.alignment is not None:
            return self.app.alignment.pairs[["reference_index", "moving_index"]].to_numpy(dtype=int)
        if self.pair_source.get() == "Manual":
            return np.asarray(self.controls.pairs, dtype=int).reshape(-1, 2)
        return np.empty((0, 2), dtype=int)

    def _draw_pairs(self, x0, x1, y0, y1):
        segments = np.empty((0, 2, 2))
        if self.visible["pairs"].get() and self.plot_points:
            pairs = self._pair_indices()
            if len(pairs):
                segments = np.stack([self.plot_points["left"][pairs[:, 0]], self.plot_points["right"][pairs[:, 1]]], axis=1)
                finite = np.isfinite(segments).all(axis=(1, 2))
                low, high = segments.min(axis=1), segments.max(axis=1)
                mask = finite & (high[:, 0]>=x0) & (low[:, 0]<=x1) & (high[:, 1]>=y0) & (low[:, 1]<=y1)
                segments = segments[mask]
                if len(segments)>3000: segments = segments[np.linspace(0, len(segments)-1, 3000, dtype=int)]
        self.drawn_pairs = len(segments)
        self.pair_lines.set_segments(segments)
        self.pair_dots.set_offsets(segments[:, 0])

    def _draw_controls(self):
        for artist in self.annotations:
            try: artist.remove()
            except (ValueError, NotImplementedError): pass
        self.annotations = []
        if not self.plot_points: return
        for side, col in (("left", 0), ("right", 1)):
            points = self.plot_points[side]
            if self.visible["pairs"].get():
                for number, pair in enumerate(self.controls.pairs, 1):
                    xy = points[pair[col]]
                    if not np.isfinite(xy).all(): continue
                    inspected = tuple(pair) == self.inspected_pair
                    self.annotations.append(self.ax.scatter(*xy, s=110 if inspected else 70, facecolors="none", edgecolors=self.app.colors["selected"], linewidths=2 if inspected else 1.2, zorder=5))
                    self.annotations.append(self.ax.annotate(f"{number}{'R' if side == 'left' else 'C'}", xy, xytext=(5, 5 if side == "left" else -10), textcoords="offset points", fontsize=self.app.ui.pt(8)))
            index = self.pending[side]
            if index is not None and self.visible[side].get() and np.isfinite(points[index]).all():
                self.annotations.append(self.ax.scatter(*points[index], s=130, marker="+", color=self.app.colors["selected"], zorder=6))
        self.canvas.draw_idle()

    def _click(self, event):
        if self.app.busy or not self.selection_enabled.get() or event.button != 1 or getattr(event, "dblclick", False) or event.inaxes is not self.ax: return
        side = "left" if self.pick_catalog.get() == "Reference" else "right"
        indices = self.rendered.get(side, [])
        if not self.visible[side].get() or not len(indices):
            self.app.status.set("The active catalog layer is hidden or has no rendered sources here."); return
        screen = self.ax.transData.transform(self.plot_points[side][indices])
        distance = np.linalg.norm(screen-[event.x, event.y], axis=1)
        nearest = int(np.argmin(distance))
        if distance[nearest] > 10:
            self.app.status.set("Click near a rendered star of the active catalog; zoom in for crowded fields."); return
        self.select_star(side, int(indices[nearest]))

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.app.root, title="Export field plot", defaultextension=".png", filetypes=[("PNG", "*.png"), ("PDF", "*.pdf"), ("SVG", "*.svg")])
        if path: self.figure.savefig(path, dpi=180, facecolor=self.figure.get_facecolor())

    def add_by_identity(self, reference, comparison):
        """Resolve exact IDs or explicit 1-based original data rows before mutation."""
        if self.app.busy:
            raise AlignmentError("Wait for the current calculation before adding controls.")
        def resolve(catalog, text):
            if catalog is None:
                raise AlignmentError("Load both catalogs first.")
            if text.startswith("row:"):
                value = text[4:]
                if not value.isdigit() or int(value) < 1:
                    raise AlignmentError("Use row:N with a positive original data row (1-based).")
                found = np.flatnonzero(catalog.source_rows == int(value)-1)
            else:
                identifier = text[3:] if text.startswith("id:") else text
                if not identifier:
                    raise AlignmentError("Enter a source ID or row:N.")
                found = np.flatnonzero(catalog.table[catalog.id_column].eq(identifier).to_numpy())
            if len(found) != 1:
                raise AlignmentError("Source not found or ID repeats. Use row:N to identify an exact original data row.")
            return int(found[0])
        a, b = resolve(self.app.left, reference), resolve(self.app.right, comparison)
        validated = ControlPairs(list(self.controls.pairs)); validated.add(a, b)
        self.controls = validated
        self.pending = {"left": None, "right": None}; self.pick_catalog.set("Reference")
        self.pair_source.set("Manual"); self.visible["pairs"].set(True)
        self._update_pairs(); self._refresh_visible()
        self.pair_info.set(f"Confirmed reference {reference} ↔ comparison {comparison}. {len(self.controls.pairs)} control pairs.")

    def identity_dialog(self):
        if self.app.left is None or self.app.right is None:
            self.app.status.set("Load both catalogs first."); return
        window = tk.Toplevel(self.app.root)
        window.title("Add a confirmed control pair"); window.transient(self.app.root)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Enter exact source IDs, or row:N for a 1-based original data row.\nOnly confirm a pair you know represents the same source.", wraplength=440).pack(anchor="w", pady=(0, 8))
        values = []
        for label in ("Reference ID / row:N", "Comparison ID / row:N"):
            ttk.Label(frame, text=label).pack(anchor="w")
            variable = tk.StringVar(); values.append(variable)
            entry = ttk.Entry(frame, textvariable=variable, width=45); entry.pack(fill="x", pady=(3, 8))
            hint(entry, "ID text is matched exactly. row:12 means original source data row 12, not file line 12. Duplicate IDs require row:N. Prefix id: to use a literal ID that begins with row: or id:.", self.app)
        message = tk.StringVar()
        ttk.Label(frame, textvariable=message, wraplength=440).pack(anchor="w")
        def accept():
            try:
                self.add_by_identity(*(v.get() for v in values))
            except (ValueError, KeyError) as exc:
                message.set(str(exc)); return
            window.destroy()
        ttk.Button(frame, text="Add confirmed pair", command=accept, style="Accent.TButton").pack(anchor="e", pady=(8, 0))


    def select_star(self, side, index):
        catalog = getattr(self.app, side)
        if catalog is None or not 0 <= index < len(catalog): raise AlignmentError("Star is outside the catalog.")
        self.pending[side] = index
        self.pick_catalog.set("Comparison" if side == "left" else "Reference")
        identifier = str(catalog.table[catalog.id_column].iloc[index])
        self.pair_info.set(f"{'Reference' if side == 'left' else 'Comparison'}: {identifier}\nOriginal row {int(catalog.source_rows[index])+1}. Select its partner in the other active catalog.")
        if all(v is not None for v in self.pending.values()):
            try:
                self.controls.add(self.pending["left"], self.pending["right"])
                self.pair_info.set(f"{len(self.controls.pairs)} pairs. Degree 1 needs at least 3 non-collinear stars; prefer extra controls spread across the field.")
            except AlignmentError as exc:
                self.app.status.set(str(exc))
            self.pending = {"left": None, "right": None}
            self.pick_catalog.set("Reference")
            self.pair_source.set("Manual")
            self.visible["pairs"].set(True)
            self._update_pairs()
        self._refresh_visible()

    def _update_pairs(self):
        self.tree.delete(*self.tree.get_children())
        for n, (a, b) in enumerate(self.controls.pairs):
            self.tree.insert("", "end", iid=str(n), values=(n+1, self.app.left.table[self.app.left.id_column].iloc[a], self.app.right.table[self.app.right.id_column].iloc[b]))

    def _pair_selected(self, _=None):
        selected = self.tree.selection()
        if not selected: return
        index = int(selected[0])
        if index >= len(self.controls.pairs): return
        a, b = self.controls.pairs[index]
        self.inspected_pair = (a, b)
        left, right = self.app.left, self.app.right
        self.pair_info.set(f"Ref. {left.table[left.id_column].iloc[a]} · row {int(left.source_rows[a])+1}\nComp. {right.table[right.id_column].iloc[b]} · row {int(right.source_rows[b])+1}")
        self._draw_controls()

    def remove_selected(self):
        if self.app.busy: return
        selected = self.tree.selection()
        if selected: self.controls.remove(int(selected[0]))
        elif self.controls.pairs: self.controls.remove(-1)
        self.pending = {"left": None, "right": None}
        self._update_pairs(); self._refresh_visible()
        self.pair_info.set(f"{len(self.controls.pairs)} selected pairs.")

    def clear(self):
        if self.app.busy: return
        self.controls = ControlPairs(); self.pending = {"left": None, "right": None}
        self.inspected_pair = None
        self._update_pairs(); self._refresh_visible()
        self.pair_info.set("No manual pair selected.")

    def fit_manual(self):
        if not self.app._guard(self.app.left is not None and self.app.right is not None and
                              all(ColumnRoles.from_catalog(c).spatial!="None" for c in (self.app.left,self.app.right)),
                              "Assign a spatial reference for both catalogs in Catalogs → Column roles before manual alignment."):
            self.app.choose_columns();return
        if not self.app._guard(bool(self.controls.pairs), "Select at least three corresponding control pairs first."): return
        try:
            self.views = self._read_views()
            degree, tolerance = int(self.degree.get()), float(self.tolerance.get())
            left_view, right_view = self.views["left"], self.views["right"]
            specification = {side: view.spec() for side, view in self.views.items()}
            controls = list(self.controls.pairs)
            refine = self.refine.get()
        except (ValueError, KeyError) as exc:
            self.app.status.set(str(exc)); return
        def operation():
            rv = np.flatnonzero(np.isfinite(left_view.fit).all(axis=1))
            mv = np.flatnonzero(np.isfinite(right_view.fit).all(axis=1))
            rmap, mmap = {v: i for i, v in enumerate(rv)}, {v: i for i, v in enumerate(mv)}
            try: mapped = [(rmap[a], mmap[b]) for a, b in controls]
            except KeyError as exc: raise AlignmentError("A selected control pair has invalid coordinates.") from exc
            result = align_from_pairs(right_view.fit[mv], left_view.fit[rv], mapped, degree=degree,
                                      refine=refine, tolerance=tolerance, unit=left_view.unit,
                                      cancel=self.app.cancel_event.is_set)
            result.pairs["reference_index"] = rv[result.pairs.reference_index]
            result.pairs["moving_index"] = mv[result.pairs.moving_index]
            result.moving_xy = right_view.fit
            result.model.reference_plane = left_view.plane
            frame = self.app.right.table.copy()
            if {"x_aligned", "y_aligned", "ra_aligned", "dec_aligned"} & set(frame):
                raise AlignmentError("The catalog already contains *_aligned columns. Reload the originals or rename those columns.")
            values = np.full((len(frame), 2), np.nan); values[mv] = result.model.apply(right_view.fit[mv])
            frame["x_aligned"], frame["y_aligned"] = values.T
            sky = self.app.right.sky
            if left_view.plane:
                celestial = np.full_like(values, np.nan); celestial[mv] = left_view.plane.unproject(values[mv])
                frame["ra_aligned"], frame["dec_aligned"] = celestial.T
                sky = SkyColumns("ra_aligned", "dec_aligned", "icrs")
            metadata = {**self.app.right.metadata, "plate_transform": result.model.to_dict(),
                        "manual_alignment": {"views": specification, "degree": degree, "refine": refine, "tolerance": tolerance,
                          "control_pairs": ControlPairs(controls).to_dict(self.app.left, self.app.right)},
                        "units": {**self.app.right.metadata.get("units", {}), "x_aligned": left_view.unit, "y_aligned": left_view.unit}}
            output = Catalog(frame, self.app.right.id_column, sky, self.app.right.source_id, self.app.right.source_rows, metadata)
            return result, output
        def accept(value):
            result, output = value
            self.app.accept_alignment(result, output, left_view.fit, specs=specification)
            self.last_fit_specs = specification
            self.overlay.set(True)
            self.render()
            self.app.status.set("Manual alignment completed. Inspect the overlay and residuals; with only 3 controls the fit residual is not an independent validation.")
        self.app._start("Fitting confirmed control pairs…", operation, accept)

    def save_pairs(self):
        if not self.controls.pairs: self.app.status.set("No control pairs to save."); return
        path = filedialog.asksaveasfilename(parent=self.app.root, defaultextension=".json", filetypes=[("CataPack control pairs", "*.json")])
        if path:
            try:
                specs = {side: view.spec() for side, view in self.views.items()}
                specs["catalog_roles"]={side:ColumnRoles.from_catalog(getattr(self.app,side)).spatial_spec(getattr(self.app,side))
                                        for side in ("left","right")}
                specs["fit"] = {"degree": int(self.degree.get()), "refine": self.refine.get(), "tolerance": float(self.tolerance.get())}
                self.controls.save(path, self.app.left, self.app.right, views=specs, overwrite=True)
                self.app.status.set("Control pairs saved with source identities and view specifications.")
            except (OSError, ValueError) as exc: self.app.status.set(str(exc))

    def load_pairs(self):
        if self.app.left is None or self.app.right is None: self.app.status.set("Add catalogs first (File → Add catalogs…)."); return
        path = filedialog.askopenfilename(parent=self.app.root, filetypes=[("CataPack control pairs", "*.json")])
        if path:
            try:
                controls, specs = ControlPairs.load(path, self.app.left, self.app.right)
                if "catalog_roles" in specs:
                    for side in ("left","right"):
                        actual=ColumnRoles.from_catalog(getattr(self.app,side)).spatial_spec(getattr(self.app,side))
                        if specs["catalog_roles"].get(side)!=actual:
                            raise AlignmentError("Saved pairs use different spatial roles. Review Catalogs → Column roles before loading them.")
                if "fit" in specs:
                    options = specs["fit"]
                    if options["degree"] not in range(1, MAX_DEGREE+1) or not np.isfinite(options["tolerance"]) or options["tolerance"] <= 0:
                        raise AlignmentError("Invalid saved fit parameters.")
                current=self._read_views()
                for side in ("left", "right"):
                    if side not in specs: continue
                    saved=specs[side]; actual=current[side].spec()
                    saved_mode=normalize_mode(saved["mode"])
                    compatible=(saved_mode=="Columns" and actual["mode"]=="Columns" and
                                tuple(saved.get("columns") or ())==tuple(actual.get("columns") or ()) and
                                saved.get("unit","pixel")==actual["unit"])
                    compatible |= saved_mode in ("TAN","RA/Dec") and actual["mode"] in ("TAN","RA/Dec")
                    if not compatible:
                        raise AlignmentError("Saved pairs use different spatial roles. Review Catalogs → Column roles before loading them.")
                if "fit" in specs:
                    self.degree.set(str(options["degree"])); self.refine.set(bool(options["refine"])); self.tolerance.set(str(options["tolerance"]))
                self.controls, self.pending = controls, {"left": None, "right": None}
                self.display_mode.set("RA/Dec" if self.app.left.sky else "Columns")
                self.pair_source.set("Manual"); self.visible["pairs"].set(True)
                self._update_pairs(); self.render()
                self.pair_info.set(f"{len(controls.pairs)} control pairs loaded and checked against original source rows.")
            except (OSError, ValueError, KeyError) as exc: self.app.status.set(str(exc))

    def theme_changed(self):
        if "left" in self.clouds: self.clouds["left"].set_facecolor(self.app.colors["left"])
        if "right" in self.clouds: self.clouds["right"].set_edgecolor(self.app.colors["right"])
        self.pair_lines.set_color(self.app.colors["selected"])
        self.pair_dots.set_color(self.app.colors["selected"])
        self._refresh_visible()
        draw_theme(self.figure, self.canvas, self.app.colors, self.app.ui.text_factor)

    def close(self):
        self.navigation.close()
        if self.refresh_job:
            try: self.parent.after_cancel(self.refresh_job)
            except tk.TclError: pass


class ResidualWorkspace:
    PLOTS = ("Residual vectors", "Residual distribution", "Histograms", "Residuals across the field",
             "Distortion map (affine residuals)", "Degree study (held-out RMS)", "Match model (probabilistic)")
    GAIN_PLOTS = (PLOTS[0],)
    PAIR_PLOTS, STUDY_PLOTS = PLOTS[:4], PLOTS[4:]  # study plots describe a model, not individual pairs

    def __init__(self, app, parent):
        self.app, self.parent = app, parent
        self.source = tk.StringVar(value="Alignment")
        self.plot_kind = tk.StringVar(value=self.PLOTS[0])
        self.gain = tk.StringVar(value="50")
        self.aspect = tk.StringVar(value="auto")
        self.info = tk.StringVar(value="Run matching or alignment to inspect residuals.")
        controls = ttk.Frame(parent); controls.pack(fill="x", pady=(0, 6))
        ttk.Label(controls, text="Source").pack(side="left")
        source = ttk.Combobox(controls, textvariable=self.source, values=["Alignment", "Matching"], state="readonly", width=14)
        source.pack(side="left", padx=8); source.bind("<<ComboboxSelected>>", lambda _: self.render())
        hint(source, "Alignment shows the fitted-pair residuals. Matching shows residuals for the independently accepted search pairs: registered-plane differences after alignment, native-plane differences or original-sky offsets, depending on the chosen matching frame. Units follow the result.", app)
        ttk.Label(controls, text="Plot").pack(side="left", padx=(8, 0))
        plot = ttk.Combobox(controls, textvariable=self.plot_kind, values=self.PLOTS, state="readonly", width=34)
        plot.pack(side="left", padx=8); plot.bind("<<ComboboxSelected>>", lambda _: self.render())
        hint(plot, "Choose one diagnostic at full size: field vectors, residual scatter, histograms or residual magnitude across the field. Statistics use all finite accepted pairs. "
             "Distortion map and Degree study describe the alignment: the first shows, cell by cell, how the pairs depart from the best affine model (the distortion a higher degree absorbs); "
             "the second shows the held-out accuracy of each polynomial degree on the same pairs. "
             "Match model shows the fitted probabilistic model of a match against the candidates' distances.", app)
        app._button(controls, "Export plot...", self.export).pack(side="right")
        settings = ttk.Frame(parent); settings.pack(fill="x", pady=(0, 6))
        ttk.Label(settings, text="Arrows x").pack(side="left", padx=(0, 4))
        self.gain_entry = ttk.Entry(settings, textvariable=self.gain, width=7); self.gain_entry.pack(side="left")
        self.gain_entry.bind("<Return>", lambda _: self.render())
        hint(self.gain_entry, "Amplify vector lengths for visibility. Available for Residual vectors only (Distortion map scales its arrows to the cell size); numerical residuals and statistics are unchanged.", app)
        ttk.Label(settings, text="Aspect").pack(side="left", padx=(12, 4))
        aspect = ttk.Combobox(settings, textvariable=self.aspect, values=["auto", "equal"], state="readonly", width=7)
        aspect.pack(side="left"); aspect.bind("<<ComboboxSelected>>", lambda _: self.set_aspect())
        hint(aspect, "Aspect applies to the visible plot: auto fills it, equal gives one X and Y unit the same spacing. Auto is usually preferable for histograms and trends with unlike axis units.", app)
        app._button(settings, "Refresh", self.render).pack(side="left", padx=10)
        clear = app._button(settings, "Clear highlight", app.clear_pair_selection)
        clear.pack(side="left")
        hint(clear, "Clear the shared pair highlight without changing matches, fits, statistics or loaded catalogs.", app)
        self.info_label = ttk.Label(parent, textvariable=self.info)
        self.info_label.pack(anchor="w", pady=(0, 5))
        hint(self.info_label, "Statistics use all finite accepted pairs. Matching residuals are unfitted; alignment residuals are model minus reference. Arrow amplification changes only the drawing.", app)
        self.figure = Figure(figsize=(10, 6), dpi=100, layout="constrained")
        self.axes = np.array([self.figure.add_subplot(111)])
        self.canvas = FigureCanvasTkAgg(self.figure, master=parent)
        frame = ttk.Frame(parent); frame.pack(side="bottom", fill="x")
        ttk.Label(frame, text=GESTURES, style="Subtitle.TLabel", wraplength=1000).pack(anchor="w")
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.data, self.colorbar = None, None
        self._study_cache = None
        self.selection_artists, self.selection_points = [], []
        self.pair_rows = np.empty((0, 2), dtype=int)
        self.navigation = MouseNavigation(self.canvas, self.axes, enabled=lambda: not app.busy)
        self.render(empty=True)

    def _data(self):
        if self.source.get() in ("Alignment", "Allineamento"):
            if self.app.alignment is None or self.app.alignment_reference_xy is None:
                raise AlignmentError("Run automatic or manual alignment first.")
            pairs = self.app.alignment.pairs
            positions = self.app.alignment_reference_xy[pairs.reference_index.to_numpy()]
            delta = pairs[["residual_x", "residual_y"]].to_numpy(float)
            unit = self.app.alignment.model.unit
            return positions, delta, unit, "model(comparison) − reference"
        if self.app.result is None: raise AlignmentError("Run matching first.")
        pairs = self.app.result.matches
        positions,comparison,unit=self.match_coordinates()
        a,b=pairs.left_index.to_numpy(),pairs.right_index.to_numpy()
        description="registered comparison − reference" if self.app.result.config.get("context",{}).get("frame")=="aligned" else "comparison − reference, without fitting or epoch propagation"
        return positions[a],comparison[b]-positions[a],unit,description

    def match_coordinates(self):
        result=self.app.result
        if result.left_xy is not None:return result.left_xy,result.right_xy,result.distance_unit
        lv=make_view(result.left,"TAN");rv=make_view(result.right,"TAN",plane=lv.plane)
        return lv.fit,rv.fit,"arcsec"

    def render(self, *, empty=False):
        if self.app.busy: return
        if self.colorbar is not None:
            self.colorbar.remove(); self.colorbar = None
        clear_artists(self.selection_artists)
        self.selection_points = []
        ax = self.axes[0]; ax.set_axes_locator(None); ax.set_anchor("C"); ax.clear()
        kind = self.plot_kind.get()
        self.gain_entry.state(["!disabled"] if kind in self.GAIN_PLOTS else ["disabled"])
        if empty:
            self.data = None
            if not self.info.get().startswith("Unavailable:"):
                self.info.set("No residuals available.")
            ax.text(.5, .5, "Residuals are not available yet", transform=ax.transAxes, ha="center", fontsize=self.app.ui.pt(10))
            self.navigation.rebuild(); self.theme_changed(); return
        if kind in self.STUDY_PLOTS:
            self._render_study(kind); return
        try:
            positions, delta, unit, description = self._data()
            if kind not in self.PLOTS: raise ValueError("Select a residual plot.")
            gain = float(self.gain.get()) if kind == self.PLOTS[0] else 1.
            if not np.isfinite(gain) or gain <= 0: raise ValueError("Arrow scale must be positive.")
            valid = np.isfinite(positions).all(axis=1) & np.isfinite(delta).all(axis=1)
            positions, delta = positions[valid], delta[valid]
            if not len(delta) and not (self.source.get() in ("Matching","Sky match") and self.app.selected_pair is not None):
                raise AlignmentError("No finite accepted residuals to display.")
        except (ValueError, KeyError) as exc:
            self.app.status.set(str(exc)); self.info.set(f"Unavailable: {exc}")
            self.render(empty=True); return
        self.data = (positions, delta, unit)
        if self.source.get() in ("Alignment", "Allineamento"):
            pairs = self.app.alignment.pairs[["reference_index", "moving_index"]]
        else:
            pairs = self.app.result.matches[["left_index", "right_index"]]
        self.pair_rows = pairs.to_numpy(dtype=int)[valid]
        norm = np.linalg.norm(delta, axis=1)
        shown = np.linspace(0, len(delta)-1, min(50000, len(delta)), dtype=int)
        if not len(delta):
            ax.set_title(kind)
            labels = ((f"Reference X [{unit}]", f"Reference Y [{unit}]"),
                      (f"Delta X [{unit}]", f"Delta Y [{unit}]"),
                      (f"Residual [{unit}]", "Pairs"),
                      (f"Distance from accepted-pair centre [{unit}]", f"|delta| [{unit}]"))
            xlabel, ylabel = labels[self.PLOTS.index(kind)]
            ax.set_xlabel(xlabel); ax.set_ylabel(ylabel)
            ax.text(.5, .5, "No accepted pairs", transform=ax.transAxes, ha="center", color=self.app.colors["muted"])
            self.info.set("N=0 accepted · Candidate inspection only; no accepted-pair statistics.")
            self.set_aspect(); self.navigation.rebuild(); self.theme_changed(); self.reveal_selection()
            return
        if kind == self.PLOTS[0]:
            indices = np.linspace(0, len(delta)-1, min(2000, len(delta)), dtype=int)
            arrows = ax.quiver(*positions[indices].T, *(delta[indices]*gain).T, norm[indices],
                              angles="xy", scale_units="xy", scale=1, cmap="viridis", width=.003)
            self.colorbar = side_colorbar(self.figure, ax, arrows)
            self.colorbar.set_label(f"|delta| [{unit}]", fontsize=self.app.ui.pt(9))
            ax.set_title(f"Residual vectors x{gain:g} (cap 2,000)")
            ax.set_xlabel(f"Reference X [{unit}]"); ax.set_ylabel(f"Reference Y [{unit}]")
        elif kind == self.PLOTS[1]:
            ax.scatter(*delta[shown].T, s=7, alpha=.45, color=self.app.colors["left"], rasterized=True)
            ax.axhline(0, color=self.app.colors["muted"], lw=.7); ax.axvline(0, color=self.app.colors["muted"], lw=.7)
            ax.set_xlabel(f"Delta X [{unit}]"); ax.set_ylabel(f"Delta Y [{unit}]"); ax.set_title(kind)
        elif kind == self.PLOTS[2]:
            ax.hist(delta[:, 0], bins=50, histtype="step", color=self.app.colors["left"], label="Delta X")
            ax.hist(delta[:, 1], bins=50, histtype="step", color=self.app.colors["right"], label="Delta Y")
            ax.set_xlabel(f"Residual [{unit}]"); ax.set_ylabel("Pairs"); ax.set_title("Histograms - all pairs")
            ax.legend(facecolor=self.app.colors["panel"], edgecolor=self.app.colors["line"], labelcolor=self.app.colors["fg"])
        else:
            radius = np.linalg.norm(positions-np.median(positions, axis=0), axis=1)
            ax.scatter(radius[shown], norm[shown], s=7, alpha=.45, color=self.app.colors["right"], rasterized=True)
            ax.set_xlabel(f"Distance from sample centre [{unit}]"); ax.set_ylabel(f"|delta| [{unit}]"); ax.set_title(kind)
        rms = np.sqrt(np.mean(delta**2, axis=0)); mean = np.mean(delta, axis=0)
        self.info.set(f"N={len(delta):,} · RMS X/Y {display_number(rms[0], unit)} / {display_number(rms[1], unit)} {unit} · Mean X/Y {display_number(mean[0], unit)} / {display_number(mean[1], unit)} {unit}")
        self.info_label.tooltip.text = description+". Statistics use all finite accepted pairs; arrows alone are amplified."
        self.set_aspect()
        self.navigation.rebuild(); self.theme_changed(); self.reveal_selection()

    def _alignment_pairs_xy(self):
        """Paired comparison (model input) and reference positions of the current alignment."""
        if self.source.get() not in ("Alignment", "Allineamento"):
            raise AlignmentError("Distortion map and Degree study describe an alignment: choose Source → Alignment.")
        result = self.app.alignment
        if result is None or self.app.alignment_reference_xy is None:
            raise AlignmentError("Run automatic or manual alignment first.")
        if result.moving_xy is None:
            raise AlignmentError("This alignment does not carry its comparison positions; run it again.")
        mi, ri = result.pairs.moving_index.to_numpy(), result.pairs.reference_index.to_numpy()
        moving, reference = result.model.fitted_input(result.moving_xy)[mi], self.app.alignment_reference_xy[ri]
        good = np.isfinite(moving).all(axis=1) & np.isfinite(reference).all(axis=1)
        return moving[good], reference[good], result.model.unit

    def _degree_study(self, moving, reference, unit):
        """Degree-study rows: Auto-align's own, or computed once from this alignment's pairs."""
        result = self.app.alignment
        auto = result.diagnostics.get("auto_align")
        if auto:
            return auto["degree_study"], auto["degree"], "chosen by Auto-align"
        if self._study_cache is not None and self._study_cache[0] is result:
            return self._study_cache[1]
        try:
            top = int(self.app.fields["auto_max_degree"].get())
        except (KeyError, ValueError):
            top = DEFAULT_MAX_DEGREE
        everywhere = result.moving_xy[np.isfinite(result.moving_xy).all(axis=1)]
        study = select_degree(moving, reference, max_degree=min(max(top, 1), MAX_DEGREE), extent=everywhere, unit=unit)
        value = (study.rows, study.chosen, "suggested by spatial cross-validation")
        self._study_cache = (result, value)
        return value

    def _render_match_model(self):
        ax, colors = self.axes[0], self.app.colors
        result = self.app.result
        try:
            if self.source.get() not in ("Matching", "Sky match"):
                raise AlignmentError("Match model describes a probabilistic match: choose Source → Matching.")
            if result is None or getattr(result, "model", None) is None:
                raise AlignmentError("Run matching with the probabilistic policy (or Optimal parameters) first.")
        except AlignmentError as exc:
            self.app.status.set(str(exc)); self.info.set(f"Unavailable: {exc}")
            self.render(empty=True); return
        model, unit = result.model, result.distance_unit
        table = model.histogram(30)
        centers, width = (table.low+table.high)/2, (table.high-table.low).iloc[0]
        ax.bar(centers, table.observed, width=width*.95, color=colors["left"], alpha=.55, label="Candidates")
        ax.plot(centers, table.expected_true, color=colors["right"], linewidth=2, label="Fitted: same source")
        ax.plot(centers, table.expected_chance, color=colors["muted"], linewidth=2, linestyle="--", label="Fitted: chance neighbors")
        ax.plot(centers, table.expected_true+table.expected_chance, color=colors["selected"], linewidth=1.5, label="Fitted: total")
        accepted = result.candidates.loc[result.candidates.accepted, "normalized_distance"]
        if len(accepted):
            ax.axvline(float(accepted.max()), color=colors["fg"], linestyle=":", linewidth=1,
                       label="Largest accepted distance")
        ax.set_xlabel("Normalized distance (offset / σ of true pairs)"); ax.set_ylabel("Candidate pairs")
        s = model.summary()
        tails = "Gaussian" if s["tail_nu"] is None else f"Student-t ν = {s['tail_nu']:g}"
        ax.set_title(f"Match model: σ ≈ {display_number(model.sigma, unit)} {unit}, {tails}, prior {s['prior']:.0%}")
        ax.legend(facecolor=colors["panel"], edgecolor=colors["line"], labelcolor=colors["fg"])
        self.data = (np.zeros((0, 2)), np.zeros((0, 2)), unit)
        self.pair_rows = np.empty((0, 2), dtype=int)
        c = result.config
        self.info.set(f"{len(result.candidates):,} candidates · {int(result.candidates.accepted.sum()):,} accepted at "
                      f"{c['alpha']:.1%} false matches (≈{c['expected_false_matches']:.1f} expected false) · "
                      f"search radius {display_number(model.radius, unit)} {unit}")
        self.info_label.tooltip.text = ("Bars: normalized distances of all candidate pairs. Curves: the fitted model, true "
                                        "pairs concentrated at small distances and chance neighbors growing with the area. "
                                        "A good fit follows the bars; a large excess at intermediate distances suggests "
                                        "structure the model does not describe (e.g. blends or proper motions).")
        self.set_aspect()
        self.navigation.rebuild(); self.theme_changed()

    def _render_study(self, kind):
        ax, colors = self.axes[0], self.app.colors
        if kind == self.PLOTS[6]:
            self._render_match_model(); return
        try:
            moving, reference, unit = self._alignment_pairs_xy()
            if kind == self.PLOTS[4]:
                dmap = distortion_map(moving, reference, unit=unit)
            else:
                rows, chosen, origin = self._degree_study(moving, reference, unit)
        except (ValueError, KeyError, AlignmentError) as exc:
            self.app.status.set(str(exc)); self.info.set(f"Unavailable: {exc}")
            self.render(empty=True); return
        self.data = (reference, np.zeros_like(reference), unit)
        self.pair_rows = np.empty((0, 2), dtype=int)
        model = self.app.alignment.model
        fitted_rms = float(np.sqrt(np.mean(self.app.alignment.pairs.distance.to_numpy(float)**2)))
        if kind == self.PLOTS[4]:
            ax.scatter(*reference.T, s=2, alpha=.15, color=colors["muted"], rasterized=True)
            if len(dmap.vectors):
                size = np.linalg.norm(dmap.vectors, axis=1)
                # The longest arrow spans most of a cell, whatever the distortion amplitude.
                cell = float(np.min(np.ptp(reference, axis=0)))/dmap.cells
                gain = .9*cell/size.max() if size.max() > 0 else 1.
                arrows = ax.quiver(*dmap.centers.T, *(dmap.vectors*gain).T, size, angles="xy", scale_units="xy",
                                   scale=1, cmap="viridis", width=.004)
                self.colorbar = side_colorbar(self.figure, ax, arrows)
                self.colorbar.set_label(f"|mean departure| [{unit}]", fontsize=self.app.ui.pt(9))
                largest = (f"largest cell mean {display_number(size.max(), unit)} {unit} "
                           f"({dmap.significance:.1f}× its standard error)")
            else:
                ax.text(.5, .5, "Too few pairs per cell", transform=ax.transAxes, ha="center", color=colors["muted"])
                largest, gain = "no cell has enough pairs", 1.
            magnified = f"{gain:,.0f}" if gain >= 100 else f"{gain:.3g}"
            ax.set_title(f"Departure from an affine model x{magnified} · cell means ({dmap.cells}×{dmap.cells} grid, ≥5 pairs)")
            ax.set_xlabel(f"Reference X [{unit}]"); ax.set_ylabel(f"Reference Y [{unit}]")
            self.info.set(f"N={len(moving):,} pairs · affine RMS {display_number(dmap.affine_rms, unit)} {unit} · "
                          f"current degree-{model.degree} RMS {display_number(fitted_rms, unit)} {unit} · {largest}")
            self.info_label.tooltip.text = ("Arrows are cell means of affine(comparison) − reference. A coherent pattern well above "
                                            "its standard error is a smooth distortion (or a differential proper motion) that a "
                                            "higher degree absorbs; arrows like noise mean the affine model already describes the field.")
        else:
            usable = [r for r in rows if r.get("eligible") and "heldout_rms" in r]
            degrees = [r["degree"] for r in usable]
            ax.errorbar(degrees, [r["heldout_rms"] for r in usable], yerr=[r["heldout_se"] for r in usable],
                        marker="o", capsize=3, color=colors["left"], label="Held-out RMS (spatial folds)")
            ax.plot(degrees, [r["train_rms"] for r in usable], marker=".", linestyle="--", color=colors["right"],
                    label="Training RMS (all pairs)")
            ax.axvline(chosen, color=colors["selected"], linestyle=":", linewidth=2, label=f"Suggested degree {chosen}")
            if model.degree != chosen:
                ax.axvline(model.degree, color=colors["muted"], linestyle="-.", label=f"Current model degree {model.degree}")
            values = [r["heldout_rms"] for r in usable]+[r["train_rms"] for r in usable]
            if values and min(values) > 0 and max(values)/min(values) > 20:
                ax.set_yscale("log")
            ax.set_xticks(range(1, max(r["degree"] for r in rows)+1))
            ax.set_xlabel("Polynomial degree"); ax.set_ylabel(f"RMS [{unit}]")
            ax.set_title("Degree study: accuracy on pairs left out of the fit")
            ax.legend(facecolor=colors["panel"], edgecolor=colors["line"], labelcolor=colors["fg"])
            best = next(r for r in usable if r["degree"] == chosen)
            skipped = [r["degree"] for r in rows if not r.get("eligible")]
            self.info.set(f"N={len(moving):,} pairs · degree {chosen} {origin}: held-out RMS "
                          f"{display_number(best['heldout_rms'], unit)} {unit} · current model degree {model.degree}"
                          + (f" · degrees {min(skipped)}–{max(skipped)} skipped: too few pairs per term" if skipped else "")
                          + (f" · departs from affine by up to {display_number(best['departure_max'], unit)} {unit} over the catalog"
                             if chosen > 1 else ""))
            self.info_label.tooltip.text = ("Held-out RMS: each degree is fitted on three quarters of the pairs (spatial folds) "
                                            "and tested on the rest. The suggestion is the lowest degree not significantly worse than the best "
                                            "when compared star by star (paired). Training RMS always decreases with degree and does not measure accuracy.")
        self.set_aspect()
        self.navigation.rebuild(); self.theme_changed()

    def set_aspect(self):
        if self.aspect.get() not in ("auto", "equal"):
            self.app.status.set("Aspect must be auto or equal."); return
        self.axes[0].set_aspect(self.aspect.get(), adjustable="box")
        self.axes[0].set_anchor("C")
        self.canvas.draw_idle()

    def draw_selection(self):
        clear_artists(self.selection_artists)
        self.selection_points = []
        pair = self.app.selected_pair
        if pair is None or self.data is None or self.plot_kind.get() in self.STUDY_PLOTS:
            return
        ax, colors = self.axes[0], self.app.colors
        limits = (ax.get_xlim(), ax.get_ylim())
        positions, deltas, unit = self.data
        selected = np.flatnonzero((self.pair_rows == [pair.reference, pair.comparison]).all(axis=1))
        caption = pair_caption(self.app)
        if len(selected):
            position, delta = positions[selected[0]], deltas[selected[0]]
        elif self.source.get() in ("Matching","Sky match") and self.app.result is not None:
            left,right,_=self.match_coordinates()
            position=left[pair.reference];delta=right[pair.comparison]-position
            label="Matching" if self.app.result.distance_column=="distance" else "Sky match"
            caption += f"\nExcluded from {label} statistics"
        else:
            self.selection_artists.append(selection_box(ax, caption+"\nPair absent from this alignment", colors, self.app.ui.text_factor))
            return
        if not np.isfinite([position, delta]).all():
            self.selection_artists.append(selection_box(ax, caption+"\nResidual unavailable", colors, self.app.ui.text_factor))
            return
        caption += f"\n{self.source.get()} delta X/Y: {display_number(delta[0], unit)} / {display_number(delta[1], unit)} {unit}"
        color = colors["selected"]
        kind = self.plot_kind.get()
        if kind == self.PLOTS[0]:
            endpoint = position + delta*float(self.gain.get())
            self.selection_points = [position, endpoint]
            self.selection_artists.extend(ax.plot(*np.array([position, endpoint]).T, color=color, linewidth=2, zorder=12))
            self.selection_artists.append(ax.scatter(*position, s=180, facecolors="none", edgecolors=color, linewidths=2, zorder=13))
        elif kind == self.PLOTS[1]:
            self.selection_points = [delta]
            self.selection_artists.append(ax.scatter(*delta, s=180, facecolors="none", edgecolors=color, linewidths=2, zorder=13))
        elif kind == self.PLOTS[2]:
            self.selection_artists.extend([ax.axvline(delta[0], color=color, linewidth=2),
                                           ax.axvline(delta[1], color=color, linewidth=2, linestyle="--")])
            mid_y = np.mean(limits[1])
            self.selection_points = [[delta[0], mid_y], [delta[1], mid_y]]
        else:
            if not len(positions):
                caption += "\nRadial centre unavailable: no accepted pairs"
                self.selection_artists.append(selection_box(ax, caption, colors, self.app.ui.text_factor))
                return
            radius = np.linalg.norm(position-np.median(positions, axis=0))
            point = [radius, np.linalg.norm(delta)]
            self.selection_points = [point]
            self.selection_artists.append(ax.scatter(*point, s=180, facecolors="none", edgecolors=color, linewidths=2, zorder=13))
        self.selection_artists.append(selection_box(ax, caption, colors, self.app.ui.text_factor))
        ax.set_xlim(limits[0]); ax.set_ylim(limits[1])

    def reveal_selection(self):
        if len(self.selection_points):
            if self.data is not None and not len(self.data[0]):
                points = np.asarray(self.selection_points)
                center = (points.min(axis=0)+points.max(axis=0))/2
                half = np.maximum(np.ptp(points, axis=0)*.6, .01)
                self.axes[0].set_xlim(center[0]-half[0], center[0]+half[0])
                if self.plot_kind.get() != self.PLOTS[2]:
                    self.axes[0].set_ylim(center[1]-half[1], center[1]+half[1])
            else:
                reveal_points(self.axes[0], self.selection_points)
            self.canvas.draw_idle()

    def close(self):
        self.navigation.close()

    def theme_changed(self):
        self.draw_selection()
        draw_theme(self.figure, self.canvas, self.app.colors, self.app.ui.text_factor)

    def export(self):
        if self.data is None: self.app.status.set("Generate residual plots first."); return
        path = filedialog.asksaveasfilename(parent=self.app.root, defaultextension=".png", filetypes=[("PNG", "*.png"), ("PDF", "*.pdf"), ("SVG", "*.svg")])
        if path:
            self.figure.savefig(path, dpi=180, facecolor=self.figure.get_facecolor())
            self.app.status.set(f"Plot saved: {Path(path).name}")
