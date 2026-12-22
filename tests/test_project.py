"""Project: one reference and many comparisons, aligned and matched with the same results as the GUI."""
import json
import subprocess
import sys
import time

import numpy as np
import pandas as pd
import pytest
from test_config import write

from catapack import (
    Catalog,
    CatalogError,
    ConfigError,
    PlateTransform,
    SkyColumns,
    read_catalog,
    read_export,
)
from catapack.alignment import TangentPlane
from catapack.config import load_config
from catapack.loading import open_entry
from catapack.project import Project

SETTINGS = "[align]\ntolerance = 0.1\n[match]\nradius_arcsec = 0.2\n"


def make_job(folder, body=SETTINGS, names=("one", "two", "three"), n=250, noise=(), extra="", files="'data/*.csv'"):
    """A sky reference and comparisons in pixels, each rotated and shuffled.

    Returns (job file, {name: reference row of every comparison row}); names in noise are unrelated fields.
    """
    rng = np.random.default_rng(5)
    xy, mag = rng.uniform(-60, 60, (n, 2)), rng.uniform(15, 21, n)
    ra, dec = TangentPlane(150., 2.).unproject(xy).T
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"data").mkdir(exist_ok=True)
    pd.DataFrame({"name": [f"r{i}" for i in range(n)], "ra": ra, "dec": dec, "mag": mag}).to_csv(
        folder/"ref.csv", index=False)
    truth = {}
    for k, name in enumerate(names):
        angle, order = .3*(k+1), rng.permutation(n)
        turn = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
        pixels = xy@turn.T*(10+k)+500+rng.normal(0, .05, (n, 2))
        if name in noise:
            pixels = rng.uniform(0, 1000, (n, 2))
        pd.DataFrame({"star": [f"{name}{i}" for i in range(n)], "x": pixels[order, 0], "y": pixels[order, 1],
                      "mag": mag[order]+.1*k, "magerr": .02}).to_csv(folder/"data"/f"{name}.csv", index=False)
        truth[f"{name}.csv"] = order
    catalogs = f"\n[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfiles = {files}\n"
    return write(folder, body+catalogs+extra), truth


def links(project, step, name):
    """{(reference row, comparison row)} saved by a step for one catalog."""
    alias = next(c.alias for c in project.catalogs if c.name == name)
    return set(map(tuple, project.results.links(step, alias).tolist()))


def right(found, truth):
    return np.mean([truth[row] == ref for ref, row in found])


def test_align_and_match_every_comparison(tmp_path):
    path, truth = make_job(tmp_path)
    project = Project.from_config(path)
    seen = []
    aligned = project.align_all(progress=lambda outcome, done, total: seen.append((outcome.name, done, total)))
    matched = project.match_all()
    assert list(aligned) == list(matched) == ["one.csv", "three.csv", "two.csv"]
    assert seen == [("one.csv", 1, 3), ("three.csv", 2, 3), ("two.csv", 3, 3)]
    for name, order in truth.items():
        assert aligned[name].status == matched[name].status == "done", (aligned[name], matched[name])
        for step in ("align", "match"):
            found = links(project, step, name)
            assert len(found) >= .95*len(order) and right(found, order) == 1
        assert aligned[name].result is None and aligned[name].metrics["pairs"] >= 238
        assert matched[name].metrics["accepted_pairs"] >= 238
    folder = tmp_path/"results"
    assert (folder/"alignment"/"one"/"model.json").exists() and (folder/"matching"/"two"/"matches.csv").exists()
    out = read_catalog(folder/"alignment"/"one"/"aligned.parquet")
    assert {"star", "x_aligned", "ra_aligned", "mag"} <= set(out.table)
    record = json.loads((folder/"matching"/"step.json").read_text(encoding="utf-8"))["catalogs"]["one"]
    assert record["upstream"]["align"] and record["settings"]["match.radius_arcsec"] == .2


@pytest.mark.parametrize("fmt, table", [("txt", "matches.txt"), ("csv", "matches.csv"), ("fits", "matches.csv")])
def test_output_formats(tmp_path, fmt, table):
    path, truth = make_job(tmp_path, SETTINGS+f"[output]\nformat = '{fmt}'\n", names=("one",))
    project = Project.from_config(path)
    project.align_all()
    project.match_all()
    aligned = tmp_path/"results"/"alignment"/"one"/f"aligned.{fmt}"
    catalog = read_catalog(aligned) if fmt == "fits" else read_export(aligned)
    assert len(catalog) == 250 and (tmp_path/"results"/"matching"/"one"/table).exists()
    assert right(links(project, "match", "one.csv"), truth["one.csv"]) == 1


def test_same_results_as_the_gui(tk_root, tmp_path):
    import tkinter as tk
    from dataclasses import asdict

    from catapack.gui import CataPackApp
    from catapack.gui_roles import ColumnRoles, with_placeholders
    path, _ = make_job(tmp_path, names=("one", "two"))
    project = Project.from_config(path)
    project.align_all()
    project.match_all()
    catalogs = [read_catalog(c.path, sky=SkyColumns("ra", "dec", "icrs") if c.reference else None)
                for c in project.catalogs]
    for catalog, entry in zip(catalogs, project.catalogs):
        catalog.metadata["gui_column_roles"] = asdict(
            ColumnRoles("Sky", magnitude="mag") if entry.reference else ColumnRoles("XY", "x", "y", magnitude="mag",
                                                                                    error="magerr"))
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    app.root.withdraw()

    def wait():
        until = time.monotonic()+120
        while app.busy and time.monotonic() < until:
            app.root.update()
            time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
    try:
        app._accept_catalogs([with_placeholders(c)[0] for c in catalogs], names=[c.name for c in project.catalogs])
        app.fields["tolerance"].set("0.1")
        app.align_all()
        wait()
        app.match_radii["arcsec"] = "0.2"
        app.fields["radius"].set("0.2")
        app.match_all()
        wait()
        for entry in app.comparisons:
            alias = entry.name[:-4]
            saved = PlateTransform.load(tmp_path/"results"/"alignment"/alias/"model.json")
            np.testing.assert_array_equal(saved.coefficients, entry.alignment.model.coefficients)
            pairs = entry.alignment.pairs
            assert links(project, "align", entry.name) == set(zip(pairs.reference_index, pairs.moving_index))
            matches = entry.result.matches
            assert links(project, "match", entry.name) == set(zip(matches.left_index, matches.right_index))
            saved = pd.read_csv(tmp_path/"results"/"matching"/alias/"matches.csv")
            np.testing.assert_allclose(saved.distance, matches.distance, rtol=1e-12)
    finally:
        app._close()


def test_failed_catalog_is_excluded_and_others_go_on(tmp_path):
    path, _ = make_job(tmp_path, noise=("three",))
    # Damaged far below the lines examined with the configuration: found when the data are read.
    (tmp_path/"data"/"broken.csv").write_text("star,x,y,mag\n"+"a,1,2,3\n"*20000+"b,1,2,3,4,5\n")
    project = Project.from_config(path)
    aligned, matched = project.align_all(), project.match_all()
    assert [o.status for o in aligned.values()] == ["failed", "done", "failed", "done"]
    assert [o.status for o in matched.values()] == ["excluded", "done", "excluded", "done"]
    assert aligned["three.csv"].message and matched["three.csv"].message.startswith("alignment failed: ")
    assert "broken.csv" in aligned["broken.csv"].message
    # The record on disk says the same to a later run.
    again = Project.from_config(path).match_all(overwrite=True)
    assert again["three.csv"].status == "excluded" and again["two.csv"].status == "done"
    # Aligning again tries every catalog again.
    assert Project.from_config(path).align_all(overwrite=True)["three.csv"].status == "failed"


def test_check_reports_every_problem_at_once(tmp_path):
    path, _ = make_job(tmp_path, "[align]\nstrategy = 'icp'\n[combine]\noutputs = { m = 'AVE(one.mag)' }\n",
                       extra="roles.x = ''\n")
    with pytest.raises(ConfigError) as error:
        Project.from_config(path).check(["align", "match"])
    text = str(error.value)
    for expected in ("align.tolerance", "match.radius_arcsec", "icp", "one.csv, three.csv, two.csv", "roles.x"):
        assert expected in text
    assert text.count("align.tolerance") == 1 and not (tmp_path/"results").exists()
    path, _ = make_job(tmp_path/"b", SETTINGS+"policy = 'all'\n[combine]\noutputs = { m = 'AVE(one.mag)' }\n")
    with pytest.raises(ConfigError, match="match.policy = 'all'"):
        Project.from_config(path).check(["align", "match", "combine"])
    path, _ = make_job(tmp_path/"c", SETTINGS)
    Project.from_config(path).align_all()
    with pytest.raises(ConfigError, match="already run"):
        Project.from_config(path).check(["align"])
    assert Project.from_config(path).check(["align"], overwrite=True) == []


def test_units_of_the_matching_radius(tmp_path):
    """A native reference plane takes match.radius in its own unit; nothing is assumed."""
    body = "[align]\ntolerance = 0.1\n[match]\nradius = 0.2\n"
    reference = "\n[[catalog]]\nfile = 'ref.csv'\nroles.spatial = 'xy'\nroles.x = 'x'\nroles.y = 'y'\nroles.unit = 'mm'\n"

    def job(body):
        path, truth = make_job(tmp_path, body, names=("one",), extra=reference)
        frame = pd.read_csv(tmp_path/"ref.csv")
        x, y = TangentPlane(150., 2.).project(frame.ra, frame.dec).T
        frame.assign(x=x, y=y).to_csv(tmp_path/"ref.csv", index=False)
        return Project.from_config(path), truth
    project, _ = job(body)
    with pytest.raises(ConfigError, match="match.unit = 'pixel'.*mm"):
        project.check(["align", "match"])
    project, truth = job(body+"unit = 'mm'\n")
    project.align_all()
    assert project.match_all()["one.csv"].status == "done"
    assert right(links(project, "match", "one.csv"), truth["one.csv"]) == 1


def test_match_resumes_a_saved_alignment(tmp_path):
    path, _ = make_job(tmp_path)
    together = Project.from_config(path)
    together.align_all()
    together.match_all()
    first = pd.read_csv(tmp_path/"results"/"matching"/"one"/"matches.csv")
    later = Project.from_config(path, overrides={"align.degree": 2})
    notes = later.check(["match"], overwrite=True)
    assert any("align.degree = 1" in note and "now 2" in note for note in notes)
    later.match_all(overwrite=True)
    pd.testing.assert_frame_equal(pd.read_csv(tmp_path/"results"/"matching"/"one"/"matches.csv"), first)
    # Without results of the alignment, auto coordinates mean the sky, which these catalogs do not have.
    with pytest.raises(ConfigError, match="RA/Dec"):
        Project.from_config(path, output=tmp_path/"other").check(["match"])
    # A catalog added after the alignment is not matched in another way in silence.
    (tmp_path/"data"/"late.csv").write_bytes((tmp_path/"data"/"one.csv").read_bytes())
    with pytest.raises(ConfigError, match="late.*run align again"):
        Project.from_config(path).check(["match"], overwrite=True)


def test_changed_file_is_not_matched_with_the_old_alignment(tmp_path):
    path, _ = make_job(tmp_path)
    Project.from_config(path).align_all()
    frame = pd.read_csv(tmp_path/"data"/"two.csv")
    frame.iloc[::-1].to_csv(tmp_path/"data"/"two.csv", index=False)
    with pytest.raises(ConfigError, match="two.csv changed.*run align again"):
        Project.from_config(path).match_all()
    assert not (tmp_path/"results"/"matching").exists()


def test_interruption_keeps_finished_catalogs(tmp_path):
    path, _ = make_job(tmp_path)

    def stop(outcome, done, total):
        if done == 2:
            raise KeyboardInterrupt
    project = Project.from_config(path)
    with pytest.raises(KeyboardInterrupt):
        project.align_all(progress=stop)
    folder = tmp_path/"results"/"alignment"
    assert sorted(p.name for p in folder.iterdir()) == ["one", "step.json", "three"]
    assert {k: v["status"] for k, v in project.results.done("align").items()} == {"one": "done", "three": "done"}
    asked = []

    def cancel():
        asked.append(len(asked))
        return len(asked) > 1
    outcomes = Project.from_config(path, output=tmp_path/"cancelled").align_all(cancel=cancel)
    assert [o.status for o in outcomes.values()].count("cancelled") >= 2


def test_project_from_memory_writes_nothing(tmp_path, monkeypatch):
    _, truth = make_job(tmp_path)
    monkeypatch.chdir(tmp_path)
    reference = read_catalog("ref.csv", sky=SkyColumns("ra", "dec", "icrs"))
    comparisons = {name: read_catalog(f"data/{name}.csv") for name in ("one", "two")}
    before = comparisons["one"].table.copy()
    project = Project(reference, comparisons, settings={"align.tolerance": .1, "match.radius_arcsec": .2},
                      roles={"two": {"band": "V"}})
    aligned, matched = project.align_all(), project.match_all()
    assert not (tmp_path/"results").exists()
    assert matched["two"].status == "done" and len(aligned["two"].result.result.pairs) >= 238
    pairs = matched["two"].result.matches
    assert right(set(zip(pairs.left_index, pairs.right_index)), truth["two.csv"]) == 1
    pd.testing.assert_frame_equal(comparisons["one"].table, before)
    assert "gui_column_roles" not in comparisons["one"].metadata
    assert [c.alias for c in project.catalogs] == ["reference", "one", "two"]
    with pytest.raises(ConfigError, match="did you mean 'align.tolerance'"):
        Project(reference, comparisons, settings={"align.tolerence": .1})
    with pytest.raises(ConfigError, match="'three'"):
        Project(reference, comparisons, roles={"three": {"band": "V"}})
    with pytest.raises((ConfigError, CatalogError), match="magg"):
        Project(reference, comparisons, roles={"two": {"magnitude": "magg"}})
    # The same catalogs, saved: the files are those of a job read from disk.
    saved = Project(reference, comparisons, settings={"align.tolerance": .1, "match.radius_arcsec": .2},
                    output=tmp_path/"saved")
    assert saved.align_all()["one"].result is None
    assert (tmp_path/"saved"/"alignment"/"one"/"model.json").exists()
    changed = {**comparisons, "one": Catalog(comparisons["one"].table[["x", "y", "mag"]].iloc[::-1])}
    with pytest.raises(ConfigError, match="one changed.*run align again"):
        Project(reference, changed, settings={"match.radius_arcsec": .2}, output=tmp_path/"saved").match_all()


def test_sky_catalogs_are_aligned_from_their_positions(tmp_path):
    """RA/Dec in both: the matching radius finds the starting pairs, as in the GUI."""
    path, _ = make_job(tmp_path, names=("one",))
    frame = pd.read_csv(tmp_path/"ref.csv")
    frame.assign(ra=frame.ra+.1/3600, name=frame.name+"b").to_csv(tmp_path/"data"/"one.csv", index=False)
    project = Project.from_config(path)
    outcome = project.align_all()["one.csv"]
    assert outcome.status == "done" and outcome.metrics["initialization"].startswith("sky matches")
    assert project.match_all()["one.csv"].metrics["accepted_pairs"] == 250
    # Without an alignment, auto coordinates compare the sky positions themselves.
    direct = Project.from_config(path, output=tmp_path/"direct").match_all()["one.csv"]
    assert direct.metrics["coordinates"] == "sky" and direct.metrics["median_separation_arcsec"] > .09
    with pytest.raises(ConfigError, match="starting pairs"):
        make_job(tmp_path, "[align]\ntolerance = 0.1\n", names=())
        Project.from_config(path).check(["align"], overwrite=True)


def test_settings_of_one_catalog(tmp_path):
    path, _ = make_job(tmp_path, SETTINGS+"[profile.warped]\nalign.degree = 2\n",
                       extra="[[catalog]]\nfile = 'data/two.csv'\nprofile = 'warped'\n")
    outcomes = Project.from_config(path).align_all()
    assert [o.metrics["degree"] for o in outcomes.values()] == [1, 1, 2]
    auto = Project.from_config(path, output=tmp_path/"auto").align_all(auto=True)
    assert all(o.status == "done" and "auto_align" in o.metrics for o in auto.values())


def test_load_counts_rows_and_reports_markers(tmp_path):
    path, _ = make_job(tmp_path, names=("one",))
    frame = pd.read_csv(tmp_path/"data"/"one.csv")
    frame.loc[:19, "mag"] = 99.999
    frame.to_csv(tmp_path/"data"/"one.csv", index=False)
    loaded = Project.from_config(path).load()
    assert loaded["ref.csv"] == {"rows": 250, "notes": []}
    assert loaded["one.csv"] == {"rows": 250, "notes": ["mag: 99.999 treated as missing (20 rows)"]}


def test_project_does_not_import_tkinter():
    code = "import sys, catapack.project; assert 'tkinter' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_auto_align_needs_no_tolerance(tmp_path):
    body = "[align]\nauto = true\n[match]\nradius_arcsec = 0.2\n"
    path, truth = make_job(tmp_path, body, names=("one",))
    project = Project.from_config(path)
    notes = project.check(["align"])
    assert any("align.auto starts from 0.2 arcsec" in note and "one.csv" in note for note in notes), notes
    assert project.align_all()["one.csv"].status == "done"
    found = links(project, "align", "one.csv")
    assert len(found) >= .95*len(truth["one.csv"]) and right(found, truth["one.csv"]) == 1
    # The initial tolerance alone is enough too, and is not replaced.
    again = Project.from_config(load_config(path, overrides={"align.initial_tolerance": .3}, output=tmp_path/"b"))
    assert not any("align.auto starts" in note for note in again.check(["align"]))
    metrics = again.align_all()["one.csv"].metrics
    assert metrics["pairs"] >= .95*len(truth["one.csv"])


def test_auto_argument_decides_whether_a_tolerance_is_needed(tmp_path):
    path, _ = make_job(tmp_path, "[align]\ndegree = 1\n", names=("one",))
    with pytest.raises(ConfigError, match="align.tolerance is required.*unless align.auto = true"):
        Project.from_config(path).align_all()
    assert Project.from_config(path).align_all(auto=True)["one.csv"].status == "done"
    path, _ = make_job(tmp_path/"b", "[align]\nauto = true\n", names=("one",))
    with pytest.raises(ConfigError, match="align.tolerance is required"):
        Project.from_config(path).align_all(auto=False)


# -- catalogs already loaded -------------------------------------------------------------------

def loaded(path):
    config = load_config(path)
    return config, {e.alias: open_entry(e).read() for e in config.catalogs}


def test_loaded_catalogs_give_the_results_of_the_files(tmp_path):
    path, _ = make_job(tmp_path)
    files, memory = Project.from_config(path), Project.from_loaded(*loaded(path))
    for step in ("align_all", "match_all"):
        ours, theirs = getattr(memory, step)(), getattr(files, step)()
        assert {n: (o.status, o.metrics) for n, o in ours.items()} == {n: (o.status, o.metrics) for n, o in theirs.items()}
    assert not (tmp_path/"results"/"summary.json").exists()
    for name, outcome in memory.outcomes["align"].items():
        saved = PlateTransform.load(tmp_path/"results"/"alignment"/name/"model.json")
        np.testing.assert_array_equal(outcome.result.result.model.coefficients, saved.coefficients)
        matches = memory.outcomes["match"][name].result.matches[["left_index", "right_index"]]
        assert set(map(tuple, matches.to_numpy().tolist())) == links(files, "match", f"{name}.csv")


def test_given_alignments_are_used(tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    config, catalogs = loaded(path)
    first = Project.from_loaded(config, catalogs)
    first.align_all()
    again = Project.from_loaded(config, catalogs, aligned={"one": first.outcomes["align"]["one"].result,
                                                           "two": "no significant pattern"})
    found = again.match_all()
    assert found["one.csv"].status == "done" and found["one.csv"].metrics["coordinates"] == "aligned"
    assert found["two.csv"].status == "excluded"
    assert found["two.csv"].message == "alignment failed: no significant pattern"


def test_problems_are_listed_by_catalog(tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"), files="'data/one.csv'",
                       extra="[[catalog]]\nfile = 'data/two.csv'\nroles.spatial = 'none'\n")
    project = Project.from_config(path)
    general, single = project.problems(["align"])
    assert general == [] and list(single) == ["two"]
    assert single["two"] == ["no positions to align: set roles.x and roles.y, or roles.ra and roles.dec"]
    with pytest.raises(ConfigError, match="no positions to align.*: two.csv"):
        project.check(["align"])
    path.write_text(path.read_text().split("[[catalog]]\nfiles")[0])
    assert Project.from_config(path).problems(["align"]) == (["there is no comparison catalog, only the reference"], {})


def test_outcome_settings_stay_out_of_the_summary(tmp_path):
    path, _ = make_job(tmp_path, names=("one",))
    summary = Project.from_config(path).run(["align"])
    assert summary.outcomes[0].settings["align.tolerance"] == .1
    assert "settings" not in summary.to_dict()["outcomes"][0]


@pytest.mark.parametrize("separate", [False, True])
def test_failed_alignment_is_left_out_of_every_later_step(tmp_path, separate):
    """Also of a matching on the sky, or by ID, that would not use the alignment."""
    path, _ = make_job(tmp_path, names=("one", "two"), noise=("two",),
                       extra="[combine]\nlink = 'ids'\noutputs.shift = 'one.mag-ref.mag'\n")
    reference = pd.read_csv(tmp_path/"ref.csv")
    for name in ("one", "two"):  # their own RA/Dec too, so that a matching on the sky is possible
        frame = pd.read_csv(tmp_path/"data"/f"{name}.csv")
        frame.assign(ra=reference["ra"], dec=reference["dec"]).to_csv(tmp_path/"data"/f"{name}.csv", index=False)
    path.write_text(path.read_text().replace("files = ", "roles.spatial = 'xy'\nid = 'star'\nfiles = ")
                    .replace("reference = true", "reference = true\nid = 'name'")
                    .replace("radius_arcsec = 0.2", "radius_arcsec = 0.2\ncoordinates = 'sky'"))
    if separate:
        Project.from_config(path).align_all()
        found = Project.from_config(path).match_all()
        combined = Project.from_config(path).combine()
    else:
        summary = Project.from_config(path).run(["align", "match", "combine"])
        found = {o.name: o for o in summary.outcomes if o.step == "match"}
        combined = summary.outcomes[-1]
    assert (found["one.csv"].status, found["two.csv"].status) == ("done", "excluded")
    assert found["two.csv"].message.startswith("alignment failed: ")
    assert combined.metrics["catalogs"] == ["ref.csv", "one.csv"]
