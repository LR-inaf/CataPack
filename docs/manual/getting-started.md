# Getting started

## Installation and first launch

Use Python 3.10 or newer in an isolated environment. Until a public PyPI release
is announced, install a supplied wheel or a local checkout; the examples below
do not imply that the public `catapack` name has been published by this project.

```console
python -m venv .venv
```

Activate with `.venv\Scripts\Activate.ps1` in Windows PowerShell, or
`source .venv/bin/activate` on Linux/macOS. Then install the **actual supplied
wheel path**, for example:

```console
python -m pip install ./dist/catapack-0.12.0-py3-none-any.whl
catapack --help
catapack gui
catapack docs
```

From a source checkout `python -m pip install .` also installs the bundled manual.
The normal install includes NumPy, SciPy, pandas, Astropy, Matplotlib, PyArrow and
h5py. It does not need Sphinx to display the manual. The GUI additionally requires
Tkinter/Tcl/Tk from your Python distributor; on Debian/Ubuntu this usually means
installing the OS package `python3-tk`. API and CLI use remain possible without Tk.

Windows/Python 3.12 is the locally exercised environment. The project has an
automated verification matrix for Windows, Linux and macOS; a configured matrix
is not evidence that every combination has already run successfully.

## Obtain the small tutorial

Download {download}`manual_workflow.py <../../examples/manual_workflow.py>` from this
local manual. It creates deterministic, synthetic stars and needs no network or
private catalogs. Run it in your environment, selecting a **new** output directory:

```console
python manual_workflow.py --output tutorial-run
```

The script writes three CSV inputs (with metadata sidecars), an aligned catalog,
model, matching tables, WCS solution, calibrated positions, photometry, combination
and small disk-workflow results. `tutorial-report.json` records the numerical
checks. The controlled experiment has 100 objects, 100 sky matches and 100 accepted
registered matches. These simple data are a teaching example, not a performance or
real-field accuracy benchmark.

For Jupyter, download {download}`the tutorial notebook <../../examples/manual_workflow.ipynb>`
and the script into the **same directory**, start a kernel in the environment where
CataPack is installed, and execute the notebook. Use a new output folder on reruns.

The following CLI commands operate on those generated files (each command is one
line). In-memory alignment requires three distinct outputs: transformed catalog,
model JSON and fitted-pair CSV. The `moving reference` order for align differs
from the `left right` naming used by match.

```console
catapack match tutorial-run/reference.csv tutorial-run/sky-comparison.csv --frame icrs --radius-arcsec 0.05 --output tutorial-sky-matches
catapack align tutorial-run/detector.csv tutorial-run/reference.csv --reference-sky --reference-x ra --reference-y dec --tolerance 0.05 --degree 1 --strategy auto --output tutorial-aligned.parquet --model tutorial-model.json --pairs tutorial-pairs.csv
```

## Your first GUI workflow: pixels to sky

1. Choose **Add catalogs…** and add `reference.csv` and `detector.csv`, with the
   reference first. Keep Profile `auto` and HDU / dataset blank, and **Import**.
2. In the **Column roles** panel of the Catalogs step, for the reference, select
   Sky, assign `ra` and `dec` in degrees; optionally assign `star` as ID. For the comparison select XY, assign
   `x`, `y`, and native unit `pixel`; leave RA/Dec and external ID blank. Assign
   `mag` and `err` as magnitude and uncertainty for both. **Apply column roles**.
   (When all files share the same columns, assign the roles once in the import
   window instead.)
3. Open **Alignment**. Use degree 1, tolerance 0.05 arcsec, sample 40 and
   initialization `auto`. Run **Align catalogs**. On these data the result should
   overlay the 100 sources correctly and have residuals close to numerical precision.
   The fitted-pair sample can contain fewer than 100 stars; the later matching
   step independently searches all input positions.
4. Open **Fields & pairs**. Display TAN, enable both catalogs and **Apply alignment**.
   Enable Pairs from Alignment. Try left-drag box zoom, wheel zoom at the pointer,
   right-drag pan and double-click/Home reset.
5. Open **Matching**. Select Auto, radius 0.05 arcsec and policy `unique`.
   **Find matches** performs a new search in the registered plane. Expect 100 matches.
   Select a table row and inspect its highlight in Fields & pairs and Residuals.
6. In **Residuals**, select Matching, then examine vectors and residual distribution.
   Change Aspect to auto when comparing axes with different units. Almost zero
   residuals are expected here because the synthetic mapping is exactly affine;
   real observations contain additional effects.
7. Save a model for reuse, transformed coordinates for analysis, and matching
   results for associations. These are different products: see [exports](alignment.md#saving-results).

For a standard astrometric header, continue to [WCS calibration](wcs.md). To combine
measurements, follow [Combination](combination.md) and [photometry](photometry.md).

## Other starting situations

| Available coordinates | Next step |
|---|---|
| RA/Dec in both catalogs, already consistent | Match Original sky; fit only if scientifically justified |
| Reference RA/Dec, comparison X/Y | Register comparison pixels into the reference TAN plane, then match Auto |
| X/Y in both, different frames | Register XY into XY, then match Auto in reference-plane units |
| X/Y already in the same physical frame | Match Native plane directly |
| You recognize common stars but automatic initialization fails | Confirm manual control pairs in Fields & pairs |

Coordinate systems, unit declarations and source quality matter more than choosing
a higher polynomial degree. When a real-field result is surprising, inspect the
field overlap and role assignments before changing algorithms.

## A view of the desktop

The window is organized as a numbered workflow. The sidebar lists the steps
(Catalogs, Fields & pairs, Alignment, Matching, Residuals, Combination); hover
over a step for its purpose and prerequisites, or press Ctrl+1…6. Below them the sidebar lists the session catalogs; drag its right edge to widen it (the width is remembered). The menu bar holds
**File** (Add catalogs… Ctrl+O, large-catalog workflow, combination recipes,
Export, Exit; closing the window asks for confirmation first), **View** (step, **Theme**: Dark, Light or Midnight Sky Blues, **Text size** 100–150% applied to
controls, tables and plots; both saved locally) and **Help** (help for the current
step F1, manual, log folder, About). On Windows each monitor's scaling is applied automatically, so the
window stays sharp and keeps its apparent size when moved between screens with
different scaling; the new scaling is applied when you drop the window, not while
you drag it. CataPack reopens on the screen, at the position and size (or
maximized) where it was closed; if that screen is no longer connected, it opens
on the main screen.

The following screenshots show the actual 0.12.0 GUI with a synthetic session: 100
sources in a sky reference and three pixel comparison catalogs, aligned and matched
with Align all / Match all. They illustrate role assignment and a registered TAN
overlay of every comparison; they do not represent accuracy measured on real
observations.

![Post-import roles and catalog previews, light theme](_static/gui-catalogs-light.png)

![Registered TAN overlay of all comparisons, dark theme](_static/gui-fields-dark.png)
