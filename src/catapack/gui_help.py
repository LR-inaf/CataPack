"""Small themed, delayed hover hints. No global mouse or keyboard bindings."""
import tkinter as tk
from tkinter import ttk


class ToolTip:
    def __init__(self, widget, text, *, colors=None, delay=550):
        self.widget, self.text, self.delay = widget, text, delay
        self.colors = colors or (lambda: {"panel": "#162237", "fg": "#e4edf8", "line": "#33465d"})
        self.job = self.window = None
        self.bindings = [(event, widget.bind(event, callback, add="+")) for event, callback in (
            ("<Enter>", self.schedule), ("<Leave>", self.hide), ("<ButtonPress>", self.hide),
            ("<Destroy>", self.hide), ("<FocusOut>", self.hide), ("<Motion>", self.ensure_scheduled))]

    def ensure_scheduled(self,_=None):
        # Returning from a combobox popdown does not always emit another Enter.
        if self.window is not None and callable(self.text) and self.text()!=getattr(self,"rendered_text",None):
            self.hide()
        if self.job is None and self.window is None:self.schedule()

    def schedule(self, _=None):
        self.hide()
        self.job = self.widget.after(self.delay, self._show_hover)

    def _show_hover(self):
        self.job = None
        # Ancestors also receive Enter events. Only the control actually under
        # the pointer should explain itself, not its notebook or enclosing box.
        try:
            target = self.widget.winfo_containing(self.widget.winfo_pointerx(), self.widget.winfo_pointery())
        except tk.TclError:
            return
        if target == self.widget:
            self.show()

    def show(self):
        self.job = None
        if not self.widget.winfo_exists() or not self.widget.winfo_viewable():
            return
        colors = self.colors()
        owner = self.widget.winfo_toplevel()
        previous = getattr(owner, "_active_tooltip", None)
        if previous is not None:
            previous.hide()
        owner._active_tooltip = self
        self.window = tk.Toplevel(self.widget)
        self.window.withdraw()
        self.window.wm_overrideredirect(True)
        self.window.transient(self.widget.winfo_toplevel())
        self.window.attributes("-topmost", True)
        content=self.text() if callable(self.text) else self.text
        self.rendered_text=content
        if isinstance(self.widget,ttk.Combobox):
            content += f"\n\nCurrent selection: {self.widget.get() or '(none)'}."
        label = tk.Label(self.window, text=content, justify="left", wraplength=470,
                         background=colors["panel"], foreground=colors["fg"], relief="solid", borderwidth=1,
                         padx=10, pady=7, font="TkTooltipFont")
        label.pack()
        self.window.update_idletasks()
        # Clamp to the monitor under the pointer, not to the primary screen:
        # secondary monitors may have negative or offset virtual coordinates.
        from .gui_scaling import place_popup
        x, y = place_popup(self.widget, self.window, self.widget.winfo_pointerx(), self.widget.winfo_pointery())
        self.window.geometry(f"+{x}+{y}")
        self.window.deiconify()

    def hide(self, _=None):
        if self.job is not None:
            try: self.widget.after_cancel(self.job)
            except tk.TclError: pass
            self.job = None
        if self.window is not None:
            try: self.window.destroy()
            except tk.TclError: pass
            self.window = None


FIELD_HELP = {
    "path": "Input catalog file. CSV, TSV, FITS, Parquet, HDF5 and explicitly described text catalogs are supported.",
    "id": "Optional column identifying each source, for example source_id or a star number. Leave blank if the catalog has no identifier: CataPack creates a local zero-based row index automatically. IDs are preserved as text, including long numbers and leading zeros. Repeated IDs remain distinct rows; they are not automatically merged or used as evidence that stars match between catalogs.",
    "ra": "Right ascension column, in ICRS degrees (0 to 360). Do not put detector X here. Leave both sky fields blank for a pixel-only catalog.",
    "dec": "Declination column, in ICRS degrees (-90 to +90). Do not put detector Y here. Leave both sky fields blank for a pixel-only catalog.",
    "profile": "Choose hugs for the supplied HUGS text layout and its documented missing-value rules. auto uses the file format.",
    "selector": "Which table inside the file should be loaded?\n\nCSV, TSV, text and Parquet: leave this blank.\nFITS: a file can contain several extensions called HDUs (Header/Data Units), holding images or tables. Enter a TABLE extension name (e.g. CATALOG) or its zero-based index (e.g. 1 for the first extension). Leave blank only if the file has exactly one table; an image HDU cannot be imported as a catalog.\nHDF5: enter the internal path of the table dataset or column group, e.g. /stars. External HDF5 files require this path; CataPack's own HDF5 exports select their catalog automatically. This is an internal path, not another filename.",
    "epoch": "Epoch of the positions, e.g. J2015.0. This is metadata: positions are not propagated and new proper motions are not measured.",
    "radius": "Maximum match separation in the unit displayed beside Radius. Original-sky matching uses great-circle arcseconds. Registered TAN uses planar arcseconds, and pixel registration uses reference-plane pixels. Auto uses the current registration when available. Matching queries every candidate within this radius; the policy resolves ambiguities globally. Radius is a new search threshold, separate from the alignment tolerance.",
    "policy": "unique accepts isolated one-to-one candidates; greedy takes nearest pairs without reusing rows; all retains every candidate.",
    "initial_tolerance": "Distance used only while searching for the first, rough solution: each candidate solution is scored by how many stars land within it. Make it generous, larger than the Fit tolerance, so that an imprecise starting geometry still succeeds. Blank uses the Fit tolerance. Auto-align starts from this value and widens it if needed. When both catalogs use RA/Dec, the first pairs come from the Matching radius instead, and this distance only discards first pairs that do not agree with the solution. Same units as the Fit tolerance.",
    "tolerance": "Final pairing distance. Once a first solution is found, each comparison star is paired with the nearest reference star within this distance, and only these pairs are fitted and reported. Use a few times the expected position error; Auto-align sets it to 5× the measured residual scatter. Units: arcseconds on the TAN plane, degrees for native RA/Dec, pixels for detector coordinates.",
    "degree": "Polynomial degree, 1 (affine) to 9. Higher degrees describe stronger instrument distortion but need many well-distributed stars (about ten per term: degree d has (d+1)(d+2)/2 terms), are only constrained inside the area covered by the fitted pairs (stars outside it are reported as extrapolated) and can absorb real spatial signals such as differential proper motions between epochs. Prefer the lowest degree that does not leave a systematic pattern in the residuals.",
    "sample": "Maximum stars used to initialize triangle matching. The final fit can use more sources; this does not discard input rows.",
    "priority": "Ranking for triangle initialization only; declared sky inputs use sky seeds instead. Lower values rank first, including unmasked zeros or other sentinels. Blank uses the Magnitude column, so the brightest stars of both catalogs are compared; this is strongly recommended when the fields differ in size or depth. Choose another column only if it ranks stars more meaningfully.",
    "mag": "Magnitude column. Only average measurements in a comparable band and photometric system. Use a difference for a color.",
    "error": "Uncertainty column in the same units as the measurement. Missing, zero and negative errors are excluded from weighted means.",
    "space": "magnitude averages magnitudes directly; flux converts to relative flux, averages, then converts back. No band calibration is inferred.",
    "sigma": "Symmetric rejection threshold. Blank disables clipping. Rejected measurements and counts are recorded in the output.",
    "min_count": "Minimum number of usable measurements AFTER clipping. Results below this threshold are missing, rather than presented as valid means.",
    "x": "Horizontal coordinate column used by the fit in a native detector/planar system. Its meaning is independent of the shared display space.",
    "y": "Vertical coordinate column used by the fit in a native detector/planar system. Use the same physical unit as the horizontal coordinate.",
}

FIELD_HELP.update({
    "priority_exclude": "Optional comma-separated values to ignore in this catalog's sampling ranking (the priority column, or the magnitude when priority is blank), for example 0 or 99.999. When left blank, Apply column roles pre-fills exact values such as 0 or 99.999 that are repeated in many rows (typical missing-value markers) and reports it; edit them, or type none to keep every value. These exact values become unavailable only to the triangle initialization sample. Original magnitudes, input rows, photometry and full-catalog refinement are unchanged. Zero can be a valid magnitude or rank in other data: nothing is excluded by default. Leave this blank unless the catalog documents missing-value sentinels. This setting is not used by spherical sky-seed matching.",
    "spatial": "Choose the coordinates used by automatic AND manual alignment. Sky uses the assigned ICRS RA/Dec, projected on a common TAN plane in arcseconds. XY uses the assigned native X/Y columns and their declared plane unit. None leaves spatial analysis unconfigured. You may declare both sky and native columns, then choose the alignment reference here once. The plot's display-plane selector never changes this choice.",
    "unit": "Physical unit of the native X/Y plane, usually pixel. Both native coordinates must use this unit. This is a declaration, not a conversion or an inferred pixel scale. Sky alignment instead uses TAN arcseconds automatically.",
    "ra_unit": "Unit in which the selected RA values are stored: deg means degrees; hourangle means hours (1 hour = 15 degrees); rad means radians; arcsec means arcseconds. This declaration is used to convert to ICRS degrees internally. It does not change the original column.",
    "dec_unit": "Unit in which the selected declination values are stored, normally deg. rad and arcsec are also angular units. After conversion valid declinations range from -90 to +90 degrees. No precession, frame conversion or proper-motion propagation is implied.",
    "strategy": "Choose how unknown correspondences are initialized. triangles compares well-conditioned triangles from a bounded stellar sample. local uses nearby-star triangles and affine RANSAC consensus, often reducing initialization work. auto tries local first and falls back to complete triangles when that initialization fails. All methods need sufficient overlap and a geometry initially close to a similarity. When BOTH selected spatial references are Sky, unique spherical matches initialize the fit instead; the Matching radius controls those seeds. Inspect residuals and field coverage after fitting.",
    "rejection": "Choose how candidate correspondences are checked. clip fits and iteratively removes large radial residuals using a robust median/MAD threshold. ransac first searches for an affine consensus among candidate pairs, discarding inconsistent pairs before the requested polynomial fit; the final polynomial fit still clips residuals. RANSAC uses the Fit tolerance as its inlier threshold and a reproducible seed. It does not discover star identities by itself and may reject strongly distorted fields. Confirmed manual control pairs follow their separate fixed-control workflow.",
    "policy": "Choose the assignment policy after searching all neighbors within the radius in the selected sky or common plane. unique accepts a pair only if BOTH sources have exactly one candidate; crowded or ambiguous cases remain unmatched. greedy sorts by increasing separation and accepts pairs without reusing a source; it is deterministic but not a globally optimal assignment. all accepts every candidate, including many-to-many relations; resolve these before one-object-per-row combination. probabilistic fits a model of true and chance neighbors to these two catalogs and gives every candidate a probability of being the same source; pairs are assigned one to one and accepted so that the expected fraction of false matches stays below False matches. The radius is then only the initial search radius. Changing the policy does not fit a transformation or correct epochs.",
    "pos_err_form": "Optional positional uncertainties of this catalog, in any convention: axis = per-axis standard deviations σx, σy and optionally their correlation (columns 1–3); circular = one σ for both axes; radial_rms = radial RMS (σ = value/√2); confidence = radius containing Confidence % of the positions; ellipse = 1σ semi-major and semi-minor axes and position angle in degrees from north through east. Used only by the probabilistic matching policy, which recalibrates them; leave blank if the catalog has none.",
    "pos_err_a": "First column of the positional uncertainty: σx (axis), σ (circular), radial RMS, confidence radius or semi-major axis (ellipse).",
    "pos_err_b": "Second column: σy (axis) or semi-minor axis (ellipse). Leave blank for one-column forms.",
    "pos_err_c": "Third column: correlation coefficient (axis, optional) or position angle in degrees (ellipse).",
    "pos_err_unit": "Unit of the positional uncertainties, e.g. mas, arcsec, deg or pixel. Angular values convert to any angular matching plane; other units must equal the plane in which they are used (e.g. pixel errors for a pixel comparison, propagated through the alignment).",
    "pos_err_percent": "Confidence form only: the percentage of positions inside the declared radius, e.g. 95.",
    "pos_err_ra": "How the first per-axis column describes RA: cos_dec = σ(α cos δ), already an angle on the sky; angle = σ(α) in the declared angular unit (multiplied by cos δ); time_seconds = σ(α) in seconds of time (× 15 cos δ).",
    "false_rate": "Probabilistic policy only: the largest acceptable expected fraction of false matches among the accepted pairs, in percent (default 1). Lower values accept fewer, more certain pairs. The expected number of false matches is reported with the result.",
    "profile": "A profile is a preset for READING the file, not a coordinate system or a stellar classification.\n\nauto: the recommended starting point for ordinary catalogs. Detect the supported file format and, for text, its separator and header. Use Import setup / preview if detection needs adjusting.\nhugs: only for the supported HUGS text layout (such as hugs_cat.txt). Applies its fixed column names and missing-value rules; do not select it for arbitrary HST catalogs.\n\nAfter loading, assign ID, sky/pixel and photometry columns in Column roles. Changing the profile alone does not reload a catalog.",
    "space": "magnitude averages the supplied magnitudes directly. flux converts magnitudes to relative flux, averages there, then converts the result back to a magnitude. These are different estimators, especially for variable sources or large errors. Inputs must refer to a comparable band and photometric system; neither option infers zero points or calibrates different filters.",
    "mag": "Choose the primary magnitude measurement for this catalog. Combination uses it, with its Uncertainty and Band / system label: @label selects it in every catalog and Add band averages averages it by band. Average only comparable measurements; use a difference for a colour.",
})

COMMON_HELP = {
    "Load catalogs": "Read both input files with the declared ID, coordinate and table settings. Previous matching/alignment results are cleared.",
    "Find matches": "Search for associations in the selected common coordinate frame using the shown radius unit and ambiguity policy. Auto uses the registered plane after alignment, including pixel-only catalogs; Original sky compares the supplied celestial positions. Native plane requires that X/Y already share a coordinate system. This performs a new search and assignment, not simply a copy of the fit pairs, and does not refit or propagate epochs.",
    "Align catalogs": "Use unique sky seeds for declared celestial columns, or geometric triangles for native columns, then refine the transformation. Check residuals and field coverage; convergence alone does not validate the astrometry.",
    "Use reference sky coordinates on the TAN plane (arcsec)": "Fit on a tangent plane in arcseconds rather than directly in RA/Dec degrees. Comparison X/Y can still be pixels.",
    "Object filter (e.g. IN2 or a.mag < 20)": "Select objects using input columns or catalog presence. IN2 means present in at least two catalogs; 1 && 2 means present in catalogs 1 and 2.",
    "Working memory MiB*": "Working memory for the blocks of every step, in MiB; blank for automatic (one eighth of the RAM, at least 256 MiB). The same value as View → Working memory and Large catalogs. Input catalogs, association indices and collected output occupy additional memory.",
    "Objects/block": "Objects per computation block; blank to derive them from the working memory. A number typed here takes precedence. This changes execution size, not which objects belong to the result.",
    "Output column name": "Name of the new result column. Adding the same name updates its definition; original catalog columns are not changed.",
    "Operation": "Choose extraction, a fallback list, statistics, a color, or an expression in the supported CataComb syntax.",
    "Expression or column list (comma separated)": "Use alias.column, e.g. a.mag,b.mag. Plain lists take the first valid value; AVE/WAVE combine measurements. C2_1 means physical column 2 of catalog 1.",
    "Errors for weighted mean / photometry (optional)": "Provide uncertainty references in the same order and units as the measurements. Missing or nonpositive errors cannot receive a valid inverse-variance weight.",
    "Band": "Physical photometric band of all measurements being averaged, for example F606W. A declaration does not calibrate different bands.",
    "System": "Common photometric calibration system, for example Vega or AB. Convert incompatible systems before combining.",
    "Average in": FIELD_HELP["space"],
    "Clipping σ (blank: none)": FIELD_HELP["sigma"],
    "Min. measurements": FIELD_HELP["min_count"],
    "Preview": "Examine only the first 500 associated objects; the table shows up to 150 rows. A preview is not exported as a full result.",
    "Calculate all": "Evaluate the recipe for all associated objects and collect the result in memory. Use Export blocks for progressive output.",
    "Save recipe…": "Save column definitions, row associations, input read settings and content fingerprints for reproducible reuse.",
    "Open recipe…": "Read a saved recipe and verify its source contents, schema and row order before restoring the associations.",
    "Use current catalogs": "Leave the loaded recipe binding and build associations from the currently loaded reference/comparison catalogs.",
    "Add catalog…": "Add another input to the combination, linking it to reference a. Existing ambiguous links must be resolved first.",
    "Export blocks…": "Calculate and write Parquet parts into a new directory without collecting all output. Input catalogs and associations still reside in RAM.",
    "Cancel": "Request cancellation of the current background operation. Cancellation is checked at safe points.",
    "Alias (e.g. c)": "Short unique catalog name used in expressions such as c.mag. Start with a letter; use only letters, digits and underscores.",
    "ID column": FIELD_HELP["id"],
    "RA, Dec in ICRS degrees (blank for ID join)": "Enter the two sky column names separated by a comma. These must be celestial angles, not detector X/Y.",
    "hugs profile or blank": FIELD_HELP["profile"],
    "FITS HDU / HDF5 dataset (optional)": FIELD_HELP["selector"],
}

COMMON_HELP.update({
    "Column roles": "These are the applied spatial and photometric roles shared across the suite. Edit them in Catalogs → Column roles after importing. Changes take effect with Apply column roles and clear stale matches, alignments, manual pairs and photometry. Changing a plot projection does not edit these roles.",
    "Edit column roles in Catalogs": "Go to the single column-role editor inside Catalogs. Assign IDs, celestial/native coordinates and photometry there; other tabs reuse the applied choices. This button does not open another independent configuration.",
    "Apply column roles": "Validate and apply the ID, sky/native coordinate and photometric assignments for all loaded catalogs together. Existing results and manual controls are cleared because they may refer to different columns. This changes the in-memory interpretation; it neither overwrites nor edits your input files. Export a catalog to preserve its metadata on disk.",
    "Load catalogs": "Read the two files using the import layout and table selector. IDs, RA/Dec and photometric columns are not prerequisites. After loading, the Column roles panel becomes available with selectors populated from the actual columns. Loading replaces the current catalogs and clears previous analysis results.",
    "Save model…": "Save the current geometric transformation as a CataPack JSON model: polynomial degree, normalization, coefficients, output unit and TAN tangent point when present. It can transform further positions in the same coordinate system. This file does not contain the full input catalogs or pair table, and is not a standard FITS WCS. Export transformed coordinates for source-by-source results, or Solve / export WCS for TAN/SIP calibration.",
    "Save pairs…": "Save confirmed manual control pairs as JSON, including exact source identity/original rows, current spatial-reference specifications and manual-fit settings. This preserves which stars you recognized; it does not save a fitted transformation or full catalog. Reopening checks source identity and coordinate roles before applying the controls.",
    "Load…": "Load a JSON file of confirmed manual pairs. Source identities and original rows are checked. Spatial roles must agree with the current Catalogs configuration; loading does not silently replace that configuration. Saved manual-fit settings are restored when compatible.",
    "Export reference…": "Write all rows and columns of the currently loaded reference catalog, including applied identity/coordinate metadata. The format is chosen in the save dialog (CSV, TSV, FITS, Parquet or HDF5). CSV/TSV also creates a CataPack metadata sidecar; keep it with the data file. This exports the reference, not the match result or alignment model.",
    "Export comparison…": "Write the original loaded comparison catalog with all its rows, columns and current role metadata. To save aligned positions use Export transformed coordinates instead. CSV/TSV produces a metadata sidecar that must accompany the table; binary exports embed the metadata.",
    "Export transformed coordinates…": "Write the complete transformed comparison catalog: original columns plus x_aligned/y_aligned and, for a celestial reference, derived ra_aligned/dec_aligned. Includes transformation metadata and source-row identity. This is a data-table export, separate from the reusable JSON model and the standard WCS solution.",
    "Export results…": "Save the complete current matching result: candidates.csv (including rejected/ambiguous candidates), matches.csv, unmatched_left.csv, unmatched_right.csv and manifest.json with coordinate frame, units, parameters and provenance. Sky results use separation_arcsec; planar results use distance/residuals in the declared plane unit and include searched coordinates. These contain all rows, including those filtered out of the table. Existing result files are protected.",
    "Export result…": "Save the full calculated Combination output catalog, including requested output columns, object identity/provenance and diagnostic columns. A table preview is not a complete result; run Calculate all first. Save recipe separately to preserve the computation and its input associations.",
    "Export plot…": "Save the currently displayed plot as PNG, PDF or SVG. This stores the visual appearance, axes and visible layers/highlights at the current view; it is not a numeric catalog, pair table or scientific model. Plotting caps may limit the stars drawn, even though table exports retain all results.",
    "Export plot...": "Save the current residual diagnostic as PNG, PDF or SVG, including its current axes, selected pair and annotation. Arrows may be visually amplified; statistics and underlying values are not. Use data exports for numerical analysis rather than extracting numbers from the image.",
    "Solve / export WCS…": "Calibrate the native X/Y columns assigned in Catalogs against the reference ICRS positions. The dialog requires pixel origin 0 or 1 and offers TAN or explicit SIP distortion degree plus an optional held-out validation threshold. Saves a new folder containing standalone wcs.fits, pair table, validation/provenance report and calibrated catalog. It does not modify an astronomical image.",
    "Solve and export": "Run WCS calibration with the declared pixel convention and selected distortion degree. Reserve spatially distributed stars for validation, then save wcs.fits, pairs.csv, report.json and calibrated.parquet in a new folder. Review the holdout p95 and extrapolation flags; a fitted WCS does not establish independent absolute astrometric accuracy.",
    "Save recipe…": "Save a reproducible Combination JSON recipe: output definitions, filters, statistics settings, positional associations, original input-read options, post-import ID/sky roles and source fingerprints. Reopening verifies the inputs before restoring links. The file references source catalogs and does not bundle them; keep those files available and unchanged.",
    "Browse…": "Choose an input catalog file. Browsing changes the path only; use Load catalogs or Preview file to inspect/read it. The input file is not modified.",
    "Import setup / preview...": "Inspect a bounded text sample and its detected separator/header before loading the entire catalog. Override the layout if needed, type the column names when the file has none or its names line does not match the data, and review renamed duplicate labels. This configures how the file is read; scientific ID/spatial/photometric roles are assigned after loading.",
    "Clear highlight": "Clear the inspected-match highlight and its information box from the plots. Accepted matches, manual control pairs, models and computed statistics are unchanged.",
    "Align from pairs": "Fit using the confirmed manual control pairs and the same spatial roles assigned in Catalogs. Degree 1 requires at least three non-collinear controls. Optional refinement can add other stars while retaining confirmed controls. With few controls, small fit residuals are not independent validation.",
    "Large catalogs / disk workflow…": "Open the separate workflow that previews source schemas, assigns column roles after preview and processes catalogs using disk caches and bounded numeric buffers. Full catalogs are not loaded into the main GUI tables. Output goes to a new folder; a selected-pair viewer inspects a bounded sample.",
    "Use settings": "Keep the chosen import layout for this file path. This stores the import configuration in the current session; it does not write a new catalog or load the complete table. Use Load catalogs next.",
    "Update preview": "Read another bounded preview using the current separator/header settings. This does not load the full file, modify the source or apply scientific column roles.",
    "Preview file": "Read at most 150 records from this input and inspect the columns actually available. This enables the ID and spatial column selectors for the disk workflow without loading the full catalog. Preview is not a saved scientific result.",
    "Run to new folder…": "Process the source catalogs using the assigned columns and selected disk operation. Sky match saves caches plus a SQLite candidate/assignment dataset; pixel registration saves caches, a model and pair dataset. Choose a new directory. It does not overwrite your inputs or automatically create a standard FITS WCS.",
    "Pixel origin (required)": "Declare the convention of the native detector positions: 0 for zero-based pixel centers, 1 for FITS/Fortran pixel centers. Choosing the wrong convention shifts the exported WCS by one pixel. This cannot be inferred reliably from the column names or their minimum values.",
    "SIP degree": "None fits a TAN WCS without polynomial distortion. Degrees 2, 3, 4 or 5 explicitly add SIP distortion terms of increasing complexity and require more well-distributed calibration stars. High degree can overfit or extrapolate badly; use held-out validation rather than the training residual alone.",
    "Validation p95 limit [arcsec; optional]": "Optional acceptance threshold in arcseconds for the 95th percentile of held-out star separations. Blank leaves acceptance undecided while retaining validation metrics. A failed threshold still saves a diagnostic solution; it does not certify or silently discard it.",
    "Remove": "Remove the selected confirmed manual pair from the control list (or the last pair if no row is selected). This does not remove stars from either catalog or change automatic matches. Refit if you want a new manual model from the revised control list.",
    "Clear": "Remove all confirmed manual controls and pending picks. Input catalogs, automatic matches and saved files are not deleted. The last calculated model remains available until a new calculation or column-role change replaces/clears it.",
    "Refresh": "Recompute the displayed residual diagnostic from the current match/alignment result and plot settings. This redraws an existing result; it does not rerun matching, refit the model or change the accepted pair list.",
    "Add / update column": "Add the current output definition to the Combination recipe, or replace the definition with the same output name. This edits a recipe in memory; Calculate all evaluates it, Export result saves data, and Save recipe preserves the definitions and associations.",
    "Import expressions": "Parse the semicolon-separated CataComb expressions and add their output definitions to the recipe. No arbitrary Python is executed and no file is written. Inspect the output-column list before calculating the combined catalog.",
    "Remove selected": "Remove selected output definitions from the Combination recipe. Original catalog columns and rows remain unchanged. Recalculate the output and save the recipe again to preserve the revised definitions.",
    "Add confirmed pair": "Add the two exact source identities as a manual control pair. Use row:N to disambiguate duplicate IDs; each source can appear in only one control. This confirms a correspondence, rather than running an automatic match or saving a model.",
    "Load catalog": "Load this additional catalog for Combination without requiring IDs or sky columns at import. After loading, assign its roles in Catalogs → Column roles. The alias identifies this input in expressions; the file is not modified.",
})
FIELD_HELP["band"]="Photometric band and system label of this catalog's magnitude column, for example F606W (Vega) or G (Gaia). In Combination, @F606W selects the magnitude labelled F606W in every catalog, whatever its column name, and Add band averages adds one weighted mean per label. No calibration is inferred."
COMMON_HELP["Average in"]=FIELD_HELP["space"]
FIELD_HELP["ra"]="Choose the ICRS right-ascension column and declare its angular unit below (normally degrees). This is a celestial angle, not detector X. Leave both RA and Dec blank for a catalog without sky positions; native X/Y can still be assigned independently. No automatic epoch correction is applied."
FIELD_HELP["dec"]="Choose the ICRS declination column and declare its angular unit below (normally degrees). Valid values after conversion lie between -90 and +90 degrees. This is not detector Y. RA and Dec must either both be assigned or both left blank."
COMMON_HELP["Operation"]="Expression evaluates the supported CataComb syntax. First valid chooses the first usable input in order. Mean averages valid values; Weighted mean uses inverse-variance uncertainties (a plain mean when there are none); Median takes the middle value. Scatter and Mean error summarize repeated measurements. Color (A−B) subtracts two measurements rather than averaging bands. Input references use alias.column, @band (magnitudes by Band / system label in Column roles) or {name1,name2} (first existing name in each catalog); arithmetic inside a statistic applies catalog by catalog, e.g. AVE(10^(-0.4*@V)). Outputs whose measurements all have uncertainties gain a <name>_ERR column."


def field_help(name):
    for suffix in ("pos_err_form", "pos_err_a", "pos_err_b", "pos_err_c", "pos_err_unit", "pos_err_percent", "pos_err_ra",
                   "false_rate", "band", "priority_exclude", "ra_unit", "dec_unit", "spatial", "unit", "strategy", "rejection", "min_count", "priority", "initial_tolerance", "tolerance", "selector", "profile", "epoch", "radius", "policy", "sample", "degree",
                   "error", "space", "sigma", "path", "mag", "ra", "dec", "id", "x", "y"):
        if name == suffix or name.endswith("_"+suffix):
            return FIELD_HELP[suffix]
    return "Choose the input or processing option described by this field. Hover over its label for context."


def hint(widget, text, app=None):
    previous = getattr(widget, "tooltip", None)
    if previous:
        previous.text = text
        return widget
    widget.tooltip = ToolTip(widget, text, colors=(lambda: app.colors) if app else None)
    if isinstance(widget, (ttk.Label, ttk.LabelFrame)):
        widget.configure(cursor="question_arrow")
    return widget


def help_tree(parent, app, descriptions=None, context=""):
    """Fill gaps for dialogs/forms while preserving manually supplied hints."""
    descriptions = descriptions or {}
    last_label = context
    for widget in parent.winfo_children():
        if isinstance(widget, ttk.Label):
            last_label = str(widget.cget("text"))
        if isinstance(widget, (ttk.Entry, ttk.Combobox, ttk.Checkbutton, ttk.Button, ttk.Label)) and not hasattr(widget, "tooltip"):
            text = str(widget.cget("text")) if isinstance(widget, (ttk.Checkbutton, ttk.Button)) else last_label
            explanation = descriptions.get(text)
            if explanation:
                hint(widget, explanation, app)
        help_tree(widget, app, descriptions, last_label)
    # Forms often attach the precise explanation to the input itself. Make its
    # caption equally useful, without guessing from generic words such as X.
    caption = None
    for widget in parent.winfo_children():
        if isinstance(widget, ttk.Label):
            caption = widget if widget.cget("text") and not widget.cget("textvariable") else None
        elif isinstance(widget, (ttk.Entry, ttk.Combobox)):
            if caption is not None and not hasattr(caption, "tooltip") and hasattr(widget, "tooltip"):
                hint(caption, widget.tooltip.text, app)
            caption = None
