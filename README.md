<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/manual/_static/catapack-logo-dark.svg">
    <img alt="CataPack" src="docs/manual/_static/catapack-logo-light.svg" width="360">
  </picture>
</p>

# CataPack

**Astronomical catalog registration, matching, photometry and combination — Python beta 0.15.1.**

CataPack provides an interactive desktop GUI, a CLI and the same scientific API for
Python scripts and Jupyter notebooks. It is a public beta: the project has not been
published on PyPI and is not yet a 1.0 release.

## Install and start

Download the wheel from [GitHub Releases](https://github.com/LR-inaf/CataPack/releases).
Python **3.12** is the recommended
starting point; the package supports Python 3.11+.

```console
python -m venv .venv
```

Activate with `.venv\Scripts\Activate.ps1` on Windows PowerShell or
`source .venv/bin/activate` on Linux/macOS. From the wheel's download directory:

```console
python -m pip install ./catapack-0.15.1-py3-none-any.whl
python -m catapack gui
python -m catapack docs
```

The GUI requires Tkinter/Tcl/Tk from your Python distributor (Debian/Ubuntu:
`python3-tk`). The normal package includes FITS, Parquet and HDF5 dependencies.
The built manual is included; reading it needs neither Sphinx nor an Internet
connection. See [beta testing instructions](BETA_TESTING.md) for installation,
suggested checks, reporting problems and testing the newest `main` between releases.

## What you can do

- Import CSV, TSV, supported delimited/whitespace text, FITS tables, Parquet and HDF5.
  Assign spatial, photometric and optional ID roles after loading.
- Register pixel→pixel or pixel→sky catalogs using triangles, robust candidate
  rejection or manually confirmed controls. Scripts also support ICP refinement.
- Search original celestial positions or a common native/registered plane, with
  explicit units and unique/greedy/all ambiguity policies.
- Work on one reference and many comparison catalogs in the GUI: align and match
  them all to the reference in one step, save the session as a job file that
  `catapack run` repeats and the GUI opens again, copy column roles to compatible catalogs
  and average magnitudes per declared band.
- Inspect overlaid fields, linked pair highlights and residual diagnostics with
  direct mouse navigation, light/dark appearance, adjustable text size and
  per-monitor DPI scaling.
- Fit/export standard TAN or explicit TAN-SIP WCS, with pixel convention, held-out
  validation and extrapolation flags.
- Combine comparable photometry and build source-bound CataComb-compatible recipes.
- Process larger data using explicit file-source/disk APIs and the dedicated GUI
  workflow instead of loading the full input into the main GUI.

## Many catalogs from the command line

One job file describes the catalogs, their columns and the settings of every step
(`catapack docs configuration`):

```text
catapack -d job.toml          # write a commented job file to fill in
catapack config show job.toml # what will be used, and where each value comes from
catapack run job.toml         # align, match and combine every catalog
catapack summary job.toml     # show the report of the last run again
```

## Manual and reproducible examples

Use **Help → Manual** in the GUI, **F1** for contextual help, or:

```console
catapack docs --list
catapack docs alignment
catapack docs wcs --path
```

The [manual source](docs/manual/index.md) contains the practical guide, method
explanations, API/CLI reference and troubleshooting. Its downloadable
[Python tutorial](examples/manual_workflow.py) and
[notebook](examples/manual_workflow.ipynb) create 100 synthetic sources and require
no private catalogs. Run the script with `--output` pointing to a new directory.

## Scientific status

Registration is relative to the supplied reference. A low fitted RMS or convergence
does not certify absolute astrometry. There is no automatic epoch propagation or
proper-motion measurement, blind sky solving, GPU mode, image-FITS modification or
automatic calibration between photometric bands. Working-memory settings are not
hard process-RAM limits. Validate your associations and WCS before scientific use.

The full test suite (over 300 tests) passes on Linux with Python 3.11–3.14 (pandas 2
with Astropy 6 on 3.11, pandas 3 on the newest), on Windows with Python 3.11 and 3.14
and on macOS with Python 3.12; the 0.12.0 validation is described in
[validation details](analysis/VALIDAZIONE_0.12.0.md). Continuous integration has
three levels, to keep billed minutes low: every ready pull request runs Linux with
Python 3.11 and 3.14 plus the manual (`verify.yml`); the complete Linux and Windows
matrix and a single macOS job run only on demand (`full.yml`, Actions → Run workflow,
optionally on selected test files). Report any other OS/Python/pandas combination you
use.

## Develop from source

```console
git clone https://github.com/LR-inaf/CataPack.git
cd CataPack
python -m venv .venv
```

Activate the environment, then:

```console
python -m pip install -e ".[dev]"
python -m pytest -q
```

Optional tests requiring locally supplied real catalogs skip when they are absent.
To rebuild the manual use Python 3.11+, install `.[docs]`, then run
`python tools/build_manual.py` and `python tools/build_manual.py --check`.
Both source and prebuilt manual are retained in the repository. Historical Italian
development notes are preserved [separately](docs/DEVELOPMENT_HISTORY_IT.md).

## Credits and license

The original CataPack was authored by **Paolo Montegriffo**, copyright
**2001–2006 INAF — Osservatorio Astronomico di Bologna**. Python modernization:
**Luca Rosignoli and contributors**. The repository distributes the Python suite;
original C archives, user catalogs, environments and working databases stay local.

Licensed under **GPL-2.0-or-later**. See [LICENSE](LICENSE) and [CREDITS](CREDITS.md).
