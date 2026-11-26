# Inspecting residuals

First compute a registration or matching result. **Source** selects which pair
set and coordinate metric you inspect. Alignment shows model-minus-reference
residuals for fitted pairs. Matching shows comparison-minus-reference differences
for accepted search pairs, after registration when the matching frame is aligned.
Original-sky matching offsets are measured on a tangent plane without fitting or
epoch propagation. A new search can yield more pairs than the fit used.

Choose one **Plot** at a time:

| Diagnostic | What to inspect |
|---|---|
| Residual vectors | Coherent direction, edge patterns, local systematics |
| Residual distribution | Offset of the center, anisotropy, tails and outliers in ΔX/ΔY |
| Histograms | Marginal spread and asymmetry of each component |
| Across the field | Residual magnitude versus distance from the sampled field center |
| Distortion map | Alignment only: how the pairs depart from the best affine model, averaged in cells |
| Degree study | Alignment only: accuracy of each polynomial degree on pairs left out of the fit |
| Match model | Probabilistic matching only: the fitted model against the candidates' distances |

**Arrows ×** magnifies drawn vectors only; it does not multiply reported values.
Vector and scatter layers may be capped or sampled. Summary statistics use all
finite accepted pairs. **Aspect equal** makes equal numerical units equally spaced;
**auto** is usually preferable for histograms or plots whose axes have different
units. Mouse navigation matches Fields & pairs. Refresh redraws an existing result;
it does not recalculate correspondences or refit the model.

Select a Matching row to inspect the same identities in the diagnostic. The shared
information box reports the pair's result-frame values. Switching between matching
and alignment may change the pair membership and residual meaning; if the selected
pair is absent, do not infer a zero residual from an absent marker.

RMS is the square root of the mean squared component; it includes any nonzero
mean offset. It is not the uncertainty of a stellar proper motion. Record units,
epoch baseline, centroid errors, reference errors and model assumptions before
interpreting residual structure. Spatially varying patterns can arise from optical
distortion, and fitting them away can also remove real signals.

## Inspecting distortions

**Distortion map** and **Degree study** turn an alignment into a map of the
comparison catalog's distortion relative to the reference. They need only the
fitted pairs, so they work for any instrument and any reference.

- **Distortion map** refits the alignment pairs with an affine model and draws, cell
  by cell, the mean of affine(comparison) − reference (about 20 pairs per cell, at
  least 5). The information line reports the affine RMS, the RMS of the current
  model and the largest cell mean in units of its standard error. A coherent
  pattern well above that standard error is a smooth distortion a higher degree can
  absorb; arrows that look like noise mean the affine model already describes the
  field. The longest arrow spans most of a cell; the title gives the magnification.
- **Degree study** shows, for each degree, the held-out RMS on spatial folds (with
  its standard error) and the training RMS. Training RMS always decreases with the
  degree; only the held-out curve measures accuracy. The suggested degree is the
  lowest that is not significantly worse than the best when the degrees are compared
  star by star on the same held-out stars (the error bars shown are fold-level and
  larger than that paired comparison). After **Auto-align** the curve is
  the one Auto-align used; after a manual or fixed-degree alignment it is computed
  once from that alignment's pairs, up to **Auto-align up to degree**. Degrees with
  fewer than ten pairs per term are skipped.

A smooth pattern can also be real: differential proper motions between epochs, or
systematics of the reference itself, look like distortion. Fitting them away
removes them from the residuals.

**Export plot** writes the currently shown figure, axes and annotations. It cannot
replace export of numerical pairs and metadata for reproducible analysis.
