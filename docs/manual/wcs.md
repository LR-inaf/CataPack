# Calibrating a WCS

A WCS maps detector pixels to celestial coordinates in a standard representation.
CataPack fits it **separately** from its generic registration polynomial, using
Astropy. It does not translate arbitrary polynomial coefficients into SIP terms.

## Prerequisites and GUI procedure

1. Import an astrometrized Reference with declared ICRS RA/Dec and a Comparison
   with native detector X/Y. Configure the comparison native columns in Catalogs,
   even if another spatial role is active for ordinary alignment.
2. Verify overlap, input quality, discovery tolerance and sampling priorities.
   An ordinary registration and residual inspection are useful checks, but the
   WCS action performs its own discovery/calibration workflow.
3. In Alignment choose **Solve / export WCS**. Declare **Pixel origin** from the
   producer's convention: `0` for zero-based centers, `1` for FITS/Fortran centers.
   Column minima and names cannot reliably determine it. A wrong origin introduces
   a one-pixel convention error when the WCS is used elsewhere.
4. Start with **SIP degree None** (TAN without distortion). Explicit degrees 2–5
   add distortion coefficients. Use well-spread calibration stars and independent
   residual structure to justify them, not merely the training RMS.
5. Optionally enter an acceptance limit in arcseconds for held-out p95. Select a
   new output folder, solve, and inspect the report before using the solution.

## Validation and limitations

The solver reserves 20% of discovered candidate pairs with reproducible spatial
strata before the final WCS fit. Training rejection does not use held-out sky
positions. The report gives RMS, median, p95 and coverage when enough pairs remain;
otherwise validation is explicitly unavailable. Correspondence discovery itself
uses the reference, so this is conditional validation of the fitted mapping,
not a fully independent absolute astrometric assessment.

Without an acceptance threshold, `accepted` remains `None`. A failed threshold
still permits saving a diagnostic solution; callers must inspect the report.
An optional refit on all retained pairs preserves the earlier held-out report as
a separate result; it must not be described as validation of a different refit.
Held-out pairs beyond the training rejection limit (median + 4 MAD of the training
residuals, reported as `holdout_refit_limit_arcsec`) are never added to that refit;
their count is `holdout_rejected_from_refit`, and `pairs.csv` marks the pairs used
by the exported WCS in `final_calibration`.

Each transformed source has `ra_wcs`, `dec_wcs`, `wcs_valid` and
`wcs_extrapolated`. Invalid predictions are flagged/missing; finite extrapolated
positions lie outside the calibration hull and have no certified accuracy there.
Original columns and row identities remain available.

## Refining an existing WCS

In a job (`steps = ["wcs", "match"]`, see [Configuration files](configuration.md)) the
`wcs` step also works on catalogs that already have a WCS: the header of the FITS catalog
(SExtractor's `LDAC_IMHEAD` table included), their RA/Dec columns, or a FITS file named
by `wcs.initial`. Stars are paired one to one within `wcs.refine_radius_arcsec` of
their starting positions, a new WCS is fitted to the pixels, and an F test asks whether
the starting one needs a correction, given the scatter of the residuals:

| `status` | Meaning | Positions used |
|---|---|---|
| `consistent` | the correction is not significant (probability of chance 1% or more) | the starting ones |
| `refined` | the correction is significant and lowers the residuals | the new WCS |
| `kept` | a correction is needed, but the new WCS fits worse; often a distorted field without `wcs.sip_degree` | the starting ones |
| `solved` | there was no starting WCS (or `wcs.mode = "solve"`) | the new WCS |

The step fails when the separations of the pairs are spread over the whole search
circle, as for unrelated stars: the starting WCS is then wrong by more than
`wcs.refine_radius_arcsec`, or the radius reaches the neighbouring stars.

`step.json` and `summary.json` report the probability (`p_value`), the mean correction at
the stars (`shift_arcsec`), the uncertainty of the fitted WCS there (`uncertainty_arcsec`, per
axis) and the RMS before and after, on stars left out of the fit. `calibrated.*` holds
the positions used; `wcs.fits` is always the newly fitted WCS. The Python function is
`catapack.astrometry.refine_wcs`.

## Python and output files

```python
from catapack import solve_wcs, write_catalog, AstrometricSolution
solution = solve_wcs(detector, reference, pixel_origin=0,
    moving_columns=("x", "y"), tolerance=0.05, strategy="auto")
solution.write("new-wcs")
write_catalog(solution.transform(detector), "calibrated.parquet")
restored = AstrometricSolution.load("new-wcs")
```

`write()` saves `wcs.fits`, `pairs.csv` and `report.json`; the GUI/CLI additionally
write `calibrated.parquet` inside their selected result folder. The FITS product
is a standalone WCS header, **not an updated exposure/image**. Keep the bundle and
pixel convention together. `coordinates()` returns sky positions, validity and
extrapolation flags; `iter_batches()` transforms a file source without collecting
the whole result in memory.

Astropy's [fit_wcs_from_points](https://docs.astropy.org/en/stable/api/astropy.wcs.utils.fit_wcs_from_points.html)
describes the underlying standard WCS fit. Reading that external link requires
network access; this manual's calibration instructions do not.
