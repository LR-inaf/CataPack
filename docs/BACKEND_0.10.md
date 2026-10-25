# Registration, WCS and disk workflows (0.10 / GUI 0.10.1)

All scientific operations are public Python functions, also used by the CLI and GUI.
No operation propagates epochs or estimates proper motion.

## Detector catalog to celestial reference

```python
from catapack import read_catalog, SkyColumns, solve_wcs

reference = read_catalog("reference.csv", sky=SkyColumns("ra", "dec", "icrs"))
detector = read_catalog("detector.csv")  # only x/y required; no ID required
solution = solve_wcs(detector, reference, pixel_origin=1,
                     tolerance=0.5, strategy="auto", sip_degree=None)
solution.write("new-wcs-solution")
calibrated = solution.transform(detector)
```

`pixel_origin` is required: 0 for zero-based positions, 1 for FITS positions. The
coordinate convention cannot be discovered reliably from a catalog alone.
`tolerance` is the correspondence radius in the reference TAN plane, in arcsec.
When discovering pairs, `moving_priority` and `reference_priority` may be numeric
arrays ranking bright/quality stars (lower first); filter known sentinels explicitly.
From GUI 0.10.2, set Sampling priority for each input in Catalogs → Column roles
and optionally enter comma-separated Ignore priority values. For example, the
supplied NGC6749 detector catalog has missing F606W measurements coded as 0;
use m6061c(6) with 0 ignored and reference gmag. This masks only the priority array;
all original measurements and rows remain available to refinement/photometry.
Blank priority uses spatial sampling, which can fail when the two catalogs have
very different density or footprints. Assigning a photometric magnitude alone does
not necessarily configure a sampling priority; verify the applied-role summary.
Non-finite priorities are always excluded from initialization; if too few finite
stars remain, the solver fails explicitly rather than sampling invalid ranks.
The solver never reads a moving catalog's declared RA/Dec to discover pixel matches.

TAN is the default. Request SIP explicitly with `sip_degree=2..5`; additional
coefficients require additional well-distributed independent stars. Rank-deficient
geometries fail. A more complex model is not automatically a better model.

Twenty percent of candidate pairs are held out with reproducible spatial strata.
Training clipping does not use held-out sky positions. The report distinguishes
training residuals, holdout RMS/median/p95, coverage, and optional final refit on all
retained pairs. Validation is conditional on correct correspondences; it is not an
independent absolute astrometric calibration. Insufficient pairs produce unavailable
validation. With no `validation_threshold`, `accepted` stays `None`. With a threshold
in arcsec, acceptance means holdout p95 is below that threshold. A failed threshold
does not destroy the diagnostic solution; callers must check the result before use.

Outputs include `ra_wcs`, `dec_wcs`, `wcs_valid` and `wcs_extrapolated`. Input columns
and stable source rows are preserved. Finite extrapolated predictions are flagged,
not certified. `write()` creates a new directory with `wcs.fits`, exact-ID `pairs.csv`
and `report.json`. Use `AstrometricSolution.load()` to reload it. This is a standalone
WCS header, not a modification of an image. `iter_batches(source)` applies it without
collecting the transformed catalog in RAM.

The CLI equivalent is `catapack solve-wcs detector.csv reference.csv new-solution
--pixel-origin 1 --tolerance 0.5`. Use `--moving-profile hugs`, priority options and
`--sip-degree` as necessary. The main Alignment tab has **Solve / export WCS…**. In GUI 0.10.1 the native X/Y
mapping comes from Catalogs → Column roles, even if Sky is the active alignment
reference. Configure the roles once after import and click Apply column roles;
Alignment, manual fitting and Photometry reuse them. Display plane selects only
plot representation. Roles are preserved in exported catalog metadata.

## Registration strategies

`register_catalogs()` is the catalog-level interface; `align()` remains the planar
array API. Pixel/pixel needs no sky roles. For pixel/sky, declare reference
`SkyColumns` and set `reference_sky=True`. Sky/sky may explicitly request
`sky_seed_radius=0.3*u.arcsec`. Native RA-wrap fitting is guarded in seeded mode;
use TAN inputs across the wrap.

- `strategy="triangles"`: compatible initialization using bounded complete triangles.
- `strategy="local"`: bounded local-neighbor triangles and affine RANSAC consensus.
- `strategy="auto"`: local initialization, then complete triangles on failure.
- `strategy="icp", initial_model=model`: refine a supplied approximate transform.
- `rejection="ransac"`: robust affine consensus from supplied candidate pairs,
  followed by the requested polynomial refinement. These are not fixed manual controls.

`random_state=0` makes RANSAC repeatable. Thresholds are in reference-plane units.
Manual controls continue through `align_from_pairs()` and retain their fixed meaning.
For CLI ICP, supply `--strategy icp --initial-model model.json`.

## Large catalogs

```python
from astropy import units as u
from catapack import open_catalog, SkyColumns, crossmatch_to_disk

a = open_catalog("a.parquet", sky=SkyColumns("ra", "dec", "icrs"))
b = open_catalog("b.csv", sky=SkyColumns("ra", "dec", "icrs"))
result = crossmatch_to_disk(a, b, "new-match-result", radius=0.3*u.arcsec,
                            working_memory_mb=256, policy="unique", workers=1)
for accepted in result.iter_batches(batch_size=20000):
    print(len(accepted))
```

The SQLite result contains all candidates and global assignments. `kind` can be
`matches`, `candidates`, `unmatched_left` or `unmatched_right`; `get_pair()` retrieves
a positional pair. CSV export streams. Source IDs, original rows and exact external
IDs are retained; no many-to-many decision is made separately inside a partition.
The coordinate index uses adaptive partitions of Cartesian unit vectors, including
exact distance checks across leaf boundaries, poles and RA=0.

The working budget controls explicit numerical buffers and SQLite cache; it does
not cap the OS file cache, caller-resident DataFrames or arbitrary-width string
columns. `max_candidates` bounds candidate explosion; dense all-to-all matches
still require proportional disk space or fail explicitly. Intermediate files are
in a sibling staging directory; output must be a new directory. Cancellation closes
memory maps and removes staging data. No automatic resume after interruption.

`DiskCatalog.create(source, new_directory)` stores bounded Parquet blocks and
`get_rows(positions)` fetches selected original positional rows. This supports GUI
inspection and `DiskAssociations.from_matches(stores, links, directory)` for N
catalogs with reference/common/outer joins. Only one-to-one accepted links are
valid. Source row-order/ID fingerprints prevent applying links to reordered stores.
`associations.combine(recipe)` streams the same CataComb recipes as the memory API,
including stable global object IDs. It reads complete bounded Parquet blocks for
selected rows; wide catalogs should use smaller cache blocks.

`register_sources()` caches sources, initializes from bounded samples and refines
all unique correspondences via streaming QR least squares. It accepts an initial
model for ICP, or brightness-priority column names for sampling. Without priorities,
reservoir samples may contain too few common stars; an explicit failure is preferable
to a false registration. Current disk registration uses fixed-radius rejection,
unique assignments, and no robust globally estimated uncertainty model. Its convergence
flag does not validate astrometry. `iter_pairs()` and `iter_transformed()` stream
results. Sky references are fitted in TAN arcsec. Source registration does not itself
export a standard TAN/SIP WCS; use the in-memory `solve_wcs` calibration on an
appropriately selected calibration subset, then apply its solution in blocks.

CLI: `match --disk --working-memory-mb 256 ...` and `align --disk ...`. The Catalogs
tab also offers **Large catalogs / disk workflow…**: explicit source previews,
post-preview column roles, disk processing and inspection of the first 150 accepted
pairs. It uses its own fields/residual viewer and does not populate the main in-memory
catalogs. Sky roles in this dialog are explicitly ICRS degrees. Main-workflow unit
controls remain available for other units. This first disk GUI does not expose
combination recipes or WCS fitting; those are available through the Python APIs.

## CPU, GPU and portability

`workers=1` is reproducible and conservative; `-1` enables all available CPU threads
for KD-tree queries. Numerical fitting uses one BLAS thread to avoid nested thread
pools. Worker count does not alter assignment policy or tie breaking. GPU is deferred
until a representative benchmark demonstrates a benefit after transfer costs.

The package contains no native extensions of its own. Normal installation includes
FITS, Parquet and HDF5 dependencies. `pip install path/to/catapack-0.10.0-py3-none-any.whl`
installs the prepared local distribution; no public PyPI release is claimed.
Tkinter comes from the Python distributor, sometimes through `python3-tk` on Linux.
API/CLI remain usable without it. Wheel/sdist build and Windows checks are local;
the CI matrix prepares Python 3.10–3.14 tests on Windows/Linux/macOS. Those jobs still
need to run in a GitHub repository before cross-platform verification can be claimed.
No artifacts are uploaded by the workflow. Public naming and license selection
remain prerequisites for publication.


## Common-plane matching (0.11)

After automatic or manual registration, GUI Matching defaults to Auto and searches
the transformed comparison in the reference fit plane. Pixel/pixel distances are
pixels; TAN distances are planar arcseconds. This is a new radius search, with its
own unique/greedy/all decisions; accepted pairs may differ from the fitted subset.
Original sky explicitly uses input positions before fitting. Native plane is an
explicit declaration that both assigned X/Y mappings already share a frame/unit;
registration is required otherwise. Radius and distance units are shown in the GUI
and saved in the manifest. A new registration invalidates prior aligned-plane
matches and derived photometry. Additional GUI combination inputs still require a
common ICRS frame or explicit links through the API; their angular search never
reinterprets the current pixel radius as arcseconds.

```python
from catapack import register_catalogs, crossmatch_planar
registered = register_catalogs(moving, reference, tolerance=0.3)
matches = crossmatch_planar(reference, moving, radius=0.5, unit="pixel",
    left_columns=("x", "y"),
    right_xy=registered.catalog.table[["x_aligned", "y_aligned"]].to_numpy(float))
```

For a celestial reference, set reference_sky=True during registration and pass
`left_xy=registered.alignment.model.reference_plane.project(*reference.coordinates_deg())`
and `unit="arcsec"` to the planar search. The planar result retains the original
Catalog bindings for AssociationSet/photometry, and readonly snapshots of searched
coordinates for residual inspection. Its distance/residual fields use the declared
unit, not an artificial separation_arcsec. Table export includes searched positions
and frame/model provenance when supplied; raw inputs and sky mappings are unchanged.

CLI example after exporting the transformed comparison:
`catapack match reference.csv aligned.parquet --plane --radius 0.5 --unit pixel
--right-x x_aligned --right-y y_aligned --output new-matches`.
Use --left-x/--left-y for nonstandard native column names. --disk streams inputs
through crossmatch_planar_to_disk without collecting the result table in memory.
Spherical crossmatch/--frame icrs --radius-arcsec behavior is unchanged.
