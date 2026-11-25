import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from astropy.coordinates import SkyCoord
from catapack import Catalog, SkyColumns, TangentPlane, solve_wcs, AstrometricSolution, register_catalogs, align, AlignmentError
from catapack.alignment import ransac_affine


def field(n=100, origin=0):
    xy = np.random.default_rng(123).uniform(0, 2000, (n, 2))
    sky = TangentPlane(359.999, -72).unproject((xy-1000)*.05)
    m = Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:, 0]+origin, y=xy[:, 1]+origin)))
    r = Catalog.from_dataframe(pd.DataFrame(dict(ra=sky[:, 0], dec=sky[:, 1])), sky=SkyColumns("ra", "dec", "icrs"))
    return m, r, xy+origin


@pytest.mark.parametrize("origin", [0, 1])
@pytest.mark.parametrize("sip", [None, 2, 3])
def test_wcs_roundtrip_holdout_origin_and_export(tmp_path, origin, sip):
    m, r, xy = field(origin=origin)
    sol = solve_wcs(m, r, pixel_origin=origin, sip_degree=sip,
                    initial_pairs=np.column_stack((np.arange(len(m)), np.arange(len(m)))), validation_threshold=.001)
    assert sol.validation["accepted"]
    assert sol.validation["holdout_pairs"] == 20
    sky, valid, outside = sol.coordinates(xy)
    assert valid.all()
    expected = SkyCoord(*r.coordinates_deg(), unit="deg")
    assert np.max(SkyCoord(*sky.T, unit="deg").separation(expected).arcsec) < .001
    np.testing.assert_allclose(sol.wcs.all_world2pix(sky, origin), xy, atol=.001)
    sol.write(tmp_path/"solution")
    restored = AstrometricSolution.load(tmp_path/"solution")
    np.testing.assert_allclose(restored.coordinates(xy)[0], sky)
    out = restored.transform(m)
    np.testing.assert_array_equal(out.source_rows, m.source_rows)
    assert "ra_wcs" not in m.table
    assert sol.coordinates([[1e6, 1e6], [np.nan, 2]])[2].all()


def test_registration_pixel_sky_and_pixel_pixel():
    m, r, xy = field()
    result = register_catalogs(m, r, reference_sky=True, tolerance=.01,
                              initial_pairs=np.column_stack((np.arange(100), np.arange(100))))
    assert result.catalog.sky.ra == "ra_aligned"
    pixel = Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:, 0]*2+10, y=xy[:, 1]*2-30)))
    result = register_catalogs(m, pixel, tolerance=.01, strategy="local")
    assert len(result.alignment.pairs) == 100
    assert result.catalog.sky is None


def test_ransac_contaminated_seeds_and_icp():
    rng = np.random.default_rng(31)
    x = rng.uniform(0, 100, (100, 2))
    y = x @ np.array([[.8, .6], [-.6, .8]])+20
    contaminated = y.copy()
    contaminated[:40] = rng.uniform(-100, 100, (40, 2))
    model, mask, _ = ransac_affine(x, contaminated, threshold=.01)
    assert mask.sum() == 60
    result = align(x, y, strategy="icp", initial_model=model, tolerance=.01)
    assert len(result.pairs) == 100


def test_unavailable_and_required_origin():
    m, r, _ = field(6)
    pairs = np.column_stack((np.arange(6), np.arange(6)))
    sol = solve_wcs(m, r, pixel_origin=0, initial_pairs=pairs)
    assert not sol.validation["available"] and sol.validation["accepted"] is None
    with pytest.raises(TypeError):
        solve_wcs(m, r, initial_pairs=pairs)
    with pytest.raises(AlignmentError):
        solve_wcs(m, r, pixel_origin=True, initial_pairs=pairs)


def test_holdout_does_not_change_fit_when_refit_disabled():
    from catapack.astrometry import _holdout
    m,r,xy=field(); pairs=np.column_stack((np.arange(100),np.arange(100)))
    first=solve_wcs(m,r,pixel_origin=0,initial_pairs=pairs,refit_all=False)
    validation=_holdout(xy,.2,0)
    r.table.loc[validation,"dec"]+=1/3600
    contaminated=solve_wcs(m,r,pixel_origin=0,initial_pairs=pairs,refit_all=False,validation_threshold=.1)
    np.testing.assert_allclose(first.coordinates(xy)[0],contaminated.coordinates(xy)[0])
    assert not contaminated.validation["accepted"]


def test_real_sip_distortion_and_degenerate_geometry():
    from astropy.wcs import WCS,Sip
    xy=np.random.default_rng(234).uniform(0,2000,(150,2))
    truth=WCS(naxis=2);truth.wcs.crpix=[900,950];truth.wcs.crval=[359.999,-72]
    truth.wcs.cd=np.diag([.05/3600,.05/3600]);truth.wcs.ctype=["RA---TAN-SIP","DEC--TAN-SIP"]
    a=np.zeros((3,3));b=a.copy();a[2,0]=2e-6;b[1,1]=-1e-6
    truth.sip=Sip(a,b,None,None,truth.wcs.crpix)
    sky=truth.all_pix2world(xy,0)
    m=Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:,0],y=xy[:,1])))
    r=Catalog.from_dataframe(pd.DataFrame(dict(ra=sky[:,0],dec=sky[:,1])),sky=SkyColumns("ra","dec","icrs"))
    pairs=np.column_stack((np.arange(150),np.arange(150)))
    linear=solve_wcs(m,r,pixel_origin=0,initial_pairs=pairs,refit_all=False)
    sip=solve_wcs(m,r,pixel_origin=0,initial_pairs=pairs,sip_degree=2,refit_all=False)
    assert linear.validation["p95_arcsec"]>.01
    assert sip.validation["p95_arcsec"]<.001
    m.table["y"]=m.table.x
    with pytest.raises(AlignmentError,match="Rank-deficient"):
        solve_wcs(m,r,pixel_origin=0,initial_pairs=pairs)


def test_refit_all_never_admits_wrong_holdout_pairs():
    """Regression: wrong identifications in the holdout must not enter the final WCS."""
    rng = np.random.default_rng(1)
    n = 300
    xy = rng.uniform(0, 2000, (n, 2))
    sky = TangentPlane(150, 2).unproject((xy-1000)*.05)
    m = Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:, 0], y=xy[:, 1])))
    r = Catalog.from_dataframe(pd.DataFrame(dict(ra=sky[:, 0], dec=sky[:, 1])), sky=SkyColumns("ra", "dec", "icrs"))
    pairs = np.column_stack((np.arange(n), np.arange(n)))
    bad = rng.choice(n, 30, replace=False)
    pairs[bad, 1] = np.roll(bad, 1)
    good = np.ones(n, bool)
    good[bad] = False
    sol = solve_wcs(m, r, pixel_origin=0, initial_pairs=pairs, refit_all=True)
    wrong_in_holdout = int((sol.pairs.validation_holdout & ~good).sum())
    assert wrong_in_holdout > 0
    assert sol.validation["holdout_rejected_from_refit"] >= wrong_in_holdout
    assert not (sol.pairs.final_calibration & ~good).any()
    predicted, _, _ = sol.coordinates(xy[good])
    error = SkyCoord(*predicted.T, unit="deg").separation(SkyCoord(*sky[good].T, unit="deg")).arcsec
    assert error.max() < 1e-3


def test_sky_seeds_with_pixel_reference_columns_are_not_an_ra_wrap():
    """Regression: the RA-wrap guard must read declared RA, not reference X pixels."""
    rng = np.random.default_rng(3)
    ra, dec = rng.uniform(150, 150.05, 200), rng.uniform(2, 2.05, 200)
    reference = Catalog.from_dataframe(pd.DataFrame(dict(x=(ra-150)*36000, y=(dec-2)*36000, ra=ra, dec=dec)),
                                       sky=SkyColumns("ra", "dec", "icrs"))
    moving = Catalog.from_dataframe(pd.DataFrame(dict(ra=ra+1e-6, dec=dec)), sky=SkyColumns("ra", "dec", "icrs"))
    result = register_catalogs(moving, reference, moving_columns=("ra", "dec"), reference_columns=("x", "y"),
                               sky_seed_radius=1*u.arcsec, tolerance=2.0)
    assert len(result.alignment.pairs) == 200


def test_ransac_reports_trials_actually_run():
    points = np.random.default_rng(5).uniform(0, 100, (50, 2))
    _, mask, trials = ransac_affine(points, points+1, threshold=.1, max_trials=1500)
    assert mask.all() and trials == 1
