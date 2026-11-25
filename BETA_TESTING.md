# CataPack 0.12.0 beta testing

This is an invited beta of the Python suite, before a public PyPI release.
You need access to the private [repository](https://github.com/RhoLuke/CataPack).
Do not share catalog data in reports unless you have permission.

## Install the prerelease wheel

1. Open [GitHub Releases](https://github.com/RhoLuke/CataPack/releases) while signed
   in to the invited GitHub account.
2. Download `catapack-0.12.0-py3-none-any.whl` and optionally `SHA256SUMS.txt`.
3. Create a fresh environment using Python **3.12** for the initially verified path:

```console
python -m venv .venv
```

Activate with `.venv\Scripts\Activate.ps1` in Windows PowerShell, or
`source .venv/bin/activate` on Linux/macOS. If PowerShell activation is restricted,
use `.venv\Scripts\python.exe` directly instead of changing your execution policy.

```console
python -m pip install ./catapack-0.12.0-py3-none-any.whl
python -m catapack gui
python -m catapack docs
```

Install from the directory containing the downloaded wheel, or substitute its actual
path. The wheel needs no CataPack compiler, but pip may download binary runtime
dependencies. The GUI requires the Python distributor's Tkinter/Tcl/Tk; on
Debian/Ubuntu install `python3-tk`. No Sphinx installation is needed for the manual.
Python 3.10–3.14 is configured in the verification workflow, but no remote run has
completed yet: only Windows with Python 3.12 has been verified. Reports from other
operating systems, Python versions and pandas 2.x are especially valuable; always
state the actual combination you tested.

## First useful checks

- In the GUI choose **Help → Getting started**, download the
  synthetic script/notebook, and complete the 100-source example.
- Try your own supported input formats with **File → Add catalogs…**; verify Setup / preview, Profile/HDU selection,
  column-role assignment and generated IDs for catalogs without an ID column.
- Test pixel→pixel and pixel→sky registration; run Matching afterward with Auto.
- Inspect residuals, select matching rows to highlight pairs and export results.
- Test manual controls, light/dark appearance, F1 help and plot mouse navigation.
- For WCS, declare pixel origin explicitly and inspect held-out validation and
  extrapolation flags. For photometry, confirm comparable measurements before averaging.
- For large inputs use the disk workflow rather than treating a plot cap as a memory limit.

## Report a problem

Open a [Bug report](https://github.com/RhoLuke/CataPack/issues/new/choose), including
CataPack version, OS/Python, workflow, input format, column roles/units, parameters,
expected result and actual error. Prefer the synthetic tutorial or an anonymized
minimal reproducer. Screenshots are useful alongside the exact error and settings.
Keep credentials, private paths and unpublished catalog contents out of attachments.

## Installing the source instead

After accepting the repository invitation and authenticating GitHub:

```console
git clone https://github.com/RhoLuke/CataPack.git
cd CataPack
python -m venv .venv
```

Activate the environment, then `python -m pip install .`. For development use
`python -m pip install -e ".[dev]"`. The repository already contains the built
manual. Do not put tokens in pip commands or clone URLs.

This beta is relative catalog registration/analysis, not a validated proper-motion
pipeline or blind plate solver. Small training residuals do not certify absolute
astrometry. Preserve original input files and review the manual's scientific limits.
