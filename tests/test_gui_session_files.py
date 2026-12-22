"""The session of the desktop client saved as a job file, and job files opened in the window."""
# ruff: noqa: F811 (window is a fixture)
import tomllib

import numpy as np
import pandas as pd
import pytest
from test_gui_project import entry, pairs_of, press, same_as_job, window  # noqa: F401
from test_project import SETTINGS, make_job

from catapack import ControlPairs, PlateTransform
from catapack.cli import main
from catapack.config import load_config
from catapack.gui_project import (
    changed,
    open_session,
    save_session,
    session_files,
)
from catapack.gui_roles import ColumnRoles
from catapack.loading import column_roles, sky_columns
from catapack.project import Project

# -- saving ------------------------------------------------------------------------------------------

def saved(app, path):
    assert save_session(app, path) == path, app.status.get()
    return tomllib.loads(path.read_text(encoding="utf-8"))


def job_of(path):
    """The results of catapack run on a file, in a folder of its own."""
    config = load_config(path, output=path.parent/f"run-{path.stem}")
    project = Project.from_config(config)
    summary = project.run(overwrite=True)
    return project, summary


def test_saved_session_runs_from_the_command_line(window, tmp_path, capsys):
    path, _ = make_job(tmp_path)
    app = window(path)
    press(app, app.align_all)
    press(app, app.match_all)
    page = app.combinations
    page.use_current()
    page.specs = [{"name": "m", "expression": "AVE(b.mag, c.mag)", "statistics": {"sigma": None, "min_count": 1}}]
    press(app, page.run)
    assert app.last_error is None, app.last_error
    data = saved(app, tmp_path/"work.toml")
    assert data["run"]["steps"] == ["align", "match", "combine"]
    assert [c["file"] for c in data["catalog"]] == ["ref.csv", "data/one.csv", "data/three.csv", "data/two.csv"]
    assert data["view"]["catalog"] == "one.csv"
    assert main(["run", str(tmp_path/"work.toml"), "-q"]) == 0, capsys.readouterr()
    project = Project.from_config(tmp_path/"work.toml")
    for alias, found in zip("bcd", app.comparisons):
        model = PlateTransform.load(tmp_path/"results"/"alignment"/alias/"model.json")
        np.testing.assert_array_equal(model.coefficients, found.alignment.model.coefficients)
        assert sorted(map(tuple, pairs_of(found.result))) == sorted(map(tuple, project.results.links("match", alias).tolist()))
    table = pd.read_parquet(next((tmp_path/"results"/"combination").glob("combined.*")))
    np.testing.assert_array_equal(table["m"], page.result.table["m"])


def test_values_used_are_saved_per_catalog(window, tmp_path):
    path, _ = make_job(tmp_path)
    app = window(path)
    press(app, app.align_all)
    app.select_comparison(1)
    app.fields["degree"].set("2")
    press(app, app.align_catalogs)
    app.fields["degree"].set("1")
    data = saved(app, tmp_path/"work.toml")
    assert "degree" not in data["align"] and data["align"]["tolerance"] == .1
    assert [c.get("align") for c in data["catalog"]] == [None, None, {"degree": 2}, None]
    # After Auto-align all, the file repeats it from its starting tolerance, not from the values it chose.
    app.fields["tolerance"].set("0.2")
    press(app, app.align_all, auto=True)
    assert app.fields["tolerance"].get() != "0.2"
    data = saved(app, tmp_path/"auto.toml")
    assert data["align"] == {"auto": True, "tolerance": .2} and not any("align" in c for c in data["catalog"])
    project, summary = job_of(tmp_path/"auto.toml")
    assert summary.ok
    for outcome, found in zip(project.outcomes["align"].values(), app.comparisons):
        model = PlateTransform.load(outcome.path/"model.json")
        np.testing.assert_array_equal(model.coefficients, found.alignment.model.coefficients)


def test_control_pairs_are_saved_with_the_session(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    press(app, app.align_all)
    app.workspace.controls = ControlPairs([(int(truth["one.csv"][row]), row) for row in range(5)])
    app.workspace.refine.set(False)
    press(app, app.workspace.fit_manual)
    assert app.last_error is None, app.last_error
    data = saved(app, tmp_path/"work.toml")
    assert data["view"]["pairs"] == "work.pairs.csv"
    assert data["catalog"][1]["align"]["pairs"] == "work.pairs.csv" and "align" not in data["catalog"][2]
    assert "pairs" not in data["align"]
    project, summary = job_of(tmp_path/"work.toml")
    assert summary.ok, str(summary)
    model = PlateTransform.load(project.outcomes["align"]["one"].path/"model.json")
    np.testing.assert_array_equal(model.coefficients, app.alignment.model.coefficients)
    # Another session beside a file of pairs that is not its own leaves it alone.
    (tmp_path/"other.pairs.csv").write_text("mine")
    data = saved(app, tmp_path/"other.toml")
    assert data["view"]["pairs"] == "other.pairs-2.csv" and (tmp_path/"other.pairs.csv").read_text() == "mine"
    assert not changed(app)
    saved(app, tmp_path/"other.toml")
    assert not (tmp_path/"other.pairs-3.csv").exists()


def test_hand_written_file_is_not_replaced(window, tmp_path, monkeypatch):
    from tkinter import filedialog, messagebox
    path, _ = make_job(tmp_path, names=("one",))
    before = path.read_bytes()
    app = window(path)
    assert save_session(app, path) is None and "is not replaced" in app.status.get()
    app.session.path = path
    asked, warned = [], []
    answers = [str(path), str(tmp_path/"job-session.toml")]
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **k: asked.append(k["initialfile"]) or answers.pop(0))
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: warned.append(a))
    assert save_session(app) == tmp_path/"job-session.toml"
    assert asked == ["job-session.toml"]*2 and len(warned) == 1 and path.read_bytes() == before
    app.fields["degree"].set("3")
    assert changed(app) and save_session(app) == tmp_path/"job-session.toml"  # replaced without questions
    assert not answers and "degree = 3" in (tmp_path/"job-session.toml").read_text()


def test_column_without_clipping_stays_without(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    app.combinations.specs = [{"name": "k", "expression": "AVE(b.mag, c.mag)", "statistics": {"sigma": None, "min_count": 2}},
                              {"name": "s", "expression": "AVE(b.mag, c.mag)", "statistics": {"sigma": 3.0, "space": "flux"}}]
    app.combinations.selection.set("a.mag < 20")
    data = saved(app, tmp_path/"work.toml")
    assert "sigma" not in data["combine"] and data["combine"]["selection"] == "a.mag < 20"
    columns = load_config(tmp_path/"work.toml").combine["columns"]
    assert [c["statistics"].get("sigma") for c in columns] == [None, 3.0]
    assert columns[0]["statistics"]["min_count"] == 2 and columns[1]["statistics"]["space"] == "flux"


def test_catalog_without_a_file_cannot_be_saved(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    app.comparisons[1].source = {}
    assert save_session(app, tmp_path/"work.toml") is None
    assert "two.csv was not read from a file" in app.status.get() and not (tmp_path/"work.toml").exists()
    assert changed(app) is None


def test_closing_asks_only_when_something_changed(window, tmp_path, monkeypatch):
    from tkinter import messagebox
    path, _ = make_job(tmp_path, names=("one",))
    app = window(path)
    asked, answer = [], [None]
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda title, message, **k: asked.append(title) or answer[0])
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: pytest.fail("the question of an empty session"))
    closed = []
    monkeypatch.setattr(app, "_close", lambda: closed.append(True))
    app.request_close()
    assert asked == ["Close CataPack"] and not closed  # Cancel
    saved(app, tmp_path/"work.toml")
    assert app.root.title().startswith("work.toml · CataPack")
    app.tabs.select(app.tabs.tabs()[1])
    app.request_close()
    assert len(asked) == 1 and closed == [True]
    app.fields["degree"].set("2")
    answer[0] = True
    app.request_close()
    assert len(asked) == 2 and len(closed) == 2 and "degree = 2" in (tmp_path/"work.toml").read_text()
    monkeypatch.undo()


def test_markers_and_roles_are_saved(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one",))
    frame = pd.read_csv(tmp_path/"data"/"one.csv")
    frame.loc[:9, "mag"] = 99.999
    frame.to_csv(tmp_path/"data"/"one.csv", index=False)
    app = window(path)
    one = app.comparisons[0]
    one.catalog = app.right = ColumnRoles("XY", "x", "y", "pixel", "mag", band="V").apply(one.catalog)
    saved(app, tmp_path/"work.toml")
    entries = load_config(tmp_path/"work.toml").catalogs
    assert entries[1].read["null_values"] == {"mag": [99.999]} and not entries[1].find_null_values
    assert entries[1].roles["band"] == "V" and not entries[1].roles.get("error")  # cleared, not proposed again
    assert session_files(app, tmp_path/"work.toml")[2] == []


# -- opening -----------------------------------------------------------------------------------------

def opened(window, path):
    app = window()
    press(app, open_session, app, path)
    assert app.last_error is None, app.last_error
    return app


def effective(config):
    """Everything of a job that decides its results."""
    from catapack.parameters import PARAMETERS
    catalogs = {c.alias: (c.name, c.path, c.reference, c.id_column, column_roles(c), sky_columns(c), c.read,
                          {p.key: config.value(p.key, c) for p in PARAMETERS}) for c in config.catalogs}
    return catalogs, config.steps, config.output


RICH = """
[run]
steps = ["align", "wcs", "match", "combine"]
[output]
directory = "out"
format = "csv"
[align]
tolerance = 0.1
degree = 2
max_trials = 1234
[match]
radius_arcsec = 0.123456789
policy = "greedy"
[wcs]
pixel_origin = 1
tolerance = 0.5
sip_degree = 3
[performance]
working_memory_mb = 512
[profile.deep]
read.null_values = { mag = [99.0] }
roles.error = "magerr"
roles.pos_err = { form = "circular", a = "magerr", unit = "arcsec" }
align.initial_tolerance = 0.4
match.policy = "probabilistic"
match.false_matches = 2.5
[combine]
sigma = 3
selection = "main.mag < 21"
uncertainties = { m = "magerr" }
[combine.outputs]
m = "AVE(first.mag, three.mag)"
"""


def test_open_then_save_gives_the_same_job(window, tmp_path):
    path, _ = make_job(tmp_path, body=RICH, extra="""
[[catalog]]
file = "ref.csv"
alias = "main"
[[catalog]]
file = "data/one.csv"
alias = "first"
name = "First epoch"
profile = "deep"
""")
    app = opened(window, path)
    assert app.root.title().startswith("job.toml · CataPack") and not changed(app)
    assert app.fields["degree"].get() == "2" and app.fields["radius"].get() == "0.123456789"
    assert [e.name for e in app.comparisons][:1] == ["First epoch"]
    assert "initial tolerance 0.4" in app.own_alignment.text.get() and "policy probabilistic" in app.own_match.text.get()
    before, data = effective(load_config(path)), saved(app, tmp_path/"copy.toml")
    after = effective(load_config(tmp_path/"copy.toml"))
    assert after[1:] == before[1:]
    for alias, found in before[0].items():
        for one, other in zip(found, after[0][alias]):
            if isinstance(one, dict):
                one, other = ({k: v for k, v in d.items() if not k.startswith("combine.")} for d in (one, other))
            assert one == other, alias
    assert data["wcs"]["sip_degree"] == 3 and data["performance"] == {"working_memory_mb": 512}
    assert data["align"]["max_trials"] == 1234
    combine = load_config(tmp_path/"copy.toml").combine
    assert combine["columns"][0]["expression"] == "AVE(first.mag, three.mag)"
    assert combine["columns"][0]["statistics"]["sigma"] == 3 and combine["selection"] == "main.mag < 21"
    # Opened again, it is the same session.
    again = opened(window, tmp_path/"copy.toml")
    text = (tmp_path/"copy.toml").read_bytes()
    saved(again, tmp_path/"copy.toml")
    assert (tmp_path/"copy.toml").read_bytes() == text


@pytest.mark.parametrize("auto", [False, True])
def test_opened_job_equals_catapack_run(window, tmp_path, auto):
    body = SETTINGS if not auto else SETTINGS.replace("tolerance = 0.1", "auto = true", 1)
    assert not auto or "auto = true" in body
    path, _ = make_job(tmp_path, body=body, extra="[[catalog]]\nfile = 'data/two.csv'\nalign.degree = 2\n"
                       "[combine]\nselection = 'ref.mag < 20'\n[combine.outputs]\nm = 'AVE(one.mag, two.mag, three.mag)'\n")
    app = opened(window, path)
    if auto:
        assert app.fields["tolerance"].get() == "0.2" and "press Auto-align all, then Match all" in app.status.get()
    press(app, app.align_all)
    assert app.last_error is None
    if auto:
        assert all("auto_align" in e.alignment.diagnostics for e in app.comparisons)
    press(app, app.match_all)
    press(app, app.combinations.run)
    assert app.last_error is None, app.last_error
    project = Project.from_config(path)
    assert project.run().ok
    same_as_job(app, project)
    table = pd.read_parquet(next((project.config.output["directory"]/"combination").glob("combined.*")))
    np.testing.assert_array_equal(table["m"], app.combinations.result.table["m"])


def test_expressions_keep_the_aliases_of_the_file(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"), extra="[combine.outputs]\nk = 'two.mag - ref.mag'\n")
    app = opened(window, path)
    assert list(app.combinations.session_aliases()) == ["ref", "one", "two"]
    (tmp_path/"more.csv").write_bytes((tmp_path/"data"/"one.csv").read_bytes())
    app.import_loaded([(str(tmp_path/"more.csv"), {}, app.comparisons[0].catalog)])
    assert list(app.combinations.session_aliases())[:3] == ["ref", "one", "two"]
    data = saved(app, tmp_path/"copy.toml")
    assert data["combine"]["columns"][0]["expression"] == "two.mag - ref.mag"


def test_pairs_and_view_come_back(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    app.workspace.controls = ControlPairs([(int(truth["one.csv"][row]), row) for row in range(5)])
    app.workspace.refine.set(False)
    press(app, app.workspace.fit_manual)
    app.select_comparison(1)
    drawn = [(int(truth["two.csv"][row]), row) for row in range(4)]
    app.workspace.controls = ControlPairs(list(drawn))
    app.tabs.select(app.tabs.tabs()[2])
    saved(app, tmp_path/"work.toml")
    again = opened(window, tmp_path/"work.toml")
    assert again.active == 1 and again.tabs.select() == again.tabs.tabs()[2]
    assert again.workspace.controls.pairs == drawn
    again.select_comparison(0)
    assert len(again.workspace.controls.pairs) == 5 and "work.pairs.csv" in again.own_alignment.text.get()
    press(again, again.align_all)
    np.testing.assert_array_equal(entry(again, "one.csv").alignment.model.coefficients,
                                  entry(app, "one.csv").alignment.model.coefficients)
    # A copy of the session does not share its file of pairs.
    (tmp_path/"copy.toml").write_bytes((tmp_path/"work.toml").read_bytes())
    pairs = (tmp_path/"work.pairs.csv").read_bytes()
    copy = opened(window, tmp_path/"copy.toml")
    copy.workspace.controls = ControlPairs(drawn[:3])
    assert saved(copy, tmp_path/"copy.toml")["view"]["pairs"] == "copy.pairs.csv"
    assert (tmp_path/"work.pairs.csv").read_bytes() == pairs


def test_failed_or_cancelled_opening_keeps_the_session(window, tmp_path, monkeypatch):
    from tkinter import messagebox
    path, _ = make_job(tmp_path/"good", names=("one",))
    bad, _ = make_job(tmp_path/"bad", names=("one", "two"))
    app = opened(window, path)
    shown = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, text, **k: shown.append(text))
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *a, **k: pytest.fail("nothing has changed"))

    def unchanged():
        return app.session.path == path and [e.name for e in app.comparisons] == ["one.csv"] and not changed(app)
    text = bad.read_text()
    bad.write_text(text.replace("[align]", "[aling]"))
    open_session(app, bad)
    assert not app.busy and "aling" in shown[0] and unchanged()
    bad.write_text(text)
    import catapack.gui_project as module
    from catapack.errors import CatalogError
    real = module.open_entry

    def broken(entry):
        if entry.name == "two.csv":
            raise CatalogError("two.csv: the file is damaged")
        return real(entry)
    monkeypatch.setattr(module, "open_entry", broken)
    press(app, open_session, app, bad)
    assert "two.csv: the file is damaged" in app.last_error and unchanged()
    monkeypatch.setattr(module, "open_entry", lambda entry: app.cancel_event.set() or real(entry))
    press(app, open_session, app, bad)
    assert app.status.get() == "Cancelled." and unchanged()
    # More than half of the memory: asked first.
    monkeypatch.setattr(module, "open_entry", real)
    monkeypatch.setattr(module, "available_memory_mb", lambda: .001)
    asked = []
    monkeypatch.setattr(messagebox, "askokcancel", lambda title, text, **k: asked.append(text) and False)
    open_session(app, bad)
    assert len(asked) == 1 and not app.busy and unchanged()


def test_recipe_of_the_file_stays_a_recipe(window, tmp_path):
    from catapack.combination import CombinationRecipe
    path, _ = make_job(tmp_path, names=("one",), extra="[combine]\nrecipe = 'colour.json'\n")
    CombinationRecipe([{"name": "d", "expression": "one.mag - ref.mag"}]).save(tmp_path/"colour.json")
    app = opened(window, path)
    assert app.combinations.specs[0]["name"] == "d"
    assert saved(app, tmp_path/"copy.toml")["combine"] == {"recipe": "colour.json"}
    app.combinations.selection.set("ref.mag < 20")
    data = saved(app, tmp_path/"copy.toml")["combine"]
    assert "recipe" not in data and data["columns"][0]["name"] == "d" and data["selection"] == "ref.mag < 20"


def test_gui_command_checks_the_file_first(tmp_path, monkeypatch, capsys):
    import catapack.gui
    path, _ = make_job(tmp_path, names=("one",))
    calls = []
    monkeypatch.setattr(catapack.gui, "main", lambda **options: calls.append(options))
    assert main(["gui", str(tmp_path/"missing.toml")]) == 2 and "missing.toml" in capsys.readouterr().err
    text = path.read_text()
    path.write_text(text.replace("[align]", "[aling]"))
    assert main(["gui", str(path)]) == 2 and "aling" in capsys.readouterr().err
    assert not calls
    path.write_text(text)
    assert main(["gui", str(path)]) == 0 and calls == [{"demo": False, "session": str(path)}]
    assert main(["gui"]) == 0 and calls[-1] == {"demo": False, "session": None}
    with pytest.raises(SystemExit):
        main(["gui", str(path), "--demo"])


# -- what the file must not get wrong ----------------------------------------------------------------

def same_as_run(app, path):
    """The file gives the results of the window, for every catalog and step."""
    project, _ = job_of(path)
    for job in project.config.comparisons:
        found, aligned = entry(app, job.name), project.outcomes.get("align", {}).get(job.alias)
        if aligned is not None and aligned.status == "done" and found.alignment is not None:
            model = PlateTransform.load(aligned.path/"model.json")
            np.testing.assert_array_equal(model.coefficients, found.alignment.model.coefficients)
        matched = project.outcomes["match"][job.alias]
        assert (matched.status == "done") == (found.result is not None), (job.name, matched.message)
        if found.result is not None:
            assert sorted(map(tuple, pairs_of(found.result))) == sorted(
                map(tuple, project.results.links("match", job.alias).tolist())), job.name
    return project


def controls_of(truth, name, rows):
    return ControlPairs([(int(truth[name][row]), row) for row in rows])


def sky_copy(path, truth, names):
    """Give these comparisons the RA/Dec of the reference as well."""
    reference = pd.read_csv(path.parent/"ref.csv")
    for name in names:
        file = path.parent/"data"/name
        pd.read_csv(file).assign(ra=reference["ra"].to_numpy()[truth[name]], dec=reference["dec"].to_numpy()[truth[name]]
                                 ).to_csv(file, index=False)


def test_two_catalogs_of_one_file_are_not_saved(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one",))
    app = opened(window, path)
    app.import_loaded([(str(tmp_path/"data"/"one.csv"), {}, app.comparisons[0].catalog)])
    assert save_session(app, tmp_path/"work.toml") is None and not (tmp_path/"work.toml").exists()
    assert "same file" in app.status.get() and "one.csv (2)" in app.status.get()


@pytest.mark.parametrize("where", ["general", "catalog"])
def test_matching_uses_the_unit_of_the_alignment(window, tmp_path, where):
    general = "[align]\ntolerance = 0.00003\ntangent_plane = false\n[match]\nradius_arcsec = 0.2\n"
    path, _ = make_job(tmp_path, names=("one", "two"), body=general if where == "general" else SETTINGS, extra="" if
                       where == "general" else "[[catalog]]\nfile = 'data/one.csv'\nalign.tangent_plane = false\n"
                       "align.tolerance = 0.00003\n")
    app = opened(window, path)
    press(app, app.align_all)
    assert app.last_error is None and app.comparisons[0].alignment.model.unit == "deg"
    press(app, app.match_all)
    assert app.last_error is None, app.last_error
    for found in app.comparisons:
        assert len(found.result.matches) > 240, found.name
    saved(app, tmp_path/"work.toml")
    same_as_run(app, tmp_path/"work.toml")
    # The plane is that of the fit, whatever the settings say now.
    app.tan.set(True)
    press(app, app.match_all)
    assert len(app.comparisons[0].result.matches) > 240


@pytest.mark.parametrize("single", [False, True])
def test_failed_auto_align_is_saved_as_auto(window, tmp_path, single):
    path, _ = make_job(tmp_path, names=("few", "one"))
    file = tmp_path/"data"/"few.csv"
    pd.read_csv(file).iloc[:30].to_csv(file, index=False)
    app = opened(window, path)
    if single:
        app.select_comparison([e.name for e in app.comparisons].index("few.csv"))
        press(app, app.align_catalogs, auto=True)
        app.select_comparison([e.name for e in app.comparisons].index("one.csv"))
        press(app, app.align_catalogs, auto=True)
    else:
        press(app, app.align_all, auto=True)
    press(app, app.match_all)
    assert entry(app, "few.csv").align_error and entry(app, "few.csv").result is None
    saved(app, tmp_path/"work.toml")
    project = same_as_run(app, tmp_path/"work.toml")
    assert project.outcomes["align"]["few"].status == "failed"


def test_manual_fit_is_saved_with_its_plane(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one",), body="[align]\ntolerance = 0.1\ntangent_plane = false\n[match]\n"
                           "radius_arcsec = 0.2\n")
    app = opened(window, path)
    app.workspace.controls = controls_of(truth, "one.csv", range(5))
    app.workspace.refine.set(False)
    press(app, app.workspace.fit_manual)
    press(app, app.match)
    assert app.last_error is None and app.alignment.model.unit == "arcsec"
    saved(app, tmp_path/"work.toml")
    same_as_run(app, tmp_path/"work.toml")


def test_pairs_drawn_after_the_fit_are_kept(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one",))
    app = opened(window, path)
    app.workspace.controls = controls_of(truth, "one.csv", range(5))
    app.workspace.refine.set(False)
    press(app, app.workspace.fit_manual)
    press(app, app.match_all)
    saved(app, tmp_path/"work.toml")
    more = controls_of(truth, "one.csv", range(9))
    app.workspace.controls = ControlPairs(list(more.pairs))
    assert changed(app)
    saved(app, tmp_path/"work.toml")
    assert not changed(app)
    same_as_run(app, tmp_path/"work.toml")  # the results are still those of the five pairs
    again = opened(window, tmp_path/"work.toml")
    assert again.workspace.controls.pairs == more.pairs and not changed(again)
    # Fitted again with all of them: Align all repeats that fit, not the one of the file.
    again.workspace.degree.set("2")
    again.workspace.refine.set(False)
    press(again, again.workspace.fit_manual)
    nine = again.alignment.model.coefficients
    press(again, again.align_all)
    np.testing.assert_array_equal(again.alignment.model.coefficients, nine)
    press(again, again.match_all)
    saved(again, tmp_path/"work.toml")
    same_as_run(again, tmp_path/"work.toml")


def test_opening_asks_when_the_session_cannot_be_saved(window, tmp_path, monkeypatch):
    from tkinter import messagebox
    path, _ = make_job(tmp_path, names=("one",))
    app = opened(window, path)
    app.fields["degree"].set("")
    asked, answer = [], [False]
    monkeypatch.setattr(messagebox, "askokcancel", lambda title, text, **k: asked.append(text) or answer[0])
    press(app, open_session, app, path)
    assert len(asked) == 1 and "Degree" in asked[0] and app.fields["degree"].get() == ""
    answer[0] = True
    press(app, open_session, app, path)
    assert app.fields["degree"].get() == "1"


def test_failed_manual_fit_leaves_the_catalog_out(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one", "two"))
    sky_copy(path, truth, ["one.csv"])
    app = opened(window, path)
    app.select_comparison([e.name for e in app.comparisons].index("one.csv"))
    app.workspace.controls = controls_of(truth, "one.csv", range(2))
    press(app, app.workspace.fit_manual)
    one = entry(app, "one.csv")
    assert one.align_error and one.status() == "failed"
    press(app, app.match_all)
    assert one.result is None and "one.csv: alignment failed" in app.status.get()
    saved(app, tmp_path/"work.toml")
    project, _ = job_of(tmp_path/"work.toml")
    assert project.outcomes["align"]["one"].status == "failed" and project.outcomes["match"]["one"].status == "excluded"


def test_matching_on_the_sky_is_saved_as_such(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one",))
    sky_copy(path, truth, ["one.csv"])
    path.write_text(path.read_text().replace("files =", "roles.spatial = 'xy'\nfiles ="))
    app = opened(window, path)
    press(app, app.match_all)
    assert app.comparisons[0].alignment is None and app.comparisons[0].result is not None
    data = saved(app, tmp_path/"work.toml")
    assert data["run"]["steps"] == ["align", "match"] and data["match"]["coordinates"] == "sky"
    project = same_as_run(app, tmp_path/"work.toml")
    assert project.outcomes["match"]["one"].metrics["coordinates"] == "sky"


def test_columns_of_extra_catalogs_are_left_out(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    app = opened(window, path)
    page = app.combinations
    page.extra_catalogs["gaia"] = app.comparisons[0].catalog
    page.specs = [{"name": "k", "expression": "one.mag - ref.mag"}, {"name": "g", "expression": "AVE(gaia.mag, one.mag)"}]
    page.selection.set("gaia.mag < 20")
    data = saved(app, tmp_path/"work.toml")
    assert [c["name"] for c in data["combine"]["columns"]] == ["k"] and "selection" not in data["combine"]
    assert "gaia" in app.status.get() and "column g" in app.status.get() and "object filter" in app.status.get()
    summary = job_of(tmp_path/"work.toml")[1]
    assert summary.ok, str(summary)


def test_new_settings_are_saved_after_a_new_alignment(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one",))
    app = opened(window, path)
    press(app, app.align_all)
    press(app, app.match_all)
    for align in (app.align_all, app.align_catalogs):
        press(app, align)
        assert app.comparisons[0].result is None
        app.fields["radius"].set("0.5")
        app.fields["policy"].set("greedy")
        data = saved(app, tmp_path/"work.toml")
        assert data["match"] == {"radius_arcsec": .5, "policy": "greedy"} and "match" not in data["catalog"][1]
        app.fields["radius"].set("0.2")
        app.fields["policy"].set("unique")
        press(app, app.match_all)
