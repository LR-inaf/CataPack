"""Project with catalogs larger than the working memory: data on disk, same pairs and positions as in memory."""
import numpy as np
import pandas as pd
import pytest
from test_project import SETTINGS, links, make_job, right

from catapack import (
    DiskMatchResult,
    PlateTransform,
    read_catalog,
    working_memory_settings,
)
from catapack.project import Project

SMALL = {"performance.working_memory_mb": 16}


def heavy_job(folder, body=SETTINGS, n=1500, **options):
    """Catalogs of about 3 MB each, most of it a text column: more than 16 MiB together as estimated."""
    path, truth = make_job(folder, body, names=("one",), n=n, **options)
    for file in (folder/"ref.csv", folder/"data"/"one.csv"):
        pd.read_csv(file).assign(comment="c"*2000).to_csv(file, index=False)
    return path, truth["one.csv"]


@pytest.mark.parametrize("body", [SETTINGS, SETTINGS.replace("0.1", "1.5").replace("0.2", "1.5")])
def test_disk_and_memory_agree(tmp_path, body):
    """A sparse field, and one where the tolerance holds several candidates."""
    path, order = heavy_job(tmp_path, body)
    large = Project.from_config(path, overrides={"performance.working_memory_mb": 4000}, output=tmp_path/"memory")
    small = Project.from_config(path, overrides=SMALL, output=tmp_path/"disk")
    before = working_memory_settings()
    for project, storage in ((large, "memory"), (small, "disk")):
        for outcomes in (project.align_all(), project.match_all()):
            assert (outcomes["one.csv"].status, outcomes["one.csv"].storage) == ("done", storage), outcomes
        assert project.results.done("match")["one"]["storage"] == storage
    assert working_memory_settings() == before  # the job's memory is not left as the setting of the process
    for step in ("align", "match"):
        assert links(small, step, "one.csv") == links(large, step, "one.csv")
    assert right(links(small, "align", "one.csv"), order) > .99
    models = [PlateTransform.load(tmp_path/name/"alignment"/"one"/"model.json") for name in ("memory", "disk")]
    xy = pd.read_csv(tmp_path/"data"/"one.csv")[["x", "y"]].to_numpy()
    np.testing.assert_allclose(models[1].apply(xy), models[0].apply(xy), atol=1e-6)  # 0.001 mas
    whole = read_catalog(next((tmp_path/"memory"/"alignment"/"one").glob("aligned.*"))).table
    parts = sorted(p for p in (tmp_path/"disk"/"alignment"/"one"/"aligned").iterdir() if not p.name.endswith(".json"))
    blocks = pd.concat([read_catalog(p).table for p in parts], ignore_index=True)
    assert set(blocks) == set(whole) and list(blocks.star) == list(whole.star)
    np.testing.assert_allclose(blocks[["x_aligned", "y_aligned"]].astype(float),
                               whole[["x_aligned", "y_aligned"]].astype(float), atol=1e-6)
    names = {p.name for p in (tmp_path/"disk"/"alignment"/"one").iterdir()}
    assert names == {"model.json", "pairs.csv", "aligned"}  # no copies of the catalogs are left behind


def test_match_results_on_disk(tmp_path):
    path, _ = heavy_job(tmp_path)
    project = Project.from_config(path, overrides=SMALL)
    project.align_all()
    outcome = Project.from_config(path, overrides=SMALL).match_all()["one.csv"]  # resumed from the folder
    assert outcome.metrics["coordinates"] == "aligned" and outcome.path == project.results.folder("match", "one")
    saved = DiskMatchResult(outcome.path)
    table = pd.read_csv(outcome.path/"matches.csv")
    assert saved.summary()["accepted_pairs"] == len(table) == outcome.metrics["accepted_pairs"] > 1400
    assert set(zip(table.left_index, table.right_index)) == links(project, "match", "one.csv")
    # An alignment made in blocks serves a matching in memory, and the other way round.
    again = Project.from_config(path, overrides={"performance.working_memory_mb": 4000})
    assert again.match_all(overwrite=True)["one.csv"].storage == "memory"
    assert links(again, "match", "one.csv") == set(zip(table.left_index, table.right_index))


def test_sky_and_native_matching_on_disk(tmp_path):
    path, _ = heavy_job(tmp_path)
    frame = pd.read_csv(tmp_path/"ref.csv")
    frame = frame.assign(x=(frame.ra-150)*3600, y=(frame.dec-2)*3600)
    frame.to_csv(tmp_path/"ref.csv", index=False)
    frame.assign(ra=frame.ra+.1/3600, x=frame.x+.1).to_csv(tmp_path/"data"/"one.csv", index=False)
    for coordinates in ("sky", "native"):
        found = []
        for memory in (16, 4000):
            project = Project.from_config(path, output=tmp_path/f"{coordinates}{memory}", overrides={
                "performance.working_memory_mb": memory, "match.coordinates": coordinates, "match.radius": .2,
                "match.unit": "pixel"})
            outcome = project.match_all()["one.csv"]
            assert (outcome.status, outcome.storage) == ("done", "disk" if memory == 16 else "memory"), outcome
            found.append(links(project, "match", "one.csv"))
        assert found[0] == found[1] and len(found[0]) > 1450


@pytest.mark.parametrize("step, setting, extra", [
    ("align", "align.auto", {"align.auto": True}),
    ("align", "align.rejection", {"align.rejection": "ransac"}),
    ("align", "align.initial_tolerance", {"align.initial_tolerance": .3}),
    ("align", "roles.priority_exclude", {}),
    ("align", "roles.spatial", {}),
    ("match", "match.policy", {"match.policy": "probabilistic", "match.coordinates": "sky"}),
])
def test_disk_refuses_what_it_cannot_do(tmp_path, step, setting, extra):
    path, _ = heavy_job(tmp_path)
    if setting == "roles.priority_exclude":
        path.write_text(path.read_text()+"roles.priority_exclude = '99'\n")
    if setting in ("roles.spatial", "match.policy"):
        (tmp_path/"data"/"one.csv").write_bytes((tmp_path/"ref.csv").read_bytes())
    project = Project.from_config(path, overrides={**SMALL, **extra})
    outcome = getattr(project, f"{step}_all")()["one.csv"]
    assert outcome.status == "failed" and setting in outcome.message
    # The message gives the memory with which the same job runs.
    needed = int(outcome.message.split("performance.working_memory_mb = ")[1].split()[0])
    assert 16 < needed < 60
    project = Project.from_config(path, overrides={**extra, "performance.working_memory_mb": needed})
    outcome = getattr(project, f"{step}_all")(overwrite=True)["one.csv"]
    assert (outcome.status, outcome.storage) == ("done", "memory"), outcome


def test_disk_uses_configured_sample(tmp_path, monkeypatch):
    from catapack import source_registration
    path, _ = heavy_job(tmp_path)
    seen, original = {}, source_registration.align

    def spy(*args, **options):
        seen.update(options)
        return original(*args, **options)
    monkeypatch.setattr(source_registration, "align", spy)
    outcome = Project.from_config(path, overrides={**SMALL, "align.max_stars": 60, "align.max_trials": 700}).align_all()
    assert outcome["one.csv"].status == "done" and (seen["max_stars"], seen["max_trials"]) == (60, 700)


def test_cancelled_on_disk_leaves_nothing(tmp_path):
    path, _ = heavy_job(tmp_path)
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 4
    outcome = Project.from_config(path, overrides=SMALL).align_all(cancel=cancel)["one.csv"]
    assert outcome.status == "cancelled"
    assert [p.name for p in next(tmp_path.glob("*/alignment")).iterdir()] == ["step.json"]
