# Sky initialization and single residual diagnostics

The supplied NGC6749 case reproduced exactly: 129 pairs, RMS 0.38202/0.39988
arcsec. 25,350 zero values in the selected magnitude priority caused the first
100 seed stars to occupy a small unrelated patch. A false triangle transform
then supported a local degree-five fit, whose extrapolation exploded elsewhere.
Zero is not globally classified as missing: priority columns are generic and
their sentinel interpretation must remain explicit.

When the selected moving columns are the catalog's declared sky columns and
the reference is TAN or its declared sky columns, the GUI initializes from
unique spherical matches using the Matching radius. At least six seeds are
required; otherwise it fails with an actionable message, retaining the prior
successful result. Native column inputs retain triangle initialization.
Sky seeds bypass magnitude priorities, including unknown sentinel values.

The shared `align` API accepts optional `initial_pairs`, integer one-to-one
(moving_index, reference_index) pairs. A robust affine model initializes the
existing full-catalog iterative refinement. Seeds are not fixed manual controls.
`AlignmentResult.initialization` records the method, including manual controls.
For the automatic raw-RA input path a field crossing the RA wrap fails clearly;
the existing Fields & pairs TAN fit inputs support such fields without fitting
a discontinuous longitude. No epoch propagation or proper-motion inference occurs.

TAN output remains arcsec, with inverse-projected sky coordinates for display.
Native declared sky output now carries aligned RA/Dec roles and actual reference
units: the overlay uses those transformed positions rather than the originals.
For degree > 1 the GUI reports the number of rows outside the fitted-pair convex
hull. A small fit RMS and stable iteration do not validate this extrapolation.
Output rows are retained; no unrequested masking of measurements is performed.

Residuals shows one diagnostic axis and a selector: vectors, scatter, histograms,
or magnitude across the field. A colorbar exists only for the vector view.
All views retain the same full finite-pair statistics. Display sampling remains
2,000 vectors / 50,000 scatter points; histograms use all pairs. Navigation and
export apply to the active view. Aspect applies to that view; the former multi-
panel scope control is removed. Selected plot and aspect are saved preferences.

Acceptance: reproduce and correct the supplied TAN case; preserve native
triangle alignment; show transformed native celestial output with correct units;
validate supplied seeds; retain row identities and residual statistics; switch,
navigate and export each residual diagnostic with no stale colorbars or panels.
