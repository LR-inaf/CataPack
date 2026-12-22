# Configuration files

A configuration file is one text file (TOML) that describes a whole job: the
catalogs, how to read them, their column roles, the settings of every step and
where results go. The same file serves the command line, the Python API and,
later, the GUI sessions, so a job can be repeated exactly or shared.

```{note}
In this release a configuration file can be written and checked. Running a whole
job from it (`catapack run`) arrives in the next release.
```

## Start from the default file

```console
catapack -d job.toml
catapack config show job.toml
```

`catapack -d job.toml` writes a new file with every key, its default and an
explanation; lines starting with `#` are comments. `catapack -d` alone prints it
(`catapack -d > job.toml` works too). Read options that apply only to text files
(or only to FITS/HDF5), inherited from `[defaults]` or a profile, are skipped for
the other kind of file, with a note.
`catapack config show` checks the file and prints what CataPack will use: every
catalog with its final settings, each value commented with where it came from
(`defaults`, `profile acs`, `catalog #3`, `proposed`, `file`, `--set`, `default`).
`--set align.degree=3` changes a value for that command only; `--no-inspect` skips
opening the catalogs.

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
tolerance = 0.05
degree = 3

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
