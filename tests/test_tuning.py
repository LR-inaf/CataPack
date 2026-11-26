"""Auto-align: initialization ladder, chance test, degree by cross-validation, tolerance from residuals."""
from pathlib import Path

import numpy as np
import pytest

from catapack import AlignmentError
from catapack.tuning import auto_align, chance_pairs, select_degree, spatial_folds

ROOT = Path(__file__).resolve().parents[1]


def field(rng, *, cubic=0., n=1500, overlap=.25, spurious=300, noise=.03):
    reference = rng.uniform(0, 1000, (n, 2)); magnitude = rng.uniform(14, 22, n)
    u = (reference-500)/500
    shape = np.column_stack([u[:, 0]+cubic*(2*u[:, 0]**3-u[:, 0]*u[:, 1]**2),
                             u[:, 1]+cubic*(1.5*u[:, 1]**3+u[:, 0]**2*u[:, 1])])
    angle = np.deg2rad(17); rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    moving = shape@rotation.T*1200+3000+rng.normal(0, noise, reference.shape)
    keep = reference[:, 0] > overlap*1000
    moving, mags = moving[keep], magnitude[keep]+rng.normal(0, .03, keep.sum())
    moving = np.vstack([moving, rng.uniform(moving.min(0), moving.max(0), (spurious, 2))])
    mags = np.r_[mags, rng.uniform(14, 22, spurious)]
    return moving, reference, mags, magnitude, int(keep.sum())


def test_auto_align_recovers_a_known_cubic_distortion():
    rng = np.random.default_rng(3)
    moving, reference, mp, rp, true = field(rng, cubic=.001)
    result, advice = auto_align(moving, reference, tolerance=2., moving_priority=mp, reference_priority=rp)
    assert advice.settings["degree"] == 3
    assert advice.settings["tolerance"] < .1*advice.settings["initial_tolerance"]
    assert len(result.pairs) >= .97*true and (result.pairs.moving_index < true).all()
    assert result.diagnostics["auto_align"]["degree"] == 3 and advice.attempts[-1]["success"]
    assert any("proper motions" in w for w in advice.warnings)


def test_affine_field_keeps_degree_one():
    rng = np.random.default_rng(4)
    moving, reference, mp, rp, true = field(rng, cubic=0.)
    result, advice = auto_align(moving, reference, tolerance=2., moving_priority=mp, reference_priority=rp)
    assert advice.settings["degree"] == 1 and len(result.pairs) >= .97*true


def test_unrelated_fields_are_rejected_against_chance():
    rng = np.random.default_rng(5)
    a, b = rng.uniform(0, 100, (400, 2)), rng.uniform(0, 100, (400, 2))
    with pytest.raises(AlignmentError, match="chance|triangle"):
        auto_align(a, b, tolerance=.5, moving_priority=rng.uniform(14, 20, 400), reference_priority=rng.uniform(14, 20, 400))


def test_folds_span_the_field_and_degree_needs_pairs_per_term():
    rng = np.random.default_rng(6)
    xy = rng.uniform(0, 1, (2000, 2))
    folds = spatial_folds(xy)
    for k in range(4):
        part = xy[folds == k]
        assert .2 < len(part)/len(xy) < .3 and np.ptp(part, axis=0).min() > .9  # spread over the whole field
    target = xy*2+.01*xy**2
    study = select_degree(xy[:200], target[:200], max_degree=7)
    eligible = {r["degree"]: r["eligible"] for r in study.rows}
    assert eligible[2] and eligible[4] and not eligible[5]  # 200 pairs: at most ~15 terms at 10 pairs/term
    assert chance_pairs(xy, xy, .001) == pytest.approx(2000*2000*np.pi*1e-6, rel=.2)  # occupied area ≈ 1


@pytest.mark.integration
@pytest.mark.skipif(not (ROOT/"NGC6749.CAT.v1").exists(), reason="User catalogs not bundled in the package")
def test_auto_align_ngc6749_gaia_hst():
    from catapack import read_catalog, SkyColumns, project_sky
    ref = read_catalog(ROOT/"NGC6749_GAIAHUB_REWIND_CORR.csv").with_columns(sky=SkyColumns("ra", "dec", "icrs"))
    hst = read_catalog(ROOT/"NGC6749.CAT.v1")
    g = ref.table["gmag"].to_numpy(float, na_value=np.nan)
    m = hst.table["m6061c(6)"].to_numpy(float, na_value=np.nan); m[m == 0] = np.nan
    result, advice = auto_align(hst.table[["x(3)", "y(4)"]].to_numpy(float), project_sky(ref)[0], tolerance=.2,
                                unit="arcsec", moving_priority=m, reference_priority=g)
    assert advice.settings["degree"] == 2 and len(result.pairs) > 1500
    assert advice.settings["tolerance"] < .03 and max(advice.sigma) < .005


def test_chance_estimate_is_not_inflated_for_sparse_catalogs():
    """Regression: a fixed fine occupancy grid made 100 uniform stars look 10x denser."""
    rng = np.random.default_rng(12)
    xy = rng.uniform(-18, 18, (100, 2))
    expected = 100*100/36**2*np.pi*.5**2
    assert chance_pairs(xy, xy, .5) == pytest.approx(expected, rel=.35)
