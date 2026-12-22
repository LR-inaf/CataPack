import json

import numpy as np
import pandas as pd

from catapack import read_export, PlateTransform
from catapack.cli import main


def test_cli_convert_and_combine(tmp_path, capsys):
    path = tmp_path / "input.csv"
    pd.DataFrame({"id": ["a", "b"], "m1": [10., 12.], "m2": [10.2, 12.2],
                  "e1": [.1, .1], "e2": [.1, .1]}).to_csv(path, index=False)
    binary = tmp_path / "converted.parquet"
    assert main(["convert", str(path), str(binary), "--id", "id"]) == 0
    capsys.readouterr()
    output = tmp_path / "combined.h5"
    assert main(["combine", str(binary), str(output), "--columns", "m1", "m2", "--errors", "e1", "e2"]) == 0
    result = read_export(output)
    np.testing.assert_allclose(result.table.value, [10.1, 12.1])
    assert main(["convert", str(path), str(binary), "--id", "id"]) == 2


def test_cli_triangle_align(tmp_path, capsys):
    rng = np.random.default_rng(75)
    xy = rng.uniform(0, 100, (20, 2))
    reference = xy @ np.array([[0., -2.], [2., 0.]]).T+[70., -35.]
    moving = tmp_path / "moving.csv"
    target = tmp_path / "reference.csv"
    pd.DataFrame({"id": np.arange(20), "x": xy[:, 0], "y": xy[:, 1]}).to_csv(moving, index=False)
    pd.DataFrame({"id": np.arange(20), "x": reference[:, 0], "y": reference[:, 1]}).to_csv(target, index=False)
    output, model, pairs = tmp_path/"aligned.parquet", tmp_path/"model.json", tmp_path/"pairs.csv"
    code = main(["align", str(moving), str(target), "--moving-id", "id", "--reference-id", "id",
                 "--tolerance", ".01", "--output", str(output), "--model", str(model), "--pairs", str(pairs)])
    assert code == 0, capsys.readouterr().err
    np.testing.assert_allclose(PlateTransform.load(model).apply(xy), reference, atol=1e-10)
    assert len(read_export(output)) == 20
    assert main(["align",str(moving),str(target),"--moving-id","id","--reference-id","id",
                 "--strategy","icp","--initial-model",str(model),"--tolerance",".01",
                 "--output",str(tmp_path/"icp.parquet"),"--model",str(tmp_path/"icp.json"),"--pairs",str(tmp_path/"icp.csv")])==0


def test_cli_auto_align_and_probabilistic_match(tmp_path, capsys):
    import json
    import pandas as pd
    rng = np.random.default_rng(21)
    xy = rng.uniform(0, 1000, (1500, 2)); mag = rng.uniform(15, 22, 1500); has = rng.random(1500) < .8
    angle = np.deg2rad(12); rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    moved = np.vstack([(xy[has]-500)@rotation.T*1.1+rng.normal(0, .05, (has.sum(), 2)), rng.uniform(-600, 600, (800, 2))])
    pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "mag": mag}).to_csv(tmp_path/"ref.csv", index=False)
    pd.DataFrame({"x": moved[:, 0], "y": moved[:, 1], "mag": np.r_[mag[has], rng.uniform(15, 22, 800)]}).to_csv(tmp_path/"cmp.csv", index=False)
    assert main(["align", str(tmp_path/"cmp.csv"), str(tmp_path/"ref.csv"), "--tolerance", "3", "--auto",
                 "--moving-priority", "mag", "--reference-priority", "mag", "--output", str(tmp_path/"aligned.csv"),
                 "--model", str(tmp_path/"model.json"), "--pairs", str(tmp_path/"pairs.csv")]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["diagnostics"]["auto_align"]["settings"]["degree"] == 1 and summary["pairs"] > .95*has.sum()
    assert main(["align", str(tmp_path/"cmp.csv"), str(tmp_path/"ref.csv"), "--tolerance", "3", "--auto", "--disk",
                 "--output", str(tmp_path/"disk")]) == 2
    capsys.readouterr()
    assert main(["match", str(tmp_path/"ref.csv"), str(tmp_path/"aligned.csv"), "--plane", "--radius", "2",
                 "--right-x", "x_aligned", "--right-y", "y_aligned", "--policy", "probabilistic",
                 "--false-matches", "0.5", "--right-mag", "mag", "--output", str(tmp_path/"match")]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["config"]["policy"] == "probabilistic" and result["config"]["alpha"] == .005
    assert abs(result["accepted_pairs"]-has.sum()) < .05*has.sum()
    assert main(["match", str(tmp_path/"ref.csv"), str(tmp_path/"aligned.csv"), "--plane", "--radius", "2",
                 "--right-mag", "mag", "--output", str(tmp_path/"m2")]) == 2


def test_default_config_without_command(tmp_path, capsys):
    import tomllib

    import pytest
    with pytest.raises(SystemExit) as stop:
        main(["-d"])
    assert stop.value.code == 0
    assert tomllib.loads(capsys.readouterr().out)["format"] == 1
    target = tmp_path/"job.toml"
    with pytest.raises(SystemExit):
        main(["-d", str(target)])
    assert tomllib.loads(target.read_text(encoding="utf-8"))["output"]["format"] == "parquet"
    with pytest.raises(SystemExit) as stop:
        main(["-d", str(target)])
    assert stop.value.code == 2 and "already exists" in capsys.readouterr().err


def test_config_show(tmp_path, capsys):
    from test_config import field
    path = field(tmp_path)
    assert main(["config", "show", str(path)]) == 0
    out = capsys.readouterr().out
    assert "[[catalog]]" in out and "# profile acs" in out and "# proposed" in out
    assert main(["config", "show", str(path), "--set", "align.degree=4", "--no-inspect"]) == 0
    assert "degree = 4" in capsys.readouterr().out.split("[match]")[0]


def test_config_show_error_exit_code(tmp_path, capsys):
    from test_config import field
    path = field(tmp_path, "\n[algin]\ndegree = 2\n")
    assert main(["config", "show", str(path)]) == 2
    assert "did you mean 'align'" in capsys.readouterr().err
    assert main(["config", "show", str(field(tmp_path)), "--set", "align.degree"]) == 2


def test_redirected_output_is_utf8(monkeypatch):
    import io
    import sys

    from catapack.cli import _write_text
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    _write_text("città\n")  # cp1252 could write it, but the file would not be UTF-8
    stream.flush()
    assert stream.buffer.getvalue().decode("utf-8") == "città\n"


def test_default_config_into_a_missing_folder(tmp_path, capsys):
    import pytest
    target = tmp_path/"configs"/"field"/"job.toml"
    with pytest.raises(SystemExit) as stop:
        main(["-d", str(target)])
    assert stop.value.code == 0 and target.is_file() and "Wrote" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stop:  # a file where a folder is needed
        main(["-d", str(target/"job.toml")])
    assert stop.value.code == 2 and "cannot write" in capsys.readouterr().err
