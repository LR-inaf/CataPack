# Fields, pairs and manual controls

## Inspect the overlay

After import and role assignment open **Fields & pairs**. RA/Dec displays celestial
angles; TAN displays a shared tangent plane in arcseconds; Columns displays the
assigned native coordinates. An unregistered pixel field and a celestial field do
not initially share numerical coordinates, so their raw overlay need not overlap.
Select a suitable display or inspect source identities to establish controls.

Enable Reference, Comparison and Pairs independently. **Apply alignment** uses the
available fitted comparison coordinates. Pairs from chooses Matching or Alignment;
fitted pairs and an independent match search need not be identical. **RA leftwards**
reverses the celestial horizontal display. **Aspect equal** gives one numerical X
unit and one numerical Y unit equal screen spacing; **auto** fills the available
area. Equal aspect in an RA/Dec chart does not itself correct spherical geometry.

Points / layer caps what is drawn inside the current view, not the loaded data.
Zooming queries the loaded catalogs again. Pair lines also have a drawing cap.
A sparse display is not evidence that the backend discarded most sources.

| Mouse or key | Action |
|---|---|
| Left drag | Rectangle zoom |
| Wheel | Zoom around the pointer |
| Right drag | Pan |
| Double-click or Home | Reset view |

**All comparisons** overlays every other session comparison in its own colour —
aligned when it has a usable alignment in this frame, otherwise native — to check
coverage; picking, pairs and residuals still refer to the selected comparison.

Select a row in Matching or Alignment, or find a star by ID there, to highlight
that exact pair here and in Residuals.
Its information box identifies both sources and the applicable separation or
residual. The highlight can show a pair outside the ordinary drawing sample.
**Clear highlight** removes only the inspection marker, never an accepted match.

## Establish known correspondences

1. Assign the intended spatial roles in Catalogs first. Enable manual selection.
2. Select the active catalog, then briefly click a known star. The active side
   switches to its partner. A drag still zooms rather than confirming a source.
3. Click its counterpart and inspect the added control row. Hidden layers cannot
   be selected. Alternatively use **Add by ID** when visual selection is ambiguous.
4. In the ID dialog use exact ID text; `row:12` means original data row 12, not
   physical file line 12. Use row syntax for duplicate IDs; prefix `id:` for literal
   identifiers beginning with `row:` or `id:`.
5. Choose the manual degree and run **Align from pairs**. Degree 1 requires at least
   three non-collinear controls. Use extra well-spread stars to test consistency.
   If the fit fails and the catalog has no earlier alignment, it is left out of the later
   steps until it is aligned.

Controls are confirmed identities, not candidates for automatic RANSAC rejection.
They are retained. Optional **Refine with other stars** adds nearby stars using
the stated reference-plane tolerance; inconsistent fixed controls cause an error
rather than being silently replaced. Remove an incorrect control explicitly and
refit. A model fitted to exactly its minimum number of controls can appear perfect
without providing an independent precision estimate.

**Save pairs** stores JSON identities, original rows and relevant configuration.
**Load** verifies the source catalogs and coordinate roles; it does not silently
reinterpret controls in another system. Saving controls does not save a fitted
model. **File → Save session** saves the pairs of every catalog too, in a CSV beside the
session, and `catapack run` can align from them: see
[Control pairs chosen by hand](configuration.md). **Remove/Clear** edits the control list; refit to calculate a revised model.

**Export plot** saves PNG/PDF/SVG of the visible view, including drawing caps and
inspection annotations. It is a figure, not a numerical catalog or pair export.
