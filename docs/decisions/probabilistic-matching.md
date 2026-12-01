# Probabilistic, provider-agnostic matching (design, before implementation)

Status: model and diagnostics implemented (`catapack.probabilistic`:
`counterparts_planar`, `counterparts_sky`, `ProbabilisticMatch`); acceptance mode in
matching and the GUI follow. A fixed radius with `unique`/`greedy`/`all` remains
available and remains the default; this adds an optional acceptance mode set by
**Matching → Optimal parameters**.

Implementation choices that refine this note: the cross-density is floored at 10% of
the global value, not at the global value (a full floor would inflate the chance term
in the sparse outskirts of a cluster field); ν is chosen from a grid (30 … 1.5) by
likelihood, only with ≥ 300 likely counterparts and a gain Δ log L > 2; the search
radius is 6 core scales, extended to the 99% radius of a fitted heavy tail (≤ 15 core
scales); `sigma_used` is the core scale (σ for a Gaussian). Positional-uncertainty
roles (all forms above) are available in Column roles; native comparison errors are
propagated through the alignment's Jacobian. Two extensions came from comparing with the
legacy CataPack on real catalogs: coordinate grids (e.g. float32 RA, 55 mas steps) are
detected and their rounding variance bounds the scatter per axis from below (not added: two
roundings on one grid are not independent of offsets smaller than the step); and the
empirical scatter may be elliptical (unit-determinant shape, ≥ 300 likely pairs, kept for
Δ log L > 2). Not yet implemented: the transform's own
prediction variance and the inflation outside its valid domain, the
magnitude-dependent chance term q(m)/n(m), the companion excess, the global
assignment option and the disk path.

## Requirement: no dependence on a data provider

CataPack must match heterogeneous catalogs from any instrument or survey. The model
uses only quantities the user declares through column roles, or quantities estimated
from the two catalogs being matched. No column name, error convention, magnitude
system or survey property is hard-coded; richer inputs (per-source errors, magnitudes)
may improve the result, but the method must work without them and must not trust
declared errors blindly. Name-based role *suggestions* in the GUI are only
editable proposals and must not be survey-specific (to be generalised in this PR).

**Direction.** Matching is directional: one catalog is the *reference* (each of its
sources gets "no counterpart" or one counterpart), the other the *comparison*. The
fitted prior and posteriors depend on that choice (a deep catalog matched against a
shallow one has a small counterpart fraction), and the report states it.

## Inputs, from most generic to optional

1. **Positions and offset vectors** in the matching plane: original sky (offsets in a
   local tangent plane per reference source), a registered plane (TAN arcsec or
   reference native units) or an explicitly declared common native plane. Candidate
   tables store the offset vector (dx, dy), not only the separation.
2. **Positional uncertainties (optional, per catalog, per row)**. New roles, distinct
   from the existing magnitude `error` role: *Position error form* — per-axis σ,
   circular σ, radial RMS (σ_r = √2 σ), confidence radius at a stated percentage,
   or error ellipse (a, b, PA) — with the matching columns and a declared unit; RA
   errors declared as σ(α cos δ), σ(α) in angle, or σ(α) in seconds of time
   (×15 cos δ); optional correlation (clipped to |ρ| < 1 − ε). Rows with missing or
   non-positive errors fall back to the empirical model for that row. Comparison
   errors in native units are propagated through the Jacobian of the fitted
   transform, adding the transform's own prediction variance and an inflation for
   positions outside the model's valid domain.
3. **Magnitudes (optional)**, with sentinels removed (the same rule as sampling
   priorities) and binned by quantile. The user declares whether larger values are
   fainter (magnitudes) or brighter (fluxes/S/N).
4. **Nothing else.** Photometric consistency priors are a later option, off by default
   and only with an explicit band/system declaration.

## Model

For reference source *i* and candidate comparison source *k* at offset **d**ᵢₖ:

**Same object.** **d** follows a bivariate Student-t with scale matrix Σᵢₖ and ν
degrees of freedom (ν = ∞, i.e. Gaussian, by default; fitted only with ample
high-purity pairs), truncated to the search radius R and renormalised:

f(**d**) = Γ((ν+2)/2) / (Γ(ν/2) νπ |Σ|^½) · (1 + **d**ᵀΣ⁻¹**d**/ν)^(−(ν+2)/2).

Σ is a scale matrix (covariance ν/(ν−2) Σ); the reported `sigma_used` is the
equivalent per-axis standard deviation.

- Errors declared on both sides: Σᵢₖ = s_ref² Σᵢ + s_cmp² Jₖ Σₖ Jₖᵀ + σ²_sys I.
- Errors on one side only: the other side uses the empirical σ(m) below.
- No errors: Σ = σ_emp(m)² I, with σ_emp a function of the comparison magnitude,
  σ²(m) = a² + b² 10^(0.4(m − m₀)), or binned by quantile when the form does not fit;
  constant when no magnitude exists. It is estimated from the separation
  distribution of the candidates themselves — never only from the bright, priority-
  sampled alignment pairs, which are biased low for faint sources.

**Chance neighbour.** Poisson with the local **cross-density** ρᵢₖ: the comparison
catalog's density around the reference position, from an adaptive k-nearest-
neighbour estimate (k ≈ 20–50, via `query`/`query_ball_point(return_length=True)`;
`count_neighbors` only gives aggregate counts), corrected for the comparison
footprint (occupancy grid or valid-domain hull) so field edges and partial overlap do
not dilute it, and floored at the global value. Opt-in refinements: density per
comparison-magnitude bin n(m) — then the counterpart magnitude distribution q(m)
(background-subtracted histogram near reference sources) enters the numerator — and
a stacked radial excess around reference sources of similar magnitude (companions,
PSF wings, spikes), fitted at r ≳ 3σ with true counterparts excluded (P > 0.5,
iterated) and extrapolated inwards as a constant.

**Posterior (Sutherland & Saunders / NWAY formulation).** With likelihood ratio
LRᵢₖ = fᵢₖ / ρᵢₖ (or q(mₖ) fᵢₖ / n(mₖ) with magnitudes) and prior π:

P(k | i) = π LRᵢₖ / [(1 − π) + π Σₗ LRᵢₗ],  P(none | i) = (1 − π) / [same].

Computed in log space (logsumexp). π is fitted by EM, π = ⟨Σₖ P(k|i)⟩, over reference
sources inside the comparison footprint only; optionally per reference-magnitude
bin with shrinkage.

**Identifiability.** s, σ_sys, ν, π and the background trade off against each other.
Strategy: calibrate s and σ_sys on a high-purity subset (P > 0.99, isolated
candidates); keep ν fixed unless Σ P is large; bound every parameter; report
profile-likelihood uncertainties. If Σ P < 30 (mostly chance, tiny overlap) no
calibration is attempted: declared or alignment σ are used as given and the result
is flagged.

## Acceptance and one-to-one assignment

- **Two-sided normalisation.** Per-reference posteriors ignore competition on the
  comparison side (Σᵢ P(i→k) may exceed 1). Posteriors are therefore also normalised
  on the comparison side (iterative row/column scaling until Σᵢ P(i→k) ≤ 1) before
  acceptance.
- **Acceptance.** The user sets α, the maximum expected false-match fraction
  (default 1%). Candidates are ranked by posterior and the largest prefix with
  Σ(1 − P)/N ≤ α is accepted, N being the number of accepted pairs (Bayesian FDR).
- **Assignment.** Descending posterior by default; optionally a global optimum of the
  sparse bipartite problem maximising Σ log LR, with one "no counterpart" dummy node
  per source weighted log((1 − π)/π), so that no full matching is forced.
- **Empirical null test.** The comparison catalog is re-matched after shifts or
  rotations of many σ; the number of pairs accepted there estimates the real chance
  acceptance independently of the model. It is reported next to Σ(1 − P).
- **Outputs.** `probability`, `log_lr`, `sigma_used`, dx, dy in the candidate table;
  a report with fitted parameters and uncertainties, direction, α, expected false
  matches, null-test result, normalised-separation histogram with the fitted mixture,
  and the distribution of effective radii.

## Search radius and scale

R = 6 σ_max of the Gaussian core (heavy-tail quantiles explode: ~35σ for ν = 5),
with f renormalised inside R. In-memory and disk candidate searches at R; the disk
path stores (dx, dy, errors) in reference-sorted chunks (memmap/Parquet) instead of
iterating EM over SQLite rows, and replaces its per-star Python insertion loop. The
default candidate budget and string ID columns are revisited for 10⁷ sources.

## Validation (required before release)

Synthetic: pixel–pixel and sky–sky without errors; errors on one side only; errors in
different units and forms (per-axis, circular, confidence radius, ellipse, RA in
seconds of time); declared errors wrong by ×2 (calibration must recover); magnitude-
dependent errors without declared errors; ground-based σ ≈ 0.1″ at high density;
injected heavy tails and duplicates; density gradient (cluster core); partial overlap;
very different depths; a dataset with no true counterparts, where the expected result
is zero acceptances. The realised false fraction must be within simulation noise of α,
and the null test must agree with Σ(1 − P). Real: NGC 6749 (Gaia + HST) and 47 Tuc
(HST + HST), optional tests skipped when the files are absent.

## Non-goals

No proper-motion or epoch propagation (positions are compared as supplied; residual
motion inflates the fitted σ and is reported). No inference of errors from catalog
names. Duplicate detection is a catalog-inspection diagnostic, not part of matching.
