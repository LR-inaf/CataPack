"""The desktop client runs its steps with the engine of catapack run: same results, same exclusions."""
import time

import numpy as np
import pandas as pd
import pytest
from test_project import make_job

from catapack import ConfigError, PlateTransform
from catapack.config import load_config
from catapack.gui import CataPackApp
from catapack.gui_project import (
    session_config,
)
from catapack.gui_roles import ColumnRoles
from catapack.loading import open_entry
from catapack.project import Project


def wait(app, limit=90):
    until = time.monotonic()+limit
    while app.busy and time.monotonic() < until:
        app.root.update()
        time.sleep(.01)
    assert not app.busy


def press(app, action, *args, **options):
    action(*args, **options)
    wait(app)


@pytest.fixture
def window(tk_root, tmp_path):
    import tkinter as tk
    apps = []

    def new(path=None):
        root = tk.Toplevel(tk_root)
        root.withdraw()
        app = CataPackApp(root, settings_path=tmp_path/"ui.json")
        apps.append(app)
        if path is not None:
            config = load_config(path)
            entries = [config.reference, *config.comparisons]
            app._accept_catalogs([open_entry(e).read() for e in entries], names=[e.name for e in entries],
                                 sources=[{"path": str(e.path), "options": {}} for e in entries])
            app.fields["tolerance"].set("0.1")
            app.fields["radius"].set("0.2")
        return app
    yield new
    for app in apps:
        app._close()


def entry(app, name):
    return next(e for e in app.comparisons if e.name == name)


def pairs_of(result):
    return result.matches[["left_index", "right_index"]].to_numpy().tolist()


def same_as_job(app, project):
    for outcome in project.outcomes["align"].values():
        saved = PlateTransform.load(outcome.path/"model.json")
        found = entry(app, outcome.name)
        np.testing.assert_array_equal(saved.coefficients, found.alignment.model.coefficients)
        assert sorted(map(tuple, pairs_of(found.result))) == sorted(
            map(tuple, project.results.links("match", outcome.alias).tolist()))


@pytest.mark.parametrize("auto", [False, True])
def test_all_buttons_equal_the_job(window, tmp_path, auto):
    path, _ = make_job(tmp_path)
    app = window(path)
    press(app, app.align_all, auto=auto)
    assert app.last_error is None and "3/3 catalogs completed" in app.status.get()
    assert "3 of 3 aligned in" in app.align_info.get() and "median (min; max): pairs " in app.align_info.get()
    press(app, app.match_all)
    assert "3 of 3 matched in" in app.match_info.get()
    project = Project.from_config(path, overrides={"align.auto": auto})
    project.align_all()
    project.match_all()
    same_as_job(app, project)
    # One catalog at a time gives the same again.
    before = entry(app, "two.csv").alignment.model.coefficients
    app.select_comparison([e.name for e in app.comparisons].index("two.csv"))
    app.fields["tolerance"].set("0.1")
    app.fields["initial_tolerance"].set("")
    app.reset_alignment_fields()
    app.fields["tolerance"].set("0.1")
    press(app, app.align_catalogs, auto=auto)
    np.testing.assert_array_equal(app.alignment.model.coefficients, before)
    press(app, app.match)
    same_as_job(app, project)


def test_failed_alignment_is_left_out_of_match_all(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "noise"), noise=("noise",))
    app = window(path)
    press(app, app.align_all)
    noise = entry(app, "noise.csv")
    assert noise.alignment is None and noise.align_error and noise.status() == "failed"
    assert "noise.csv" in app.align_info.get()
    press(app, app.match_all)
    assert entry(app, "one.csv").result is not None and noise.result is None
    assert noise.status() == "failed" and "alignment failed" in noise.error
    assert "1/2" in app.status.get() and "noise.csv: alignment failed" in app.status.get()


def test_failed_alignment_stops_find_matches_and_combination(window, tmp_path):
    path, truth = make_job(tmp_path, names=("one", "noise"), noise=("noise",))
    for name, order in truth.items():  # the same IDs in every catalog
        pd.read_csv(tmp_path/"data"/name).assign(star=[f"r{i}" for i in order]).to_csv(tmp_path/"data"/name, index=False)
    path.write_text(path.read_text().replace("reference = true", "reference = true\nid = 'name'")
                    .replace("files = ", "id = 'star'\nfiles = "))
    app = window(path)
    press(app, app.align_all)
    noise = entry(app, "noise.csv")
    app.select_comparison(app.comparisons.index(noise))
    for mode in ("Auto", "Native plane"):
        app.match_mode.set(mode)
        app.match()
        assert not app.busy and "noise.csv is left out: its alignment failed" in app.status.get()
    combination = app.combinations
    combination.use_current()
    combination.link_mode.set("Explicit IDs")
    combination.specs = [{"name": "m", "expression": "a.mag"}]
    press(app, combination.run)
    assert app.last_error is None and "Left out (alignment failed): noise.csv" in combination.info.get()
    assert not [c for c in combination.result.table if c.startswith("b.")]  # noise is b, one is c
    # A single alignment that fails leaves the catalog out as well; a good one brings it back.
    app.match_mode.set("Auto")
    press(app, app.align_catalogs)
    assert noise.align_error and "Failed" in app.align_info.get()
    noise.catalog = app.right = entry(app, "one.csv").catalog
    press(app, app.align_catalogs)
    assert noise.align_error is None and noise.error is None
    press(app, app.match)
    assert app.last_error is None and noise.result is not None


def test_a_failed_attempt_keeps_the_previous_alignment(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    press(app, app.align_all)
    app.fields["tolerance"].set("0.0000001")
    press(app, app.align_catalogs)
    active = app.comparisons[app.active]
    assert app.last_error and active.alignment is not None and active.align_error is None
    assert "Previous alignment remains available" in app.align_info.get()


def with_sky(folder, name, n=250):
    """Give a comparison its own RA/Dec."""
    reference, frame = pd.read_csv(folder/"ref.csv"), pd.read_csv(folder/"data"/name)
    order = np.argsort(np.argsort(frame["mag"]))
    places = reference.sort_values("mag").iloc[order]
    frame.assign(ra=places["ra"].to_numpy(), dec=places["dec"].to_numpy()).to_csv(folder/"data"/name, index=False)


def test_never_aligned_catalog_is_matched_on_the_sky(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two", "plain"))
    with_sky(tmp_path, "two.csv")
    app = window(path)
    press(app, app.align_catalogs)
    assert app.comparisons[app.active].name == "one.csv"
    press(app, app.match_all)
    assert entry(app, "one.csv").result.config["context"]["frame"] == "aligned"
    assert app._match_frame_of(entry(app, "two.csv").result)[0] == "Original sky"
    assert len(entry(app, "two.csv").result.matches) > 240
    plain = entry(app, "plain.csv")
    assert plain.result is None and "needs RA/Dec" in plain.error and "roles." not in plain.error
    app.match_mode.set("Aligned plane")
    press(app, app.match_all)
    assert "not aligned yet" in entry(app, "two.csv").error


def test_catalog_without_roles_does_not_stop_the_others(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    two = entry(app, "two.csv")
    two.catalog = ColumnRoles("None").apply(two.catalog)
    press(app, app.align_all)
    assert entry(app, "one.csv").alignment is not None
    assert "Column roles" in two.error and "roles." not in two.error
    assert "1/2" in app.status.get()


def test_own_values_win_and_are_shown(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    app = window(path)
    two = entry(app, "two.csv")
    two.source["settings"] = {"align.degree": 2, "match.radius_arcsec": .01}
    assert not app.own_alignment.frame.winfo_manager()
    press(app, app.align_all)
    assert [e.alignment.model.degree for e in app.comparisons] == [1, 2]
    app.select_comparison(1)
    assert app.own_alignment.frame.winfo_manager() and "degree 2" in app.own_alignment.text.get()
    assert "radius" not in app.own_alignment.text.get() and "radius [arcsec] 0.01" in app.own_match.text.get()
    press(app, app.align_catalogs)
    assert app.alignment.model.degree == 2 and two.used["align.degree"] == 2
    press(app, app.match_all)
    assert len(two.result.matches) < len(entry(app, "one.csv").result.matches)
    app.own_alignment.drop()
    assert not app.own_alignment.frame.winfo_manager() and two.source["settings"] == {"match.radius_arcsec": .01}
    press(app, app.align_all)
    assert [e.alignment.model.degree for e in app.comparisons] == [1, 1]


def test_rows_without_position_are_reported(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one", "two"))
    frame = pd.read_csv(tmp_path/"data"/"one.csv")
    frame.loc[:2, "x"] = np.nan
    frame.to_csv(tmp_path/"data"/"one.csv", index=False)
    app = window(path)
    text = "one.csv: 3 rows have no position"
    for action, info in ((app.align_catalogs, app.align_info), (app.match, app.match_info),
                         (app.align_all, app.align_info), (app.match_all, app.match_info)):
        press(app, action)
        assert app.last_error is None and text in info.get()


def test_progress_names_the_catalog(window, tmp_path):
    path, _ = make_job(tmp_path)
    app = window(path)
    seen = []
    app.status.trace_add("write", lambda *_: seen.append(app.status.get()))
    press(app, app.align_all)
    assert any(text.startswith("Align all: ") and " of 3 · " in text and text.endswith(".csv: done") for text in seen)


def test_cancel_keeps_finished_catalogs(window, tmp_path, monkeypatch):
    path, _ = make_job(tmp_path)
    app = window(path)
    press(app, app.align_all)
    before = [e.alignment for e in app.comparisons]
    from catapack import project
    original = project.align_pair

    def then_cancel(*args, **options):
        found = original(*args, **options)
        app.cancel_event.set()
        return found
    monkeypatch.setattr(project, "align_pair", then_cancel)
    press(app, app.align_all)
    assert app.comparisons[0].alignment is not before[0]
    assert [e.alignment for e in app.comparisons[1:]] == before[1:]
    assert all(e.align_error is None for e in app.comparisons) and "2 cancelled" in app.status.get()


def test_wrong_field_is_named(window, tmp_path):
    path, _ = make_job(tmp_path, names=("one",))
    app = window(path)
    app.fields["degree"].set("two")
    with pytest.raises(ConfigError, match="Degree"):
        session_config(app)
    app.align_all()
    assert not app.busy and app.status.get().startswith("Degree:")
