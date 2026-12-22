"""Control pairs chosen by hand (align.pairs): the same alignment in the GUI and in a job."""
import shutil
import time

import numpy as np
import pandas as pd
import pytest
from test_project import SETTINGS, make_job

from catapack import ConfigError, ControlPairs, PlateTransform
from catapack.alignment import AlignmentError
from catapack.config import load_config
from catapack.loading import open_entry
from catapack.manual import align_from_pairs
from catapack.pairing import read_pairs, write_pairs
from catapack.project import Project


def catalogs_of(path):
    config = load_config(path)
    return config, {e.alias: open_entry(e).read() for e in config.catalogs}


def choose(order, rows=range(5)):
    """Pairs of some rows of the comparison with the reference rows they come from."""
    return ControlPairs([(int(order[row]), row) for row in rows])


def with_pairs(folder, sky=True, options="", names=("one", "two")):
    """A job in which 'one' is aligned from control pairs, and the pairs."""
    path, truth = make_job(folder, SETTINGS, names=names)
    text = path.read_text()
    if not sky:
        frame = pd.read_csv(folder/"data"/"two.csv")
        frame.to_csv(folder/"ref.csv", index=False)
        text = text.replace("radius_arcsec = 0.2", "unit = 'pixel'\nradius = 1").replace("tolerance = 0.1", "tolerance = 1")
    config, catalogs = catalogs_of(path)
    pairs = choose(truth["one.csv"])
    if not sky:
        inverse = np.argsort(truth["two.csv"])
        pairs = choose(inverse[truth["one.csv"]], range(10, 15))  # none of them is a 3-sigma outlier
    reference = catalogs.pop(config.reference.alias)
    write_pairs(folder/"job.pairs.csv", {"one": pairs}, reference, catalogs)
    path.write_text(text+f"[[catalog]]\nfile = 'data/one.csv'\nalign.pairs = 'job.pairs.csv'\n{options}")
    return path, pairs


def test_pairs_csv_round_trip_also_after_moving_the_folder(tmp_path):
    _, pairs = with_pairs(tmp_path/"a")
    shutil.copytree(tmp_path/"a", tmp_path/"b")
    for folder in (tmp_path/"a", tmp_path/"b"):
        config, catalogs = catalogs_of(folder/"job.toml")
        found = read_pairs(folder/"job.pairs.csv", "one", catalogs[config.reference.alias], catalogs["one"])
        assert found.pairs == pairs.pairs
    header = (tmp_path/"a"/"job.pairs.csv").read_text().splitlines()[0]
    assert header == ("catalog,reference_row,comparison_row,reference_id,comparison_id,"
                      "reference_x,reference_y,comparison_x,comparison_y")


def test_pairs_csv_detects_changed_rows(tmp_path):
    path, _ = with_pairs(tmp_path)
    config, catalogs = catalogs_of(path)
    reference = catalogs[config.reference.alias]
    with pytest.raises(AlignmentError, match="no control pairs of 'two'"):
        read_pairs(tmp_path/"job.pairs.csv", "two", reference, catalogs["two"])
    frame = pd.read_csv(tmp_path/"data"/"one.csv")
    frame.loc[2, "x"] += .5
    frame.to_csv(tmp_path/"data"/"one.csv", index=False)
    moved = catalogs_of(path)[1]["one"]
    with pytest.raises(AlignmentError, match="one.*row 2.*position"):
        read_pairs(tmp_path/"job.pairs.csv", "one", reference, moved)
    frame.iloc[::-1].to_csv(tmp_path/"data"/"one.csv", index=False)
    with pytest.raises(AlignmentError, match="one.*row 0 has another (ID|position)"):
        read_pairs(tmp_path/"job.pairs.csv", "one", reference, catalogs_of(path)[1]["one"])
    frame.iloc[:3].to_csv(tmp_path/"data"/"one.csv", index=False)
    outcome = Project.from_config(path).align_all()  # only that catalog fails
    assert (outcome["one.csv"].status, outcome["two.csv"].status) == ("failed", "done")


@pytest.mark.parametrize("refine", [False, True])
def test_job_aligns_from_pairs(tmp_path, refine):
    path, pairs = with_pairs(tmp_path, options=f"align.refine = {str(refine).lower()}\n")
    project = Project.from_config(path)
    outcomes = project.align_all()
    assert outcomes["one.csv"].metrics["initialization"] == "manual pairs"
    assert outcomes["one.csv"].metrics["pairs"] == (250 if refine else 5)
    assert outcomes["two.csv"].metrics["initialization"] != "manual pairs"
    config, catalogs = catalogs_of(path)
    from catapack.alignment import reference_plane
    direct = align_from_pairs(catalogs["one"].table[["x", "y"]], reference_plane(catalogs[config.reference.alias])[0],
                              pairs, unit="arcsec", refine=refine, tolerance=.1)
    saved = PlateTransform.load(tmp_path/"results"/"alignment"/"one"/"model.json")
    np.testing.assert_allclose(saved.coefficients, direct.model.coefficients, rtol=0, atol=1e-12)
    assert project.match_all()["one.csv"].metrics["accepted_pairs"] >= 245


def test_pairs_need_no_tolerance_unless_refined(tmp_path):
    path, _ = with_pairs(tmp_path, names=("one",))
    path.write_text(path.read_text().replace("tolerance = 0.1\n", ""))
    assert Project.from_config(path).align_all()["one.csv"].status == "done"
    with pytest.raises(ConfigError, match="align.tolerance is required"):
        Project.from_config(path, overrides={"align.refine": True}).align_all(overwrite=True)


def test_missing_pairs_file_is_reported_before_running(tmp_path):
    path, _ = with_pairs(tmp_path)
    (tmp_path/"job.pairs.csv").unlink()
    with pytest.raises(ConfigError, match="align.pairs.*job.pairs.csv"):
        load_config(path)


@pytest.mark.parametrize("sky", [True, False])
@pytest.mark.parametrize("refine", [True, False])
def test_gui_and_job_give_the_same_manual_alignment(tk_root, tmp_path, sky, refine):
    import tkinter as tk

    from catapack.gui import CataPackApp
    path, pairs = with_pairs(tmp_path, sky, options=f"align.refine = {str(refine).lower()}\nalign.degree = 1\n")
    project = Project.from_config(path)
    assert project.align_all()["one.csv"].status == "done"
    config, catalogs = catalogs_of(path)
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    app.root.withdraw()
    try:
        app._accept_catalogs([catalogs[config.reference.alias], catalogs["one"]], names=["ref", "one"])
        app.workspace.controls = ControlPairs(list(pairs.pairs))
        app.workspace.refine.set(refine)
        app.workspace.tolerance.set("0.1" if sky else "1")
        app.workspace.fit_manual()
        until = time.monotonic()+60
        while app.busy and time.monotonic() < until:
            app.root.update()
            time.sleep(.01)
        assert not app.busy and app.last_error is None and app.alignment is not None
        saved = PlateTransform.load(tmp_path/"results"/"alignment"/"one"/"model.json")
        np.testing.assert_array_equal(saved.coefficients, app.alignment.model.coefficients)
        assert app.transformed.metadata["manual_alignment"]["views"]["left"]["mode"] == ("TAN" if sky else "Columns")
    finally:
        app._close()


def test_sky_catalog_on_a_pixel_reference_is_fitted_on_its_tangent_plane(tmp_path):
    """RA/Dec far from the equator are not a linear function of pixels: only their tangent plane is."""
    from catapack import Catalog, SkyColumns, TangentPlane
    from catapack.pairing import align_controls
    xy = np.random.default_rng(4).uniform(-600, 600, (60, 2))
    ra, dec = TangentPlane(6., -72.).unproject(xy).T
    names = [f"s{i}" for i in range(60)]
    sky = Catalog.from_dataframe(pd.DataFrame({"id": names, "ra": ra, "dec": dec}), id_column="id",
                                 sky=SkyColumns("ra", "dec", "icrs"))
    pixels = pd.DataFrame({"id": names, "x": xy[:, 0]*2+900, "y": xy[:, 1]*2+800})
    reference = Catalog.from_dataframe(pixels, id_column="id")
    pair = align_controls(sky, reference, choose(range(60), range(8)), use_tan=False)
    np.testing.assert_allclose(pair.catalog.table[["x_aligned", "y_aligned"]], pixels[["x", "y"]], atol=.02)
    pair.result.model.save(tmp_path/"model.json")
    np.testing.assert_allclose(PlateTransform.load(tmp_path/"model.json").apply(np.column_stack([ra, dec])),
                               pair.catalog.table[["x_aligned", "y_aligned"]], atol=1e-9)


def test_changed_pairs_make_the_alignment_out_of_date(tmp_path):
    path, _ = with_pairs(tmp_path)
    Project.from_config(path).align_all()
    assert Project.from_config(path).match_all()["one.csv"].status == "done"
    file = tmp_path/"job.pairs.csv"
    file.write_text("\n".join(file.read_text().splitlines()[:-1])+"\n")
    with pytest.raises(ConfigError, match="control pairs of one.csv changed after the align step: run align again"):
        Project.from_config(path).match_all(overwrite=True)


def test_replacing_results_never_removes_the_pairs(tmp_path):
    path, _ = with_pairs(tmp_path)
    Project.from_config(path).align_all()
    inside = tmp_path/"results"/"alignment"/"one"/"pairs.csv"
    path.write_text(path.read_text().replace("'job.pairs.csv'", "'results/alignment/one/pairs.csv'"))
    with pytest.raises(ConfigError, match="is an input of this job"):
        Project.from_config(path).align_all(overwrite=True)
    assert inside.is_file()


def test_large_catalogs_need_memory_for_pairs(tmp_path):
    path, _ = with_pairs(tmp_path)
    outcome = Project.from_config(path, overrides={"performance.working_memory_mb": .001}).align_all()["one.csv"]
    assert outcome.status == "failed" and "align.pairs" in outcome.message


def test_record_keeps_the_pairs(tmp_path):
    path, _ = with_pairs(tmp_path)
    assert Project.from_config(path).run(["align"]).ok
    again = load_config(tmp_path/"results"/"catapack-run.toml")
    entry = next(e for e in again.comparisons if e.alias == "one")
    assert again.value("align.pairs", entry) == str((tmp_path/"job.pairs.csv").resolve())
