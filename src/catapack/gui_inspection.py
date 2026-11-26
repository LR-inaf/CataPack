"""Display precision and row-based inspection shared by desktop plots."""
from dataclasses import dataclass
import math

import numpy as np
from astropy import units as u


def display_number(value, unit=None):
    if value is None or not np.isfinite(value):
        return "—"
    decimals = 3
    if unit:
        try:
            resolution = (1e-6*u.arcsec).to_value(u.Unit(unit))
            decimals = max(0, int(math.ceil(-math.log10(resolution))))
        except (ValueError, TypeError, u.UnitConversionError):
            pass
    text = f"{value:.{decimals}f}".rstrip("0").rstrip(".") if decimals else f"{value:.0f}"
    return "0" if text in ("", "-0") else text


@dataclass(frozen=True)
class SelectedPair:
    reference: int
    comparison: int
    source: str
    accepted: bool = True
    separation: float | None = None


def pair_caption(app):
    pair = app.selected_pair
    if pair is None:
        return ""
    def label(cat, index):
        value = str(cat.table[cat.id_column].iloc[index])
        return value if len(value) <= 48 else value[:24]+"…"+value[-20:]
    status = pair.source if pair.accepted else "Matching candidate"
    return f"{status}\nID 1: {label(app.left, pair.reference)}\nID 2: {label(app.right, pair.comparison)}"


def selection_box(ax, text, colors, scale=1.):
    artist = ax.text(.02, .98, text, transform=ax.transAxes, va="top", ha="left", fontsize=8*scale,
                     color=colors["fg"], zorder=20,
                     bbox={"boxstyle": "round,pad=0.45", "facecolor": colors["panel"],
                           "edgecolor": colors["selected"], "alpha": .94})
    artist.set_in_layout(False)
    return artist


def clear_artists(artists):
    for artist in artists:
        try:
            artist.remove()
        except (ValueError, NotImplementedError):
            pass
    artists.clear()


def reveal_points(ax, points):
    """Bring an off-screen selection into view, retaining current zoom where possible."""
    points = np.asarray(points, float).reshape(-1, 2)
    points = points[np.isfinite(points).all(axis=1)]
    if not len(points):
        return
    for axis, getter, setter in ((0, ax.get_xlim, ax.set_xlim), (1, ax.get_ylim, ax.set_ylim)):
        bounds = getter(); lo, hi = sorted(bounds)
        low, high = points[:, axis].min(), points[:, axis].max()
        if low < lo or high > hi:
            half = max((hi-lo)/2, (high-low)*.6, 1e-12)
            center = (low+high)/2
            limits = (center-half, center+half)
            setter(limits[::-1] if bounds[0] > bounds[1] else limits)
