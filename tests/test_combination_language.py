"""Expression language for many catalogs: band selectors, name sets, per-catalog arithmetic,
reductions and propagated uncertainties (<name>_ERR)."""
import numpy as np
import pandas as pd
import pytest

from catapack import AssociationSet, Catalog, CombinationError, CombinationRecipe
from catapack.photometry import combine_photometry


def catalogs():
    """Three catalogs of the same two stars, with different column names for the same band."""
    def cat(columns, roles=None):
        frame = pd.DataFrame({"id": ["s1", "s2"], **columns})
        catalog = Catalog.from_dataframe(frame, id_column="id")
        if roles:
            catalog.metadata["gui_column_roles"] = roles
        return catalog
    return {
        "a": cat({"F606W": [20., 21.], "eF606W": [.1, .2], "sharp": [.1, .3], "I": [19., 20.], "eI": [.1, .1]},
                 {"magnitude": "F606W", "error": "eF606W", "band": "F606W"}),
        "b": cat({"m606": [20.2, 21.4], "e606": [.2, .2], "shp": [.2, -.1]},
                 {"magnitude": "m606", "error": "e606", "band": "f606w"}),
        "c": cat({"mag": [19.9, np.nan], "err": [.1, .3], "SHARP": [0., .2], "I": [18.8, 20.1], "eI": [.2, .1]},
                 {"magnitude": "mag", "error": "err", "band": "F606W"}),
    }


def run(expressions, names, **kwargs):
    assoc = AssociationSet.from_ids(catalogs())
    return CombinationRecipe([{"name": n, "expression": x} for n, x in zip(names, expressions)], **kwargs).execute(assoc)


def test_band_selector_combines_differently_named_columns_with_propagated_errors():
    result = run(["WAVE(@F606W)", "WAVE(@F606W)^2", "WAVE(@F606W_[1-2])"], ["v", "v2", "v12"])
    m = np.array([[20., 20.2, 19.9], [21., 21.4, np.nan]])
    s = np.array([[.1, .2, .1], [.2, .2, .3]])
    w = np.where(np.isfinite(m), 1/s**2, 0)
    mean = np.nansum(np.nan_to_num(m)*w, axis=1)/w.sum(axis=1)
    np.testing.assert_allclose(result.table.v, mean)
    np.testing.assert_allclose(result.table.v_ERR, 1/np.sqrt(w.sum(axis=1)))
    np.testing.assert_allclose(result.table.v2, mean**2)
    np.testing.assert_allclose(result.table.v2_ERR, 2*mean/np.sqrt(w.sum(axis=1)))
    w12 = w[:, :2]
    np.testing.assert_allclose(result.table.v12, (m[:, :2]*w12).sum(axis=1)/w12.sum(axis=1))
    with pytest.raises(CombinationError, match="band 'F814W'"):
        run(["AVE(@F814W)"], ["x"])


def test_name_sets_and_per_catalog_arithmetic_inside_reductions():
    result = run(["MEDIAN({sharp,shp,SHARP})", "AVE(10^(-0.4*@F606W))", "AVE(@F606W - I)", "SUM(2*{sharp,shp,SHARP})"],
                 ["sharp", "flux", "color", "twice"])
    np.testing.assert_allclose(result.table["sharp"], [.1, .2])
    flux = 10**(-.4*np.array([[20., 20.2, 19.9], [21., 21.4, np.nan]]))
    np.testing.assert_allclose(result.table.flux, np.nanmean(flux, axis=1))
    # Colours pair the two lists catalog by catalog: a and c have I, b does not.
    np.testing.assert_allclose(result.table.color, [np.mean([20-19, 19.9-18.8]), 21-20])
    np.testing.assert_allclose(result.table.twice, [2*(.1+.2+0.), 2*(.3-.1+.2)])
    # Without uncertainties for every measurement there is no _ERR column.
    assert "sharp_ERR" not in result.table and "twice_ERR" not in result.table
    assert "flux_ERR" in result.table


def test_new_reductions():
    result = run(["MIN(@F606W)", "MAX(@F606W)", "QSUM(eI)", "NMAD(@F606W)", "CHI2R(@F606W)", "COUNT(@F606W)"],
                 ["low", "high", "q", "nmad", "chi", "n"])
    np.testing.assert_allclose(result.table.low, [19.9, 21.])
    np.testing.assert_allclose(result.table.high, [20.2, 21.4])
    np.testing.assert_allclose(result.table.q, [np.hypot(.1, .2), np.hypot(.1, .1)])
    np.testing.assert_allclose(result.table.nmad, [1.4826*.1, 1.4826*.2])
    np.testing.assert_allclose(result.table.low_ERR, [.1, .2])  # error of the selected measurement
    m, s = np.array([20., 20.2, 19.9]), np.array([.1, .2, .1])
    mean = np.sum(m/s**2)/np.sum(1/s**2)
    np.testing.assert_allclose(result.table.chi.iloc[0], np.sum(((m-mean)/s)**2)/2)
    assert result.table.n.tolist() == [3, 2] and "chi_ERR" not in result.table and "n_ERR" not in result.table


def test_errors_are_optional_and_propagate_through_arithmetic():
    result = run(["a.F606W - a.I", "a.F606W*a.F606W", "AVE(sharp, shp)", "WAVE({sharp,shp,SHARP})"],
                 ["color", "square", "plain", "unweighted"], uncertainties={"I": "eI"})
    # a.I has no uncertainty without the recipe pair: the colour then has no _ERR.
    assert "color_ERR" not in run(["a.F606W - a.I"], ["color"]).table
    np.testing.assert_allclose(result.table.color_ERR, [np.hypot(.1, .1), np.hypot(.2, .1)])
    # The same measurement twice is fully correlated: d(x²)/dx = 2x.
    np.testing.assert_allclose(result.table.square_ERR, [2*20*.1, 2*21*.2])
    assert "plain_ERR" not in result.table
    # A weighted mean without uncertainties is the plain mean, not an error.
    np.testing.assert_allclose(result.table.unweighted, [np.mean([.1, .2, 0.]), np.mean([.3, -.1, .2])])
    # Recipe-level pairs by column name, in every catalog that has both.
    named = run(["AVE(I)"], ["i"], uncertainties={"I": "eI"})
    np.testing.assert_allclose(named.table.i_ERR, [np.hypot(.1, .2)/2, np.hypot(.1, .1)/2])


def test_flux_space_matches_the_photometric_combination():
    result = run(["WAVE(@F606W)"], ["v"], statistics={"sigma": None, "min_count": 1, "space": "flux"})
    m = np.array([[20., 20.2, 19.9], [21., 21.4, np.nan]])
    s = np.array([[.1, .2, .1], [.2, .2, .3]])
    reference = combine_photometry(m, errors=s, space="flux", sigma=None)
    np.testing.assert_allclose(result.table.v, reference.table.value)
    np.testing.assert_allclose(result.table.v_ERR, reference.table.error, rtol=1e-10)


def test_mixed_bands_warn_and_err_names_are_reserved():
    cats = catalogs()
    cats["b"].metadata["gui_column_roles"]["band"] = "F814W"
    assoc = AssociationSet.from_ids(cats)
    result = CombinationRecipe([{"name": "x", "expression": "AVE(a.F606W, b.m606)"}]).execute(assoc)
    assert any("F606W, F814W" in w for w in result.catalog.metadata["warnings"])
    with pytest.raises(CombinationError, match="reserved"):
        CombinationRecipe([{"name": "v", "expression": "a.F606W"}, {"name": "v_ERR", "expression": "a.eF606W"}])
