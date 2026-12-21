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
    # Band averages: one column per declared band, over every matched catalog carrying it.
    combination.specs = []
    combination.detail_columns.set(True)
    combination.add_band_averages()
    assert [s["expression"] for s in combination.specs] == ["WAVE(@V)", "WAVE(@I)"]
    combination.run(); wait(app)
    table = combination.result.table
    assert {"V", "V_ERR", "I", "I_ERR"} <= set(table)
    np.testing.assert_allclose(table["V.__stat1_n_used"], 3)
    np.testing.assert_allclose(table["V"], catalogs[0].table.mag+.03, atol=1e-9)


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


def test_import_window_applies_roles_to_every_file_and_reports_exceptions(tk_root, tmp_path):
    import tkinter as tk
    from catapack.gui import CataPackApp
    rng = np.random.default_rng(8)
    files = []
    for name, columns in (("ref.csv", ("x", "y", "mag")), ("c1.csv", ("x", "y", "mag")), ("odd.csv", ("u", "v", "mag"))):
        data = {c: rng.uniform(1, 10, 40) for c in columns}
        data["mag"][:10] = 0.  # repeated missing-value marker
        pd.DataFrame(data).to_csv(tmp_path/name, index=False); files.append(tmp_path/name)
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"ui.json")
    try:
        dialog = app.open_import(files[:1]); app.root.update()
        dialog.run(); assert "at least two" in dialog.status.get()
        dialog.add_paths(files[1:]); app.root.update()
        # Roles are per file: each file shows the roles detected from its own columns.
        assert dialog.roles_title.get().endswith("odd.csv") and dialog.values["spatial"].get() == "None"
        dialog.tree.selection_set("0"); app.root.update()
        assert dialog.values["spatial"].get() == "XY" and dialog.values["magnitude"].get() == "mag"
        dialog.values["band"].set("G")
        dialog.tree.selection_set("1"); app.root.update()
        assert dialog.values["band"].get() == "" and dialog.values["x"].get() == "x"  # not carried over
        dialog.copy_previous()
        assert dialog.values["band"].get() == "G"
        dialog.values["band"].set("V")
        dialog.tree.selection_set("0"); app.root.update()
        assert dialog.values["band"].get() == "G"  # each file keeps its own edits
        dialog.tree.selection_set("1"); app.root.update()
        dialog.apply_to_all()
        dialog.run(); wait(app)
        assert app.last_error is None and app.reference_name == "ref.csv"
        assert [e.name for e in app.comparisons] == ["c1.csv", "odd.csv"]
        roles = {e.name: ColumnRoles.from_catalog(e.catalog) for e in app.comparisons}
        # The repeated 0 marker is missing (0.15.1), so nothing is left to ignore in sampling.
        assert roles["c1.csv"].band == "V" and roles["c1.csv"].priority_exclude == ""
        assert all(e.catalog.table["mag"].isna().sum() == 10 for e in app.comparisons)
        assert roles["odd.csv"].band == "" and "odd.csv" in app.status.get()
        assert ColumnRoles.from_catalog(app.left).x == "x" and ColumnRoles.from_catalog(app.left).band == "V"
        # A second import adds comparisons and can start from a loaded catalog's roles.
        more = tmp_path/"c2.csv"; pd.read_csv(files[1]).to_csv(more, index=False)
        dialog = app.open_import([more]); app.root.update()
        dialog.source.set("c1.csv"); dialog._fill_roles()
        assert dialog.values["band"].get() == "V"
        dialog.run(); wait(app)
        assert [e.name for e in app.comparisons][-1] == "c2.csv"
        assert ColumnRoles.from_catalog(app.comparisons[-1].catalog).band == "V"
    finally:
        app._close()


def test_make_reference_swaps_and_clears_relative_results(session, monkeypatch):
    app, catalogs = session
    app.align_catalogs(); wait(app)
    assert app.alignment is not None
    from tkinter import messagebox
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: True)
    app.make_reference(1)
    assert app.reference_name == "f2" and app.left is catalogs[2]
    assert [e.name for e in app.comparisons] == ["f1", "ref", "f3", "noise"]
    assert app.right is catalogs[0] and app.active == 1
    assert all(e.alignment is None and e.result is None for e in app.comparisons) and app.alignment is None
    menu_rows = app.catalog_list.tree.get_children()
    assert menu_rows[0] == "ref" and app.catalog_list.tree.item("c1", "text").endswith("ref")


def test_reset_fields_restore_defaults_and_keep_results(session):
    app, _ = session
    app.align_catalogs(); wait(app)
    alignment = app.alignment
    for key, value in (("tolerance", "5"), ("degree", "3"), ("sample", "20"), ("strategy", "local"), ("rejection", "ransac")):
        app.fields[key].set(value)
    app.reset_alignment_fields()
    assert [app.fields[k].get() for k in ("tolerance", "degree", "sample", "strategy", "rejection")] == ["0.2", "1", "80", "triangles", "clip"]
    assert app.alignment is alignment
    app.match_mode.set("Native plane"); app.refresh_match_frame()
    app.fields["radius"].set("7"); app.fields["policy"].set("all")
    app.reset_matching_fields()
    assert app.match_mode.get() == "Auto" and app.fields["policy"].get() == "unique"
    assert app.match_unit.get() == "pixel" and app.fields["radius"].get() == "1.0"  # Auto → aligned pixel plane
    assert app.match_radii == {"arcsec": "0.3", "pixel": "1.0"} and app.alignment is alignment


def test_auto_align_writes_and_restores_per_catalog_settings(session):
    app, _ = session
    app.fields["tolerance"].set("5")
    app.align_catalogs(auto=True); wait(app, 120)
    assert app.last_error is None and app.alignment.diagnostics["auto_align"]["settings"]["degree"] == 1
    chosen = float(app.fields["tolerance"].get())
    assert chosen < 1 and float(app.fields["initial_tolerance"].get()) == 5
    assert app.align_info.get().startswith("Auto-align: degree 1")
    app.reset_alignment_fields()
    assert app.fields["initial_tolerance"].get() == "" and app.fields["auto_max_degree"].get() == "7"
    app.fields["tolerance"].set("5")
    app.align_all(auto=True); wait(app, 240)
    done = [e for e in app.comparisons if e.alignment is not None]
    assert [e.name for e in done] == ["f1", "f2", "f3"] and app.comparisons[3].error
    assert all("auto_align" in e.alignment.diagnostics for e in done)
    app.fields["tolerance"].set("9"); app.select_comparison(1)
    assert float(app.fields["tolerance"].get()) == pytest.approx(app.comparisons[1].alignment.diagnostics["auto_align"]["settings"]["tolerance"], rel=1e-3)
    assert "Auto-align settings" in app.align_info.get()


def test_role_suggestions_are_generic():
    from catapack.gui_roles import suggest_roles
    cases = {("RAJ2000", "DEJ2000", "Vmag", "e_Vmag", "Bmag"): ("", "", "RAJ2000", "DEJ2000", "Vmag", "e_Vmag"),
             ("X_IMAGE", "Y_IMAGE", "MAG_AUTO", "MAGERR_AUTO", "FLAGS"): ("X_IMAGE", "Y_IMAGE", "", "", "MAG_AUTO", "MAGERR_AUTO"),
             ("ra(1)", "dec(2)", "x(3)", "y(4)", "m6061c(6)"): ("x(3)", "y(4)", "ra(1)", "dec(2)", "", ""),
             ("ID", "RA [deg]", "Dec [deg]", "F606W_mag", "F606W_err"): ("", "", "RA [deg]", "Dec [deg]", "F606W_mag", "F606W_err"),
             ("source_id", "ra", "dec", "phot_g_mean_mag", "phot_g_mean_mag_error"): ("", "", "ra", "dec", "phot_g_mean_mag", "phot_g_mean_mag_error"),
             ("xcentroid", "ycentroid", "mag_flag", "magnitude", "sigma_mag"): ("xcentroid", "ycentroid", "", "", "magnitude", "sigma_mag"),
             ("image", "x", "y", "xerr", "yerr"): ("x", "y", "", "", "", ""),
             # Band names without a "mag" word.
             ("n", "RA", "Dec", "g", "r"): ("", "", "RA", "Dec", "g", ""),
             ("n", "RA", "Dec", "g_psf", "eg_psf", "gK", "r_psf", "er_psf"): ("", "", "RA", "Dec", "g_psf", "eg_psf"),
             ("id", "x", "y", "V", "e_V", "I", "e_I"): ("x", "y", "", "", "V", "e_V"),
             ("ra", "dec", "F606W", "F606W_err", "F814W"): ("", "", "ra", "dec", "F606W", "F606W_err"),
             ("x", "y", "Ks", "sigKs"): ("x", "y", "", "", "Ks", "sigKs"),
             ("x", "y", "radius", "rank"): ("x", "y", "", "", "", ""),
             # IRAF/DAOPHOT text output (names from "#N" lines).
             ("ID", "XCENTER", "YCENTER", "MAG", "MERR"): ("XCENTER", "YCENTER", "", "", "MAG", "MERR"),
             ("ID", "XCENTRE", "YCENTRE", "MSKY", "MAG", "MERR", "PIER"): ("XCENTRE", "YCENTRE", "", "", "MAG", "MERR")}
    for columns, expected in cases.items():
        guess = suggest_roles(columns)
        assert tuple(guess[k] for k in ("x", "y", "ra", "dec", "magnitude", "error")) == expected, columns
