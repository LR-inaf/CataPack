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
- **probabilistic:** give every candidate the probability of being the same source
  and accept one-to-one pairs so that the expected fraction of false matches does
  not exceed **False matches [%]** (default 1%). The radius is then only the
  initial search radius. See below.

Run **Find matches**, inspect counts and select rows to highlight specific pairs.
The table lists every candidate: sort it by any column, filter it (accepted, not
accepted, ambiguous) or use **Find in** with a reference or comparison ID to jump to
a star and highlight its pair (see [Browsing a table](catalogs.md#browsing-a-table)).
**Export results** includes all candidates and accepted/unmatched data. Rejected candidates provide ambiguity diagnostics and
must not be mistaken for accepted associations.

## Probabilistic matching and Optimal parameters

A fixed radius is a compromise: too small loses true pairs with larger offsets,
too large accepts chance neighbors, and the right value changes with the density
of the field and the brightness of the stars. The probabilistic policy replaces it
with a model fitted to the two catalogs being matched (see
[Methods](methods.md#probabilistic-counterparts)): the scatter of true pairs, with
heavy tails when the data need them and as a function of the comparison magnitude
when a magnitude column is assigned; the local density of unrelated sources; and the
fraction of reference sources that have a counterpart. It needs only positions, so
it works for catalogs from any instrument or survey; positional uncertainties
declared in Column roles, in any convention, are used and recalibrated when present.

**Optimal parameters** fits this model in the current frame (after alignment,
usually the aligned plane), writes the fitted search radius into **Radius** and
selects the probabilistic policy. The line below reports the scatter of true pairs,
the fraction of reference sources with a counterpart, how many pairs are accepted at
0.1%, 1% and 3% false matches with the expected number of false ones, and a **null
test**: the comparison catalog is shifted by several search radii and matched again,
and the pairs accepted there, which can only be chance coincidences, are compared
with the model's own expectation. Nothing is matched until **Find matches**.

Matching is directional: the reference is the catalog whose sources each get one
counterpart or none. Results keep every candidate with `probability` (after the
competition for the same comparison source), `probability_reference`, `log_lr`,
`sigma_used` and the normalized distance; unmatched rows with candidates are marked
`below_probability`. Residuals → **Match model** compares the fitted model with the
candidates' distances. Probabilistic acceptance is not available for disk-based
matching of very large catalogs.

```python
result = crossmatch(reference, comparison, radius=1*u.arcsec,
                    policy="probabilistic", alpha=0.01)
result.model.summary()          # fitted σ, tails, prior, search radius
result.model.null_test(0.01)    # chance acceptances on a shifted catalog
```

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

**File → Export → Matched catalog…** writes one catalog with every column of the
reference with its own name, every column of the selected comparison with its
Combination alias as suffix (`mag_b`), the pair distance and, for the probabilistic
policy, the probability. A window first asks which rows to keep, with the same names
as in Combination:

- **common** (default): one row per accepted pair, identified by `pair_id`.
- **reference**: every reference row; comparison columns, distance and probability
  are empty where no pair was accepted.
- **outer**: every reference row, then each unpaired comparison row as a row of its
  own, with empty reference columns.

With reference and outer, rows are identified by `row_id`, and `match_status`
(`matched`, `reference_only`, `comparison_only`) marks each one. These two choices
need one-to-one pairs, so they are not offered after matching with the `all` policy.
Integer columns with empty values stay exact integers. From Python:
`result.matched_catalog(suffix="_b", rows="outer")`. To choose columns, combine
several catalogs or add computed columns, use **Add input columns…** in
[Combination](combination.md).

**Export results…** first asks for the file format, CSV or plain text (.txt, space-aligned
columns under a `#` header line), then for the folder. The folder receives
`candidates`, `matches`, `unmatched_left` and `unmatched_right` in that format, plus
`manifest.json`. From Python: `result.write(folder, format="txt")`. An isolated table
does not contain all parameters/provenance of this bundle. Exact behavior for
invalid positions and candidate limits is documented in the [API](api.rst).

## Every comparison at once

**Match all** matches each comparison to the reference with the selected frame,
radius and policy. In *Auto* each catalog uses its own alignment when it has one,
otherwise its original sky positions. A catalog whose alignment failed is left out,
in every frame. A catalog that cannot be matched in the chosen
frame is reported and the others continue. Radii are remembered separately per
distance unit, so a session mixing pixel and arcsecond frames uses each stored value.

**Reset fields** restores the default frame (Auto), radii (0.3 arcsec and 1 pixel),
policy (`unique`) and false matches (1%); existing matching results are kept.
