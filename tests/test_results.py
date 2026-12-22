"""The results folder: steps are protected, recorded one catalog at a time, and refused when stale."""
import json
import os
import stat
from dataclasses import replace

import pytest
from test_config import job, write

from catapack.config import load_config
from catapack.config_schema import ConfigError
from catapack.results import Results, fingerprint


def entries(folder, options=""):
    write(folder, "x,y,mag\n1,2,18\n3,4,19\n", "stars.csv")
    blocks = f"[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfile = 'stars.csv'\n{options}"
    return load_config(job(folder, catalogs=blocks)).catalogs


def inputs(catalogs):
    return {c.name: fingerprint(c) for c in catalogs}


def done(results, step, alias, catalogs, text="1", **options):
    def save(folder):
        (folder/"pairs.csv").write_text(text)
        (folder/"aligned").mkdir()
        (folder/"aligned"/"block-0.csv").write_text(text)
    results.publish(step, alias, save)
    return results.record(step, alias, status="done", inputs=inputs(catalogs), settings={"align.degree": 1}, **options)


def test_step_is_protected_without_overwrite(tmp_path):
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    done(results, "align", "stars", catalogs)
    with pytest.raises(ConfigError, match="align.*already.*overwrite"):
        Results(tmp_path/"results").begin("align", overwrite=False)
    assert (tmp_path/"results"/"alignment"/"stars"/"pairs.csv").read_text() == "1"
    Results(tmp_path/"results").begin("match", overwrite=False)  # another step is free
    record = Results(tmp_path/"results").usable("align", "stars", inputs(catalogs))
    assert record["status"] == "done" and record["settings"] == {"align.degree": 1}
    assert record["storage"] == "memory"


def test_overwrite_keeps_files_of_the_user(tmp_path):
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    done(results, "align", "stars", catalogs)
    step = tmp_path/"results"/"alignment"
    for note in (step/"note.txt", step/"stars"/"note.txt", step/"stars"/"aligned"/"note.txt"):
        note.write_text("mine")
    again = Results(tmp_path/"results")
    again.begin("align", overwrite=True)
    assert sorted(p.name for p in step.rglob("*") if p.is_file()) == ["note.txt"]*3 + ["step.json"]
    done(again, "align", "stars", catalogs, text="2")  # beside the notes left in its folder
    assert (step/"stars"/"pairs.csv").read_text() == "2" and (step/"stars"/"note.txt").read_text() == "mine"


def test_overwrite_never_leaves_the_step_folder(tmp_path):
    write(tmp_path, "keep", "keep.csv")
    for name in ("../../keep.csv", str(tmp_path/"keep.csv")):
        write(tmp_path, json.dumps({"schema_version": 1, "step": "align", "files": [name], "catalogs": {}}),
              "results/alignment/step.json")
        with pytest.raises(ConfigError, match="step.json"):
            Results(tmp_path/"results").begin("align", overwrite=True)
    assert (tmp_path/"keep.csv").exists()
    write(tmp_path, "{", "results/alignment/step.json")
    with pytest.raises(ConfigError, match="step.json"):
        Results(tmp_path/"results").begin("align", overwrite=True)


def test_a_folder_of_the_user_is_not_replaced(tmp_path):
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    write(tmp_path, "mine", "results/alignment/stars/pairs.csv")
    results.begin("align", overwrite=True)
    with pytest.raises(ConfigError, match="pairs.csv.*not written by CataPack"):
        done(results, "align", "stars", catalogs)
    assert (tmp_path/"results"/"alignment"/"stars"/"pairs.csv").read_text() == "mine"


def test_changed_input_is_refused(tmp_path):
    results = Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    done(results, "align", "stars", entries(tmp_path))
    write(tmp_path, "x,y,mag\n1,2,18\n3,4,20\n", "stars.csv")
    changed = load_config(tmp_path/"job.toml").catalogs
    with pytest.raises(ConfigError, match="stars.csv.*run align again"):
        results.usable("align", "stars", inputs(changed))
    with pytest.raises(ConfigError, match="other.*run align again"):
        results.usable("align", "other", inputs(changed))
    with pytest.raises(ConfigError, match="no match results.*run match first"):
        results.usable("match", "stars", inputs(changed))


def test_changed_reading_is_refused(tmp_path):
    plain, stars = entries(tmp_path)
    results = Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    done(results, "align", "stars", [plain, stars])
    skipped = replace(stars, read={**stars.read, "skip_lines": 1})
    swapped = replace(stars, roles={**stars.roles, "x": "y", "y": "x"})
    for other in (skipped, swapped):
        with pytest.raises(ConfigError, match="stars.csv is read differently.*run align again"):
            results.usable("align", "stars", inputs([plain, other]))
    # What does not change rows or positions does not matter: a repeated run has the markers written down.
    same = replace(stars, read={**stars.read, "null_values": {"mag": [99.999]}}, find_null_values=False,
                   roles={**stars.roles, "band": "V", "unit": "pixel"})
    assert results.usable("align", "stars", inputs([plain, same]))


def test_redone_alignment_makes_matching_stale(tmp_path):
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    token = done(results, "align", "stars", catalogs)
    results.begin("match", overwrite=False)
    done(results, "match", "stars", catalogs, upstream={"align": token})
    assert results.usable("match", "stars", inputs(catalogs))
    results.begin("align", overwrite=True)
    done(results, "align", "stars", catalogs)
    with pytest.raises(ConfigError, match="align.*done again.*run match again"):
        results.usable("match", "stars", inputs(catalogs))


def test_failed_write_leaves_no_folder(tmp_path):
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    results.begin("align", overwrite=False)

    def broken(folder):
        (folder/"pairs.csv").write_text("half")
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        results.publish("align", "stars", broken)
    assert [p.name for p in (tmp_path/"results"/"alignment").iterdir()] == ["step.json"]
    results.record("align", "stars", status="failed", message="too few stars", inputs=inputs(catalogs), settings={})
    assert Results(tmp_path/"results").failed("align") == {"stars": "too few stars"}
    assert Results(tmp_path/"results").failed("match") == {}


def test_combination_goes_in_its_own_folder(tmp_path):
    results = Results(tmp_path/"results")
    results.begin("combine", overwrite=False)
    results.publish("combine", None, lambda folder: (folder/"combined.csv").write_text("a"))
    assert (tmp_path/"results"/"combination"/"combined.csv").exists()
    results.begin("combine", overwrite=True)
    assert not (tmp_path/"results"/"combination"/"combined.csv").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows refuses to remove folders marked read-only")
def test_overwrite_removes_read_only_folders(tmp_path):
    # Folders of synchronized or personalized locations carry the read-only attribute on Windows.
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    done(results, "align", "stars", catalogs)
    folder = tmp_path/"results"/"alignment"/"stars"
    for path in (folder/"aligned", folder):
        os.chmod(path, stat.S_IREAD)
    again = Results(tmp_path/"results")
    again.begin("align", overwrite=True)
    assert not folder.exists()
    done(again, "align", "stars", catalogs, text="2")
    assert (folder/"pairs.csv").read_text() == "2"


def test_overwrite_goes_on_when_a_folder_cannot_be_removed(tmp_path, monkeypatch):
    # e.g. a folder open in another program: its files are gone, and an empty folder does no harm.
    catalogs, results = entries(tmp_path), Results(tmp_path/"results")
    results.begin("align", overwrite=False)
    done(results, "align", "stars", catalogs)

    def refuse(path, *args, **options):
        raise PermissionError(13, "Access is denied", str(path))
    again = Results(tmp_path/"results")
    with monkeypatch.context() as patch:
        patch.setattr(os, "rmdir", refuse)
        patch.setattr("catapack.results.time.sleep", lambda seconds: None)
        again.begin("align", overwrite=True)
    done(again, "align", "stars", catalogs, text="2")
    assert (tmp_path/"results"/"alignment"/"stars"/"pairs.csv").read_text() == "2"


@pytest.mark.skipif(os.name != "nt", reason="Windows refuses to remove folders marked read-only")
def test_remove_tree_with_read_only_folders(tmp_path):
    from catapack.disk import remove_tree
    (tmp_path/"work"/"part").mkdir(parents=True)
    (tmp_path/"work"/"part"/"a.csv").write_text("1")
    for path in (tmp_path/"work"/"part", tmp_path/"work"):
        os.chmod(path, stat.S_IREAD)
    remove_tree(tmp_path/"work")
    assert not (tmp_path/"work").exists()
