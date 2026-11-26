# Combining photometric measurements

The Photometry step combines measurements for **accepted Matching pairs**. First
assign a magnitude column and, when available, its uncertainty for each catalog in
Catalogs → Column roles; apply the roles and run Matching. Alignment pairs alone
are not a substitute for the accepted matching result used by this step.

## Decide whether averaging is meaningful

Confirm **The selected measurements are comparable in the same band and photometric
system** only if that is physically justified. Gaia G and an HST filter are not
interchangeable measurements of one band. Different filters can define a color or
remain separate output columns in Combination. CataPack does not infer bandpasses,
zero-point transformations, extinction corrections or color calibrations.

| Setting | Meaning |
|---|---|
| magnitude | Average supplied magnitudes directly |
| flux | Convert magnitudes to relative flux, average there, convert back |
| Sigma | Iterative clipping threshold; blank disables clipping where offered |
| Minimum count | Minimum usable measurements **after** clipping |

These averaging spaces are different estimators. In relative-flux mode,
`f = 10 ** (-0.4 * (m - zero_point))`. The inverse conversion is
`m = zero_point - 2.5 * log10(f)`. A zero point defines this mathematical scale;
it does not calibrate incompatible measurements.

Provided errors must be finite positive magnitude uncertainties. Invalid errors
are excluded by default rather than silently receiving arbitrary weights.
Weighted means use inverse variance in the selected combination space. Scatter
describes observed dispersion, whereas error of the mean describes propagated
uncertainty under the assumed errors/independence. Neither detects every systematic
or variability effect. With only two measurements robust clipping has limited
diagnostic power; inspect discrepancies rather than relying only on rejection.

Run **Combine photometry**, inspect counts, validity and rejection diagnostics,
then **Export photometry**. The exported table is the calculated result, not a
recipe or a photometric calibration.

```python
from catapack import combine_matched_photometry
photo = combine_matched_photometry(matches,
    left_column="mag", right_column="mag", left_error="err", right_error="err",
    space="flux", sigma=3.0, min_count=2)
photo.table.to_csv("photometry.csv", index=False)
```

For repeated measurements already arranged as an N-object × M-measurement array,
use `combine_photometry(values, errors=..., ...)`. The result also records the
used-measurement mask and configuration. Association correctness remains the
caller's responsibility: a mathematically correct average of unrelated stars is
not valid photometry.

## Combine all catalogs by band

**Combine all by band** averages, for each *Band / system label* declared in
Column roles, the magnitudes of the reference and of every matched comparison
carrying exactly that label. Each band yields `<band>.mag`, `.error`, `.scatter`
and `.n_used` columns, one row per reference object. Weights are used only when
every catalog of the band declares an uncertainty column. The sigma, minimum-count
and magnitude/flux settings above apply to each band. Comparisons without a match
result, a magnitude role or a band label are listed and skipped; matches with
many-to-many candidates (policy `all`) cannot define one object per row.
