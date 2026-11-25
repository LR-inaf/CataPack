# Building a combined catalog

Combination creates named output columns from an explicit object-association set.
Start with loaded catalogs and either a current matching/alignment result or
shared, meaningful external IDs. It is not an automatic transitive clustering
system across arbitrary input lists.

## Associate the inputs

In the desktop session the reference is `a` and the comparisons are `b`, `c`, … in
sidebar order (after `z`: `cat27`, `cat28`, …). Every comparison with the chosen
link (Matching or Alignment result) is included automatically; catalogs without it
are named in the result summary. *Explicit IDs* joins every session catalog.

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

| Expression / operation | Meaning |
|---|---|
| `a.mag` | Extract a named input column |
| `a.mag-b.mag` | Difference, or a color when the chosen bands justify it |
| `mag_[1-3]` | First valid magnitude in the ordered input range |
| `AVE(mag_[1-3])` | Average valid values |
| `WAVE(mag_[1-3]:err_[1-3])` | Inverse-variance weighted average |
| `N_PRESENT` | Number of input catalogs containing the object |
| Selection `IN2` | Keep objects present in at least two inputs |

Legacy physical-column references such as `C2_1` refer to columns by input/physical
position. Prefer named `alias.column` references for readable new recipes. Use
the supported CataComb expression language, not arbitrary Python. Missing values,
clipping and minimum counts affect statistics; inspect diagnostic columns. Explicit
photometry definitions require declared comparable band/system and an averaging
space; mathematical expressions do not infer those physical declarations.

Preview the recipe, then **Calculate all** and **Export result** for the full table.
Objects/block and numeric-work budget alter execution sizing, not object membership.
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
