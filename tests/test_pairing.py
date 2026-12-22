"""One reference and one comparison, aligned and matched from their column roles (no Tk)."""
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest
from astropy import units as u

from catapack import Catalog, SkyColumns, crossmatch, register_catalogs
from catapack.alignment import TangentPlane
from catapack.gui_roles import ColumnRoles
from catapack.pairing import (
    AlignmentSettings,
    align_pair,
    match_pair,
    plane_unit,
    spatial_columns,
)


def field(n=400, seed=3):
    """Reference (sky and x/y, arcsec-like) and a rotated comparison in pixels; row i is the same star."""
    rng = np.random.default_rng(seed)
    plane = TangentPlane(150., 2.)
    xy, mag = rng.uniform(-60, 60, (n, 2)), rng.uniform(15, 22, n)
    ra, dec = plane.unproject(xy).T
    turn = np.array([[.8, -.6], [.6, .8]])
    pixels = xy@turn.T*10+500+rng.normal(0, .02, (n, 2))
    reference = Catalog(pd.DataFrame({"ra": ra, "dec": dec, "x": xy[:, 0], "y": xy[:, 1], "mag": mag}),
                        sky=SkyColumns("ra", "dec", "icrs"))
    comparison = Catalog(pd.DataFrame({"x": pixels[:, 0], "y": pixels[:, 1], "mag": mag}))
    return reference, ColumnRoles("XY", "x", "y", magnitude="mag").apply(comparison)


def settings(columns, tan, **options):
    return AlignmentSettings(columns, tan, {"tolerance": .05, "unit": "arcsec" if tan else "pixel", **options})


@pytest.mark.parametrize("spatial", ["Sky", "XY"])
def test_align_pair_equals_register_catalogs(spatial):
    reference, comparison = field()
    ColumnRoles(spatial, "x", "y", magnitude="mag").apply(reference)
    columns, _, _ = spatial_columns(reference)
    assert columns == (("ra", "dec") if spatial == "Sky" else ("x", "y"))
    pair = align_pair(comparison, reference, settings(columns, spatial == "Sky"))
    mag = comparison.table["mag"].to_numpy(float)
    direct = register_catalogs(comparison, reference, reference_columns=columns, reference_sky=spatial == "Sky",
                               tolerance=.05, unit="arcsec" if spatial == "Sky" else "pixel",
                               moving_priority=mag, reference_priority=mag)
    np.testing.assert_array_equal(pair.result.model.coefficients, direct.alignment.model.coefficients)
    pd.testing.assert_frame_equal(pair.result.pairs, direct.alignment.pairs)
    assert len(pair.reference_xy) == len(reference) and "x_aligned" in pair.catalog.table
    assert pair.catalog.metadata["alignment_initialization"] == "triangles"


def test_match_pair_modes():
    reference, comparison = field()
    ColumnRoles("Sky", "x", "y", magnitude="mag").apply(reference)
    with pytest.raises(ValueError, match="not aligned yet"):
        match_pair(reference, comparison, coordinates="aligned", radius=.1, unit="arcsec", policy="unique")
    with pytest.raises(ValueError, match="needs RA/Dec on both catalogs"):
        match_pair(reference, comparison, coordinates="sky", radius=.1, unit="arcsec", policy="unique")
    aligned = align_pair(comparison, reference, settings(("ra", "dec"), True))
    result = match_pair(reference, comparison, coordinates="aligned", radius=.1, unit="arcsec", policy="unique",
                        aligned=aligned)
    assert len(result.matches) == 400 and (result.matches.left_index == result.matches.right_index).all()
    assert result.config["context"]["frame"] == "aligned" and result.config["left_columns"] == ["ra", "dec"]
    sky = aligned.catalog  # carries ra_aligned, dec_aligned
    found = match_pair(reference, sky, coordinates="sky", radius=.1, unit="arcsec", policy="unique").matches
    pd.testing.assert_frame_equal(found, crossmatch(reference, sky, radius=.1*u.arcsec).matches)
    native = match_pair(reference, reference, coordinates="native", radius=.01, unit="pixel", policy="unique")
    assert len(native.matches) == 400 and native.config["context"] == {"frame": "native"}
    ColumnRoles("XY", "x", "y", unit="arcsec").apply(comparison)
    with pytest.raises(ValueError, match="units differ"):
        match_pair(reference, comparison, coordinates="native", radius=.1, unit="pixel", policy="unique")


def test_match_pair_probabilistic_uses_the_roles():
    reference, comparison = field(n=1500)
    ColumnRoles("Sky", magnitude="mag").apply(reference)
    aligned = align_pair(comparison, reference, settings(("ra", "dec"), True))
    result = match_pair(reference, comparison, coordinates="aligned", radius=.1, unit="arcsec",
                        policy="probabilistic", alpha=.01, aligned=aligned)
    assert len(result.matches) > 1400 and result.config["policy"] == "probabilistic"


def test_plane_unit():
    reference, _ = field()
    ColumnRoles("XY", "x", "y", unit="mm").apply(reference)
    assert plane_unit(reference, ("ra", "dec"), True) == "arcsec"
    assert plane_unit(reference, ("ra", "dec"), False) == "deg"
    assert plane_unit(reference, ("x", "y"), False) == "mm"


def test_pairing_does_not_import_tkinter():
    code = "import sys, catapack.pairing; assert 'tkinter' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)
