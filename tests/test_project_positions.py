"""Difficult positions: missing ones, RA/Dec catalogs far from the equator or across RA 0, wrong starting WCS."""
import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from test_project import SETTINGS, links, make_job, right
from test_project_disk import heavy_job
from test_project_wcs import field, refine

from catapack import (
    AlignmentError,
    Catalog,
    PlateTransform,
    Project,
    SkyColumns,
    register_catalogs,
)
from catapack.alignment import TangentPlane

# -- missing positions -----------------------------------------------------------------------------


def spoil(folder, rows=(3, 40)):
    """Blank x in rows of one.csv, and ra in the same rows of the reference."""
    for file, column in ((folder/"data"/"one.csv", "x"), (folder/"ref.csv", "ra")):
        table = pd.read_csv(file)
        table.loc[list(rows), column] = np.nan
        table.to_csv(file, index=False)


@pytest.mark.parametrize("memory", [4000, 16])
def test_rows_without_a_position_are_left_out(tmp_path, memory):
    if memory == 16:
        path, order = heavy_job(tmp_path, SETTINGS)
        truth = {"one.csv": order}
    else:
        path, truth = make_job(tmp_path)
    spoil(tmp_path)
    summary = Project.from_config(path, overrides={"performance.working_memory_mb": memory}).run(["align", "match"])
    assert summary.ok, [o.message for o in summary.outcomes]
    assert {o.storage for o in summary.outcomes} == {"memory" if memory == 4000 else "disk"}
    project = Project.from_config(path)
    total = len(next(iter(truth.values())))
    for step in ("align", "match"):
        found = links(project, step, "one.csv")
        assert right(found, truth["one.csv"]) == 1 and len(found) > .9*total, step
        assert not {row for _, row in found} & {3, 40} and not {ref for ref, _ in found} & {3, 40}
    notes = " | ".join(summary.notes)
    assert "one.csv: 2 rows have no position" in notes and "ref.csv: 2 rows have no position" in notes
    assert "two.csv" not in notes
    if memory == 4000:  # every row is still in the results
        aligned = pd.read_parquet(project.results.folder("align", "one")/"aligned.parquet")
        assert len(aligned) == total and aligned["x_aligned"].isna().to_numpy().nonzero()[0].tolist() == [3, 40]
        assert aligned["ra_aligned"].isna().sum() == 2


def test_missing_positions_on_the_sky(tmp_path):
    moving, reference = field()
    for catalog, column in ((moving, "ra"), (reference, "dec")):
        catalog.table.loc[7, column] = np.nan
    settings = {"align.tolerance": .1, "match.radius_arcsec": .2, "wcs.pixel_origin": 1}
    for steps in (["match"], ["align", "match"], ["wcs", "match"]):
        summary = Project(reference, {"one": moving}, settings=settings).run(steps)
        assert summary.ok, summary.outcomes
        assert summary.outcomes[-1].metrics["accepted_pairs"] >= 195, steps
    summary = Project(reference, {"one": moving}, settings={**settings, "match.policy": "probabilistic"}).run(
        ["align", "match"])
    assert summary.ok, summary.outcomes


def test_no_position_at_all(tmp_path):
    path, _ = make_job(tmp_path)
    file = tmp_path/"data"/"one.csv"
    table = pd.read_csv(file)
    table["x"] = np.nan
    table.to_csv(file, index=False)
    summary = Project.from_config(path).run(["align", "match"])
    status = {(o.step, o.name): (o.status, o.message) for o in summary.outcomes}
    assert status["align", "one.csv"][0] == "failed" and "position" in status["align", "one.csv"][1]
    assert status["match", "two.csv"][0] == "done"


# -- two catalogs with RA/Dec ------------------------------------------------------------------------


def sky_pair(ra, dec, arcmin, n=400, noise=.01, unit="deg"):
    rng = np.random.default_rng(2)
    plane = TangentPlane(ra, dec)
    xy = rng.uniform(-30*arcmin, 30*arcmin, (n, 2))
    catalogs = []
    for scatter, name in ((0, "deg"), (noise, unit)):
        sky = plane.unproject(xy+rng.normal(0, scatter or 1e-12, (n, 2)))
        if name == "hourangle":
            sky[:, 0] /= 15
        frame = pd.DataFrame({"ra": sky[:, 0], "dec": sky[:, 1], "mag": rng.uniform(15, 20, n)})
        catalogs.append(Catalog(frame, sky=SkyColumns("ra", "dec", "icrs", ra_unit=name)))
    return catalogs


@pytest.mark.parametrize("ra, dec, arcmin, unit", [
    (100, 20, 10, "deg"), (100, 60, 10, "deg"), (100, -75, 60, "deg"), (0, 30, 20, "deg"), (0, 60, 20, "hourangle")])
def test_sky_catalogs_lose_no_pairs(ra, dec, arcmin, unit):
    reference, moving = sky_pair(ra, dec, arcmin, unit=unit)
    summary = Project(reference, {"one": moving}, settings={"align.tolerance": .1, "match.radius_arcsec": .1}).run(
        ["align", "match"])
    assert summary.ok, summary.outcomes
    align, match = summary.outcomes
    assert align.metrics["pairs"] >= 385 and match.metrics["accepted_pairs"] == 400
    assert match.metrics["coordinates"] == "aligned"
    table = align.result.catalog.table
    np.testing.assert_allclose(table["dec_aligned"], moving.table["dec"], atol=.02/3600)


def test_model_of_a_sky_catalog_is_saved_whole(tmp_path):
    reference, moving = sky_pair(0, 60, 20)
    result = register_catalogs(moving, reference, moving_columns=("ra", "dec"), reference_columns=("ra", "dec"),
                               reference_sky=True, tolerance=.1, sky_seed_radius=.2*u.arcsec)
    model = result.alignment.model
    model.save(tmp_path/"model.json")
    loaded = PlateTransform.load(tmp_path/"model.json")
    points = moving.table[["ra", "dec"]].to_numpy(float)
    np.testing.assert_array_equal(loaded.apply(points), model.apply(points))
    np.testing.assert_allclose(loaded.apply_sky(points)[:, 1], points[:, 1], atol=.02/3600)
    assert not loaded.outside_domain(points[result.alignment.pairs["moving_index"]]).any()
    # Older versions would apply it to degrees as if they were plane coordinates: they must refuse it.
    assert loaded.to_dict()["schema_version"] == 2
    far = loaded.apply(np.array([[180., -60.], [np.nan, 1.], points[0]]))
    assert np.isnan(far[:2]).all() and np.isfinite(far[2]).all()


def test_sky_catalogs_are_resumed_from_the_folder(tmp_path):
    reference, moving = sky_pair(0, 60, 20)
    for name, catalog in (("ref", reference), ("one", moving)):
        catalog.table[["ra", "dec", "mag"]].to_csv(tmp_path/f"{name}.csv", index=False)
    path = tmp_path/"job.toml"
    path.write_text("[align]\ntolerance = 0.1\n[match]\nradius_arcsec = 0.1\n[[catalog]]\nfile = 'ref.csv'\n"
                    "reference = true\n[[catalog]]\nfile = 'one.csv'\n")
    Project.from_config(path).align_all()
    assert Project.from_config(path).match_all()["one.csv"].metrics["accepted_pairs"] == 400


# -- a starting WCS that is wrong by more than the radius ----------------------------------------------


@pytest.mark.parametrize("n", [2000, 5000])
@pytest.mark.parametrize("shift", [(3., 0.), (2., 2.)])
def test_chance_pairs_are_not_a_consistent_wcs(n, shift):
    moving, reference = field(n=n, start=shift)
    with pytest.raises(AlignmentError, match="by chance.*starting WCS"):
        refine(moving, reference, radius=1.)


@pytest.mark.parametrize("n, shift", [(20, (.0, .0)), (20, (.7, .0)), (5000, (.0, .0)), (5000, (.4, .3))])
def test_true_pairs_are_not_taken_for_chance(n, shift):
    moving, reference = field(n=n, start=shift)
    assert refine(moving, reference, radius=1.).status == ("refined" if any(shift) else "consistent")


def test_chance_pairs_rate():
    """Unrelated fields are recognised whatever the number of pairs."""
    from catapack.astrometry import chance_pairs
    rng = np.random.default_rng(0)
    passed = 0
    for n in (12, 30, 200, 1000):
        for _ in range(100):
            xy = rng.uniform(-100, 100, (n, 2))
            offset = np.sqrt(rng.random(n))[:, None]*np.array([np.cos(a := rng.uniform(0, 2*np.pi, n)), np.sin(a)]).T
            design = np.column_stack([np.ones(n), xy])
            residual = offset-design@np.linalg.lstsq(design, offset, rcond=None)[0]
            passed += not chance_pairs(np.hypot(*offset.T), np.hypot(*residual.T), 1., terms=3)
    assert passed <= 4
