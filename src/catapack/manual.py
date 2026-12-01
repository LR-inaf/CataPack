"""User-confirmed correspondences, saved by source identity rather than star ID."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .alignment import AlignmentError, AlignmentResult, _pairs, _points, fit_transform
from .errors import CancelledError


@dataclass
class ControlPairs:
    """Fixed reference-index/moving-index controls confirmed by the caller.

    Each source can occur only once. Stored controls preserve source identity;
    they are not automatically clipped or reassigned during manual registration.
    """
    """One-to-one confirmed pairs: (reference positional index, moving index)."""
    pairs: list[tuple[int, int]] = field(default_factory=list)

    def add(self, reference_index, moving_index):
        """Confirm a reference-index/moving-index pair; reject negative indices or reuse of either source."""
        if any(isinstance(v, bool) or not isinstance(v, (int, np.integer)) or v < 0
               for v in (reference_index, moving_index)):
            raise AlignmentError("Control-point indices must be nonnegative integers.")
        if any(a == reference_index or b == moving_index for a, b in self.pairs):
            raise AlignmentError("A selected star is already used by another control pair.")
        self.pairs.append((int(reference_index), int(moving_index)))

    def remove(self, index):
        """Remove a control by its position in the control list, not by a catalog source ID."""
        return self.pairs.pop(index)

    def to_dict(self, reference, moving, *, views=None):
        """Serialize fixed controls with source identities/original rows and optional view configuration."""
        def source(catalog):
            return {"source_id": catalog.source_id,
                    "mtime_ns": catalog.metadata.get("mtime_ns"), "bytes": catalog.metadata.get("bytes")}
        return {"schema_version": 1, "reference": source(reference), "moving": source(moving),
                "views": views or {}, "pairs": [
                    {"reference_row": int(reference.source_rows[a]), "moving_row": int(moving.source_rows[b]),
                     "reference_id": str(reference.table[reference.id_column].iloc[a]),
                     "moving_id": str(moving.table[moving.id_column].iloc[b])} for a, b in self.pairs]}

    def save(self, path, reference, moving, *, views=None, overwrite=False):
        """Write control-pair JSON with source fingerprints; protect existing files unless overwrite=True."""
        payload = self.to_dict(reference, moving, views=views)
        with Path(path).open("w" if overwrite else "x", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path, reference, moving):
        """Restore controls only after verifying input source identity and original-row correspondence."""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if payload.get("schema_version") != 1:
            raise AlignmentError("Unsupported control-pair schema version.")
        for key, catalog in (("reference", reference), ("moving", moving)):
            saved = payload[key]
            if saved["source_id"] != catalog.source_id:
                raise AlignmentError("Control pairs belong to different catalog sources.")
            for stamp in ("mtime_ns", "bytes"):
                if saved.get(stamp) is not None and saved[stamp] != catalog.metadata.get(stamp):
                    raise AlignmentError("A catalog has changed since these control pairs were saved.")
        ref_rows = {int(row): i for i, row in enumerate(reference.source_rows)}
        mov_rows = {int(row): i for i, row in enumerate(moving.source_rows)}
        result = cls()
        for pair in payload["pairs"]:
            try:
                a, b = ref_rows[pair["reference_row"]], mov_rows[pair["moving_row"]]
            except KeyError as exc:
                raise AlignmentError("A saved source row is absent from the loaded selection.") from exc
            if (str(reference.table[reference.id_column].iloc[a]) != pair["reference_id"] or
                str(moving.table[moving.id_column].iloc[b]) != pair["moving_id"]):
                raise AlignmentError("A saved control point no longer has the same original ID.")
            result.add(a, b)
        return result, payload.get("views", {})


def align_from_pairs(moving, reference, pairs, *, degree=1, unit="pixel", refine=False,
                     tolerance=None, max_iter=10, cancel=None):
    """Fit manually confirmed pairs; optionally refine with additional stars.

    Confirmed pairs are retained, never silently reassigned or clipped away.
    If refinement finds them inconsistent with the model, it raises an error.
    Three non-collinear pairs suffice for an affine model, but have no independent
    residual degrees of freedom. Prefer extra, well-distributed control stars.
    """
    moving, reference = _points(moving), _points(reference)
    controls = pairs.pairs if isinstance(pairs, ControlPairs) else list(pairs)
    validated = ControlPairs()
    for a, b in controls:
        validated.add(a, b)
        if a >= len(reference) or b >= len(moving):
            raise AlignmentError("Control-point index outside the supplied coordinates.")
    if not controls:
        raise AlignmentError("Choose corresponding stars before fitting.")
    if isinstance(max_iter, bool) or not isinstance(max_iter, int) or max_iter < 1:
        raise AlignmentError("max_iter must be a positive integer.")
    if refine and (tolerance is None or not np.isfinite(tolerance) or tolerance <= 0):
        raise AlignmentError("Refinement requires a positive reference-plane tolerance.")
    ri, mi = np.asarray(validated.pairs, dtype=np.int64).T
    fixed_r, fixed_m = set(ri.tolist()), set(mi.tolist())
    def checkpoint():
        if cancel and cancel():
            raise CancelledError("Manual alignment cancelled.")
    checkpoint()
    fit = fit_transform(moving[mi], reference[ri], degree=degree, unit=unit, clip=False)
    all_m, all_r = mi, ri
    converged, previous = not refine, None
    if refine:
        for _ in range(max_iter):
            checkpoint()
            lm, lr = _pairs(fit.model.apply(moving), reference, tolerance)
            keep = np.array([a not in fixed_m and b not in fixed_r for a, b in zip(lm, lr)], dtype=bool)
            all_m, all_r = np.r_[mi, lm[keep]], np.r_[ri, lr[keep]]
            fitted = fit_transform(moving[all_m], reference[all_r], degree=degree, unit=unit)
            if not fitted.inliers[:len(mi)].all():
                raise AlignmentError("A confirmed pair conflicts with refinement; review the selected stars or model degree.")
            all_m, all_r = all_m[fitted.inliers], all_r[fitted.inliers]
            fit = fit_transform(moving[all_m], reference[all_r], degree=degree, unit=unit, clip=False)
            key = sorted(zip(all_m.tolist(), all_r.tolist()))
            if key == previous:
                converged = True
                break
            previous = key
    checkpoint()
    residuals = fit.model.apply(moving[all_m])-reference[all_r]
    table = pd.DataFrame({"moving_index": all_m, "reference_index": all_r,
                          "residual_x": residuals[:, 0], "residual_y": residuals[:, 1],
                          "distance": np.linalg.norm(residuals, axis=1),
                          "control_pair": [int(a) in fixed_m for a in all_m]})
    return AlignmentResult(fit, table, trials=0, converged=converged, initialization="manual pairs", moving_xy=moving)
