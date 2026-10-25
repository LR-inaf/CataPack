# Import tables before assigning scientific roles

Import requires only the file format/schema and optional HDU/dataset. The GUI
assigns ID and ICRS coordinate roles afterward from the loaded columns, including
additional combination catalogs. Existing API calls that declare roles while
reading remain supported. The HUGS profile retains its documented ID default.

`Catalog(..., id_column=None)` allocates a collision-free `_catapack_row_id`
column from zero-based original source rows. IDs remain strings as required by
the existing exact-ID contract; `source_rows` is the integer range. These local
indices survive batches, subsets and exports, but cannot drive cross-catalog
ID joins. Matching and explicit row links work without an external ID.

`Catalog.with_columns(id_column=..., sky=...)` assigns roles without changing
source identity or row order. Omitted arguments preserve the current role;
explicit `None` selects local row IDs or removes the sky declaration. A synthetic
ID column is removed when replaced by a physical ID. Invalid IDs (missing,
floating-point) remain errors. GUI role changes clear stale associations,
alignment, residuals and combination bindings while retaining extra inputs.

Unmapped text imports preserve field text, including leading zeros and large
integers. Numeric operations parse only requested measurement columns; selected
identifiers never enter arithmetic. Binary tables retain native types. Explicit
ID imports retain prior type inference unless `preserve_text=True` is requested.
This favors lossless late assignment over eager inference; raw text may require
more memory. Source descriptors retain original import options and post-import
roles so recipe verification can reproduce the exact table and its dtypes.

Text measurement pairs compare numerically when both fields parse as numbers;
other text pairs compare lexically. Boolean selections interpret True/False
and numeric fields per record (finite nonzero numbers are true), with ordinary
nonempty text retaining its text truth value. These rules never depend on the
records present in a processing block. Selected IDs always retain text semantics.

Acceptance: import ID-free data in every supported format, stable batched row
IDs, exact late IDs, optional sky matching, guarded ID joins, repeatable recipes,
and GUI role selection from loaded schemas with stale-result invalidation.
