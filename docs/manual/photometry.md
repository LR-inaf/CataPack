# Combining photometric measurements

Magnitudes are combined in the [Combination](combination.md) step, like any other
column. First assign, for each catalog in Catalogs → Column roles, the magnitude
column, its uncertainty when available, and a *Band / system label* such as
`F606W` or `G`; apply the roles, then run Matching (or Alignment) so that the
catalogs are associated.

## Average by band

**Add band averages** in Combination adds, for every band label declared in
Column roles, one output column named after the label: the weighted mean
`WAVE(@label)` of that band's magnitudes in every associated catalog, whatever the
column is called in each file. When the magnitudes have uncertainties the output
also gets `<label>_ERR`, the propagated error of the mean. Catalogs without that
label simply do not contribute. Preview, then **Calculate all** and **Export
result**.

The same can be written by hand, for example `WAVE(@F606W)`, `MEDIAN(@F606W)` or
`WAVE(@F606W_[1-5])` for the first five catalogs only. See
[expressions](combination.md#define-output-columns).

## Decide whether averaging is meaningful

Averaging is meaningful only for measurements of the same band in the same
photometric system: choosing them is up to you. Gaia G and an HST filter are not
interchangeable measurements of one band; two different filters define a colour
(`a.F606W - a.F814W`) rather than an average. CataPack does not infer bandpasses,
zero-point transformations, extinction corrections or colour calibrations. When one
average mixes magnitudes whose Column roles declare different bands, the result
summary notes it.

| Setting | Meaning |
|---|---|
| Average in: magnitude | Average the magnitudes directly |
| Average in: flux | Convert to relative flux, average there, convert back |
| Clipping σ | Iterative clipping threshold; blank disables clipping |
| Min. measurements | Minimum usable measurements **after** clipping |

These averaging spaces are different estimators. In relative-flux mode
`f = 10 ** (-0.4 * m)` and the mean is converted back with `m = -2.5 * log10(f)`; the
zero point cancels, so none is needed.

Uncertainties must be finite and positive; invalid ones are excluded rather than
silently receiving arbitrary weights. Without uncertainties a weighted mean is the
plain mean. Scatter (`STDEV`, `NMAD`) describes the observed dispersion, whereas the
`_ERR` column describes the propagated uncertainty under the assumed independent
errors; `CHI2R` compares the two. None of them detects every systematic or
variability effect. With only two measurements clipping has limited diagnostic
power: inspect discrepancies rather than relying only on rejection.

## From Python

```python
from catapack import AssociationSet, CombinationRecipe
recipe = CombinationRecipe([{"name": "F606W", "expression": "WAVE(@F606W)",
                             "statistics": {"space": "flux", "sigma": 3.0, "min_count": 2}}])
result = recipe.execute(associations)   # columns F606W, F606W_ERR and diagnostics
```

For a single matched pair, `combine_matched_photometry(matches, left_column=...,
right_column=..., left_error=..., right_error=...)` remains available. For
repeated measurements already arranged as an N-object × M-measurement array, use
`combine_photometry(values, errors=..., space=..., sigma=..., min_count=...)`; the
result also records the used-measurement mask. As in the GUI and the CLI, the defaults
are no clipping (`sigma=None`) and `min_count=1`, so an object measured once keeps
that value. Association correctness remains the
caller's responsibility: a mathematically correct average of unrelated stars is
not valid photometry.
