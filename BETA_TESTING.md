# CataPack beta testing

This is an invited beta of the Python suite, before a public PyPI release.
You need access to the private [repository](https://github.com/LR-inaf/CataPack): accept
the collaborator invitation from the e-mail or the GitHub page. Do not share catalog
data in reports unless you have permission.

Install the latest wheel from [GitHub Releases](https://github.com/LR-inaf/CataPack/releases)
(0.13.0) or, to test changes made after it, the `main` branch. `main` keeps the
release's version number until the next release: when testing `main`, always report
the commit (see [Report a problem](#report-a-problem)).

## Install the 0.13.0 wheel

Download `catapack-0.13.0-py3-none-any.whl` (and optionally `SHA256SUMS.txt`) from
Releases while signed in, then in a fresh environment:

```console
python -m venv .venv
.venv\Scripts\python.exe -m pip install ./catapack-0.13.0-py3-none-any.whl
.venv\Scripts\python.exe -m catapack gui
```

If PowerShell activation is restricted, call `.venv\Scripts\python.exe` directly, as
above, instead of changing the execution policy.

## Install `main`

Python 3.12 is recommended (3.10–3.14 are supported). The GUI needs the Python
distributor's Tkinter/Tcl/Tk; on Debian/Ubuntu install `python3-tk`. In the commands
below, on Linux/macOS replace `.venv\Scripts\python.exe` with `.venv/bin/python`.

**With git (recommended).** Updates are one `git pull` away.

```console
git clone https://github.com/LR-inaf/CataPack.git
cd CataPack
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m catapack gui
```

The first clone may open the GitHub sign-in in the browser. To update, run `git pull`
in the `CataPack` folder. With [uv](https://docs.astral.sh/uv/) instead of pip:
`uv sync --all-extras`, then `uv run --all-extras catapack gui` (the extras keep the
test and manual tools in the environment).

**Without keeping a copy** (git still required):

```console
python -m venv .venv
.venv\Scripts\python.exe -m pip install "git+https://github.com/LR-inaf/CataPack.git@main"
.venv\Scripts\python.exe -m catapack gui
```

**Without git.** Open the repository, choose **Code → Download ZIP**, extract it, open
a terminal in the folder and run the commands of the first option from
`python -m venv .venv` on, with `pip install .`. Download a new ZIP to update.

No Sphinx installation is needed: the manual opens from **Help** or with
`python -m catapack docs`.

## Verified platforms

The full test suite passes on Linux with Python 3.10–3.14 (pandas 2 with Astropy 6 on
3.10, pandas 3 on the newest), on Windows with Python 3.10 and 3.14, and on macOS with
Python 3.12. Reports from any combination of operating system, Python and pandas
version are valuable; always state what you used. On macOS the interface may look
smaller than on other systems: say so if it is hard to read.

## What to try

- **Import** (File → Add catalogs…): Setup / preview reads column names from a
  commented header line by itself, and lets you set the names line, lines to skip at
  the start and end, and the comment character. Check the proposed column roles,
  including band-named magnitudes such as `g`, `r_psf`, `F606W`.
- **Alignment → Auto-align** (and **Auto-align all**): degree, tolerance and method
  chosen from the data, also with tight starting tolerances, partial overlaps and
  coordinates stored in single precision.
- **Residuals → Distortion map** and **Degree study**.
- **Matching → Optimal parameters**, then **Find matches** with the `probabilistic`
  policy and the **False matches [%]** field; **Catalogs → Check duplicates**;
  **Column roles → Positional uncertainty** if your catalogs have position errors.
- **Combination** (step 6, now including photometry):
  - **Add band averages** (declare a Band / system label in Column roles);
  - **Add input columns…** to copy columns of the inputs next to computed ones;
  - expressions such as `WAVE(@F606W)^2`, `AVE(10^(-0.4*@F606W))`,
    `MEDIAN({sharp,shp})`, with `<name>_ERR` columns when uncertainties are known;
  - suggestions while typing after `a.`, `@` or `{` (Tab inserts).
- **File → Export → Matched catalog…** after Matching.
- Also: pixel→pixel and pixel→sky registration, manual controls, light/dark
  appearance, F1 help, plot mouse navigation, a resizable sidebar, and the disk
  workflow for large inputs. For WCS, declare the pixel origin explicitly and inspect
  held-out validation and extrapolation flags.

## Report a problem

Open a [Bug report](https://github.com/LR-inaf/CataPack/issues/new/choose), including:

- the wheel version, or for `main` the commit you tested (`git rev-parse --short HEAD`
  in the cloned folder; with a ZIP, its download date);
- operating system, Python and pandas versions;
- the workflow, input format (and number of sources), column roles/units and
  parameters;
- the expected result and the actual error or message.

Prefer the synthetic tutorial (Help → Getting started) or an anonymized minimal
reproducer; screenshots help alongside the exact error and settings. Keep
credentials, private paths and unpublished catalog contents out of attachments.

This beta is relative catalog registration/analysis, not a validated proper-motion
pipeline or blind plate solver. Small training residuals do not certify absolute
astrometry. Preserve original input files and review the manual's scientific limits.
