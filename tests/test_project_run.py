"""Project.run and catapack run: a whole job, its record and its summary."""
import json
import shutil
import tomllib

import numpy as np
import pandas as pd
import pytest
from test_project import SETTINGS, make_job

from catapack import (
    ConfigError,
    Project,
    read_catalog,
    set_working_memory,
    working_memory_settings,
)
from catapack.cli import main

COMBINE = "[combine.outputs]\nF606W = 'WAVE(@F606W)'\n"
BAND = "roles.band = 'F606W'\n"


def job(folder, body=SETTINGS+COMBINE, **options):
    return make_job(folder, body, extra=BAND, **options)[0]


def combined(folder):
    return read_catalog(next(p for p in (folder/"combination").glob("combined.*") if p.suffix != ".json")).table


def test_run_writes_summary_and_record(tmp_path):
    path = job(tmp_path, noise=("three",))
    seen = []
    summary = Project.from_config(path).run(progress=lambda o, done, total: seen.append((o.step, o.name, done, total)))
    folder = summary.directory
    assert not summary.ok and [o.step for o in summary.outcomes] == ["align"]*3+["match"]*3+["combine"]
    assert {(o.step, o.name, o.status) for o in summary.outcomes if o.status != "done"} == {
        ("align", "three.csv", "failed"), ("match", "three.csv", "excluded")}
    assert len(seen) == 7 and seen[-1] == ("combine", "combined", 1, 1)
    saved = json.loads((folder/"summary.json").read_text(encoding="utf-8"))
    assert saved == summary.to_dict() and saved["ok"] is False
    first = saved["outcomes"][0]
    assert first["path"] == "alignment/one" and first["metrics"]["pairs"] > 200 and first["seconds"] >= 0
    record = tomllib.loads((folder/"catapack-run.toml").read_text(encoding="utf-8"))
    assert record["output"]["directory"] == "." and record["run"]["steps"] == ["align", "match", "combine"]
    assert [c["file"] for c in record["catalog"]] == ["../ref.csv", "../data/one.csv", "../data/three.csv",
                                                      "../data/two.csv"]


def test_rerunning_the_record_gives_the_same_numbers(tmp_path):
    """With a missing-value marker found in the data and roles proposed from the names."""
    path = job(tmp_path)
    file = tmp_path/"data"/"one.csv"
    table = pd.read_csv(file)
    table.loc[:14, "mag"] = 99.999
    table.to_csv(file, index=False)
    first = Project.from_config(path).run()
    assert first.ok and any("99.999" in note and "one.csv" in note for note in first.notes)
    record = first.directory/"catapack-run.toml"
    text = record.read_text(encoding="utf-8")
    assert "99.999" in text and "read.find_null_values = false" in text
    second = Project.from_config(record, output=tmp_path/"again").run()
    assert second.ok
    pd.testing.assert_frame_equal(combined(first.directory), combined(second.directory))
    for step in ("alignment", "matching"):
        for name in ("one", "two", "three"):
            for result in sorted((first.directory/step/name).glob("*.csv")):
                assert result.read_bytes() == (second.directory/step/name/result.name).read_bytes()
    # Run in its own folder, the record is not replaced by a copy of itself.
    record.write_text(text+"# my note\n", encoding="utf-8")
    assert Project.from_config(record).run(overwrite=True).ok
    assert record.read_text(encoding="utf-8").endswith("# my note\n")


def test_steps_can_be_run_one_at_a_time(tmp_path):
    path = job(tmp_path)
    folder = Project.from_config(path).run(["align"]).directory
    assert Project.from_config(path).run(["match", "combine"]).ok
    record = tomllib.loads((folder/"catapack-run.toml").read_text(encoding="utf-8"))
    assert record["run"]["steps"] == ["align", "match", "combine"]
    whole = Project.from_config(path, output=tmp_path/"whole").run()
    pd.testing.assert_frame_equal(combined(folder), combined(whole.directory))


def test_changed_file_list_is_reported(tmp_path):
    path = job(tmp_path)
    Project.from_config(path).run()
    shutil.move(tmp_path/"data"/"one.csv", tmp_path/"data"/"four.csv")
    notes = Project.from_config(path).run(overwrite=True).notes
    note = next(n for n in notes if "previous run" in n)
    assert "added data/four.csv" in note and "removed data/one.csv" in note
    assert not any("previous run" in n for n in Project.from_config(path).run(overwrite=True).notes)


def test_nothing_is_written_when_check_fails(tmp_path):
    path = job(tmp_path, SETTINGS.replace("radius_arcsec = 0.2", "")+COMBINE)
    project = Project.from_config(path)
    with pytest.raises(ConfigError, match="match.radius_arcsec is required"):
        project.run()
    assert not project.results.directory.exists()


def test_a_foreign_record_is_kept(tmp_path):
    path = job(tmp_path)
    folder = Project.from_config(path).results.directory
    folder.mkdir()
    (folder/"catapack-run.toml").write_text("# mine\n")
    summary = Project.from_config(path).run()
    assert summary.ok and any("catapack-run.toml" in note for note in summary.notes)
    assert (folder/"catapack-run.toml").read_text() == "# mine\n"


def test_wcs_before_matching(tmp_path):
    from test_project_wcs import SETTINGS as WCS
    from test_project_wcs import make_job as wcs_job
    path = wcs_job(tmp_path, {"moved": (.4, -.3)}, "[run]\nsteps = ['wcs', 'match']\n"+WCS)
    summary = Project.from_config(path).run()
    assert summary.ok and summary.outcomes[1].metrics["accepted_pairs"] >= 195


def test_run_in_memory(tmp_path):
    from test_project_wcs import field
    moving, reference = field()
    options = {"settings": {"align.tolerance": .1, "match.radius_arcsec": .2}}
    summary = Project(reference, {"one": moving}, **options).run()
    assert summary.ok and summary.directory is None and summary.outcomes[1].result is not None
    summary = Project(reference, {"one": moving}, output=tmp_path/"out", **options).run()
    assert summary.ok and (tmp_path/"out"/"summary.json").exists()
    with pytest.raises(ConfigError, match="given from code"):
        Project(reference, {"one": moving}, **options).write_config(tmp_path/"job.toml")


def test_working_memory_is_restored(tmp_path):
    path = job(tmp_path, SETTINGS+"[performance]\nworking_memory_mb = 300\n")
    set_working_memory(700)
    try:
        during = []
        Project.from_config(path).run(progress=lambda *_: during.append(working_memory_settings()["working_memory_mb"]))
        assert set(during) == {300} and working_memory_settings()["working_memory_mb"] == 700
    finally:
        set_working_memory(None)


# -- command line ----------------------------------------------------------------------------


def test_cli_run_exit_codes(tmp_path, capsys):
    path = job(tmp_path, noise=("three",))
    assert main(["run", str(path), "--json"]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["ok"] is False
    assert "1/3  one" in captured.err and "2/3  three     excluded" in captured.err
    assert main(["run", str(path)]) == 2  # already run
    assert "--overwrite" in capsys.readouterr().err
    (tmp_path/"data"/"three.csv").unlink()
    assert main(["run", str(path), "--overwrite"]) == 0
    assert main(["run", str(path), "--steps", "combine", "--overwrite", "--set", "combine.join=common"]) == 0
    assert main(["run", str(path), "--steps", "allign"]) == 2
    assert "did you mean" in capsys.readouterr().err
    assert main(["run", str(tmp_path/"missing.toml")]) == 2


def test_cli_run_without_a_file(tmp_path, capsys, monkeypatch):
    job(tmp_path)
    monkeypatch.chdir(tmp_path)
    command = ["run", "--reference", "ref.csv", "--comparisons", "data/one.csv", "data/two.csv", "--output", "out",
               "--set", "align.tolerance=0.1", "--set", "match.radius_arcsec=0.2", "--working-memory-mb", "500", "--json"]
    assert main(command) == 0
    summary = json.loads(capsys.readouterr().out)
    assert {o["name"] for o in summary["outcomes"]} == {"one.csv", "two.csv"}
    assert "working_memory_mb = 500" in (tmp_path/"out"/"catapack-run.toml").read_text()
    assert main(["run", "--reference", "ref.csv"]) == 2
    assert "--comparisons" in capsys.readouterr().err


def test_cli_quoted_wildcards(tmp_path, capsys, monkeypatch):
    path = job(tmp_path)
    monkeypatch.chdir(tmp_path)
    options = ["--set", "align.tolerance=0.1", "--steps", "align", "--output", "out"]
    assert main(["run", "--reference", "ref.csv", "--comparisons", "data/*.csv", "--json", *options]) == 0
    assert len(json.loads(capsys.readouterr().out)["outcomes"]) == 3
    assert main(["run", str(path), "--comparisons", "data/*.csv"]) == 2
    assert "job file" in capsys.readouterr().err


def test_cli_reference_replaces_that_of_the_file(tmp_path, capsys):
    path = job(tmp_path, SETTINGS)
    assert main(["run", str(path), "--reference", "one.csv", "--output", str(tmp_path/"o"), "--steps", "align",
                 "--set", "align.tolerance=2", "--json"]) in (0, 1)
    names = [o["name"] for o in json.loads(capsys.readouterr().out)["outcomes"]]
    assert "one.csv" not in names and "ref.csv" in names


def test_summary_numbers_are_json(tmp_path):
    summary = Project.from_config(job(tmp_path)).run()
    text = json.dumps(summary.to_dict(), allow_nan=False)
    assert np.isfinite(json.loads(text)["outcomes"][0]["metrics"]["rms_x"])
