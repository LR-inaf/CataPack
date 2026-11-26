# Finding matches

Matching searches within a distance threshold and resolves candidate ambiguity.
It does not fit a transformation, calibrate coordinates or propagate epochs.
It works with celestial positions **or** a common registered/native plane.

## Coordinate frame and radius

| Frame | Coordinates searched | Requirement |
|---|---|---|
| Auto | Current registration if available, otherwise original celestial positions | Re-run after changing registration |
| Original sky | Original ICRS coordinates in both inputs | Both must have assigned RA/Dec |
| Aligned plane | Original reference positions and transformed comparison | A current registration; comparison RA/Dec not required |
| Native plane | Assigned raw X/Y in both inputs | They must already describe the same physical plane |

Read the unit next to **Radius**. Original sky uses great-circle arcseconds;
registered TAN uses Euclidean tangent-plane arcseconds; pixel registration uses
reference-plane pixels. These are different metrics. Do not interpret a number
entered in pixels as arcseconds. The matching radius is a new search threshold,
separate from alignment tolerance. Changing it does not refit the model.

## Assignment policy

- **unique:** accept only when both sources have exactly one candidate. A crowded
  group may leave all its members unmatched despite a very close neighbor.
- **greedy:** visit candidates by increasing distance and take pairs without
  reusing either source. Deterministic, but not a global minimum-cost assignment.
- **all:** retain every candidate within the radius, including many-to-many links.
  Resolve ambiguity before requesting a one-source-per-input Combination object.

Run **Find matches**, inspect counts and select rows to highlight specific pairs.
The table preview is bounded; **Export results** includes all candidates and
accepted/unmatched data. Rejected candidates provide ambiguity diagnostics and
must not be mistaken for accepted associations.

## Python examples

```python
from astropy import units as u
from catapack import crossmatch, crossmatch_planar, project_sky
sky_result = crossmatch(reference, sky_comparison, radius=0.05*u.arcsec,
                       policy="unique")
reference_xy, plane = project_sky(reference)
plane_result = crossmatch_planar(reference, detector, radius=0.05,
    left_xy=reference_xy,
    right_xy=registered.table[["x_aligned", "y_aligned"]].to_numpy(),
    unit="arcsec", policy="unique")
accepted = plane_result.matches
plane_result.write("new-match-result")
```

Keep the original catalogs as the left/right objects when providing transformed
coordinate arrays: source identity and associated original measurements are then
preserved. `left_xy` and `right_xy` must be in the same plane with one row per
catalog row. A declared unit labels the metric; it does not convert arbitrary arrays.

The result exposes `matches`, `candidates`, unmatched tables, `summary()` and
`joined()`. Sky distances are `separation_arcsec`; planar distances are `distance`
in `distance_unit`, with searched coordinates and residual components. Use the
result's `distance_column` rather than assuming a sky-specific column name.

An exported result folder contains `candidates.csv`, `matches.csv`,
`unmatched_left.csv`, `unmatched_right.csv` and `manifest.json`. An isolated CSV
does not contain all parameters/provenance of this bundle. Exact behavior for
invalid positions and candidate limits is documented in the [API](api.rst).

## Every comparison at once

**Match all** matches each comparison to the reference with the selected frame,
radius and policy. In *Auto* each catalog uses its own alignment when it has one,
otherwise its original sky positions. A catalog that cannot be matched in the chosen
frame is reported and the others continue. Radii are remembered separately per
distance unit, so a session mixing pixel and arcsecond frames uses each stored value.

**Reset fields** restores the default frame (Auto), radii (0.3 arcsec and 1 pixel)
and policy (`unique`); existing matching results are kept.
