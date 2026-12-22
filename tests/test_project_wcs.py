"""WCS step: solve from pixels, or refine a starting WCS only when the correction is significant."""
import json

import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.table import Table
from astropy.wcs import WCS
from test_config import write
from test_project import links

from catapack import (
    AlignmentError,
    Catalog,
    ConfigError,
    SkyColumns,
    open_catalog,
    read_catalog,
)
from catapack.astrometry import refine_wcs, starting_wcs, wcs_consistency
from catapack.project import Project

NOISE = .010  # arcsec per axis
SETTINGS = "[wcs]\npixel_origin = 1\n[match]\nradius_arcsec = 0.2\n"


def image_wcs(shift=(0., 0.), frame="ICRS"):
    """A 2000-pixel field at 0.18 arcsec/pixel, displaced by shift (arcsec, east and north)."""
    wcs = WCS(naxis=2)
    wcs.wcs.crpix, wcs.wcs.cdelt = [1000, 1000], [-5e-5, 5e-5]
    wcs.wcs.crval = [150+shift[0]/3600/np.cos(np.deg2rad(2)), 2+shift[1]/3600]
    wcs.wcs.ctype, wcs.wcs.radesys = ["RA---TAN", "DEC--TAN"], frame
    wcs.wcs.set()
    return wcs


def bend(xy, size):
    """Quadratic distortion of size pixels at the edge of the field."""
    return xy+size*((xy-1000)/1000)**2


def field(n=200, seed=1, start=(0., 0.), warp=0., warped_start=False):
    """(comparison with x/y and starting RA/Dec, reference): same rows, NOISE on the reference."""
    rng = np.random.default_rng(seed)
    xy = rng.uniform(0, 2000, (n, 2))
    true = np.column_stack(image_wcs().all_pix2world(*bend(xy, warp).T, 1))
    first = np.column_stack(image_wcs(start).all_pix2world(*bend(xy, warp if warped_start else 0).T, 1))
    noise = rng.normal(0, NOISE/3600, (n, 2))/[np.cos(np.deg2rad(2)), 1]
    mag = rng.uniform(15, 20, n)
    sky = SkyColumns("ra", "dec", "icrs")
    return (Catalog(pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "ra": first[:, 0], "dec": first[:, 1], "mag": mag}),
                    sky=sky),
            Catalog(pd.DataFrame({"ra": true[:, 0]+noise[:, 0], "dec": true[:, 1]+noise[:, 1], "mag": mag}), sky=sky))


def errors(sky, reference):
    """Separation of every star from the reference, in arcsec."""
    return SkyCoord(*sky.T, unit="deg").separation(SkyCoord(*reference.coordinates_deg(), unit="deg")).arcsec


def refine(moving, reference, initial="columns", radius=1., **options):
    return refine_wcs(moving, reference, initial=initial, pixel_origin=1, radius=radius, **options)


def test_refine_corrects_a_shifted_wcs():
    moving, reference = field(start=(.4, -.3))
    found = refine(moving, reference)
    assert found.status == "refined" and found.pairs == 200 and found.p_value < 1e-6
    assert found.shift_arcsec == pytest.approx(.5, abs=.01)
    assert found.before_arcsec == pytest.approx(.5, abs=.02) and found.after_arcsec < .02
    assert np.sqrt(np.mean(errors(found.sky, reference)**2)) < .02


def test_good_wcs_is_consistent():
    moving, reference = field()
    found = refine(moving, reference)
    assert found.status == "consistent" and found.p_value > .01
    np.testing.assert_array_equal(found.sky, np.column_stack(moving.coordinates_deg()))
    assert found.shift_arcsec < 4*found.uncertainty_arcsec


def test_consistency_false_alarms():
    """An exact WCS is called significant about 1% of the times."""
    rng = np.random.default_rng(0)
    low = [wcs_consistency(rng.uniform(0, 2000, (200, 2)), rng.normal(0, NOISE, (200, 2)))["p_value"] < .01
           for _ in range(300)]
    assert np.mean(low) < .04


def test_consistency_uncertainty():
    rng = np.random.default_rng(1)
    values = [wcs_consistency(rng.uniform(0, 2000, (200, 2)), rng.normal(0, NOISE, (200, 2)))["uncertainty_arcsec"]
              for _ in range(50)]
    assert np.mean(values) == pytest.approx(.0012, rel=.1)


def test_distorted_start_without_sip_is_kept():
    """The start knows the distortion of the field; a plain TAN cannot do better, a SIP solution can."""
    moving, reference = field(start=(.01, 0.), warp=.6, warped_start=True)
    found = refine(moving, reference)
    assert found.status == "kept" and found.p_value < .01 and found.after_arcsec > found.before_arcsec
    np.testing.assert_array_equal(found.sky, np.column_stack(moving.coordinates_deg()))
    assert refine(moving, reference, sip_degree=2).status == "refined"


def test_start_in_another_frame():
    """A header in FK4 names the same sky with other numbers."""
    moving, reference = field()
    wcs = image_wcs(frame="FK4")
    center = SkyCoord(150*u.deg, 2*u.deg).transform_to("fk4")
    wcs.wcs.crval = [center.ra.deg, center.dec.deg]
    wcs.wcs.equinox = 1950.
    found = refine(moving, reference, wcs)
    assert found.pairs > 180 and found.before_arcsec < 1
    assert np.median(errors(found.sky, reference)) < .05


def test_too_few_pairs_fail_with_the_radius():
    moving, reference = field(start=(5., 0.))
    with pytest.raises(AlignmentError, match="wcs.refine_radius_arcsec"):
        refine(moving, reference)


def test_missing_pixels_keep_their_row():
    moving, reference = field(start=(.4, -.3))
    moving.table.loc[3, "x"] = np.nan
    found = refine(moving, reference, image_wcs((.4, -.3)))
    assert found.status == "refined" and len(found.sky) == 200
    assert np.isnan(found.sky[3]).all() and np.isfinite(np.delete(found.sky, 3, axis=0)).all()


def test_starting_wcs(tmp_path):
    header = image_wcs().to_header()
    table = fits.BinTableHDU(Table({"x": [1.], "y": [2.]}))
    fits.HDUList([fits.PrimaryHDU(header=header), table]).writeto(tmp_path/"with.fits")
    fits.HDUList([fits.PrimaryHDU(), table]).writeto(tmp_path/"without.fits")
    cards = np.array([[card.ljust(80) for card in header.tostring(sep="\n").split("\n")]+["END".ljust(80)]])
    size = cards.shape[1]
    ldac = fits.BinTableHDU.from_columns([fits.Column("Field Header Card", f"{80*size}A", dim=f"(80,{size})",
                                                      array=cards)], name="LDAC_IMHEAD")
    fits.HDUList([fits.PrimaryHDU(), ldac, table]).writeto(tmp_path/"ldac.fits")
    for name in ("with.fits", "ldac.fits"):  # SExtractor keeps the image header in a table
        for initial in (None, "header", str(tmp_path/name)):
            assert starting_wcs(tmp_path/name, initial).wcs.crval[0] == pytest.approx(150)
    assert starting_wcs(tmp_path/"without.fits", None) is None and starting_wcs(tmp_path/"a.csv", None) is None
    assert starting_wcs(tmp_path/"a.csv", "columns") == "columns"
    for initial in ("header", str(tmp_path/"without.fits")):
        with pytest.raises(AlignmentError, match="no celestial WCS"):
            starting_wcs(tmp_path/"without.fits", initial)


# -- in a project ----------------------------------------------------------------------------


def make_job(folder, starts, body=SETTINGS, columns=("ra", "dec"), extra="", **options):
    """ref.csv and one comparison per start, whose RA/Dec columns come from the displaced WCS."""
    (folder/"data").mkdir()
    for name, start in starts.items():
        moving, reference = field(start=start, **options)
        table = moving.table[["x", "y", *columns, "mag"]]
        table.to_csv(folder/"data"/f"{name}.csv", index=False)
    reference.table[["ra", "dec", "mag"]].to_csv(folder/"ref.csv", index=False)
    return write(folder, body+"\n[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\n"
                 f"files = 'data/*.csv'\n{extra}")


def test_consistent_catalog_is_matched(tmp_path):
    path = make_job(tmp_path, {"good": (0, 0), "moved": (.4, -.3)})
    project = Project.from_config(path)
    found = project.wcs_all()
    assert {name: o.metrics["status"] for name, o in found.items()} == {"good.csv": "consistent",
                                                                        "moved.csv": "refined"}
    assert all(o.status == "done" for o in found.values())
    matched = project.match_all()
    assert all(o.status == "done" and o.metrics["accepted_pairs"] >= 195 for o in matched.values()), matched
    folder = project.results.directory
    for name in ("good", "moved"):
        assert {p.name for p in (folder/"wcs"/name).iterdir()} >= {"wcs.fits", "pairs.csv", "report.json"}
        file = next(p for p in (folder/"wcs"/name).glob("calibrated.*") if p.suffix != ".json")
        calibrated = read_catalog(file).table
        assert np.median(errors(calibrated[["ra_wcs", "dec_wcs"]].to_numpy(float), field()[1])) < .02
    record = json.loads((folder/"wcs"/"step.json").read_text())["catalogs"]["good"]
    assert {"p_value", "shift_arcsec", "uncertainty_arcsec", "before_arcsec", "after_arcsec", "significance"} <= set(
        record["metrics"])


def test_sky_matching_uses_the_wcs_step(tmp_path):
    """The 0.5 arcsec offset is beyond the matching radius: only the corrected positions match."""
    path = make_job(tmp_path, {"moved": (.4, -.3)})
    assert Project.from_config(path, output=tmp_path/"before").match_all()["moved.csv"].metrics["accepted_pairs"] < 5
    Project.from_config(path).wcs_all()
    project = Project.from_config(path)  # resumed from the folder
    outcome = project.match_all()["moved.csv"]
    assert outcome.metrics["coordinates"] == "sky" and outcome.metrics["accepted_pairs"] >= 195
    assert {(i, i) for i in range(5)} <= links(project, "match", "moved.csv")
    Project.from_config(path).wcs_all(overwrite=True)
    with pytest.raises(ConfigError, match="wcs step was done again"):
        project.results.usable("match", "moved", {})


def test_auto_mode_solves_without_a_starting_wcs(tmp_path):
    path = make_job(tmp_path, {"pixels": (0, 0)}, SETTINGS.replace("[wcs]", "[wcs]\ntolerance = 0.1"), columns=())
    project = Project.from_config(path)
    outcome = project.wcs_all()["pixels.csv"]
    assert (outcome.status, outcome.metrics["status"]) == ("done", "solved"), outcome
    assert outcome.metrics["holdout_rms_arcsec"] < .02
    # A comparison without RA/Dec of its own is matched on the sky with those of the solution.
    assert project.match_all()["pixels.csv"].metrics["accepted_pairs"] >= 195


def test_refine_from_columns_and_from_a_fits_file(tmp_path):
    path = make_job(tmp_path, {"one": (3., 0.)})
    fits.PrimaryHDU(header=image_wcs((.3, 0)).to_header()).writeto(tmp_path/"image.fits")
    # The columns are 3 arcsec off, beyond the search radius; the file is 0.3.
    outcome = Project.from_config(path, output=tmp_path/"a").wcs_all()["one.csv"]
    assert outcome.status == "failed" and "wcs.refine_radius_arcsec" in outcome.message
    outcome = Project.from_config(path, overrides={"wcs.refine_radius_arcsec": 5.}, output=tmp_path/"b").wcs_all()
    assert outcome["one.csv"].metrics["status"] == "refined"
    outcome = Project.from_config(path, overrides={"wcs.initial": str(tmp_path/"image.fits")},
                                  output=tmp_path/"c").wcs_all()["one.csv"]
    assert outcome.metrics["before_arcsec"] == pytest.approx(.3, abs=.02) and outcome.metrics["start"] == "image.fits"


def test_problems_found_before_running(tmp_path):
    path = make_job(tmp_path, {"pixels": (0, 0)}, columns=(), extra="")
    cases = {"wcs.tolerance is required": {}, "no starting WCS": {"wcs.mode": "refine"}}
    for message, overrides in cases.items():
        with pytest.raises(ConfigError, match=message):
            Project.from_config(path, overrides=overrides).wcs_all()
    path.write_text(path.read_text().replace("pixel_origin = 1", "tolerance = 0.1"))
    with pytest.raises(ConfigError, match="wcs.pixel_origin is required"):
        Project.from_config(path).wcs_all()
    assert not Project.from_config(path).results.directory.exists()


def test_project_in_memory(tmp_path):
    moving, reference = field(start=(.4, -.3))
    project = Project(reference, {"one": moving}, settings={"wcs.pixel_origin": 1, "match.radius_arcsec": .2})
    outcome = project.wcs_all()["one"]
    assert outcome.metrics["status"] == "refined" and outcome.result.status == "refined"
    assert project.match_all()["one"].metrics["accepted_pairs"] >= 195
    assert "ra_wcs" not in moving.table


def test_needs_the_catalogs_in_memory(tmp_path):
    path = make_job(tmp_path, {"one": (0, 0)})
    for file in (tmp_path/"ref.csv", tmp_path/"data"/"one.csv"):
        pd.read_csv(file).assign(comment="c"*15000).to_csv(file, index=False)
    outcome = Project.from_config(path, overrides={"performance.working_memory_mb": 16}).wcs_all()["one.csv"]
    assert outcome.status == "failed" and "performance.working_memory_mb = " in outcome.message


def test_output_formats(tmp_path):
    path = make_job(tmp_path, {"one": (.4, 0)}, SETTINGS+"[output]\nformat = 'fits'\n")
    outcome = Project.from_config(path).wcs_all()["one.csv"]
    assert "ra_wcs" in open_catalog(outcome.path/"calibrated.fits").inspect()["columns"]
