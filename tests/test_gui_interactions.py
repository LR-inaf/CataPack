"""Mouse gestures exercise actual Matplotlib callbacks, not toolbar modes."""
import json
import time

import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from matplotlib.backend_bases import MouseEvent, KeyEvent

from catapack import Catalog, SkyColumns, crossmatch, ControlPairs


@pytest.fixture
def app(tk_root, tmp_path):
    import tkinter as tk
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root); root.withdraw()
    instance = CataPackApp(root, settings_path=tmp_path/"ui.json")
    yield instance
    instance._close()


def xy_catalog(xy):
    return Catalog.from_dataframe(pd.DataFrame({"id": [f"s{i}" for i in range(len(xy))], "x": xy[:, 0], "y": xy[:, 1]}), id_column="id")


def send(canvas, name, xy, *, button=None, step=0, dblclick=False):
    event = MouseEvent(name, canvas, *xy, button=button, step=step, dblclick=dblclick)
    canvas.callbacks.process(name, event)
    return event


def test_two_previews_and_english_controls(app):
    app.left = xy_catalog(np.array([[1., 2.], [3., 4.]]))
    app.right = xy_catalog(np.array([[7., 8.]]))
    app.refresh_catalog_previews()
    assert len(app.catalog_tables["left"].get_children()) == 2
    assert len(app.catalog_tables["right"].get_children()) == 1
    labels = [app.tabs.tab(tab, "text") for tab in app.tabs.tabs()]
    assert labels == ["Catalogs", "Fields & pairs", "Alignment", "Matching", "Residuals", "Combination"]
    assert app.theme_name.get() in ("Dark", "Light")
    assert hasattr(app.catalog_tables["left"], "tooltip")
    assert hasattr(app.combinations.reference_box, "tooltip")
    assert len(app.workspace.figure.axes) == 1


def test_mouse_box_wheel_pan_and_home_preserve_data(app):
    values = np.column_stack([np.linspace(0, 100, 50), np.linspace(0, 100, 50)])
    app.left, app.right = xy_catalog(values), xy_catalog(values+1)
    w = app.workspace; w.reset_catalogs(); w.canvas.draw()
    ax, canvas = w.ax, w.canvas
    original = (ax.get_xlim(), ax.get_ylim())
    corners = ax.transData.transform([[20, 25], [65, 70]])
    send(canvas, "button_press_event", corners[0], button=1)
    send(canvas, "motion_notify_event", corners[1], button=1)
    send(canvas, "button_release_event", corners[1], button=1)
    np.testing.assert_allclose(ax.get_xlim(), [20, 65], atol=.5)
    np.testing.assert_allclose(ax.get_ylim(), [25, 70], atol=.5)
    assert w.pending == {"left": None, "right": None}
    canvas.draw()
    anchor = ax.transData.transform([40., 45.])
    limits = np.array([ax.get_xlim(), ax.get_ylim()])
    send(canvas, "scroll_event", anchor, button="up", step=1)
    assert np.ptp(ax.get_xlim()) < np.ptp(limits[0])
    send(canvas, "scroll_event", anchor, button="down", step=-1)
    np.testing.assert_allclose([ax.get_xlim(), ax.get_ylim()], limits, atol=.3)
    canvas.draw()
    start = ax.transData.transform([40, 45])
    before = np.array([ax.get_xlim(), ax.get_ylim()])
    send(canvas, "button_press_event", start, button=3)
    send(canvas, "motion_notify_event", start+[20, 15], button=3)
    send(canvas, "button_release_event", start+[20, 15], button=3)
    after = np.array([ax.get_xlim(), ax.get_ylim()])
    assert not np.allclose(before, after)
    np.testing.assert_allclose(np.ptp(before, axis=1), np.ptp(after, axis=1))
    canvas.callbacks.process("key_press_event", KeyEvent("key_press_event", canvas, key="home"))
    np.testing.assert_allclose([ax.get_xlim(), ax.get_ylim()], original)
    assert len(app.left) == len(app.right) == 50


def test_common_sky_pairs_visibility_active_catalog_and_inverted_zoom(app):
    table = pd.DataFrame({"id": ["a", "b", "c"], "ra": [359.99, .01, .015], "dec": [-72., -72., -72.01]})
    app.left = Catalog.from_dataframe(table, id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    second = table.copy(); second["ra"] += .01/3600
    app.right = Catalog.from_dataframe(second, id_column="id", sky=app.left.sky)
    app.result = crossmatch(app.left, app.right, radius=.1*u.arcsec)
    w = app.workspace; w.reset_catalogs(); w.pair_source.set("Sky match"); w._refresh_visible(); w.canvas.draw()
    assert w.ax.xaxis_inverted()
    assert np.ptp(w.plot_points["left"][:, 0]) < .03
    assert w.drawn_pairs == 3
    assert len(w.pair_lines.get_segments()) == 3
    reference = w.plot_points["left"].copy()
    w.visible["left"].set(False); w._refresh_visible()
    assert not w.clouds["left"].get_visible()
    assert w.drawn_pairs == 3  # independent pair layer
    w.selection_enabled.set(True); w.pick_catalog.set("Reference")
    event = send(w.canvas, "button_press_event", w.ax.transData.transform(reference[0]), button=1)
    send(w.canvas, "button_release_event", (event.x, event.y), button=1)
    assert w.pending["left"] is None
    w.visible["left"].set(True); w._refresh_visible(); w.canvas.draw()
    point = w.ax.transData.transform(reference[0])
    send(w.canvas, "button_press_event", point, button=1)
    send(w.canvas, "button_release_event", point, button=1)
    assert w.pending["left"] == 0
    assert w.pick_catalog.get() == "Comparison"
    w.pick_catalog.set("Comparison")
    point = w.ax.transData.transform(w.plot_points["right"][0])
    send(w.canvas, "button_press_event", point, button=1)
    send(w.canvas, "button_release_event", point, button=1)
    assert w.controls.pairs == [(0, 0)]
    w.visible["pairs"].set(False); w._refresh_visible()
    assert w.drawn_pairs == 0 and not len(w.pair_dots.get_offsets())
    limits = w.ax.get_xlim()
    send(w.canvas, "scroll_event", w.ax.transData.transform(reference[1]), button="up", step=1)
    assert w.ax.xaxis_inverted() and abs(np.diff(w.ax.get_xlim())[0]) < abs(np.diff(limits)[0])
    np.testing.assert_array_equal(w.plot_points["left"], reference)


def test_native_manual_fit_overlay_and_residual_aspect(app):
    rng = np.random.default_rng(20)
    moving = rng.uniform(0, 30, (24, 2)); reference = moving @ np.array([[1.2, -.2], [.2, 1.2]]).T+[100, -40]
    app.left, app.right = xy_catalog(reference), xy_catalog(moving)
    w = app.workspace; w.reset_catalogs()
    for index in (0, 4, 12, 20):
        w.select_star("left", index); w.select_star("right", index)
    w.fit_manual()
    deadline = time.monotonic()+15
    while app.busy and time.monotonic()<deadline:
        app.root.update(); time.sleep(.01)
    assert app.last_error is None, app.last_error
    assert w.comparison_aligned
    np.testing.assert_allclose(w.plot_points["right"], reference, atol=1e-10)
    assert w.drawn_pairs == 4
    w.overlay.set(False); w.render()
    np.testing.assert_allclose(w.plot_points["right"], moving)
    residual = app.residuals; residual.render()
    before = residual.data[1].copy()
    for value, expected in (("equal", 1.), ("auto", "auto")):
        residual.aspect.set(value); residual.set_aspect()
        assert all(ax.get_aspect() == expected for ax in residual.axes.ravel()[:2])
        np.testing.assert_array_equal(residual.data[1], before)
    residual.aspect.set("equal"); residual.set_aspect()
    assert all(ax.get_aspect() == 1. for ax in residual.axes.ravel())
    np.testing.assert_array_equal(residual.data[1], before)
    assert residual.colorbar.ax not in residual.navigation.axes


def test_old_preferences_and_control_views_are_migrated(tk_root, tmp_path, monkeypatch):
    import tkinter as tk
    from catapack.gui import CataPackApp
    prefs = tmp_path/"prefs.json"; prefs.write_text(json.dumps({"theme": "Chiaro"}))
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=prefs)
    try:
        assert app.theme_name.get() == "Light"
        app.left = app.right = xy_catalog(np.array([[1., 2.], [2., 3.]]))
        app.workspace.reset_catalogs()
        controls = ControlPairs(); controls.add(0, 0)
        path = tmp_path/"pairs.json"
        controls.save(path, app.left, app.right, views={side: {"mode": "Colonne", "columns": ["x", "y"], "unit": "pixel"} for side in ("left", "right")})
        monkeypatch.setattr("catapack.gui_plots.filedialog.askopenfilename", lambda **_: str(path))
        app.workspace.load_pairs()
        assert app.workspace.controls.pairs == [(0, 0)]
        assert all(v.get() == "Columns" for v in app.workspace.mode.values())
    finally:
        app._close()


def test_tooltip_delay_is_cancelled_on_leave_and_destruction(app):
    widget = app.combinations.reference_box
    tip = widget.tooltip
    assert "alias.column" in tip.text
    tip.schedule()
    assert tip.job is not None
    tip.hide(); assert tip.job is None and tip.window is None
    tip.schedule(); widget.destroy()
    assert tip.job is None and tip.window is None


@pytest.mark.parametrize("reference_is_sky", [True, False])
def test_mixed_sky_pixel_display_before_and_after_manual_alignment(app, reference_is_sky):
    from catapack import TangentPlane
    from catapack.gui_plots import make_view
    rng = np.random.default_rng(85)
    pixel = rng.uniform(-20, 20, (12, 2))
    sky_positions = TangentPlane(6., -72.).unproject(pixel*.1)
    sky = Catalog.from_dataframe(pd.DataFrame({"id": [f"s{i}" for i in range(12)],
                         "ra": sky_positions[:, 0], "dec": sky_positions[:, 1]}),
                         id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    if reference_is_sky:
        app.left, app.right = sky, xy_catalog(pixel)
    else:
        fitted_sky = make_view(sky, "TAN").fit
        app.left, app.right = xy_catalog(fitted_sky*2+[100, 50]), sky
    w = app.workspace; w.reset_catalogs()
    assert len(w.plot_points["left"]) == 12
    assert np.isfinite(w.plot_points["left"]).all()
    assert np.isnan(w.plot_points["right"]).all()
    assert w.display_mode.get() == ("RA/Dec" if reference_is_sky else "Columns")
    if reference_is_sky:
        # Columns: a celestial-only reference has no native points, the comparison is still shown.
        w.display_mode.set("Columns"); w.render()
        assert np.isnan(w.plot_points["left"]).all()
        np.testing.assert_allclose(w.plot_points["right"], pixel)
        assert "only celestial coordinates" in w.display_note and w.ax.get_xlabel().startswith("x ")
        w.display_mode.set("RA/Dec"); w.render()
    for i in (0, 3, 7, 11):
        w.add_by_identity(f"s{i}", f"s{i}")
    w.fit_manual()
    deadline = time.monotonic()+15
    while app.busy and time.monotonic()<deadline:
        app.root.update(); time.sleep(.01)
    assert app.last_error is None, app.last_error
    assert w.comparison_aligned
    np.testing.assert_allclose(w.plot_points["right"], w.plot_points["left"], atol=1e-6)
    assert w.drawn_pairs == 4


def test_every_initial_input_has_hover_help(app):
    from tkinter import ttk
    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)
    uncovered = [str(widget) for widget in walk(app.root)
                 if isinstance(widget, (ttk.Entry, ttk.Combobox)) and not hasattr(widget, "tooltip")]
    assert uncovered == []


def test_confirmed_identity_pairs_handle_duplicate_ids_and_source_rows(app):
    from catapack import AlignmentError
    a = xy_catalog(np.array([[1., 2.], [3., 4.], [5., 6.]]))
    a.table["id"] = ["dup", "dup", "row:3"]
    app.left, app.right = a.take([2, 0, 1]), xy_catalog(np.array([[10., 20.], [30., 40.], [50., 60.]]))
    w = app.workspace; w.reset_catalogs()
    with pytest.raises(AlignmentError, match="ID repeats"):
        w.add_by_identity("dup", "s0")
    assert w.controls.pairs == []
    w.add_by_identity("row:2", "s0")
    assert w.controls.pairs == [(2, 0)]  # original row, not position in reordered input
    w.add_by_identity("id:row:3", "row:3")
    assert w.controls.pairs[-1] == (0, 2)
    previous = list(w.controls.pairs)
    with pytest.raises(AlignmentError):
        w.add_by_identity("missing", "s1")
    assert w.controls.pairs == previous


def test_navigation_helpers_preserve_small_data_limits():
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from catapack.gui_navigation import MouseNavigation
    figure = Figure(); canvas = FigureCanvasAgg(figure); ax = figure.subplots()
    ax.scatter([10., 20.], [.02, .06])
    before = np.array([ax.get_xlim(), ax.get_ylim()])
    navigation = MouseNavigation(canvas, [ax])
    try:
        np.testing.assert_allclose([ax.get_xlim(), ax.get_ylim()], before)
        navigation.rebuild()
        np.testing.assert_allclose([ax.get_xlim(), ax.get_ylim()], before)
    finally:
        navigation.close()


def test_failed_render_and_tab_switch_keep_manual_controls(app):
    """Regression: an invalid display choice must not silently discard control pairs."""
    rng = np.random.default_rng(4)
    xy = rng.uniform(0, 30, (12, 2))
    app.left, app.right = xy_catalog(xy), xy_catalog(xy+5)
    w = app.workspace; w.reset_catalogs()
    for index in (0, 4, 8):
        w.select_star("left", index); w.select_star("right", index)
    assert len(w.controls.pairs) == 3
    w.display_mode.set("RA/Dec"); w.render()  # pixel-only catalogs: render fails visibly
    assert not w.views and not w.drawing
    app.tabs.select(app.match_tab); app._tab_changed()
    app.tabs.select(app.visual_tab); app._tab_changed()
    assert len(w.controls.pairs) == 3
    w.display_mode.set("Columns"); w.render()
    assert w.views and len(w.controls.pairs) == 3


def test_completed_work_is_not_reported_as_cancelled(app):
    app._start("Exporting…", lambda: (app.cancel_event.set(), "written")[1], lambda value: setattr(app, "accepted", value))
    deadline = time.monotonic()+5
    while app.busy and time.monotonic() < deadline:
        app.root.update(); time.sleep(.01)
    assert app.accepted == "written"
    assert app.status.get() == "Completed before the cancellation took effect."


def test_unexpected_callback_errors_are_logged_and_shown(app, tmp_path):
    import logging
    from catapack import gui_log
    report = gui_log.install_error_reporting(app.root, app, directory=tmp_path/"logs", dialog=False)
    try:
        raise KeyError("x")
    except KeyError as exc:
        report(type(exc), exc, exc.__traceback__)
    for handler in gui_log.log.handlers:
        handler.flush()
    assert "Unexpected error: KeyError" in app.status.get()
    assert "Traceback" in gui_log.Path(gui_log.log_location()).read_text(encoding="utf-8")
    for handler in list(gui_log.log.handlers):
        if isinstance(handler, logging.FileHandler):
            gui_log.log.removeHandler(handler); handler.close()
    gui_log._log_file = None


def test_remove_acts_on_the_selected_catalog(app, monkeypatch):
    """Regression: Remove refused with one comparison and ignored a selected reference."""
    from tkinter import messagebox
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: True)
    make = lambda: xy_catalog(np.arange(10.).reshape(5, 2))
    app._accept_catalogs([make(), make()], names=["ref", "one"])
    app.remove_catalog()  # the only comparison
    assert app.reference_name == "ref" and app.comparisons == [] and app.right is None
    app.import_loaded([("two.csv", {}, make())])
    assert [e.name for e in app.comparisons] == ["two.csv"] and app.right is app.comparisons[0].catalog
    app._accept_catalogs([make(), make(), make()], names=["ref", "one", "two"])
    app.catalog_list.tree.selection_set("ref"); app.root.update()
    assert app.catalog_list.tree.selection() == ("ref",)
    app.remove_catalog()
    assert app.reference_name == "one" and [e.name for e in app.comparisons] == ["two"]
    app.catalog_list.tree.selection_set("c0"); app.root.update()
    app.remove_catalog()
    assert app.comparisons == [] and app.left is not None
    app.remove_catalog("ref")
    assert app.left is None and app.catalog_list.tree.get_children() == ()


def test_closing_the_window_asks_first(tk_root, tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import messagebox
    from catapack.gui import CataPackApp
    asked, answer = [], [False]
    monkeypatch.setattr(messagebox, "askokcancel", lambda title, message, **k: asked.append(title) or answer[0])
    window = tk.Toplevel(tk_root)
    app = CataPackApp(window, settings_path=tmp_path/"prefs.json")
    try:
        assert "request_close" in window.protocol("WM_DELETE_WINDOW")
        app.request_close()  # Cancel keeps CataPack open
        assert asked == ["Close CataPack"] and window.winfo_exists()
        answer[0] = True
        app.request_close()
        assert asked == ["Close CataPack"]*2 and not window.winfo_exists()
    finally:
        if window.winfo_exists():
            app._close()


def test_one_working_memory_setting_for_every_step(app, monkeypatch):
    import json
    from tkinter import messagebox

    import catapack
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    assert app.combinations.memory is app.working_memory and app.working_memory.get() == ""
    try:
        dialog = app.working_memory_dialog()
        entry = next(w for w in dialog.winfo_children()[0].winfo_children()[1].winfo_children() if w.winfo_class() == "TEntry")
        entry.delete(0, "end"); entry.insert(0, "-5")
        dialog.accept(); app.root.update()
        assert errors and catapack.working_memory_settings()["working_memory_mb"] is None
        entry.delete(0, "end"); entry.insert(0, "8192")
        dialog.accept(); app.root.update()
        assert catapack.working_memory_settings()["working_memory_mb"] == 8192
        assert app.working_memory.get() == "8192" and "8,192 MiB" in app.status.get()
        assert json.loads(app.settings_path.read_text(encoding="utf-8"))["working_memory_mb"] == "8192"
        app.working_memory.set("")
        assert catapack.working_memory_settings()["working_memory_mb"] is None
    finally:
        catapack.set_working_memory(None)
