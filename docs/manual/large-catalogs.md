# Large catalogs and disk workflows

The main GUI loads full catalogs into memory, although its tables/plots show only
bounded previews. A drawing cap is not out-of-core processing. For inputs too large
for that workflow, open **Catalogs → Large catalogs / disk workflow** or use the
file-source API.

## The separate GUI workflow

1. Enter each file path and use **Preview file**. This reads at most 150 records
   and enables selectors populated from that schema. Preview both paths again if
   you change them. Main import options are reused only for the same file path.
2. Assign optional ID and the coordinates required by the operation. This dialog
   accepts sky columns already in **ICRS degrees**; there are no angular-unit
   controls. Convert other units first or use the main workflow.
3. Choose an operation and its radius/tolerance:

| Operation | Reference | Comparison | Threshold unit |
|---|---|---|---|
| Sky match | RA/Dec | RA/Dec | Great-circle arcsec |
| Pixel → pixel | X/Y pixels | X/Y pixels | Reference pixels |
| Pixel → sky | RA/Dec | X/Y pixels | Reference TAN arcsec |

4. Assignment unique/greedy/all applies to **Sky match**. Registration uses unique
   pairs, bounded local initialization and an affine refinement by default; this
   dialog does not expose every in-memory strategy or output a standard WCS.
5. Check the working memory in MiB (blank for automatic; see [Working memory](#working-memory))
   and **Run to new folder**. Ensure
   room for caches, indices, candidates and results. Existing targets are protected.
6. Inspect the bounded pair/plot sample. Full data remain on disk, separate from
   main GUI catalogs; selecting a pair does not load the complete result table.

## Python processing

`CatalogSource` describes a file without collecting all its records.
`open_catalog()` returns a suitable source; `iter_batches()` reads selected columns
in blocks. `DiskCatalog` creates Parquet caches with row access. `DiskMatchResult`
iterates accepted pairs without loading all candidates.

```python
from astropy import units as u
from catapack import open_catalog, SkyColumns, crossmatch_to_disk
sky = SkyColumns("ra", "dec", "icrs")
a = open_catalog("reference.csv", sky=sky)
b = open_catalog("sky-comparison.csv", sky=sky)
result = crossmatch_to_disk(a, b, "new-disk-matches",
    radius=0.05*u.arcsec, policy="unique", workers=1)
for pairs in result.iter_batches():
    print(len(pairs))
```

For common-plane data use `crossmatch_planar_to_disk`; inputs must already share
the declared plane. For registration from file sources use `register_sources` and
inspect its `iter_pairs()` / `iter_transformed()` output. It follows the rules of the
alignment in memory (nearest one-to-one pairs, 3-sigma clipping), so the result is the
same. Disk initialization uses
bounded samples; a small overlap can be missed by a poor sample, so consider
meaningful priority columns or a supplied initial model. Function signatures in
the API specify which settings apply to each disk entry point.

`DiskAssociations` provides row-based input access for combination. Use its
`combine()` iterator and the recipe's streaming outputs to avoid collecting the
complete combined catalog. An in-memory `AssociationSet` or `execute()` can still
be unsuitable even if matching itself ran on disk.

## Working memory

One setting, the **working memory** in MiB, sizes the blocks of every step: reading
files, matching, registration and combination, in memory or on disk. Blocks change
speed and peak memory only; the results are the same with any block size.

Left empty, the working memory is **automatic**: one eighth of the memory CataPack
may use, at least 256 MiB. That memory is the computer's RAM or, on a shared server,
the memory limit of the job (Linux cgroups, as set by SLURM or containers), whichever
is smaller. A laptop with 16 GiB uses 2 GiB; a server job limited to 256 GiB uses
32 GiB. Set a number to use more or less; there is no upper limit. A number of
**rows per block**, when given, takes precedence over the memory.

| Interface | Working memory | Rows per block |
|---|---|---|
| GUI | **View → Working memory…**, remembered between sessions; the same value appears in Large catalogs and Combination | Combination: Objects/block |
| CLI | `--working-memory-mb` on every command that reads data | `--rows-per-block` |
| Python | `catapack.set_working_memory(4096)` for the session, or `working_memory_mb=` on disk functions, matching and recipes | `set_working_memory(..., rows_per_block=...)` or `batch_size=` |

Matching results and recipe plans record the memory and block size they used
(`working_memory_mb`, `batch_size`). `catapack.working_memory_settings()` shows the
current session values.

## Resource and correctness limits

Working memory is a target for numeric buffers, **not a hard limit on total process
RAM**. Candidate explosion in crowded fields can dominate storage and runtime.
Use a scientifically justified radius, candidate limits, sufficient temporary disk
space and cancellation callbacks. `workers=1` is the portable default; supported
KD-tree queries can use `-1` for available CPUs. More workers do not guarantee a
proportional speedup, and this release has no GPU mode.

Candidate counts and ambiguity decisions are global; partitions must not decide
unique/greedy assignments independently. Celestial search uses 3D positions to
avoid a discontinuity at RA=0 or the poles and checks actual angular distances.
Protect the source files during a running job. Cancel requests are checked at
safe points; a single underlying operation may take time to return.

The small tutorial demonstrates these APIs, not a 10-million-row memory guarantee
for arbitrary data. Resource reports apply only to their documented data, machine
and versions. Choose budgets from measurement rather than total row count alone.
