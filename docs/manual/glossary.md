# Glossary

| Term | Meaning in CataPack |
|---|---|
| Affine | Linear mapping plus translation; degree-1 registration |
| Alignment / registration | Fitting a mapping from comparison coordinates into the reference system |
| Candidate | Pair within a search radius, not necessarily accepted |
| Centroid | Estimated image position of a detected source |
| Column role | Explicit meaning assigned to a loaded table column |
| Comparison / moving | Catalog transformed into the reference system |
| Coverage | How calibration/validation stars populate the field |
| Epoch | Time associated with coordinates; metadata does not imply propagation |
| Extrapolation | Prediction outside the calibration stars' spatial hull |
| Greedy | Nearest-first one-to-one assignment without row reuse |
| HDU | FITS Header/Data Unit; a table extension can hold a catalog |
| HDF5 dataset | Named array/table inside an HDF5 file; selected by internal path |
| Holdout | Reserved pairs not used to fit the final calibration model |
| ICRS | Celestial reference system used for declared sky coordinates |
| ICP | Iterative closest-pair refinement from an approximate initial mapping |
| MAD | Median absolute deviation, a robust dispersion measure |
| Matching | Radius search and assignment of associated sources |
| Native plane | Input X/Y coordinates with explicitly declared physical units |
| p95 | 95th percentile of an evaluated separation distribution |
| Pixel origin | Zero- or one-based convention of pixel centers |
| Profile | File-reading preset, e.g. auto or the supported HUGS schema |
| RANSAC | Repeated hypothesis/consensus estimation for rejecting inconsistent candidate pairs |
| Reference | Catalog defining the target coordinate system |
| Residual | Difference between compared or model-predicted and reference positions |
| RMS | Root mean square; specify components, units and evaluated pair set |
| Row identity | Stable association with an original input row, distinct from external ID text |
| Sentinel | A finite value used by a producer to represent missing/invalid data |
| SIP | Polynomial image distortion convention used with a standard celestial WCS |
| TAN | Gnomonic celestial tangent-plane projection |
| Tolerance | Reference-plane correspondence/refinement threshold for alignment |
| Unique | Acceptance only when both sources have exactly one candidate |
| WCS | Standard World Coordinate System mapping pixels to celestial coordinates |

RA is right ascension; Dec is declination. Arcsec means arcseconds; one degree is
3600 arcsec. One millipixel is 0.001 pixel and one microarcsecond is 0.000001 arcsec.
Displayed rounding does not change full-precision calculations or numeric exports.
