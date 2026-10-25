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
