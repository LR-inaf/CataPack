# Registering catalogs

Alignment estimates a transformation from **Comparison (moving)** to **Reference**.
It first discovers or accepts correspondences, then fits and refines a model.
Matching afterward searches again using a user-chosen radius and assignment policy.

## Select the coordinate problem

| Roles | Fitted reference plane | Result |
|---|---|---|
| Reference Sky, comparison XY | Reference TAN in arcsec | Registered pixels and derived RA/Dec |
| Reference XY, comparison XY | Native reference units, commonly pixels | Relative planar registration |
| Both Sky | Reference TAN in arcsec in the GUI | Relative celestial registration, initialized by sky seeds |

Set roles once in Catalogs; Alignment displays their applied summary. In the GUI,
both Sky roles use unique spherical seeds from the Matching radius; triangle
initialization is used for native inputs. Poor overlap, different passbands or
different depth can make initialization difficult even when most stars are valid.

A comparison aligned from its RA/Dec is projected on the tangent plane of the
reference before the fit, so that degree 1 is enough at any declination and across
RA 0. Rows without a position are left out of the fit and keep their place in the
results.

## Choose settings deliberately

| Setting | Effect | Useful starting point |
|---|---|---|
| Initial search tolerance | Distance used only to find the first, rough solution; blank uses the Fit tolerance | Generous, larger than the Fit tolerance, so an imprecise starting geometry still succeeds |
| Fit tolerance | Final pairing distance: only pairs within it are fitted and reported | A few times the expected centroid/registration error; TAN uses arcsec |
| Polynomial degree | Complexity of final spatial model | 1 (affine), then justify added terms from residual patterns and validation |
| Sample stars | Bound on triangle initialization sample | 80; use well-chosen priorities for differing catalog depths |
| Initialization | Unknown-correspondence discovery | `auto` tries local triangles then complete bounded triangles on failure |
| Outlier rejection | Candidate consistency check | `clip`; inspect whether an affine RANSAC consensus is appropriate |

`triangles` preserves the existing full-triangle initialization on a bounded sample.
`local` builds limited nearby-star triangles and uses affine RANSAC consensus.
`auto` falls back from a failed local initialization; it is not an exhaustive search
over all possible scientific models. All need sufficient overlap and an initial
geometry reasonably close to a similarity (scale, rotation and possible reflection).

`clip` fits, measures radial residuals and rejects large values using a robust
median/MAD rule. `ransac` first tests affine hypotheses against candidate pairs,
then the requested polynomial model is fitted with clipping. RANSAC alone does not
discover star identities. Severe non-affine distortions may conflict with its
affine-consensus assumption. Confirmed manual controls use their separate workflow.

## Run and assess

**Align all** applies the same settings to every comparison, each with its own column
roles, and continues when one fails: failures are summarised in the status bar and
marked in the sidebar. **A catalog whose alignment failed is left out of the later steps**
(matching, WCS and combination, also by ID) until it is aligned; it is named each time.
Under the results, the totals of all the catalogs are given as median (min; max), as in
`catapack run`. A catalog with its own values, from an opened
[job file](configuration.md), uses them instead of the fields: they are listed when it
is selected. **Reset fields** restores the default tolerance, degree,
sample, initialization and rejection without touching results. Run **Align catalogs**, then inspect the pair count, RMS, distribution across the
field, residual vectors and correspondence identities. Converged means that the
iterative assignment stabilized, not that the astrophysical interpretation is
correct. Sparse central controls cannot validate the outer field. A degree-5 model
should not be selected simply because its training RMS is smaller.

The same catalog-level API is available in scripts:

```python
from catapack import register_catalogs
registration = register_catalogs(detector, reference,
    moving_columns=("x", "y"), reference_sky=True,
    tolerance=0.05, degree=1, strategy="auto", max_stars=40)
model = registration.alignment.model
registered = registration.catalog
```

`align(moving_xy, reference_xy, ...)` is the lower-level planar-array API. It also
supports candidate pairs, RANSAC and ICP (`strategy="icp", initial_model=model`).
`register_catalogs` can explicitly opt into celestial seed pairs with an angular
`sky_seed_radius`; it does not secretly use moving RA/Dec for pixel discovery.
Pixel-only registration needs no celestial roles. Native-array inputs must be finite;
check missing or sentinel coordinates before fitting. The [API](api.rst) lists the
exact options for each entry point; disk and GUI controls expose subsets of them.

## Saving results

| GUI action | Product | Use |
|---|---|---|
| Save model | PlateTransform JSON, including attached TAN plane when available | Reapply the same polynomial mapping |
| Export transformed coordinates | Original comparison columns plus `x_aligned`, `y_aligned`, and celestial output when appropriate | Analyze or match registered sources |
| Solve / export WCS | Separately fitted standard TAN/TAN-SIP solution and validation | Interoperability with Astropy/FITS WCS |
| Matching → Export results | New search candidates, accepted matches and unmatched rows | Associations and ambiguity diagnostics |

A generic polynomial registration model is not automatically a valid SIP header.
The WCS action performs a separate fit. Reload original comparison data before
exporting another transformed catalog if output names already exist; CataPack
protects existing columns against accidental replacement.

## Auto-align: data-driven settings

**Auto-align** on the Alignment step chooses the settings from the data instead of
asking for them. Set a generous **Initial search tolerance** (or, if it is blank, **Fit tolerance**),
used only as the starting radius, and, if needed, **Auto-align up to degree**
(default 7, at most 9), then press **Auto-align**. When it finishes, the chosen
tolerance, degree, sample size, initialization and outlier rejection are written
into the fields, and the summary line reports the degree, tolerance, residual scale,
pair count and any warnings. Each comparison keeps its own chosen settings: selecting
another catalog in the sidebar shows that catalog's settings. **Auto-align all** does
the same for every comparison catalog. **Align catalogs** and **Align all** still use
the fields exactly as written, so Auto-align results can be fine-tuned and re-run;
only in a job opened with `align.auto = true` does **Align all** also choose the settings.

The same procedure is available from Python:
`catapack.auto_align(moving_xy, reference_xy, tolerance=..., unit=...)` runs the
two-pass Auto-align and returns the final `AlignmentResult` plus an
`AlignmentAdvice` with the chosen settings and the evidence behind them:

- **Pass 1** registers an affine model with an escalating initialization (60, 80,
  120 and 160 sampled stars, more trials, then local triangles) and accepts it only
  if the pairs found clearly exceed the number expected from chance coincidences,
  counted within the scale of the separations actually found (five times their
  typical value), so that a generous initial radius in a dense field is not mistaken
  for chance.
  `tolerance` is the initial search radius: generous values are fine. A radius that
  truncates the separations of true pairs (five times their typical value exceeds
  it), or keeps too few pairs for the degree study, is doubled up to four times while
  the extra pairs clearly exceed the extra chance pairs; the summary notes the
  widened value. In the GUI, sky-seeded runs start from at least the Matching radius
  that found the seeds, so a Fit tolerance narrowed by hand does not stop
  Auto-align.
- **Degree**: `select_degree` fits degrees 1 to 7 (`max_degree`, up to 9) on the
  pass-1 pairs with four Latin-square spatial folds, repeated on three shifted fold
  grids, so that every star has a held-out error for every degree. It keeps the lowest
  degree whose held-out RMS exceeds the best by no more than one standard error of the
  star-by-star (paired) difference, or 0.5%; degrees with fewer than ten pairs per term
  are skipped. The study table also reports how far each degree
  departs from the affine model over the whole catalog, including outside the
  fitted pairs.
- **Coordinate grid**: coordinates stored on a coarse grid (float32 RA is a 54 mas
  grid near 180°, or values written with few decimals) make residuals jump by whole
  steps, so a median absolute deviation underestimates their spread and true pairs one
  step apart would be clipped. The grid of both catalogs is detected, carried into the
  reference plane, and used as a per-axis lower bound of the residual scale and of the
  clipping spread; the summary notes it. The residual plots then show columns of
  points one step apart: that is the storage precision of the inputs, not a fit error.
- **Tolerance**: five times the robust held-out residual scale (never above the
  initial tolerance); **rejection**: RANSAC only for affine fits with more than 20%
  rejected candidates, otherwise clipping.
- **Pass 2** refines from the pass-1 model with these settings and re-assesses once
  on the refined pairs.

Only positions, optional sampling priorities and the plane unit are used. Review the
warnings: higher degrees can absorb real signals such as differential proper motions.
