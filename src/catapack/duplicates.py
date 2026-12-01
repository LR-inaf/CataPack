"""Duplicate detections inside one catalog (a diagnostic; nothing is removed).

The same source written twice — for example measured on overlapping exposures
or chips and not merged — appears as a very close pair. Pairs closer than a
radius are listed; those with identical values in every supplied measurement
column (magnitudes, errors, ...) are flagged as probable duplicates, since two
distinct stars almost never share them exactly. The number of close pairs
expected by chance at the catalog's density is reported for comparison.
Only positions and the measurement columns the caller names are used.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from .errors import CatalogError


@dataclass
class DuplicateReport:
    """Close pairs within one catalog.

    pairs: first_index, second_index (positions in the catalog), separation and
    identical (every supplied measurement equal and finite in both rows).
    """
    pairs: pd.DataFrame
    radius: float
    unit: str
    sources: int
    expected_chance_pairs: float
    measurements: tuple

    @property
    def probable(self):
        """Pairs with identical measurements: probable duplicate detections."""
        return self.pairs[self.pairs.identical].reset_index(drop=True)

    def summary(self):
        return {"sources": self.sources, "radius": self.radius, "unit": self.unit, "close_pairs": len(self.pairs),
                "expected_chance_pairs": self.expected_chance_pairs, "probable_duplicates": int(self.pairs.identical.sum()),
                "measurements": list(self.measurements)}

    def describe(self):
        s = self.summary()
        text = (f"{s['close_pairs']:,} pairs closer than {self.radius:.3g} {self.unit} "
                f"(≈{s['expected_chance_pairs']:.1f} expected by chance)")
        if self.measurements:
            text += f"; {s['probable_duplicates']:,} with identical {', '.join(self.measurements)}: probable duplicates"
        return text


def find_duplicates(xy, *, radius, unit="pixel", measurements=None, names=None):
    """List pairs closer than radius; flag those with identical measurements.

    xy: N×2 positions in one plane. measurements: optional N×M values (or a
    DataFrame) compared exactly; names label them in the report.
    """
    xy = np.asarray(xy, float)
    if xy.ndim != 2 or xy.shape[1] != 2:
        raise CatalogError("Positions must be an N×2 array.")
    if not np.isfinite(radius) or radius <= 0:
        raise CatalogError("The duplicate radius must be positive.")
    good = np.flatnonzero(np.isfinite(xy).all(axis=1))
    if isinstance(measurements, pd.DataFrame):
        names = tuple(names or measurements.columns)
        measurements = measurements.apply(pd.to_numeric, errors="coerce").to_numpy(float)
    values = None if measurements is None else np.asarray(measurements, float).reshape(len(xy), -1)
    names = tuple(names or (() if values is None else [f"column {i}" for i in range(values.shape[1])]))
    pairs = cKDTree(xy[good]).query_pairs(radius, output_type="ndarray") if len(good) > 1 else np.empty((0, 2), int)
    first, second = good[pairs[:, 0]], good[pairs[:, 1]]
    order = np.lexsort((second, first)); first, second = first[order], second[order]
    separation = np.linalg.norm(xy[first]-xy[second], axis=1)
    if values is None or not values.shape[1]:
        identical = np.zeros(len(first), bool)
    else:
        a, b = values[first], values[second]
        identical = (np.isfinite(a) & np.isfinite(b) & (a == b)).all(axis=1)
    # Chance close pairs for a uniform field of this density: N² π r² / (2 A).
    from .probabilistic import Footprint
    area = Footprint(xy[good]).area if len(good) > 1 else np.nan
    expected = float(len(good)**2*np.pi*radius**2/(2*area)) if area and np.isfinite(area) else float("nan")
    frame = pd.DataFrame({"first_index": first, "second_index": second, "separation": separation, "identical": identical})
    return DuplicateReport(frame, float(radius), unit, int(len(good)), expected, names if values is not None else ())
