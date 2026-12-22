"""Project.combine: one table from the reference and every comparison that completed the earlier steps."""
import json

import numpy as np
import pandas as pd
import pytest
from test_project import SETTINGS, links, make_job

from catapack import AssociationSet, CombinationRecipe, ConfigError, read_catalog
from catapack.project import Project

BAND = "roles.band = 'F606W'\n"


def combine(outputs="F606W = 'WAVE(@F606W)'", more=""):
    return f"{SETTINGS}[combine]\n{more}\n[combine.outputs]\n{outputs}\n"


def ready(folder, body, steps=("align", "match"), **options):
    path, truth = make_job(folder, body, extra=BAND, **options)
    project = Project.from_config(path)
    for step in steps:
        getattr(project, f"{step}_all")()
    return project, truth


def combined(project):
    folder = project.results.folder("combine")
    file = next(p for p in folder.glob("combined.*") if p.suffix != ".json")
    return read_catalog(file).table


def test_combine_bands_over_many_catalogs(tmp_path):
    project, _ = ready(tmp_path, combine("F606W = 'WAVE(@F606W)'\ncolour = 'one.mag-ref.mag'"))
    outcome = project.combine()
    assert outcome.status == "done" and outcome.metrics["objects"] == 250, outcome
    table = combined(project)
    catalogs = {"ref": tmp_path/"ref.csv", **{n: tmp_path/"data"/f"{n}.csv" for n in ("one", "three", "two")}}
    catalogs = {alias: read_catalog(path) for alias, path in catalogs.items()}
    for alias, catalog in catalogs.items():
        catalog.metadata["gui_column_roles"] = {"magnitude": "mag", **({"error": "magerr", "band": "F606W"}
                                                                       if alias != "ref" else {})}
    direct = AssociationSet.from_links(catalogs, {
        a: np.array(sorted(links(project, "match", f"{a}.csv"))) for a in ("one", "three", "two")})
    expected = CombinationRecipe([{"name": "F606W", "expression": "WAVE(@F606W)"},
                                  {"name": "colour", "expression": "one.mag-ref.mag"}]).execute(direct).catalog.table
    for column in ("F606W", "F606W_ERR", "colour"):
        np.testing.assert_allclose(table[column].astype(float), expected[column].astype(float))
    recipe, _ = CombinationRecipe.load(project.results.folder("combine")/"recipe.json")
    assert [c["name"] for c in recipe.columns] == ["F606W", "colour"]
    record = json.loads((project.results.folder("combine")/"step.json").read_text())["catalogs"]["combined"]
    assert set(record["inputs"]) == {"ref.csv", "one.csv", "three.csv", "two.csv"}
    assert set(record["upstream"]["match"]) == {"one", "three", "two"} and record["settings"]["combine.join"] == "reference"


def test_combine_by_alignment_and_ids(tmp_path):
    project, _ = ready(tmp_path, combine("m = 'one.mag'", "link = 'alignment'"), steps=("align",))
    assert project.combine().status == "done"
    reference_rows = {ref for ref, _ in links(project, "align", "one.csv")}
    assert combined(project)["m"].notna().sum() == len(reference_rows)
    # By ID: the names of the stars in both files, in another order.
    path = tmp_path/"ids"
    path.mkdir()
    for name, order in (("ref", [0, 1, 2, 3]), ("other", [2, 0, 3])):
        pd.DataFrame({"star": [f"s{i}" for i in order], "ra": 1., "dec": 2., "mag": np.array(order)+10.}).to_csv(
            path/f"{name}.csv", index=False)
    (path/"job.toml").write_text("[combine]\nlink = 'ids'\n[combine.outputs]\nd = 'other.mag-ref.mag'\n"
                                 "[[catalog]]\nfile = 'ref.csv'\nid = 'star'\nreference = true\n"
                                 "[[catalog]]\nfile = 'other.csv'\nid = 'star'\n")
    project = Project.from_config(path/"job.toml")
    assert project.combine().status == "done"
    values = combined(project)["d"].astype(float)
    assert values.isna().tolist() == [False, True, False, False] and (values.dropna() == 0).all()


def test_ids_need_an_id_column(tmp_path):
    path, _ = make_job(tmp_path, combine(more="link = 'ids'"), extra=BAND+"id = ''\n")
    with pytest.raises(ConfigError, match="link = 'ids' needs an ID column"):
        Project.from_config(path).combine()


@pytest.mark.parametrize("more", ["", "join = 'outer'", "selection = 'one.mag < 19'"])
def test_disk_combination_equals_memory(tmp_path, more):
    project, _ = ready(tmp_path, combine("F606W = 'WAVE(@F606W)'\nnote = 'one.comment'", more), steps=(), n=1200)
    for file in [tmp_path/"ref.csv", *(tmp_path/"data").iterdir()]:
        pd.read_csv(file).assign(comment="c"*4000).to_csv(file, index=False)
    tables = []
    for memory in (4000, 16):
        run = Project.from_config(project.config.path, overrides={"performance.working_memory_mb": 4000}, output=tmp_path/f"out{memory}")
        run.align_all()
        run.match_all()
        run = Project.from_config(run.config.path, overrides={"performance.working_memory_mb": memory},
                                  output=tmp_path/f"out{memory}")
        outcome = run.combine()
        assert (outcome.status, outcome.storage) == ("done", "memory" if memory == 4000 else "disk"), outcome
        if memory == 4000:
            tables.append(combined(run))
        else:
            folder = run.results.folder("combine")
            assert {p.name for p in folder.iterdir()} == {"combined", "recipe.json", "step.json"}
            parts = sorted(p for p in (folder/"combined").iterdir() if p.suffix != ".json")
            tables.append(pd.concat([read_catalog(p).table for p in parts], ignore_index=True))
    assert len(tables[0]) == len(tables[1]) > 500
    pd.testing.assert_frame_equal(tables[0], tables[1], check_dtype=False)


def test_default_steps_without_outputs_skip_combine(tmp_path):
    path, _ = make_job(tmp_path)
    steps, notes = Project.from_config(path).planned_steps()
    assert steps == ("align", "match") and len(notes) == 1 and "[combine]" in notes[0]
    assert Project.from_config(path).check() == notes
    with pytest.raises(ConfigError, match="combine.*outputs"):
        Project.from_config(path).combine()
    path.write_text("[run]\nsteps = ['align', 'match', 'combine']\n"+path.read_text())
    with pytest.raises(ConfigError, match="combine.*outputs"):
        Project.from_config(path).check()


def test_expression_with_an_excluded_catalog(tmp_path):
    project, _ = ready(tmp_path, combine("d = 'three.mag-one.mag'"), noise=("three",))
    outcome = project.combine()
    assert outcome.status == "failed"
    assert "three.csv" in outcome.message and "alignment failed" in outcome.message
    assert not list(project.results.folder("combine").glob("combined*"))


def test_file_numbers_with_an_excluded_catalog(tmp_path):
    """Numbers count the catalogs: without three.csv, number 4 would be another catalog."""
    project, _ = ready(tmp_path, combine("m = 'AVE(mag_[2,3])'"), noise=("three",))
    outcome = project.combine()
    assert outcome.status == "failed" and "three.csv" in outcome.message and "number" in outcome.message


def test_band_ignores_excluded_catalogs(tmp_path):
    project, _ = ready(tmp_path, combine(), noise=("three",))
    outcome = project.combine()
    assert outcome.status == "done" and "three.csv" in outcome.message
    table = combined(project)
    assert table["F606W"].notna().sum() >= 245 and "three.__id" not in table


def test_only_needed_columns_are_read(tmp_path, monkeypatch):
    from catapack.loading import Opened
    project, _ = ready(tmp_path, combine("m = 'one.mag'"))
    read, original = {}, Opened.read

    def spy(self, columns=None):
        read[self.entry.name] = columns
        return original(self, columns)
    monkeypatch.setattr(Opened, "read", spy)
    assert Project.from_config(project.config.path).combine().status == "done"
    assert read["one.csv"] == ["mag", "magerr"]  # the uncertainty of mag gives m_ERR
    assert read["two.csv"] == []


def test_problems_found_before_running(tmp_path):
    path, _ = make_job(tmp_path, combine("bad = 'one.magg'"), extra=BAND)
    project = Project.from_config(path)
    with pytest.raises(ConfigError, match="magg"):  # before the hours of the earlier steps
        project.check()
    with pytest.raises(ConfigError, match="needs the match step"):
        Project.from_config(path).combine()
    assert not project.results.directory.exists()


def test_changed_file_stops_the_combination(tmp_path):
    project, _ = ready(tmp_path, combine())
    file = tmp_path/"data"/"one.csv"
    file.write_text(file.read_text()+"extra,1,2,3,4\n")
    with pytest.raises(ConfigError, match=r"one.csv changed after the match step"):
        Project.from_config(project.config.path).combine()


def test_combine_in_memory(tmp_path):
    from test_project_wcs import field
    moving, reference = field()
    project = Project(reference, {"one": moving}, settings={"match.radius_arcsec": .2},
                      combine={"outputs": {"d": "one.mag-reference.mag"}})
    project.match_all()
    outcome = project.combine()
    assert outcome.status == "done" and abs(outcome.result.table["d"].astype(float)).max() == 0
    assert "d" not in reference.table
