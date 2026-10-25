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

**Export plot** writes the currently shown figure, axes and annotations. It cannot
replace export of numerical pairs and metadata for reproducible analysis.
