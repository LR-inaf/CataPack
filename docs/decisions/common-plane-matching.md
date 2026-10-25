# Matching after registration and without celestial coordinates

The former GUI always searched original ICRS positions, even when registration had
already transformed a pixel-only catalog into a usable common plane. Registration
and matching are now separate steps with an explicit frame and distance unit.

The spherical crossmatch API/schema remains compatible. crossmatch_planar accepts
Catalogs plus either common-plane numeric arrays or assigned native columns. Its
MatchResult stays bound to the ORIGINAL Catalog objects/source rows for association
and photometry; transformed positions are copied into readonly snapshots. Candidates
record distance, residual X/Y and both searched positions with the unit in config.
No pixel distance is exported as separation_arcsec. Budgets, cancellation, stable
source-row tie breaks and global unique/greedy/all policies are retained.

GUI Auto uses current alignment coordinates when available. Original sky remains
explicit; Aligned plane uses the transformed comparison and reference fit plane;
Native plane is an explicit declaration that both native mappings already share
one coordinate system/unit. Auto does not silently assume unregistered pixels are
comparable. Radius strings are remembered by unit, angular seed radii are converted
or recovered from the arcsecond cache, and new alignment invalidates searches that
used a previous alignment. Residuals/highlights/Combination/photometry consume the
same positional result. Main catalog column roles are not changed or duplicated.

The explicit disk wrapper uses the existing adaptive Cartesian index/global SQLite
assignment. CLI --plane accepts shared native or exported transformed columns, with
an explicit radius/unit and optional --disk. No new WCS is invented for pixel-only
data. Registration with a celestial reference already provides exportable derived
RA/Dec through the transformed-catalog export; these need not replace input roles
to perform matching. A small residual is not independent absolute astrometric validation.
