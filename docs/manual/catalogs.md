# Importing catalogs and assigning roles

## The import window

**Add catalogs…** (below the Catalogs step's panel, *Add…* in the sidebar, or
*File → Add catalogs…*, Ctrl+O) opens one import window for any number of files. In a new session the
**first file becomes the reference**, the system into which every comparison is
registered: for pixel-to-sky work put the astrometrized catalog first (use *Move
up / Move down*). Later imports add comparisons to the current reference. Import
does not require IDs, RA/Dec, X/Y or magnitudes.

### Browsing a table

The catalog tables, and the Alignment, Matching and Combination tables, hold every
row and show 200 at a time; the arrows below a table move between pages.

- **Sort:** click a column heading to sort the whole table by that column, and click
  again to reverse it (▲ ascending, ▼ descending). Empty values go last, and IDs
  read as text but made of digits sort as numbers. Ties keep the catalog order.
- **Find in:** choose a column (the catalog ID by default) and type a value, then
  press Enter or **Find**. The table jumps to the page holding that row and
  selects it; Enter again finds the next row with the same value. An exact value
  wins, and numbers compare by value; otherwise the first row containing the text
  is found.
- **Filter:** the Matching table can show all candidates, only accepted pairs,
  only those not accepted, or only ambiguous ones.

Sorting, finding and filtering change only what you see: catalogs, results and
exports keep their own order and every row.

| Control | Meaning | Starting choice |
|---|---|---|
| Files: Add files… / Remove / Move | Inputs and their order, preserved on disk | Reference first |
| Profile | Preset describing how bytes become a table (selected file) | `auto` for ordinary files |
| HDU / dataset | Which table inside FITS/HDF5 to read (selected file) | Blank for CSV/TSV/text/Parquet |
| Setup / preview… | Bounded sample, separator and header review | Use for unfamiliar text |
| Column roles | Roles of the selected file, prefilled from its own columns | Review each file |
| Start from | Copy roles from another file of the import or a loaded catalog | Detected, or a similar catalog |
| Copy from previous file / Apply to all files | Reuse roles across files of the same format | Same-format batches |

Detected roles are proposals made from column names only, with generic rules rather
than names of particular surveys or instruments: an x/y pair with the same qualifier
(`x`, `xpix`, `X_IMAGE`, `XCENTER`, `x(3)`), common RA/Dec spellings (`ra`, `RAJ2000`, `alpha`),
a magnitude word (`mag`, `Vmag`, `MAG_AUTO`, `F606W_mag`) and its error (`e_Vmag`,
`MAGERR_AUTO`, `F606W_err`, or `MERR` beside `MAG` as in IRAF/DAOPHOT output). Without a magnitude word, a column named like a band is
proposed (`g`, `r_psf`, `V`, `Ks`, `F606W`, `W1`), with its error (`e_g`, `eg_psf`,
`g_err`). The *Band / system label* is never guessed, because equal labels declare
comparable magnitudes: an instrumental `g` and a calibrated SDSS `g` are not.
Always review them.

Select a file to see and edit its own roles; edits are kept per file. Columns that a
file does not have are left blank when roles are copied. Files whose columns do not
fit their roles keep their detected roles and are listed
after the import; adjust them in the Catalogs step's Column roles panel. Right-click a catalog in
the sidebar to **make it the reference** (all alignments, matches and WCS solutions
are cleared, since they are relative to the reference), edit its roles, export it or
remove it. **Remove** (sidebar button or menu) acts on the selected catalog: removing
the reference makes the first comparison the reference (results are cleared after
confirmation); removing the last comparison keeps the reference so that other
comparisons can be added.

Supported table formats include CSV, TSV, delimited/whitespace text, FITS tables,
Parquet and supported HDF5 datasets/column groups. File extension alone is not a
complete schema. Text detection inspects content; unusual layouts may need explicit
separator/header settings. A numeric first record is usually data, not column names.
For headerless text, review the generated column names in the preview. Duplicate
text header labels are disambiguated; select the displayed names after loading.

Many astronomical tables keep the column names in a commented line above the data
(`#  n  RA  Dec  g  r`). With **Header: Auto** the last non-empty comment line before
the data supplies the names when it has exactly one distinct, non-numeric label per
column; the preview reports the line it used.

Lines marked **`#N`** (as in IRAF/DAOPHOT text output, `#N ID XCENTER YCENTER MAG`)
always give the names, and the `N` is not a column name. Names may continue over
several `#N … \` lines; the `#U` (units) and `#F` (formats) lines that follow are
skipped. A comment that only begins with N, such as `#Note`, is not a marker.

A names line whose number of names differs from the number of data columns (for
example 25 names over 24 columns, because one name has no data) is **never applied**:
every name after the extra one would land on the wrong column, so that RA could hold
the declinations. CataPack names the columns `column_1`, `column_2`, … instead and
shows a warning in the preview and on the Catalogs page. Loading still works: type
the names in **Column names**, or correct the line in the file.

Otherwise **Setup / preview…** offers:

| Field | Meaning |
|---|---|
| Names on line | File line (numbered under *File start*) holding the column names; a leading comment character there is removed |
| Skip first lines | Lines at the start that are never data, whatever they contain; comment and blank lines just after them are skipped too |
| Skip last lines | Non-blank lines at the end that are not data, such as a totals line |
| Column names | Names typed by hand, separated by commas (or spaces when there is no comma), one per data column from left to right. A names line in the file is then skipped as a comment, or when it is clearly not data. Fewer names than data columns is an error; more names leave the last columns empty, with a warning |
| Comment character | Default `#`. Lines starting with it are skipped before the data; in whitespace tables the rest of a line after it is ignored. Leave it empty if it can occur in the data |

From Python the same options are `header_line`, `names`, `skip_lines`, `skip_footer`
and `comment` of `read_catalog`/`open_catalog`; they are kept in the catalog metadata so
that recipes and sessions read the file the same way.
Fixed-width, mixed-section or arbitrarily nested binary files are not universally
readable merely because their extension matches a supported format.

**Profile `hugs`** is only for the supported HUGS text schema, such as the supplied
`hugs_cat.txt`; it supplies column names and documented missing-value rules. It is
not a general-purpose setting for every HST catalog. Binary/HUGS layouts define
their own structure, so separator/header controls are disabled in the preview.

**FITS HDU:** a FITS file contains Header/Data Units. Enter a table extension name
such as `CATALOG`, or its zero-based index (`1` is the first extension after the
primary HDU). Blank works only when exactly one table is available. An image HDU
is not a source catalog.

**HDF5 dataset:** enter the internal dataset or column-group path, e.g. `/stars`.
External HDF5 files require an explicit path. CataPack's own HDF5 export can select
its embedded catalog automatically. A supported column group contains equal-length
one-dimensional column datasets; a supported structured dataset is a one-dimensional
record array. This field is not the path of a second file.

## Column roles

After loading, the Catalogs step's **Column roles** panel offers selectors populated from the
actual columns. Configure both catalogs and click **Apply column roles**. Merely
changing a selector does not apply the draft. Invalid assignments do not replace
the previous valid configuration. Applying roles clears analyses tied to old roles.

| Role | Required when | Important detail |
|---|---|---|
| External ID | Optional | Blank creates a local row index; it cannot identify the same star across files |
| RA and Dec | Celestial matching/reference | Assign both, with explicit units and ICRS interpretation |
| RA unit / Dec unit | When sky columns are assigned | Normally degrees; hourangle for RA means hours × 15 degrees |
| Epoch | Optional metadata | No automatic proper-motion propagation |
| X and Y / unit | Native registration or native matching | Both axes must use compatible units and conventions |
| Spatial reference | Automatic and manual fitting | Sky uses TAN arcsec; XY uses native columns; None leaves fitting unconfigured |
| Magnitude / uncertainty | Photometric combination | Primary measurement and its error in magnitude units |
| Sampling priority | Geometric initialization | Smaller values rank first; blank uses the magnitude; not a full-data filtering rule |
| Ignore priority values | Known missing-value sentinels | Comma-separated exact values; blank lets Apply pre-fill heavily repeated markers such as `0`; `none` keeps every value |
| Band / system label | Combination: `@label`, Add band averages | Free text such as `F606W`; equal labels (case-insensitive) declare comparable magnitudes |
| Positional uncertainty | Optional, probabilistic matching only | Form, 1–3 columns, unit; see below |

IDs preserve exact text, including long numbers and leading zeros. Repeated IDs
remain separate rows; source-row identity distinguishes them. Generated row indices
are local to an input, so equal row numbers in different catalogs are not evidence
of a correspondence. Non-finite priorities are unavailable to initialization.
When the sampling priority is blank, the magnitude ranks the initialization sample,
so the brightest stars of both catalogs are compared: without a ranking the spatial
sample favours field edges, which rarely overlap when the catalogs differ in size or
depth (for example a Gaia reference covering part of an HST field). On **Apply column
roles**, exact values such as `0` or `99.999` repeated in many rows of the ranking column
are pre-filled in *Ignore priority values* and reported; edit them, or type `none` when
such a value is a genuine magnitude. Priority exclusion does not erase photometric values
or input rows and is not used for spherical sky-seed matching.

**Missing-value markers in magnitudes and uncertainties.** When a catalog is loaded,
and when Column roles are applied, the same markers (`0`, `±99`, `±99.9`, `±99.99`,
`±99.999`, `±99.9999`, `±999`, `±9999`, and `9.999`/`9.9999` used for missing
uncertainties) become **missing values** if they are repeated exactly in at least
0.5% of the rows (and five rows) of a magnitude or uncertainty column. These are the
declared Magnitude and Uncertainty columns and any column named like one (`F606W_mag`,
`MAG_AUTO`, `phot_g_mean_mag`, `g_psf`, `e_g`, `F606W_err`). Missing values never
enter averages or other combination statistics: before 0.15.1, `WAVE` of 19.0 and a
99.999 marker returned 59.4995. The status line reports each column and how many
rows were affected, and saved recipes read the same markers as missing when they are
replayed. Other columns (flags, sharpness, counts) are never changed.

In Python, declare the markers when reading: `read_catalog(path,
null_values={"F606W_mag": [99.999]})`. The command line applies the same detection to
`combine --columns/--errors` and to `--*-priority` columns, and reports it on stderr.

**Positional uncertainty** declares position errors in whatever convention the
catalog uses, distinct from the magnitude uncertainty:

| Form | Columns | Meaning |
|---|---|---|
| axis | σx, σy[, ρ] | Per-axis standard deviations and optional correlation |
| circular | σ | The same σ on both axes |
| radial_rms | σ_r | Radial RMS (σ = σ_r/√2) |
| confidence | r | Radius containing *Confidence %* of the positions |
| ellipse | a, b, PA | 1σ semi-axes; position angle in degrees from north through east |

Declare the **Unit** (`mas`, `arcsec`, `deg`, `pixel`, ...). Angular errors are
east/north on the sky; for the axis form, **RA convention** says whether the first
column is σ(α cos δ) (`cos_dec`), σ(α) as an angle (`angle`) or in seconds of time
(`time_seconds`). Errors of a pixel comparison are propagated through the alignment
into the reference plane. Rows with missing or non-positive values use the scatter
fitted from the data. Only the probabilistic matching policy uses these roles, and it
recalibrates them (a common scale and a systematic term), so errors that are too
small or too large are corrected rather than trusted. Leave Form blank when a
catalog has no position errors: they are not needed.

The display plane in Fields & pairs changes the visualization, **not these roles**.
Additional Combination catalogs can also receive roles here after loading.

## Several comparison catalogs

A session holds one reference and any number of comparison catalogs. Every
comparison is aligned and matched **directly to the reference** (a star topology);
CataPack does not chain comparisons or merge them into a cumulative master list.

- Import several at once in the import window, or add more later the same way;
  *Copy from previous file*, *Apply to all files* and *Start from* reuse roles across
  files of the same format or from a catalog already loaded.
- The sidebar list marks the reference with ★ and shows, for each comparison,
  `A` (aligned) and `M` (matched), or `failed` after a Run all error. Hover over a
  row for its full name, state and last error. Selecting a comparison makes it the
  target of Fields, Alignment, Matching, Residuals and pair photometry; its results
  and manual control pairs are kept when you switch.
- Catalogs of the same format rarely need separate role work: assign the roles of
  one comparison, then **Apply to all compatible comparisons** copies its ID, sky,
  X/Y, photometry and band roles to every other comparison with those columns.
  Incompatible catalogs are listed; select them to assign roles individually.
  Added catalogs receive the selected comparison's roles automatically when their
  columns allow it.

**File → Save session** (Ctrl+S) keeps the catalogs, their roles, the settings and the
control pairs in a job file that opens again with **File → Open session…** and runs with
`catapack run`: see [Jobs and the GUI](configuration.md).

![Catalog roles with synthetic inputs in the dark theme](_static/gui-catalogs-dark.png)

## Duplicate detections

The same source can appear twice in a catalog, for example when it was measured on
overlapping exposures or chips and the measurements were not merged. In matching,
such a pair makes the counterpart ambiguous. **Check duplicates** (Catalogs page)
lists, for the reference and the selected comparison, the pairs closer than 5% of
the mean source separation and flags as *probable duplicates* those whose magnitude
and error values are identical: two distinct stars almost never share them exactly.
Values ignored in Column roles (for example 0 or 99.999) never count as identical.
The number of close pairs expected by chance at the catalog's density is shown for
comparison. Nothing is removed. **Matching → Optimal parameters** also reports the
probable duplicates of the comparison catalog within the search radius.

```python
from catapack import find_duplicates
report = find_duplicates(xy, radius=0.5, unit="pixel",
                         measurements=catalog.table[["mag_f606w", "mag_f814w"]])
report.describe(); report.probable
```

## Python import and export

```python
from catapack import read_catalog, SkyColumns, write_catalog
reference = read_catalog("reference.csv", id_column="star",
    sky=SkyColumns("ra", "dec", "icrs", epoch="J2015.0"))
detector = read_catalog("detector.csv")  # generated local ID; no sky required
write_catalog(reference, "reference.parquet")
```

Use `hdu="CATALOG"` for a FITS table or `dataset="/stars"` for HDF5. Use
`inspect_catalog` / `preview_catalog` to examine the schema before a full read.
The API accepts explicit text format, delimiter, header and name options; see its
signatures in the [API reference](api.rst).

**Export catalog…** (right-click in the sidebar, or *File → Export*) writes all original loaded rows and applied role
metadata. It does not export the fitted transformation. Choose the format by the
file type: Parquet, FITS, HDF5, CSV, TSV or **plain text (.txt)**. Plain text has
space-aligned columns under a `#` header line, missing numbers written as `nan` and
quoted text where it contains spaces; astropy (`format="commented_header"`), TOPCAT
and `numpy.loadtxt` read it directly. CSV/TSV/text exports include a
CataPack metadata sidecar: keep it next to the table and use `read_export` for
restoration of exported metadata. Binary exports embed metadata. Renaming/moving
only part of a multi-file product can lose that context.
