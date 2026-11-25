"""Multi-catalog GUI session: one reference, N comparisons, star topology."""
import time

import numpy as np
import pandas as pd
import pytest

from catapack import Catalog
from catapack.gui_roles import ColumnRoles


def wait(app, limit=60):
    until = time.monotonic()+limit
    while app.busy and time.monotonic() < until:
        app.root.update(); time.sleep(.01)
    assert not app.busy


def make(xy, mag, *, band="", prefix="s", error=True):
    frame = pd.DataFrame({"id": [f"{prefix}{i}" for i in range(len(xy))], "x": xy[:, 0], "y": xy[:, 1],
                          "mag": mag, "err": np.full(len(xy), .02)})
    cat = Catalog.from_dataframe(frame, id_column="id")
    roles = ColumnRoles("XY", "x", "y", "pixel", "mag", "err" if error else "", "mag", "", band)
    return roles.apply(cat)


@pytest.fixture
def session(tk_root, tmp_path):
    import tkinter as tk
    from catapack.gui import CataPackApp
    rng = np.random.default_rng(7)
    xy = rng.uniform(0, 1000, (80, 2)); mag = rng.uniform(14, 20, 80)
    catalogs = [make(xy, mag, band="V")]
    for k, (angle, scale, shift) in enumerate(((10, 1.1, (30, -20)), (-25, .9, (-50, 40)), (5, 1.3, (10, 10)))):
        t = np.deg2rad(angle); rotation = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
        moved = (xy-500) @ rotation.T * scale + shift + rng.normal(0, .01, xy.shape)
        catalogs.append(make(moved, mag+.03*(k+1), band="V" if k < 2 else "I", prefix=f"c{k}_"))
    catalogs.append(make(rng.uniform(0, 1000, (80, 2)), mag, band="V", prefix="bad"))  # unrelated field
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"ui.json")
    app._accept_catalogs(catalogs, names=["ref", "f1", "f2", "f3", "noise"])
    app.fields["tolerance"].set("1")
    yield app, catalogs
    app._close()


def test_session_lists_catalogs_and_switching_keeps_each_state(session):
    app, catalogs = session
    assert [e.name for e in app.comparisons] == ["f1", "f2", "f3", "noise"]
    assert app.left is catalogs[0] and app.right is catalogs[1]
    assert app.catalog_list.tree.get_children() == ("ref", "c0", "c1", "c2", "c3")
    app.align_catalogs(); wait(app)
    assert app.last_error is None and len(app.alignment.pairs) >= 78  # robust clipping may drop one
    app.workspace.controls.add(0, 0)
    first = app.alignment
    app.select_comparison(2)
    assert app.right is catalogs[3] and app.alignment is None and app.result is None
    assert app.workspace.controls.pairs == []
    app.select_comparison(0)
    assert app.alignment is first and app.workspace.controls.pairs == [(0, 0)]
    assert app.catalog_list.tree.item("c0", "values")[0].startswith("A")


def test_align_all_continues_after_failures_then_match_combine_and_photometry(session):
    app, catalogs = session
    app.align_all(); wait(app, 120)
    status = {e.name: (e.alignment is not None, e.error) for e in app.comparisons}
    assert all(status[name][0] for name in ("f1", "f2", "f3"))
    assert status["noise"][0] is False and status["noise"][1]
    assert "3/4" in app.status.get() and "noise" in app.status.get()
    assert "failed" in app.catalog_list.tree.item("c3", "values")[0]
    app.match_all(); wait(app, 120)
    assert all(len(e.result.matches) == 80 for e in app.comparisons[:3])
    assert app.result is app.comparisons[app.active].result
    # Combination links every matched comparison to the reference automatically.
    combination = app.combinations
    combination.use_current()
    assert set(combination.session_aliases()) == {"a", "b", "c", "d", "e"}
    combination.specs = [{"name": "mean_v", "expression": "AVE(a.mag, b.mag, c.mag)"}]
    combination.run(); wait(app)
    assert app.last_error is None and len(combination.result.table) == 80
    assert "noise" in combination.info.get()  # skipped: no matching result
    # Photometry averages per declared band across all matched catalogs.
    app.combine_by_band(); wait(app)
    table = app.photometry.table
    assert {"V.mag", "I.mag"} <= set(table) and app.photometry.config["bands"]["V"]["catalogs"] == ["ref", "f1", "f2"]
    np.testing.assert_allclose(table["V.n_used"], 3)
    np.testing.assert_allclose(table["V.mag"], catalogs[0].table.mag+.03, atol=1e-9)


def test_roles_copy_to_compatible_catalogs_and_add_more(session, tmp_path):
    app, catalogs = session
    odd = Catalog.from_dataframe(pd.DataFrame({"u": [1., 2.], "v": [3., 4.]}))
    path = tmp_path/"more.csv"; catalogs[1].table.to_csv(path, index=False)
    app.add_catalogs([str(path)]); wait(app)
    assert app.comparisons[-1].name == "more.csv"
    added = app.comparisons[-1].catalog
    assert added.id_column == "id" and ColumnRoles.from_catalog(added).error == "err"  # copied, not guessed
    app.comparisons.append(type(app.comparisons[0])("odd", odd))
    editor = app.column_editor; editor.refresh()
    editor.fields["right"]["band"].set("R")
    editor.apply(copy_to_all=True); wait(app)
    bands = {e.name: ColumnRoles.from_catalog(e.catalog).band for e in app.comparisons}
    assert bands["f1"] == bands["f2"] == bands["more.csv"] == "R"
    assert bands["odd"] == "" and "odd" in app.status.get()


def test_fields_can_overlay_every_comparison(session):
    app, _ = session
    app.align_all(); wait(app, 120)
    workspace = app.workspace
    workspace.display_mode.set("Columns"); workspace.show_all.set(True); workspace.render()
    names = [name for name, _ in workspace.other_points]
    assert names[:2] == ["f2", "f3"]
    assert len(workspace.other_handles) == len(names)
    workspace.show_all.set(False); workspace.render()
    assert workspace.other_points == []


def test_load_uses_more_comparisons_when_comparison_field_is_empty(tk_root, tmp_path):
    """Regression: an empty Comparison field became the working directory ("does not exist")."""
    import tkinter as tk
    from catapack.gui import CataPackApp
    rng = np.random.default_rng(3)
    paths = []
    for name in ("ref.csv", "one.csv", "two.csv"):
        pd.DataFrame({"x": rng.uniform(0, 10, 5), "y": rng.uniform(0, 10, 5)}).to_csv(tmp_path/name, index=False)
        paths.append(str(tmp_path/name))
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"ui.json")
    try:
        app.load_catalogs()
        assert not app.busy and "reference catalog" in app.status.get()
        app.fields["left_path"].set(paths[0]); app.load_catalogs()
        assert not app.busy and "at least one comparison" in app.status.get()
        app.pending_comparisons = [paths[1], str(tmp_path/"missing.csv")]; app.load_catalogs()
        assert not app.busy and "missing.csv" in app.status.get()
        app.pending_comparisons = paths[1:]; app.load_catalogs(); wait(app)
        assert app.last_error is None
        assert [e.name for e in app.comparisons] == ["one.csv", "two.csv"] and app.reference_name == "ref.csv"
    finally:
        app._close()


def test_tooltips_stay_on_the_monitor_under_the_pointer(tk_root, monkeypatch):
    """Regression: popups were clamped to the primary screen from secondary monitors."""
    import tkinter as tk
    from catapack import gui_scaling
    popup = tk.Toplevel(tk_root); popup.withdraw()
    tk.Label(popup, text="x"*80).pack(); popup.update_idletasks()
    width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
    # Portrait monitor left of the primary, 4K monitor above-right of it.
    for area, pointer in (((-1200, -833, 0, 1047), (-300, 1000)), ((1920, -1080, 5760, 1040), (5700, -1000))):
        monkeypatch.setattr(gui_scaling, "screen_area_at", lambda widget, x, y, area=area: area)
        x, y = gui_scaling.place_popup(popup, popup, *pointer)
        left, top, right, bottom = area
        assert left <= x and x+width <= right and top <= y and y+height <= bottom
    popup.destroy()
