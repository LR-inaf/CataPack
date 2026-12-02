# Methods and interpretation

## Coordinates and projection

ICRS RA/Dec are spherical angles. Equal RA differences do not represent equal
on-sky distances at different declinations. CataPack converts declared angular
units to degrees for celestial operations; a unit declaration does not perform
precession, equinox conversion or proper-motion propagation.

For a field centered at (α₀, δ₀), TAN projects the sphere onto a tangent plane.
With angles in radians and Δα = α − α₀:

```text
D = sin(δ₀) sin(δ) + cos(δ₀) cos(δ) cos(Δα)
ξ = cos(δ) sin(Δα) / D
η = [cos(δ₀) sin(δ) − sin(δ₀) cos(δ) cos(Δα)] / D
```

Convert these angular plane coordinates to arcseconds with 206264.806... arcsec/rad.
TAN is a local projection, not a globally undistorted flat sky. Original-sky
matching uses great-circle distance; planar matching uses Euclidean distance in
its declared plane. Both require sensible input geometry, but their thresholds
are not identical definitions at arbitrary field size.

![Coordinate workflow](_static/coordinate-workflow.svg)

## Discovery, model, rejection and assignment are separate

**Discovery** identifies candidate star correspondences. Bounded triangle samples
use geometric invariants to propose scale/rotation/reflection hypotheses. Local
triangles limit neighbor combinations. Sky-seed matching is appropriate only when
both selected inputs already have consistent declared sky positions. Manual
controls are explicit user confirmations, not discovered hypotheses.

**Model:** degree 1 is affine (translation plus a general 2×2 linear mapping).
The total-degree polynomial basis begins `1, x, y, x², xy, y², ...` after input
centering/scaling, up to degree 9. A degree d model has `(d+1)(d+2)/2` terms per
output axis (55 at degree 9); plan on about ten well-distributed pairs per term.
Rank deficiency or near-collinearity can make a fit invalid despite numerous pairs.

High degrees are useful to describe or inspect the distortion of an imperfectly
calibrated instrument, but they have two limits. A polynomial is constrained only
where the fitted pairs lie: each model records the convex hull of those pairs as
its *valid domain* (the bounding box for streamed disk registrations), and sources
outside it are reported as extrapolated — with a reference covering part of the
comparison field this can be most of the catalog, and high-order terms grow very
fast there. Outside the domain a model of degree > 1 is therefore continued rather
than evaluated: the affine fit of the same pairs carries the positions, plus the
departure from it measured at the nearest domain boundary point, continued along its
tangent for extent/(2·degree) and held constant beyond. Positions stay continuous at
the boundary and grow only linearly away from it, instead of by many degrees for a
small deep reference and a wide comparison. `PlateTransform.extrapolation =
"polynomial"` evaluates the polynomial everywhere. And a flexible polynomial fits any smooth residual field, including
real signals such as a spatially varying mean proper motion between epochs; with no
epoch propagation those are absorbed into the "distortion". Check residuals on stars
not used in the fit before trusting a high degree. Note that a single global
polynomial cannot represent the gap between the chips of a two-chip detector.

The WCS export keeps its own TAN-SIP order, limited to 2–5 by the FITS SIP
convention and fitted separately; it does not inherit the alignment degree.

**Rejection:** radial residual is `r = sqrt(Δx² + Δy²)`. Iterative clipping uses a
threshold based on `median(r) + sigma × robust_scale`, where robust_scale uses
`1.4826 × median(abs(r − median(r)))` with a numerical floor. RANSAC repeatedly
fits small nondegenerate affine hypotheses, tests consensus within a plane-unit
threshold and selects a sufficiently large consistent set before polynomial
refinement. The subsequent fit still clips. A recorded seed makes random trials
repeatable; it cannot make unsuitable correspondences scientifically correct.

**Assignment:** unique, greedy and all decide which neighbors to retain after
radius search. They do not change the geometry or fit a model. ICP instead refines
an existing approximate transformation by alternating nearby-pair selection and
fit; without a good initial estimate it can converge to the wrong association.

## Probabilistic counterparts

A fixed radius accepts every neighbor inside it, true or not. The probabilistic
model instead gives each candidate a posterior probability of being the same
source, so that the matches can be accepted at a stated fraction of expected false
matches. Only positions are required; it works for catalogs from any instrument.

For a reference source *i* and a comparison candidate *k* at offset **d**:

- **Same object:** **d** follows a bivariate Student-t with scale matrix
  Σ = s²(Σ_ref + Σ_cmp) + τ²I and ν degrees of freedom (a Gaussian when ν = ∞),
  truncated to the search radius. Σ_ref and Σ_cmp are optional declared positional
  covariances, in any form (per-axis, circular, radial RMS, confidence radius,
  error ellipse; RA errors in angle, α cos δ or seconds of time). Without them,
  τ is fitted from the candidates, per quantile bin of the comparison magnitude
  when magnitudes are supplied. With them, their scale s and a systematic τ are
  fitted, so wrong declared errors are recalibrated rather than trusted.
- **Chance neighbor:** a Poisson process with the local density of the comparison
  catalog around the reference source: a k-nearest-neighbor estimate (k = 30)
  corrected for the part of the neighborhood outside the comparison footprint
  (an occupancy grid with enclosed holes filled), floored at 10% of the global
  density.
- **Posterior** (Sutherland & Saunders; NWAY): with likelihood ratio LR = f/ρ and
  the prior π, the fraction of reference sources inside the comparison footprint
  that have a counterpart,
  P(k | i) = π LR_ik / [(1 − π) + π Σ_l LR_il].

**Coordinate grids.** Catalogs that store positions with limited precision (for
example RA and Dec in single precision: 55 mas steps in RA near 180°) make true
pairs differ by zero or whole grid steps. The grid of each coordinate column is
detected from the values themselves, and its rounding variance (step²/12 per
catalog) is a lower bound on the scatter of each axis, so pairs one step apart remain
plausible instead of being rejected as outliers.

**Elliptical scatter.** With at least 300 likely counterparts the scatter of true
pairs may also be an ellipse (a fitted shape of unit area and its orientation),
kept only when the likelihood improves clearly; elongated PSFs, axis-dependent
errors or coordinate grids produce it.

π, τ (or s and the systematic term) are fitted by EM on the candidates. Student-t
tails are tried (ν from 30 down to 1.5) only when there are at least 300 likely
counterparts, and kept only when the likelihood improves clearly; heavy tails are
common between real catalogs (blends, centroid outliers, residual proper
motions). The search radius is six core scales, extended to contain 99% of a
fitted heavy tail (at most 15 core scales). With fewer than 30 likely
counterparts nothing is calibrated: the supplied σ is used and the result says so.

**Acceptance.** Posteriors are first normalized on the comparison side, so that no
comparison source is claimed more than once in expectation, and pairs are assigned
one to one by decreasing probability. Then the largest set of assigned pairs whose
expected false fraction Σ(1 − P)/N does not exceed α is accepted (a Bayesian false
discovery rate). **Null test:** the comparison catalog is shifted by three search
radii in eight directions and matched again with the fitted model; every pair
accepted there is a chance acceptance, independently of the model's own Σ(1 − P).

Matching is directional: the reference is the catalog whose sources receive a
counterpart or none. Positions are compared as supplied (no epoch propagation).

## Statistics and scientific caution

Component RMS is `sqrt(mean(Δx²))` or `sqrt(mean(Δy²))`; it includes a mean offset.
The p95 separation is the distance below which 95% of the evaluated pairs fall.
Always identify which pairs supplied a statistic: training, accepted matches or
held-out validation. An extremely small training RMS can result from overfitting.

Measured inter-epoch offsets contain centroid errors, reference errors, optical
and reduction distortions, registration errors and potentially real stellar
motion. An alignment can absorb population motion or distortion into its fitted
coefficients. Dividing a residual by an epoch difference alone is not a validated
proper-motion solution. This release does not do that calculation automatically.

Registration against a supplied reference inherits its limitations. Independent
WCS holdout tests the mapping on reserved pairs, conditional on correct discovery;
it does not certify external reference accuracy. Finite extrapolations outside
the calibration hull need separate validation. Missing validation is not a pass.

## Photometric statistics

For valid comparable measurements, inverse-variance weighting uses `wᵢ = 1/σᵢ²`,
mean `Σ(wᵢ xᵢ)/Σwᵢ`, and propagated mean error `sqrt(1/Σwᵢ)` in its working space.
Flux-space averaging propagates magnitude errors into flux and back. Observed
scatter, propagated error and systematic uncertainty are distinct. Neither clipping
nor an output error estimate calibrates different filters or removes correlated
systematics. See [photometry](photometry.md) before averaging catalogs.

Output uncertainties (`<name>_ERR`) are first-order: `σ² = Σₖ (∂f/∂xₖ)² σₖ²` over
the measurement columns `xₖ` the output depends on, with derivatives taken after
clipping (the weights `wᵢ/Σw` for means, the selected value for the median,
minimum and maximum). Measurement errors of different columns are assumed
independent; a column used twice contributes coherently. Strongly non-linear
expressions with large errors are only approximated.

## Further reading

- [Astropy WCS fitting](https://docs.astropy.org/en/stable/api/astropy.wcs.utils.fit_wcs_from_points.html)
- [Astropy coordinate matching](https://docs.astropy.org/en/stable/coordinates/matchsep.html)
- [SciPy cKDTree](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.cKDTree.html)

These external references complement the local manual. CataPack implements its own
registration/assignment workflows; listing a library does not imply identical
defaults or that an external RANSAC implementation is called.
