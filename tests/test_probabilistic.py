"""Probabilistic counterpart model: calibration, acceptance at a false-match fraction, null test."""
import numpy as np
import pytest

from catapack import MatchError, TangentPlane
from catapack.probabilistic import Footprint, PlanarGeometry, cross_density, counterparts_planar, counterparts_sky, position_covariance


def field(rng, *, n=3000, fraction=.7, extra=4000, sigma=.05, size=100., cluster=False):
    """Reference positions; comparison = noisy counterparts of a fraction + unrelated sources."""
    def positions(count):
        if not cluster:
            return rng.uniform(0, size, (count, 2))
        return np.vstack([np.clip(rng.normal(size/2, size/12, (count//2, 2)), 0, size),
                          rng.uniform(0, size, (count-count//2, 2))])
    reference = positions(n)
    has = rng.random(n) < fraction
    comparison = np.vstack([reference[has]+rng.normal(0, sigma, (has.sum(), 2)), positions(extra)])
    truth = np.full(n, -1); truth[np.flatnonzero(has)] = np.arange(has.sum())
    return reference, comparison, truth


def realised_false(result, mask, truth):
    accepted = result.candidates[mask]
    return int((truth[accepted.reference_index.to_numpy()] != accepted.comparison_index.to_numpy()).sum())


@pytest.mark.parametrize("cluster", [False, True])
def test_model_recovers_sigma_and_prior_and_controls_false_matches(cluster):
    rng = np.random.default_rng(1 if not cluster else 2)
    reference, comparison, truth = field(rng, cluster=cluster)
    result = counterparts_planar(reference, comparison, radius=1.)
    assert result.calibrated and not result.warnings
    assert result.sigma == pytest.approx(.05, rel=.05)
    assert result.model.prior == pytest.approx((truth >= 0).mean(), abs=.02)
    assert result.radius == pytest.approx(6*result.model.tau.max(), rel=.02)  # set before the final refit
    for alpha in (.01, .05):
        mask, threshold, expected = result.accept(alpha)
        assert expected <= alpha*mask.sum()+1e-9 and 0 < threshold <= 1
        wrong = realised_false(result, mask, truth)
        assert abs(wrong-expected) < 4*np.sqrt(expected)+3  # within simulation noise of the model's expectation
    curve = result.acceptance_curve()
    assert curve.accepted.is_monotonic_increasing and list(curve) == ["alpha", "accepted", "expected_false", "threshold"]
    histogram = result.histogram(12)
    model = histogram.expected_true+histogram.expected_chance
    assert np.all(np.abs(histogram.observed-model) < 5*np.sqrt(model)+10)
    null = result.null_test(.01)
    assert null["model_expected_false"]/3-3 < null["null_accepted"] < 3*null["model_expected_false"]+5


def test_one_to_one_and_two_sided_probabilities():
    rng = np.random.default_rng(3)
    reference, comparison, _ = field(rng, extra=8000)
    result = counterparts_planar(reference, comparison, radius=1.)
    c = result.candidates
    assigned = c[c.assigned]
    assert assigned.reference_index.is_unique and assigned.comparison_index.is_unique
    claimed = c.groupby("comparison_index").probability_two_sided.sum()
    assert claimed.max() <= 1+1e-6 and c.groupby("comparison_index").probability.sum().max() > 1.2
    assert c.groupby("reference_index").probability_two_sided.sum().max() <= 1+1e-9
    assert set(c) >= {"dx", "dy", "distance", "sigma_used", "normalized_distance", "log_lr", "probability"}


def test_unrelated_catalogs_give_no_acceptances():
    rng = np.random.default_rng(4)
    result = counterparts_planar(rng.uniform(0, 100, (3000, 2)), rng.uniform(0, 100, (3000, 2)), radius=1., sigma=.05)
    mask, _, _ = result.accept(.01)
    assert mask.sum() == 0 and not result.calibrated and "not calibrated" in result.warnings[0]


def test_declared_errors_are_recalibrated_when_wrong():
    rng = np.random.default_rng(5)
    reference = rng.uniform(0, 100, (4000, 2)); has = rng.random(4000) < .7
    s_ref, s_cmp = rng.uniform(.01, .04, 4000), rng.uniform(.02, .08, has.sum())
    true = np.sqrt(s_ref[has]**2+s_cmp**2)
    comparison = np.vstack([reference[has]+rng.normal(0, 1, (has.sum(), 2))*true[:, None], rng.uniform(0, 100, (4000, 2))])
    declared = np.r_[s_cmp, np.full(4000, .03)]/2  # comparison errors declared too small by ×2
    truth = np.full(4000, -1); truth[np.flatnonzero(has)] = np.arange(has.sum())
    result = counterparts_planar(reference, comparison, radius=1., reference_cov=position_covariance("circular", s_ref),
                          comparison_cov=position_covariance("circular", declared))
    assert result.model.scale > 1.3
    mask, _, expected = result.accept(.01)
    assert abs(realised_false(result, mask, truth)-expected) < 4*np.sqrt(expected)+3


def test_sigma_follows_comparison_magnitude_without_declared_errors():
    rng = np.random.default_rng(6)
    reference = rng.uniform(0, 100, (6000, 2)); has = rng.random(6000) < .7
    magnitude = rng.uniform(16, 24, has.sum())
    sigma = np.sqrt(.01**2+.01**2*10**(.4*(magnitude-20)))
    comparison = np.vstack([reference[has]+rng.normal(0, 1, (has.sum(), 2))*sigma[:, None], rng.uniform(0, 100, (3000, 2))])
    result = counterparts_planar(reference, comparison, radius=2., comparison_mag=np.r_[magnitude, rng.uniform(16, 24, 3000)])
    tau = result.model.tau
    assert len(tau) >= 4 and np.all(np.diff(tau) > 0) and tau[0] == pytest.approx(.0103, rel=.15)


def test_partial_overlap_prior_counts_only_the_footprint():
    rng = np.random.default_rng(7)
    reference = rng.uniform(0, 100, (4000, 2)); has = rng.random(4000) < .7; inside = reference[:, 0] > 60
    comparison = np.vstack([reference[has & inside]+rng.normal(0, .05, ((has & inside).sum(), 2)),
                            rng.uniform([60, 0], [100, 100], (1500, 2))])
    result = counterparts_planar(reference, comparison, radius=1.)
    assert result.model.prior == pytest.approx(has[inside].mean(), abs=.03)
    assert abs(result.in_footprint.sum()-inside.sum()) < .03*inside.sum()


def test_sky_offsets_are_local_arcsec_at_high_declination():
    rng = np.random.default_rng(8)
    plane = TangentPlane(6., -72.)
    xy = rng.uniform(-60, 60, (4000, 2)); has = rng.random(4000) < .6
    comparison = np.vstack([xy[has]+rng.normal(0, .03, (has.sum(), 2)), rng.uniform(-60, 60, (3000, 2))])
    result = counterparts_sky(plane.unproject(xy), plane.unproject(comparison), radius_arcsec=.5)
    assert result.unit == "arcsec" and result.sigma == pytest.approx(.03, rel=.07)
    likely = result.candidates[result.candidates.probability > .99]
    simulated = comparison[likely.comparison_index]-xy[likely.reference_index]  # arcsec in the central plane
    np.testing.assert_allclose(likely[["dx", "dy"]].to_numpy(), simulated, atol=1e-4)  # local (east, north)


def test_position_covariance_forms():
    np.testing.assert_allclose(position_covariance("circular", [2.])[0], [4, 4, 0])
    np.testing.assert_allclose(position_covariance("radial_rms", [np.sqrt(2)])[0], [1, 1, 0])
    radius = np.sqrt(-2*np.log(.05))  # 95% radius of a unit 2-D Gaussian
    np.testing.assert_allclose(position_covariance("confidence", [radius], percent=95)[0], [1, 1, 0])
    np.testing.assert_allclose(position_covariance("ellipse", [2.], [1.], [90.])[0], [4, 1, 0], atol=1e-12)  # major axis east
    np.testing.assert_allclose(position_covariance("axis", [1.], [1.], ra="time_seconds", dec_deg=[60.])[0], [56.25, 1, 0])
    np.testing.assert_allclose(position_covariance("axis", [1.], [2.], [.5], unit_factor=1000)[0], [1e6, 4e6, 1e6])
    assert np.isnan(position_covariance("circular", [0.])[0]).all()
    with pytest.raises(MatchError):
        position_covariance("axis", [1.], [1.], ra="angle")


def test_footprint_and_density_follow_edges():
    rng = np.random.default_rng(9)
    comparison = rng.uniform(0, 100, (20000, 2))
    footprint = Footprint(comparison)
    assert footprint.area == pytest.approx(1e4, rel=.02)
    assert footprint.inside(np.array([[50., 50.], [150., 50.]])).tolist() == [True, False]
    edge = np.array([[0., 50.], [50., 50.]])
    density, _, overall = cross_density(PlanarGeometry(edge, comparison, "px"))
    assert overall == pytest.approx(2., rel=.02)
    assert density[0] == pytest.approx(2., rel=.3) and density[1] == pytest.approx(2., rel=.3)


def test_heavy_tails_are_fitted_and_extend_the_search():
    rng = np.random.default_rng(11)
    reference = rng.uniform(0, 100, (5000, 2)); has = rng.random(5000) < .7
    weight = rng.chisquare(3, has.sum())/3  # Student-t with ν = 3 as a Gaussian scale mixture
    comparison = np.vstack([reference[has]+rng.normal(0, .03, (has.sum(), 2))/np.sqrt(weight)[:, None],
                            rng.uniform(0, 100, (5000, 2))])
    truth = np.full(5000, -1); truth[np.flatnonzero(has)] = np.arange(has.sum())
    result = counterparts_planar(reference, comparison, radius=1.)
    assert result.model.nu == 3 and result.summary()["tail_nu"] == 3
    assert result.sigma == pytest.approx(.03, rel=.07) and result.radius > 6*result.sigma
    mask, _, expected = result.accept(.01)
    assert realised_false(result, mask, truth) < expected+4*np.sqrt(expected)+3
    gaussian = counterparts_planar(reference, comparison, radius=1., tails="gaussian")
    assert np.isinf(gaussian.model.nu) and gaussian.sigma > 1.2*result.sigma


@pytest.mark.integration
def test_ngc6749_gaia_hst_registered_plane():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    root = next((p for p in (root/"test_catalogs", root) if (p/"NGC6749.CAT.v1").exists()), root)  # git-ignored
    gaia, hst = root/"NGC6749_GAIAHUB_REWIND_CORR.csv", root/"NGC6749.CAT.v1"
    if not gaia.exists() or not hst.exists():
        pytest.skip("NGC 6749 catalogs are not distributed with CataPack.")
    from catapack import SkyColumns, project_sky, read_catalog, register_catalogs
    reference = read_catalog(gaia).with_columns(sky=SkyColumns("ra", "dec", "icrs"))
    comparison = read_catalog(hst)
    g = reference.table["gmag"].to_numpy(float, na_value=np.nan)
    m = comparison.table["m6061c(6)"].to_numpy(float, na_value=np.nan); m[m == 0] = np.nan
    registered = register_catalogs(comparison, reference, moving_columns=("x(3)", "y(4)"), reference_sky=True,
                                   tolerance=.2, moving_priority=m, reference_priority=g, auto_align=True)
    result = counterparts_planar(project_sky(reference)[0], registered.catalog.table[["x_aligned", "y_aligned"]].to_numpy(float),
                          radius=.1, unit="arcsec")
    assert result.calibrated and np.isfinite(result.model.nu) and .001 < result.sigma < .006
    mask, _, expected = result.accept(.01)
    assert mask.sum() > 2400 and expected <= .01*mask.sum()
    null = result.null_test(.01)
    assert null["null_accepted"] < 3*expected+5


def catalogs(rng, *, sky=False):
    import pandas as pd
    from catapack import Catalog, SkyColumns
    xy = rng.uniform(-60, 60, (3000, 2)); has = rng.random(3000) < .7
    other = np.vstack([xy[has]+rng.normal(0, .05, (has.sum(), 2)), rng.uniform(-60, 60, (3000, 2))])
    if not sky:
        return (Catalog.from_dataframe(pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1]})),
                Catalog.from_dataframe(pd.DataFrame({"x": other[:, 0], "y": other[:, 1]})), has)
    plane = TangentPlane(10., 20.)
    make = lambda values: Catalog.from_dataframe(pd.DataFrame(dict(zip(["ra", "dec"], plane.unproject(values).T))),
                                                 sky=SkyColumns("ra", "dec", "icrs"))
    return make(xy), make(other), has


def test_crossmatch_probabilistic_policy_sky_and_planar(tmp_path):
    import json
    import astropy.units as u
    from catapack import crossmatch, crossmatch_planar, crossmatch_to_disk
    rng = np.random.default_rng(12)
    left, right, has = catalogs(rng, sky=True)
    result = crossmatch(left, right, radius=1*u.arcsec, policy="probabilistic", alpha=.01)
    c, config = result.candidates, result.config
    assert {"probability", "probability_reference", "log_lr", "sigma_used", "offset_east_arcsec"} <= set(c)
    matches = result.matches
    assert matches.left_index.is_unique and matches.right_index.is_unique
    assert config["expected_false_matches"] <= .01*len(matches) and config["radius_arcsec"] < 1
    assert (matches.probability >= config["probability_threshold"]).all() and abs(len(matches)-1960) < 150
    assert set(result.unmatched_left.reason) <= {"no_candidate", "below_probability"}
    assert result.model is not None and config["probabilistic"]["sigma"] == pytest.approx(.05, rel=.07)
    result.write(tmp_path/"out")
    assert json.loads((tmp_path/"out"/"manifest.json").read_text())["summary"]["config"]["policy"] == "probabilistic"
    planar_left, planar_right, _ = catalogs(np.random.default_rng(12))
    planar = crossmatch_planar(planar_left, planar_right, radius=1., unit="arcsec", policy="probabilistic", alpha=.001)
    assert planar.config["alpha"] == .001 and planar.summary()["accepted_pairs"] < len(matches)
    assert {"residual_x", "left_x", "probability"} <= set(planar.candidates)
    with pytest.raises(MatchError, match="in-memory"):
        crossmatch_to_disk(left, right, tmp_path/"disk", radius=1*u.arcsec, policy="probabilistic")


def test_gui_optimal_parameters_then_probabilistic_match(tk_root, tmp_path):
    import time
    import tkinter as tk
    import pandas as pd
    from catapack import Catalog
    from catapack.gui import CataPackApp
    from catapack.gui_roles import ColumnRoles
    rng = np.random.default_rng(13)
    xy = rng.uniform(0, 1000, (2500, 2)); mag = rng.uniform(15, 22, 2500); has = rng.random(2500) < .8
    angle = np.deg2rad(20); rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    moved = np.vstack([(xy[has]-500)@rotation.T*1.2+rng.normal(0, .05, (has.sum(), 2)), rng.uniform(-700, 700, (1500, 2))])
    mags = np.r_[mag[has], rng.uniform(15, 22, 1500)]
    make = lambda p, m: ColumnRoles("XY", "x", "y", "pixel", "mag", "", "mag", "", "").apply(
        Catalog.from_dataframe(pd.DataFrame({"x": p[:, 0], "y": p[:, 1], "mag": m})))
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json"); app.root.withdraw()
    def wait():
        until = time.monotonic()+120
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
    try:
        app._accept_catalogs([make(xy, mag), make(moved, mags)], names=["ref", "cmp"])
        app.fields["tolerance"].set("2"); app.align_catalogs(auto=True); wait()
        app.fields["radius"].set("3")
        app.optimal_matching(); wait()
        assert app.fields["policy"].get() == "probabilistic" and float(app.fields["radius"].get()) < 3
        assert app.match_info.get().startswith("Optimal parameters (Aligned plane)") and "null test" in app.match_info.get()
        assert "probable duplicates within the search radius (identical mag" in app.match_info.get()
        assert app.result is None  # nothing matched yet
        app.fields["false_rate"].set("0.5"); app.match(); wait()
        assert app.result.config["policy"] == "probabilistic" and app.result.config["alpha"] == .005
        assert "probabilistic at 0.5% false matches" in app.match_info.get()
        assert abs(int(app.result.candidates.accepted.sum())-has.sum()) < .1*has.sum()
        residuals = app.residuals
        residuals.plot_kind.set(residuals.PLOTS[6]); residuals.render()
        assert "accepted at 0.5% false matches" in residuals.info.get()
        app.fields["false_rate"].set("150"); app.match()
        assert "between 0 and 100" in app.status.get()
        app.reset_matching_fields()
        assert app.fields["policy"].get() == "unique" and app.fields["false_rate"].get() == "1"
    finally:
        app._close()


def test_position_error_roles_validate_and_convert():
    import pandas as pd
    from dataclasses import replace
    from catapack import Catalog, CatalogError
    from catapack.gui_roles import ColumnRoles
    catalog = Catalog.from_dataframe(pd.DataFrame({"x": [1., 2.], "y": [3., 4.], "e": [10., 20.], "f": [5., 5.],
                                                   "pa": [0., 90.]}))
    roles = ColumnRoles("XY", "x", "y", "pixel", pos_err_form="circular", pos_err_a="e", pos_err_unit="mas")
    roles.apply(catalog)
    np.testing.assert_allclose(roles.position_errors(catalog, "arcsec"), [[1e-4, 1e-4, 0], [4e-4, 4e-4, 0]])
    with pytest.raises(CatalogError, match="cannot be used in a pixel plane"):
        roles.position_errors(catalog, "pixel")
    pixel = replace(roles, pos_err_unit="pixel")
    np.testing.assert_allclose(pixel.position_errors(catalog, "pixel")[0], [100, 100, 0])
    ellipse = replace(roles, pos_err_form="ellipse", pos_err_b="f", pos_err_c="pa")
    np.testing.assert_allclose(ellipse.position_errors(catalog, "mas"), [[25, 100, 0], [400, 25, 0]], atol=1e-9)
    for bad, message in ((replace(roles, pos_err_form="axis"), "needs 2 or 3"),
                         (replace(roles, pos_err_unit=""), "Declare the unit"),
                         (replace(roles, pos_err_form="confidence"), "percentage"),
                         (replace(roles, pos_err_a="missing"), "does not exist"),
                         (replace(roles, pos_err_form="axis", pos_err_a="", pos_err_b="e", pos_err_c="f"), "filled from the first")):
        with pytest.raises(CatalogError, match=message):
            bad.apply(catalog)
    assert ColumnRoles("XY", "x", "y").position_errors(catalog, "pixel") is None


def test_gui_declared_comparison_errors_are_propagated_and_recalibrated(tk_root, tmp_path):
    import time
    import tkinter as tk
    import pandas as pd
    from catapack import Catalog
    from catapack.gui import CataPackApp
    from catapack.gui_roles import ColumnRoles
    rng = np.random.default_rng(14)
    xy = rng.uniform(0, 1000, (2500, 2)); mag = rng.uniform(15, 22, 2500); has = rng.random(2500) < .8
    angle = np.deg2rad(20); rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    sigma = rng.uniform(.03, .12, has.sum())  # comparison pixels; reference plane σ = sigma/2
    moved = np.vstack([(xy[has]-500)@rotation.T*2.+rng.normal(0, 1, (has.sum(), 2))*sigma[:, None],
                       rng.uniform(-1000, 1000, (1500, 2))])
    declared = np.r_[sigma, np.full(1500, .06)]/2  # declared too small by ×2
    reference = ColumnRoles("XY", "x", "y", "pixel", "mag", "", "mag", "", "").apply(
        Catalog.from_dataframe(pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "mag": mag})))
    comparison = ColumnRoles("XY", "x", "y", "pixel", "mag", "", "mag", "", "", pos_err_form="circular", pos_err_a="err",
                             pos_err_unit="pixel").apply(Catalog.from_dataframe(pd.DataFrame(
                                 {"x": moved[:, 0], "y": moved[:, 1], "mag": np.r_[mag[has], rng.uniform(15, 22, 1500)],
                                  "err": declared})))
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json"); app.root.withdraw()
    def wait():
        until = time.monotonic()+120
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
    try:
        app._accept_catalogs([reference, comparison], names=["ref", "cmp"])
        app.fields["tolerance"].set("2"); app.align_catalogs(auto=True); wait()
        options = app._probabilistic_options(app.right, app.alignment, reference=app.left, mode="Aligned plane")
        assert options["reference_cov"] is None
        np.testing.assert_allclose(options["comparison_cov"][:has.sum(), 0], (sigma/2/2)**2, rtol=.02)  # ×½ scale
        app.fields["policy"].set("probabilistic"); app.fields["radius"].set("1"); app.match(); wait()
        assert app.result.model.model.scale == pytest.approx(2, rel=.15)
        assert abs(int(app.result.candidates.accepted.sum())-has.sum()) < .05*has.sum()
    finally:
        app._close()


def test_review_regressions_null_rule_quantized_positions_and_bins():
    rng = np.random.default_rng(15)
    reference, comparison, truth = field(rng, n=4000, fraction=.5, sigma=.3, extra=6000, size=1000.)
    result = counterparts_planar(reference, comparison, radius=1.5)
    mask, threshold, _ = result.accept(.05)
    wrong = realised_false(result, mask, truth)
    null = result.null_test(.05)
    assert wrong/1.6 < null["null_accepted"] < 1.6*wrong  # same acceptance rule as the real match
    # Quantized coordinates: many identical positions must not collapse σ.
    grid = rng.uniform(0, 1000, (3000, 2))
    quantized = counterparts_planar(np.round(grid), np.round(grid+rng.normal(0, .2, grid.shape)), radius=3.)
    assert quantized.sigma > .3 and quantized.accept(.01)[0].sum() > 2900 and quantized.warnings
    # Explicit magnitude bins when every candidate has declared (reference) errors.
    covariance = position_covariance("circular", np.full(len(reference), .3))
    binned = counterparts_planar(reference, comparison, radius=1.5, reference_cov=covariance,
                                 comparison_mag=rng.uniform(15, 20, len(comparison)), magnitude_bins=3)
    assert len(binned.model.tau) == 1


def test_review_regressions_error_units_and_comparison_propagation(tk_root, tmp_path):
    import tkinter as tk
    import pandas as pd
    from dataclasses import asdict
    from catapack import Catalog, SkyColumns
    from catapack.alignment import TangentPlane, fit_transform
    from catapack.gui import CataPackApp
    from catapack.gui_roles import ColumnRoles
    # The RA convention applies even when the declared unit equals the plane unit.
    frame = pd.DataFrame({"x": [0.], "y": [0.], "a": [.01], "b": [.1]})
    roles = ColumnRoles("XY", "x", "y", pos_err_form="axis", pos_err_a="a", pos_err_b="b", pos_err_unit="arcsec",
                        pos_err_ra="time_seconds")
    np.testing.assert_allclose(np.sqrt(roles.position_errors(Catalog.from_dataframe(frame), "arcsec", dec_deg=[60.])[0, :2]),
                               [.075, .1])
    # Sky comparison errors reach the reference plane unchanged through an identity-like registration.
    rng = np.random.default_rng(16)
    ra, dec = 10+rng.uniform(-.01, .01, 50), 20+rng.uniform(-.01, .01, 50)
    plane = TangentPlane(10., 20.); target = plane.project(ra, dec)
    comparison = Catalog.from_dataframe(pd.DataFrame({"ra": ra/15, "dec": dec, "e": .1}),
                                        sky=SkyColumns("ra", "dec", "icrs", ra_unit="hourangle"))
    comparison.metadata["gui_column_roles"] = asdict(ColumnRoles("Sky", pos_err_form="circular", pos_err_a="e",
                                                                 pos_err_unit="arcsec"))
    reference = Catalog.from_dataframe(pd.DataFrame({"x": ra, "y": dec}))
    class Alignment: pass
    raw = np.column_stack([ra/15, dec])
    alignment = Alignment(); alignment.model = fit_transform(raw, target, degree=1).model; alignment.moving_xy = raw
    alignment.model.reference_plane = plane
    cov = CataPackApp._declared_position_errors(reference, comparison, alignment, "Aligned plane")["comparison_cov"]
    np.testing.assert_allclose(np.sqrt(cov[:, :2]), .1, rtol=1e-3)
    # Explicit Aligned plane without an alignment: a message, not an exception.
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json"); app.root.withdraw()
    try:
        app._accept_catalogs([reference.with_columns(sky=None), comparison], names=["ref", "cmp"])
        app.match_mode.set("Aligned plane"); app.fields["policy"].set("probabilistic")
        app.match()
        assert "alignment first" in app.status.get() and not app.busy
    finally:
        app._close()


def test_coordinate_grids_are_detected_and_modelled():
    """Legacy comparison (JWST, float32 RA): true pairs straddling a 55 mas RA step must stay possible."""
    import pandas as pd
    import astropy.units as u
    from catapack import Catalog, SkyColumns, crossmatch
    from catapack.probabilistic import coordinate_step, sky_rounding
    rng = np.random.default_rng(17)
    plane = TangentPlane(186., 12.2)
    xy = rng.uniform(-60, 60, (6000, 2)); has = rng.random(6000) < .8
    sky_ref = plane.unproject(xy)
    sky_cmp = plane.unproject(np.vstack([xy[has]+rng.normal(0, [.008, .004], (has.sum(), 2)),
                                         rng.uniform(-60, 60, (2000, 2))]))
    to32 = lambda radec: radec.astype(np.float32).astype(float)  # single-precision storage
    assert coordinate_step(to32(sky_ref)[:, 0]) == pytest.approx(2**-16)
    assert coordinate_step(sky_ref[:, 0]) == 0
    assert np.sqrt(sky_rounding(to32(sky_ref))[0]) == pytest.approx(2**-16*3600*np.cos(np.deg2rad(12.2))/np.sqrt(12), rel=.02)
    make = lambda radec: Catalog.from_dataframe(pd.DataFrame({"ra": radec[:, 0], "dec": radec[:, 1]}),
                                                sky=SkyColumns("ra", "dec", "icrs"))
    left, right = make(to32(sky_ref)), make(to32(sky_cmp))
    truth = np.full(6000, -1); truth[np.flatnonzero(has)] = np.arange(has.sum())
    aware = crossmatch(left, right, radius=1*u.arcsec, policy="probabilistic", alpha=.03)
    naive = crossmatch(left, right, radius=1*u.arcsec, policy="probabilistic", alpha=.03,
                       probabilistic={"rounding": np.zeros(3)})
    assert aware.config["probabilistic"]["rounding_sigma"][0] > .015 and aware.model.warnings
    found = lambda result: int((truth[result.matches.left_index] == result.matches.right_index).sum())
    assert found(aware) > .9*has.sum() and found(aware) > found(naive)+300
    false = len(aware.matches)-found(aware)
    assert false < .05*len(aware.matches)


def test_elliptical_scatter_is_fitted_when_the_data_need_it():
    rng = np.random.default_rng(18)
    reference = rng.uniform(0, 100, (5000, 2)); has = rng.random(5000) < .7
    comparison = np.vstack([reference[has]+rng.normal(0, 1, (has.sum(), 2))*[.01, .05], rng.uniform(0, 100, (4000, 2))])
    result = counterparts_planar(reference, comparison, radius=1.)
    assert result.model.anisotropic and result.summary()["scatter_axis_ratio"] == pytest.approx(5, rel=.15)
    isotropic = counterparts_planar(reference, reference+rng.normal(0, .02, reference.shape), radius=1.)
    assert isotropic.summary()["scatter_axis_ratio"] < 1.15
