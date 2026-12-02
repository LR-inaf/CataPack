"""Auto-align: initialization ladder, chance test, degree by cross-validation, tolerance from residuals."""
from pathlib import Path

import numpy as np
import pytest

from catapack import AlignmentError
from catapack.tuning import auto_align, chance_pairs, select_degree, spatial_folds

ROOT = Path(__file__).resolve().parents[1]
# Optional private catalogs: the repository root or test_catalogs/ (both git-ignored).
DATA = next((p for p in (ROOT/"test_catalogs", ROOT) if (p/"NGC6749.CAT.v1").exists()), ROOT)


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
@pytest.mark.skipif(not (DATA/"NGC6749.CAT.v1").exists(), reason="User catalogs not bundled in the package")
def test_auto_align_ngc6749_gaia_hst():
    from catapack import read_catalog, SkyColumns, project_sky
    ref = read_catalog(DATA/"NGC6749_GAIAHUB_REWIND_CORR.csv").with_columns(sky=SkyColumns("ra", "dec", "icrs"))
    hst = read_catalog(DATA/"NGC6749.CAT.v1")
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


def test_distortion_map_shows_a_coherent_pattern_only_for_distorted_fields():
    from catapack import align, distortion_map
    rng = np.random.default_rng(8)
    for cubic, distorted in ((.001, True), (0., False)):
        moving, reference, _, _, true = field(rng, cubic=cubic, spurious=0)
        ref = reference[reference[:, 0] > 250]
        dmap = distortion_map(moving[:true], ref, unit="pixel")
        assert dmap.cells == int(np.clip(np.sqrt(true/20), 3, 24)) and dmap.counts.min() >= 5
        assert (dmap.significance > 20) is distorted
        assert list(dmap.table()) == ["x", "y", "dx", "dy", "se_x", "se_y", "pairs"]
    result = align(moving, reference, tolerance=2., degree=1, max_stars=80, max_trials=3000)
    assert result.moving_xy is not None and np.array_equal(result.moving_xy, moving)
    with pytest.raises(AlignmentError, match="six"):
        distortion_map(moving[:3], ref[:3])


def test_residual_step_shows_distortion_map_and_degree_study(tk_root, tmp_path):
    import time
    import tkinter as tk
    import pandas as pd
    from catapack import Catalog
    from catapack.gui import CataPackApp
    from catapack.gui_roles import ColumnRoles
    rng = np.random.default_rng(9)
    moving, reference, mp, rp, _ = field(rng, cubic=.001, n=1200)
    def make(xy, mag):
        frame = pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "mag": mag})
        return ColumnRoles("XY", "x", "y", "pixel", "mag", "", "mag", "", "").apply(Catalog.from_dataframe(frame))
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"ui.json")
    def wait():
        until = time.monotonic()+180
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
    try:
        app._accept_catalogs([make(reference, rp), make(moving, mp)], names=["ref", "cmp"])
        app.fields["tolerance"].set("2")
        residuals = app.residuals
        app.align_catalogs(auto=True); wait()
        residuals.plot_kind.set(residuals.PLOTS[5]); residuals.render()
        assert "degree 3 chosen by Auto-align" in residuals.info.get()
        app.fields["degree"].set("1"); app.fields["tolerance"].set("2"); app.fields["sample"].set("80")
        app.align_catalogs(); wait()
        assert app.alignment.model.degree == 1 and "auto_align" not in app.alignment.diagnostics
        residuals.plot_kind.set(residuals.PLOTS[5]); residuals.render()
        assert "degree 3 suggested by spatial cross-validation" in residuals.info.get()
        assert "current model degree 1" in residuals.info.get()
        residuals.plot_kind.set(residuals.PLOTS[4]); residuals.render()
        assert "affine RMS" in residuals.info.get() and residuals.colorbar is not None
        assert "disabled" in residuals.gain_entry.state()  # arrows are scaled to the cell size
        residuals.source.set("Matching"); residuals.render()
        assert residuals.info.get().startswith("Unavailable:")
    finally:
        app._close()


def test_chance_test_uses_the_found_separation_scale_in_dense_fields():
    # Legacy comparison (JWST, ~45k sources): with a generous radius the chance expectation
    # saturated at one chance pair per star and a correct registration was rejected.
    rng = np.random.default_rng(10)
    reference = rng.uniform(0, 100, (20000, 2)); magnitude = rng.uniform(16, 28, 20000)
    moving = reference*1.0001+[.3, -.2]+rng.normal(0, .004, reference.shape)
    seeds = np.column_stack([np.arange(200), np.arange(200)])
    result, advice = auto_align(moving, reference, tolerance=1., initial_pairs=seeds)
    assert advice.attempts[-1]["success"] and advice.attempts[-1]["test_radius"] < .1
    assert len(result.pairs) > 19000 and advice.settings["degree"] == 1
    a, b = rng.uniform(0, 100, (20000, 2)), rng.uniform(0, 100, (20000, 2))
    with pytest.raises(AlignmentError, match="chance"):
        auto_align(a, b, tolerance=1., initial_pairs=seeds)  # unrelated: still rejected


def test_degree_choice_uses_a_paired_comparison():
    rng = np.random.default_rng(12)
    xy = rng.uniform(-1, 1, (300, 2))
    target = xy+.004*np.column_stack([xy[:, 0]**3-xy[:, 0]*xy[:, 1]**2, xy[:, 1]**3])+rng.normal(0, .0015, xy.shape)
    study = select_degree(xy, target, max_degree=5)
    rows = {r["degree"]: r for r in study.rows if r["eligible"]}
    assert study.chosen == 3 and not rows[2]["acceptable"] and rows[2]["paired_delta"] > 2*rows[2]["paired_se"]
    assert all({"paired_delta", "paired_se", "acceptable"} <= set(r) for r in rows.values())
    assert "significantly worse" in study.reason


def test_auto_align_widens_a_tolerance_that_truncates_the_pairs():
    # A tolerance near the residual scale (σ ≈ 0.17 per axis) truncates the pairs
    # for the degree study; Auto-align widens it instead of failing.
    rng = np.random.default_rng(5)
    moving, reference, mp, rp, true = field(rng, cubic=0., noise=.4)
    result, advice = auto_align(moving, reference, tolerance=.25, moving_priority=mp, reference_priority=rp)
    assert advice.settings["initial_tolerance"] >= .5 and any(a["strategy"] == "widen" for a in advice.attempts)
    assert any("widened" in w for w in advice.warnings)
    assert len(result.pairs) >= .95*true


def test_auto_align_keeps_pairs_of_coordinates_stored_on_a_coarse_grid():
    # As float32 RA in both catalogs (54 mas steps near 180 deg) with 5 mas errors: X residuals are 0
    # or one whole step. A tolerance or clipping spread set by the 5 mas scatter drops every pair
    # one step apart (27% of the true pairs in a real JWST pair of catalogs).
    rng = np.random.default_rng(6)
    reference = rng.uniform(0, 100, (3000, 2))
    moving = reference+[3., -2.]+rng.normal(0, .005, reference.shape)
    step = .054
    for xy in (reference, moving):
        xy[:, 0] = np.round(xy[:, 0]/step)*step
    magnitude = rng.uniform(14, 22, len(reference))
    result, advice = auto_align(moving, reference, tolerance=.3, moving_priority=magnitude, reference_priority=magnitude)
    assert len(result.pairs) >= .99*len(reference)
    assert advice.sigma[0] >= step/np.sqrt(6)*.9 and any("grid" in w for w in advice.warnings)
    assert advice.settings["tolerance"] > step


LEGACY_RUN = DATA/"catapack_legacy_output"


@pytest.mark.integration
@pytest.mark.skipif(not (LEGACY_RUN/"NGC4068gr.nat").exists(), reason="Legacy comparison catalogs are not distributed")
def test_auto_align_ngc4068_chooses_the_cubic_model():
    # Legacy comparison: with the unpaired one-standard-error rule Auto-align kept degree 2,
    # although degree 3 (the hand-chosen legacy degree) was better star by star at about 4σ.
    import pandas as pd
    import astropy.units as u
    from catapack import Catalog, SkyColumns, register_catalogs
    def read(name, ra="RA", dec="Dec"):
        header = [l for l in open(LEGACY_RUN/name) if l.startswith("#") and len(l.split()) > 3][0].lstrip("#").split()
        table = pd.read_csv(LEGACY_RUN/name, sep=r"\s+", comment="#", header=None)
        table.columns = header[:table.shape[1]]
        return Catalog.from_dataframe(table[[ra, dec]].rename(columns={ra: "ra", dec: "dec"}), sky=SkyColumns("ra", "dec", "icrs"))
    reference, comparison = read("NGC4068gr_pan_SDSS.dat"), read("NGC4068gr.nat")
    registered = register_catalogs(comparison, reference, moving_columns=("ra", "dec"), reference_columns=("ra", "dec"),
                                   reference_sky=True, sky_seed_radius=1*u.arcsec, tolerance=1., auto_align=True)
    assert registered.advice.settings["degree"] == 3 and len(registered.alignment.pairs) > 290
    # Opposite roles with a tight tolerance (a beta-test report): the deep field is the reference and
    # 0.2 arcsec truncates the SDSS residuals (σ ≈ 0.1 arcsec per axis).
    registered = register_catalogs(reference, comparison, moving_columns=("ra", "dec"), reference_columns=("ra", "dec"),
                                   reference_sky=True, sky_seed_radius=.8757*u.arcsec, tolerance=.2, auto_align=True)
    assert registered.advice.settings["degree"] == 3 and len(registered.alignment.pairs) > 290
    # A manual degree 7 on the same pairs: SDSS stars far outside the deep field keep sensible positions
    # (continuation beyond the pairs); evaluating the polynomial there threw them by degrees.
    manual = register_catalogs(reference, comparison, moving_columns=("ra", "dec"), reference_columns=("ra", "dec"),
                               reference_sky=True, sky_seed_radius=.8757*u.arcsec, tolerance=.5, degree=7)
    table = manual.catalog.table
    offset = np.hypot((table.ra_aligned-table.ra)*np.cos(np.radians(table.dec)), table.dec_aligned-table.dec)*3600
    assert manual.alignment.model.outside_domain(table[["ra", "dec"]].to_numpy(float)).mean() > .5
    assert offset.max() < 10


@pytest.mark.integration
@pytest.mark.skipif(not (LEGACY_RUN/"N4351_F115W.dat").exists(), reason="Legacy comparison catalogs are not distributed")
def test_auto_align_n4351_keeps_pairs_one_float32_step_apart():
    # Two JWST catalogs with float32 RA/Dec: RA steps of 54 mas, true scatter about 5 mas.
    import astropy.units as u
    from catapack import SkyColumns, read_catalog, register_catalogs
    read = lambda name: read_catalog(LEGACY_RUN/name, sky=SkyColumns("ra", "dec", "icrs"))
    registered = register_catalogs(read("N4351_F150W.dat"), read("N4351_F115W.dat"), moving_columns=("ra", "dec"),
                                   reference_columns=("ra", "dec"), reference_sky=True, sky_seed_radius=.5*u.arcsec,
                                   tolerance=.3, auto_align=True)
    pairs = registered.alignment.pairs
    assert len(pairs) > 31500  # it kept only those with identical RA (25,546) before
    assert (pairs.residual_x.abs() > .04).mean() > .1  # pairs one RA step apart are kept
