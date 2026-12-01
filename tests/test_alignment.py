import numpy as np
import pandas as pd
import pytest

from catapack import (AlignmentError, Catalog, SkyColumns, TangentPlane, PlateTransform,
                      align, fit_transform, project_sky, transform, CancelledError)


def test_triangle_unknown_rotation_scale_reflection_and_order():
    rng = np.random.default_rng(42)
    moving = rng.uniform(-100, 100, (90, 2))
    matrix = np.array([[.8, -.6], [-.6, -.8]])*1.7
    reference = moving @ matrix.T + [830., -512.]
    order = rng.permutation(len(reference))
    result = align(moving, reference[order], tolerance=.05, max_stars=45, min_matches=10)
    assert len(result.pairs) == len(moving)
    np.testing.assert_allclose(result.model.apply(moving), reference, atol=1e-8)
    assert result.converged


def test_triangle_with_noise_missing_stars_and_outliers():
    rng = np.random.default_rng(19)
    common = rng.uniform(0, 1000, (45, 2))
    extra = rng.uniform(0, 1000, (8, 2))
    angle = .32
    matrix = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])*.7
    moving = np.vstack([common, extra])
    truth = common @ matrix.T + [100., -40.]
    ref = np.vstack([truth + rng.normal(0, .01, truth.shape), rng.uniform(0, 1000, (8, 2))])
    result = align(moving, ref, tolerance=.15, max_stars=60, max_trials=3000, min_matches=12)
    assert len(result.pairs) >= 40
    np.testing.assert_allclose(result.model.apply(common), truth, atol=.03)


def test_polynomial_fit_holdout_clipping_and_serialization(tmp_path):
    rng = np.random.default_rng(8)
    xy = rng.uniform(-1, 1, (160, 2))
    target = np.column_stack([2+3*xy[:, 0]-.2*xy[:, 1]+.4*xy[:, 0]**2,
                              -1+xy[:, 1]+.1*xy[:, 0]*xy[:, 1]])
    observed = target[:120].copy()
    observed[0] += 100
    result = fit_transform(xy[:120], observed, degree=2)
    assert not result.inliers[0]
    inside = ~result.model.outside_domain(xy[120:])
    np.testing.assert_allclose(result.model.apply(xy[120:][inside]), target[120:][inside], atol=1e-10)
    path = tmp_path / "model.json"
    result.model.save(path)
    loaded = PlateTransform.load(path)
    assert loaded.extrapolation == "linear" and loaded.domain is not None
    loaded.extrapolation = "polynomial"
    np.testing.assert_allclose(loaded.apply(xy), target, atol=1e-10)
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["a", "b"], "x": xy[:2, 0], "y": xy[:2, 1]}), id_column="id")
    output = transform(cat, result.model)
    assert "x_aligned" not in cat.table and "x_aligned" in output.table
    assert output.source_id == cat.source_id


def test_polynomial_continues_linearly_outside_the_fitted_pairs():
    # Pairs cover a small patch; the catalog extends far beyond it, as when a deep
    # small field is the reference for a shallow wide survey.
    rng = np.random.default_rng(3)
    patch = rng.uniform(-1, 1, (300, 2))
    truth = lambda xy: xy @ np.array([[1.001, .002], [-.002, .999]]).T + [5., -3.]
    observed = truth(patch) + rng.normal(0, 1e-3, patch.shape)
    model = fit_transform(patch, observed, degree=7, clip=False).model
    far = np.array([[10., 0.], [0., -12.], [-8., 9.], [30., 30.]])
    assert model.outside_domain(far).all()
    # Continuation errs in proportion to the distance (edge slope noise) instead of diverging like x**7.
    distance = np.linalg.norm(far, axis=1)
    assert (np.linalg.norm(model.apply(far)-truth(far), axis=1) < .03*distance).all()
    model.extrapolation = "polynomial"
    assert np.abs(model.apply(far)-truth(far)).max() > 10
    model.extrapolation = "linear"
    # Continuous across the domain edge, and identical to the polynomial inside it.
    edge = np.array(model.domain["hull"][0])
    step = (edge-patch.mean(axis=0))*1e-6
    np.testing.assert_allclose(model.apply([edge+step]), model.apply([edge-step]), atol=1e-5)
    inside = patch[:20]
    model_poly = PlateTransform(model.degree, model.center, model.scale, model.coefficients, model.unit,
                                domain=model.domain, extrapolation="polynomial")
    np.testing.assert_array_equal(model.apply(inside), model_poly.apply(inside))
    # Streamed fits record only a bounding box: continuation from the clipped position.
    boxed = PlateTransform(model.degree, model.center, model.scale, model.coefficients, model.unit,
                           domain={"bounds": model.domain["bounds"], "hull": None})
    assert (np.linalg.norm(boxed.apply(far)-truth(far), axis=1) < .06*distance).all()


def test_degenerate_insufficient_cancel():
    with pytest.raises(AlignmentError):
        fit_transform(np.array([[0, 0], [1, 1], [2, 2]]), np.array([[0, 0], [1, 1], [2, 2]]))
    with pytest.raises(AlignmentError):
        align([[0, 0]], [[0, 0]], tolerance=1)
    xy = np.random.default_rng(1).normal(size=(10, 2))
    with pytest.raises(CancelledError):
        align(xy, xy, tolerance=1, cancel=lambda: True)


def test_tangent_projection_wrap_inverse():
    plane = TangentPlane(0, -72)
    sky = np.array([[359.99, -72.01], [.01, -71.99], [0, -72.]])
    np.testing.assert_allclose(plane.unproject(plane.project(*sky.T)), sky, atol=1e-10)
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["a", "b"], "ra": [359.99, .01], "dec": [-72., -72.]}),
                               id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    projected, center = project_sky(cat)
    assert np.max(np.abs(projected)) < 15


def test_model_serializes_tangent_point_for_reusable_sky_transform(tmp_path):
    rng = np.random.default_rng(62)
    xy = rng.normal(size=(15, 2))
    model = fit_transform(xy, xy*2+[7., -4.], clip=False, unit="arcsec").model
    model.reference_plane = TangentPlane(359.99, -72.)
    path = tmp_path / "sky_model.json"
    model.save(path)
    restored = PlateTransform.load(path)
    np.testing.assert_allclose(restored.apply_sky(xy), model.apply_sky(xy))


def test_nonfinite_sampling_priorities_never_reenter_and_do_not_filter_rows():
    from catapack.alignment import _sample
    xy=np.random.default_rng(37).uniform(0,100,(80,2))
    priority=np.arange(80,dtype=float);priority[:60]=np.nan
    sample=_sample(xy,60,priority)
    np.testing.assert_array_equal(sample,np.arange(60,80))
    assert _sample(xy,20,np.full(80,np.inf)).size==0
    np.testing.assert_array_equal(_sample(xy,3,np.zeros(80)),[0,1,2])
    result=align(xy,xy*1.2+[6,-4],tolerance=.001,moving_priority=priority,reference_priority=priority)
    assert len(result.pairs)==80
    with pytest.raises(AlignmentError,match="Insufficient finite priority"):
        align(xy,xy,tolerance=.1,moving_priority=np.full(80,np.nan))


def test_high_degree_models_record_their_valid_domain(tmp_path):
    """Degrees up to 9 fit strong smooth distortion; the fitted pairs' hull bounds trust."""
    import json
    from catapack.alignment import MAX_DEGREE, PlateTransform
    rng = np.random.default_rng(9)
    xy = rng.uniform(-1, 1, (800, 2))
    distorted = np.column_stack([xy[:, 0]+.05*xy[:, 0]**7-.03*xy[:, 1]**6, xy[:, 1]+.04*xy[:, 0]**3*xy[:, 1]**4])
    assert MAX_DEGREE == 9
    low = fit_transform(xy, distorted, degree=2, clip=False)
    high = fit_transform(xy, distorted, degree=7, clip=False)
    assert np.abs(high.residuals).max() < 1e-9 < np.abs(low.residuals).max()
    assert fit_transform(xy, distorted, degree=9, clip=False).model.degree == 9
    with pytest.raises(AlignmentError):
        fit_transform(xy, distorted, degree=10)
    model = high.model
    assert model.domain["bounds"] == pytest.approx([xy[:, 0].min(), xy[:, 0].max(), xy[:, 1].min(), xy[:, 1].max()])
    probe = np.array([[0., 0.], [3., 0.], [np.nan, 1.], [-1.5, -1.5]])
    np.testing.assert_array_equal(model.outside_domain(probe), [False, True, False, True])
    model.save(tmp_path/"model.json")
    raw = json.loads((tmp_path/"model.json").read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1 and raw["valid_domain"]["hull"]
    restored = PlateTransform.load(tmp_path/"model.json")
    np.testing.assert_array_equal(restored.outside_domain(probe), model.outside_domain(probe))
    np.testing.assert_allclose(restored.apply(xy), model.apply(xy))
    # Models saved before the valid domain existed still load and flag nothing.
    del raw["valid_domain"]; (tmp_path/"old.json").write_text(json.dumps(raw), encoding="utf-8")
    assert not PlateTransform.load(tmp_path/"old.json").outside_domain(probe).any()
    raw["degree"] = 10; (tmp_path/"bad.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(AlignmentError):
        PlateTransform.load(tmp_path/"bad.json")
