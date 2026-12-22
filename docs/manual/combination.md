# Building a combined catalog

Combination creates named output columns from an explicit object-association set.
Start with loaded catalogs and either a current matching/alignment result or
shared, meaningful external IDs. It is not an automatic transitive clustering
system across arbitrary input lists.

## Associate the inputs

In the desktop session the reference is `a` and the comparisons are `b`, `c`, … in
sidebar order (after `z`: `cat27`, `cat28`, …). In a session opened from a job file they
keep the aliases of the file. Every comparison with the chosen
link (Matching or Alignment result) is included automatically; catalogs without it
are named in the result summary. *Explicit IDs* joins every session catalog,
except those whose alignment failed.

Use the current reference/comparison and optional additional catalogs with aliases
such as `a`, `b`, `c`. Aliases identify inputs in expressions; names are not inferred
from apparent similarity of filenames. For positional association select the
appropriate Matching or Alignment result. Explicit IDs require unique external IDs
with the same meaning across files; generated local row indices do not qualify.

| Join | Objects retained |
|---|---|
| reference | Every reference row; missing secondary measurements remain missing |
| common | Only objects present in every input |
| outer | Reference objects plus unmatched secondary objects |

Each combined object has at most one row per input. Many-to-many `all` matches
therefore need resolution before this operation. Outer joins do not invent
transitive identities among unmatched rows in different secondary catalogs.

## Define output columns

Choose an output name and an operation, or import semicolon-separated CataComb
expressions. **Add / update column** edits the recipe; it does not calculate or
write a catalog. Selecting an existing output definition allows editing it.
**Add band averages** adds one weighted mean per *Band / system label* declared in
Column roles (see [photometry](photometry.md)).

**Add input columns…** copies columns of the input catalogs unchanged, for example
every column of the reference next to your own expressions: choose a catalog, select
its columns (**All**, **None**), then the next catalog, and **Add columns**. Columns of
the reference keep their names; those of `b`, `c` … get the alias as suffix (`mag_b`),
and repeated names get a number. Copies keep their type (text stays text) and never
add an `_ERR` column: copy the uncertainty column as well. **Objects to retain**
chooses the rows: `common` for matched objects only, `reference` for every reference
row with empty comparison columns where there is no match. From Python,
`input_column_specs({"a": [...], "b": [...]}, catalogs)` returns the same column
definitions.

While you type an expression a list of suggestions opens: after `a.` the columns
of catalog `a`, after `@` the declared bands, inside `{…}` column names, elsewhere
functions, aliases and column names. It narrows as you type (names starting with
the typed text first, then names containing it). **Tab** or **Enter** inserts the
highlighted entry, the arrows choose another, **Esc** closes the list.

### Referring to columns in many catalogs

| Reference | Meaning |
|---|---|
| `a.mag` | Column `mag` of catalog `a` |
| `mag` | Column `mag` of every catalog that has it |
| `mag_[1-3]` | Column `mag` of catalogs 1 to 3 (order of the sidebar) |
| `@F606W` | In every catalog, the magnitude whose Column roles declare band `F606W` (any column name; `` @`V (Vega)` `` for other characters) |
| `{sharp,shp,SHARP}` | In every catalog, the first of these column names that exists |
| `@F606W_[1-5]`, `{sharp,shp}_[2-4]` | The same, restricted to a range of catalogs |

Outside a function a list gives the first valid value in catalog order. Inside a
function that combines measurements, arithmetic applies **catalog by catalog**,
so no lambda is needed: `AVE(10^(-0.4*@F606W))` averages fluxes and
`AVE(@F606W - @F814W)` averages the colour of each catalog (two lists are paired
by catalog; catalogs missing from one of them do not contribute).

### Functions

| Function | Result |
|---|---|
| `AVE`, `WAVE` | Mean; inverse-variance weighted mean (the plain mean without uncertainties) |
| `MEDIAN`, `MIN`, `MAX`, `SUM` | Median, minimum, maximum, sum of the valid values |
| `QSUM` | Square root of the sum of squares, e.g. errors added in quadrature |
| `STDEV`, `WSTDEV`, `NMAD` | Scatter: standard deviation, weighted, robust (1.4826 × median absolute deviation) |
| `STERR`, `WSTERR` | Standard error of the mean from the scatter |
| `CHI2R` | Reduced χ² of the measurements about their weighted mean |
| `COUNT` | Number of valid measurements |
| `SQRT`, `ABS`, `EXP`, `LOG`, `LOG10`, `LOG2` | Mathematical functions; `^` raises to a power |
| `N_PRESENT`, `ID`, `NS` | Catalogs containing the object, association ID, presence bit mask |

Clipping σ, minimum measurements and **Average in** (magnitude or flux) apply to
the functions that combine measurements. `^` keeps the legacy left associativity:
`2^3^2` is `(2^3)^2`. Selection `IN2` keeps objects present in at least two
inputs. Use the supported expression language, not arbitrary Python.

### Uncertainties and `_ERR` columns

Uncertainties are optional. Each catalog's magnitude is paired with the
*Uncertainty* of its Column roles; other columns are paired in the
**Uncertainties** field as `measurement=uncertainty` (for example `I=eI`), in every
catalog that has both. Weighted functions also accept explicit lists,
`WAVE(a.mag, b.mag : a.err, b.err)`; a column right after the measurement is used
only when its name looks like an uncertainty (`err`, `sig`, `unc`, `e<name>`).

When every measurement an output depends on has an uncertainty, the output gets a
`<name>_ERR` column with the first-order propagated uncertainty: catalogs are
assumed independent, and a measurement used twice is correlated with itself
(`a.mag*a.mag` gives `2|m|σ`). Outputs that measure dispersion or count values
(`STDEV`, `NMAD`, `CHI2R`, `COUNT`, comparisons) have no `_ERR` column; output
names ending in `_ERR` are reserved for them.

Legacy physical-column references such as `C2_1` refer to columns by input/physical
position; prefer named references for readable new recipes. Missing values,
clipping and minimum counts affect statistics; turn on **Detail columns** to inspect them.
Repeated missing-value markers such as 99.999 in magnitude and uncertainty columns are
missing values, never measurements (see [Catalogs](catalogs.md)).

The result holds `object_id`, each catalog's source ID (`a.__id`, `b.__id` …), your
output columns and their `_ERR` uncertainties. **Detail columns** (saved with the
recipe; `detail_columns=True` in Python) also adds each catalog's source row
(`a.__row` …) and, for every output, the statistics diagnostics: value, error, scatter,
reduced χ², input/used/rejected counts and which measurements were used
(`name.__stat1_value`, `name.__stat1_n_used`, `name.__stat1_used_1` …).

Preview the recipe, then **Calculate all** and **Export result** for the full table.
Objects/block and numeric-work budget alter execution sizing, not object membership.
Leave Objects/block blank to derive it from the working memory (automatic by
default, see [Working memory](large-catalogs.md#working-memory)); a number typed there
takes precedence. On the command line the same pair is
`run-recipe --rows-per-block` (formerly `--batch-size`, still accepted) and
`--working-memory-mb`.
Input catalogs, association indices and collected outputs still occupy memory.

## Save the right artifact

**Save recipe** preserves output definitions, filters, settings, associations and
source fingerprints/read options. It references input files instead of bundling
them. Reopening verifies unchanged inputs and applicable roles before restoring
links. Keep those sources and any CSV sidecars available. **Export result** writes
the computed output table and diagnostics; it does not preserve the full recipe.

```python
from catapack import AssociationSet, CombinationRecipe
objects = AssociationSet.from_links({"a": reference, "b": detector},
                                   {"b": matches}, join="common")
recipe = CombinationRecipe([
    {"name": "reference_mag", "expression": "a.mag"},
    {"name": "comparison_mag", "expression": "b.mag"},
    {"name": "difference", "expression": "a.mag-b.mag"}])
combined = recipe.execute(objects)
combined.write("combined.parquet")
```

`execute()` collects its result. Use `iter_batches()` or `write_dataset()` when
output should remain bounded, and [disk associations](large-catalogs.md) when input
row access must remain on disk. See the executable tutorial for an end-to-end example.
