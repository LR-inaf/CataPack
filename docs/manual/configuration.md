# Configuration files

A configuration file is one text file (TOML) that describes a whole job: the
catalogs, how to read them, their column roles, the settings of every step and
where results go. The same file serves the command line, the Python API and the
GUI, which opens it and saves its sessions as such a file, so a job can be repeated
exactly or shared.

## Start from the default file

```console
catapack -d job.toml
catapack config show job.toml
```

`catapack -d job.toml` writes a new file with every key, its default and an
explanation; lines starting with `#` are comments. `catapack -d` alone prints it
(`catapack -d > job.toml` works too). Missing folders are created. Read options that apply only to text files
(or only to FITS/HDF5), inherited from `[defaults]` or a profile, are skipped for
the other kind of file, with a note.
`catapack config show` checks the file and prints what CataPack will use: every
catalog with its final settings, each value commented with where it came from
(`defaults`, `profile acs`, `catalog #3`, `proposed`, `file`, `--set`, `default`).
`--set align.degree=3` changes a value for that command only; `--no-inspect` skips
opening the catalogs.

## Run the job

```console
catapack run job.toml
```

This aligns every comparison catalog to the reference, matches it and combines all of
them, one catalog at a time, with the same functions as the GUI. The exit code is 0
when every catalog completed every step, 1 when some did not, 2 when nothing was
run because the job has a problem.

The screen shows a table for each step, with one row for each catalog as soon as it is
done, and then the totals as **median (min; max)**:

```text
ALIGN                    pairs     degree        rms       time
1/8  jf7919rbq_flc       1,554          2     3.4 mas      4.3 s
...
8 of 8 aligned in 28 s
median (min; max): pairs 1,576 (1,554; 1,692), degree 2 (2; 2), rms 3.7 (3.4; 4.7) mas, ...
```

`rms` combines both axes; `of reference` is the part of the reference catalog that was
matched; `median sep.` is the median separation of the pairs. A catalog that fails gives
the reason in its row and, whole, at the end.

| Level | Option | What is shown |
|---|---|---|
| 0 | `-q` | what did not complete and the final outcome |
| 1 | | tables, totals and short notes |
| 2 | `-v` | also the choices of Auto-align, warnings and whole notes |
| 3 | `-vv` | also the degree study, the attempts and the folders written |

`--verbosity 2` gives the level as a number. `verbosity = 2` under `[run]` sets it in the
job file; the command line wins, and the level never changes the results. For scripts,
`--json` prints the content of `summary.json` on standard output and moves the report to
standard error. In Python, `print(summary)` shows the same report, and
`summary.report(2)` another level.

To see the report of a finished run again, give its results folder, or the job file that
names it:

```console
catapack summary results
catapack summary job.toml -v
```

The text is the same as during the run, at any level, whatever level the run had. It is
that of the **last** run in the folder: after `--steps combine` it shows only the
combination. A note warns if the results changed afterwards, for example because a later
run was interrupted. In Python: `RunSummary.load("results")`.

| Option | Meaning |
|---|---|
| `--steps align,match` | run only these steps, in this order; later steps use the results already in the folder |
| `--set align.degree=3` | change a parameter for this run (repeatable) |
| `--output DIR` | another results folder |
| `--overwrite` | replace the results of the steps already run |
| `--reference R` | use another catalog of the file as the reference |
| `--working-memory-mb`, `--rows-per-block` | memory of this run |

A small job needs no file. Quote the wildcards or not, both work:

```console
catapack run --reference gaia.fits --comparisons "data/*.csv" --set align.tolerance=0.05 --set match.radius_arcsec=0.1
```

The steps are `align`, `match` and `combine`, unless `[run] steps` lists others:
`wcs` solves or refines the WCS of every comparison (see
[Calibrating a WCS](wcs.md)). The matching uses the positions computed last, by
`align` or by `wcs`, unless `match.coordinates` says otherwise. `combine` is skipped, with a note, when
`[combine]` has no outputs.

**Everything is checked first.** Missing settings, unknown columns in the
expressions and results that would be replaced are reported together, before
anything is computed or written.

**A catalog that fails does not stop the others.** It is left out of the later
steps, and the summary says why. A catalog whose alignment failed is left out of every
later step, also of a matching on the sky, a calibration or a combination by ID run
afterwards, until it is aligned (or the results are written to another folder). Expressions such as `WAVE(@F606W)` use the
catalogs that remain; an expression that names a missing catalog makes `combine` fail.
So does one that uses catalog numbers (`mag_2`, `mag_[1,3]`, `NS`), because the
numbers would change.

**Rows without a position** are left out of the pairs and kept in the results; a note
gives their number.

### The results folder

| File | Content |
|---|---|
| `alignment/<alias>/` | `model.json`, `pairs.csv` and the aligned catalog |
| `matching/<alias>/` | matches, candidates and unmatched sources |
| `wcs/<alias>/` | `wcs.fits`, `pairs.csv`, `report.json` and the calibrated catalog |
| `combination/` | the combined catalog and `recipe.json` |
| `<step>/step.json` | outcome, settings and input files of every catalog in that step |
| `summary.json` | the summary of the last run (a file of yours with this name is kept) |
| `catapack-run.toml` | the job that gives the results in the folder: every file, role, missing-value marker and setting |

`catapack run results/catapack-run.toml --output again` gives the same numbers,
even if files are added to the data folder later. A step refuses to use
results of an earlier one when an input file, or the way it is read, has changed
since, and names the step to run again. When only a setting has changed, the saved
results are used with a note, and `catapack-run.toml` keeps the settings they were
made with. Results made out of date by running an earlier step again are left out of it.

### Automatic alignment

With `align.auto = true` CataPack chooses the tolerance and the degree of each catalog
from its residuals. It only needs a radius from which to start searching:
`align.initial_tolerance`, or else `align.tolerance`, or else 0.2 (arcsec or pixels, as
in the GUI), which a note reports. A catalog whose pairs are farther apart than that
fails with a message: give a larger `align.initial_tolerance`.

### Catalogs larger than the memory

When the reference and a comparison together exceed the **working memory**
(see [Large catalogs](large-catalogs.md)), they are processed in blocks, with the
data on disk. The rules are the same and so are the pairs and positions; only the
time and the form of the files change: the aligned and combined catalogs become
folders of parts, and the matches are `matches.csv` and `results.sqlite`. A few settings need
the catalogs in memory: `align.auto`, `align.rejection = "ransac"`,
`align.initial_tolerance`, `roles.priority_exclude`, comparisons aligned from
RA/Dec, `match.policy = "probabilistic"`, `combine.link = "ids"` and the `wcs` step. The
message of the catalog that fails gives the `performance.working_memory_mb` that is enough.

### From Python

```python
from catapack import Project
summary = Project.from_config("job.toml").run()
for outcome in summary.outcomes:
    print(outcome.step, outcome.name, outcome.status, outcome.message)
```

`Project(reference, {"acs": catalog}, settings={"align.tolerance": 0.05,
"match.radius_arcsec": 0.1})` does the same with catalogs in memory; without
`output=` it writes nothing, and the results are in `outcome.result`. `align_all()`,
`match_all()`, `wcs_all()` and `combine()` run one step.

## Jobs and the GUI

```console
catapack gui job.toml
```

opens a job file in the window; so does **File → Open session…** (Ctrl+Shift+O). The
catalogs, their roles, the settings, the control pairs and the output columns are
loaded. The **results are not**: the status bar says which buttons compute them
(**Align all**, or **Auto-align all** for a job with `align.auto = true`, then **Match
all**, then **Calculate all**). They use the same engine as `catapack run` and give the
same numbers. The file is checked first; the session in the window is replaced only
when every catalog has been read. The window keeps the catalogs in memory, and asks
before opening a job that needs more than half of it.

**File → Save session** (Ctrl+S) writes the session as a job file, which opens again in
the window and runs with `catapack run`. It holds:

- each catalog with its path, how it is read, its missing-value markers and its roles;
- the values the results were made with, or those of the fields for what was not run
  yet. A value that differs in one catalog is written in the block of that catalog.
  After Auto-align it is `align.auto = true` with its starting tolerance;
- the output columns, the object filter and the choices of the Combination page;
- the control pairs chosen by hand, in `<session>.pairs.csv` beside it;
- what the opened file had without a field in the window, such as `[wcs]`, `[output]`
  or `align.max_trials`.

A file that you wrote by hand is **never replaced**: the window proposes
`<name>-session.toml`. A session saved by the window, recognised by its first line, is
replaced without asking. Closing the window asks to save when something has changed.
A catalog that was not read from a file must be exported first; so must one of two
catalogs read from the same file (two tables of one FITS, for example), because a job
file names each file once. Catalogs added only in Combination are not saved, nor are the
columns that use them; a note says so. `[view]` holds the page and the catalog
shown; it does not change the results, and `catapack run` ignores it.

**Values of one catalog.** When a profile or a `[[catalog]]` block gives a catalog its
own `align.*` or `match.*` values, these win over the fields for that catalog, as in
`catapack run`. The Alignment and Matching pages list them when it is selected; **Use
the values above** drops them.

### Control pairs chosen by hand

Pairs confirmed in *Fields & pairs* can align a catalog in a job too:

```toml
[[catalog]]
file = "data/field_07.csv"
align.pairs = "work.pairs.csv"   # written by Save session
align.degree = 1
align.refine = true              # add the stars found within align.tolerance
```

The file is a table with the alias of the catalog, and the row, ID and position of the
star in both catalogs. If a catalog has changed and a star is no longer the same, that
alignment fails and the message names the row. Saving a session writes `align.pairs` for
the catalogs that were aligned from their pairs; pairs that were only drawn, or added
after the fit, are kept in the file and come back in the window. For these catalogs
**Align all** repeats the last **Align from pairs**. The catalogs must fit in memory.

## An example

```toml
format = 1

[output]
directory = "results"            # relative to this file

[defaults]                       # every catalog, unless changed below
roles.x = "x"
roles.y = "y"
roles.magnitude = "mag"
read.null_values = { mag = [99.999] }

[profile.wfc3]                   # one per instrument or band
roles.band = "F606W"

[profile.acs]
roles.magnitude = "m814"         # only what differs
roles.band = "F814W"
wcs.pixel_origin = 1

[[catalog]]
file = "data/gaia_dr3.fits"
reference = true
roles.ra = "ra"
roles.dec = "dec"
roles.magnitude = "phot_g_mean_mag"

[[catalog]]
files = "data/*_wfc3_*.txt"      # all matching files
profile = "wfc3"

[[catalog]]
files = "data/*_acs_*.fits"
profile = "acs"

[[catalog]]                      # exception for one file
file = "data/ngc6752_acs_f814w_07.fits"
read.null_values = { m814 = [-99.0] }

[align]
tolerance = 0.05                 # arcsec on the tangent plane of the reference
degree = 3

[match]
radius_arcsec = 0.05

[combine]
outputs = { F606W = "WAVE(@F606W)", F814W = "WAVE(@F814W)" }
```

## How the values are found

- Every catalog takes `[defaults]`, then the profiles named by all its blocks,
  then the values written in its own `[[catalog]]` blocks, in the order of the file. Tables such as `roles`,
  `read` and `null_values` merge key by key; other values replace.
- `files` takes wildcards (`*`, `?`, `**` for subfolders), relative to the
  configuration file; matches are taken in alphabetical order. `exclude` removes
  files: a pattern without a folder matches file names (`*_07.txt`), one with a
  folder works like `files`. A file named by several blocks
  is one catalog, at the place of its first mention. Patterns never apply to the
  reference catalog.
- Exactly one catalog has `reference = true`.
- A role inherited from `[defaults]` or a profile that names a column missing
  from a file is skipped for that file, with a note. A role written in the
  catalog's own block must exist. Roles left unset are proposed from the column
  names, as in the GUI; `roles.x = ""` clears one on purpose.
- `[align]`, `[match]`, `[wcs]`, `[combine]` and `[performance]` hold the
  parameters of the manual pages for each step; a profile or a catalog block may
  change `align.*`, `match.*` and `wcs.*` for its own catalogs.
- Values given on the command line win over the file, which wins over the defaults.
- `include = ["instruments.toml"]` reads `[profile.*]` tables shared between projects.
- Expressions in `[combine]` name catalogs by alias (`ref.mag`; the alias is the
  file name without extension, or `alias = "..."`) or by band (`@F606W`), never by
  position.
- Unknown keys are errors, with the closest valid name suggested.

On Windows write paths with forward slashes or in single quotes
(`'C:\data\a.txt'`): inside double quotes a backslash starts an escape.

## Catalog keys

| Key | Meaning |
|---|---|
| `file` / `files` | one path, or wildcard patterns (only in `[[catalog]]`) |
| `exclude` | patterns removed from `files` |
| `name` | name in the job (default: the file name) |
| `alias` | name used in `[combine]` expressions |
| `reference` | `true` on the reference catalog |
| `profile` | a profile name, or a list applied in order |
| `id` | ID column; `""` for row numbers |
| `read.*` | how to read the file (below) |
| `roles.*` | column roles (below) |
| `align.*`, `match.*`, `wcs.*` | parameters for these catalogs only |

### `read.*`

| Key | Meaning |
|---|---|
| `format` | csv, tsv, whitespace, fits, parquet or hdf5; empty to recognise it from the file |
| `hdu` | FITS table: name or zero-based index |
| `dataset` | HDF5 table: path inside the file |
| `profile` | hugs for the HUGS catalog schema |
| `header` | true, false or 'auto': whether the first record holds the column names |
| `header_line` | line number (from 1) that holds the column names |
| `skip_lines` | lines skipped at the start of the file |
| `skip_footer` | lines skipped at the end of the file |
| `delimiter` | one separator character |
| `comment` | comment character (`''` for none) |
| `names` | column names, when the file has none |
| `preserve_text` | keep numbers as text, with their exact digits |
| `null_values` | missing-value markers per column, e.g. `{ mag = [99.999] }` |
| `find_null_values` | `true` (default) also looks for repeated markers such as 99.999 in the magnitude columns, as the import window does; `false` uses only `null_values` |

### `roles.*`

| Key | Meaning |
|---|---|
| `spatial` | positions used for alignment: sky (RA/Dec), xy (native columns) or none |
| `x`, `y` | native X and Y columns (e.g. pixels) |
| `unit` | unit of x and y, e.g. pixel |
| `ra`, `dec` | right ascension and declination columns (ICRS) |
| `ra_unit`, `dec_unit` | units of ra and dec, e.g. deg |
| `epoch` | position epoch, informational (e.g. J2016.0) |
| `magnitude` | magnitude column |
| `error` | magnitude uncertainty column |
| `band` | band label: catalogs with the same label are comparable (`@band`) |
| `priority` | column that ranks sources for the initial search (default: the magnitude) |
| `priority_exclude` | values of the priority column left out of the initial search |
| `pos_err` | positional uncertainties: `{ form, a, b, c, unit, percent, ra }` |
