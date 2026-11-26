import time
import tkinter as tk
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from catapack import Catalog, SkyColumns, TangentPlane
from catapack.gui import CataPackApp
from catapack.gui_inspection import display_number


def finish(app):
    deadline = time.monotonic()+20
    while app.busy and time.monotonic() < deadline:
        app.root.update(); time.sleep(.01)
    app.root.update()
    assert not app.busy and app.last_error is None, app.last_error


def catalog(ra, dec):
    return Catalog.from_dataframe(pd.DataFrame({"id": ["repeat"]*len(ra), "ra": ra, "dec": dec}),
                                  id_column="id", sky=SkyColumns("ra", "dec", "icrs"))


@pytest.fixture
def app(tk_root, tmp_path):
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    x, y = np.meshgrid(np.linspace(-100, 100, 101), np.linspace(-150, 150, 40))
    sky = TangentPlane(286, 2).unproject(np.column_stack([x.ravel(), y.ravel()])[:4001])
    rng = np.random.default_rng(5)
    shifted = sky+rng.uniform(.01, .05, sky.shape)/3600
    app._accept_catalogs([catalog(*sky.T).take(np.arange(len(sky))[::-1]),
                         catalog(*shifted.T).take(rng.permutation(len(sky)))])
    app.fields["radius"].set(".2")
    app.match(); finish(app)
    yield app
    app._close()


@pytest.mark.parametrize("unit,value,expected", [("arcsec", .014431434, "0.014431"),
    ("pixel", .1234567, "0.123"), ("deg", 1e-9, "0.000000001"),
    ("arcsec", -1e-8, "0"), ("pixel", 0., "0")])
def test_display_precision(unit, value, expected):
    assert display_number(value, unit) == expected


def test_table_selection_links_real_rows_bypasses_caps_and_survives_views(app):
    workspace, residual = app.workspace, app.residuals
    workspace.point_limit.set("1"); workspace.render()
    items = app.match_table.get_children()
    selected_row = app.result.candidates.iloc[1]
    a, b = int(selected_row.left_index), int(selected_row.right_index)
    app.match_table.selection_set(items[1]); app.root.update()
    assert (app.selected_pair.reference, app.selected_pair.comparison) == (a, b)
    assert a != app.left.source_rows[a]  # filtered/reordered source identity differs
    assert len(workspace.selection_artists) >= 4
    np.testing.assert_allclose(workspace.selection_artists[0].get_offsets()[0], workspace.plot_points["left"][a])
    assert a not in workspace.rendered["left"]
    baseline = residual.data[1].copy()
    assert len(baseline) == 4001
    for kind in residual.PAIR_PLOTS:
        residual.plot_kind.set(kind); residual.render(); app.root.update()
        assert residual.selection_artists
        assert "repeat" in residual.selection_artists[-1].get_text()
        np.testing.assert_array_equal(residual.data[1], baseline)
        row = np.flatnonzero((residual.pair_rows == [a, b]).all(axis=1))[0]
        if kind == residual.PLOTS[0]:
            assert row not in np.linspace(0, 4000, 2000, dtype=int)
        if kind == residual.PLOTS[1]:
            np.testing.assert_allclose(residual.selection_artists[0].get_offsets()[0], baseline[row])
    app.theme_name.set("Light"); app.change_theme(); app.root.update()
    assert app.selected_pair.reference == a
    assert residual.selection_artists[-1].get_color() == app.colors["fg"]
    app.clear_pair_selection(); app.root.update()
    assert app.selected_pair is None
    assert not residual.selection_artists and not workspace.selection_artists
    np.testing.assert_array_equal(residual.data[1], baseline)


def test_residual_group_stays_centered_through_colorbars_and_resize(app):
    residual = app.residuals
    app.tabs.select(app.residual_tab)
    for size in ("1050x700", "1400x850"):
        app.root.geometry(size); app.root.update()
        for aspect in ("equal", "auto"):
            residual.aspect.set(aspect)
            for kind in (residual.PLOTS[0], residual.PLOTS[1], residual.PLOTS[2], residual.PLOTS[0], residual.PLOTS[0]):
                residual.plot_kind.set(kind); residual.render(); app.root.update()
                axes = residual.figure.axes + ([residual.colorbar.ax] if residual.colorbar else [])
                boxes = [ax.get_position() for ax in axes]
                center = (min(b.x0 for b in boxes)+max(b.x1 for b in boxes))/2
                assert abs(center-.5) < .07, (size, aspect, kind, center)
                assert len(boxes) == (2 if kind == residual.PLOTS[0] else 1)
                assert residual.info_label.winfo_height() < 45


def test_alignment_table_and_recalculation_clear_stale_inspection(app):
    for key, value in {"moving_x": "ra", "moving_y": "dec", "reference_x": "ra", "reference_y": "dec",
                       "tolerance": ".2", "degree": "1"}.items():
        app.fields[key].set(value)
    app.align_catalogs(); finish(app)
    app.match_table.selection_set(app.match_table.get_children()[1]); app.root.update()
    app.align_table.selection_set(app.align_table.get_children()[0]); app.root.update()
    assert not app.match_table.selection()
    row = app.alignment.pairs.iloc[0]
    assert app.selected_pair.source == "Alignment"
    assert (app.selected_pair.reference, app.selected_pair.comparison) == (int(row.reference_index), int(row.moving_index))
    assert app.residuals.selection_artists
    app.match(); finish(app)
    assert app.selected_pair is None
    assert not app.align_table.selection()
    assert not app.workspace.selection_artists and not app.residuals.selection_artists


def test_candidate_is_inspected_without_changing_accepted_statistics(tk_root, tmp_path):
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    try:
        app._accept_catalogs([catalog(np.array([10., 11.]), np.array([2., 2.])),
                             catalog(np.array([10.+.01/3600, 10.+.02/3600, 11.+.01/3600]), np.array([2., 2., 2.]))])
        app.match(); finish(app)
        index = np.flatnonzero(~app.result.candidates.accepted.to_numpy())[0]
        app.match_table.selection_set(app.match_table.get_children()[index]); app.root.update()
        assert not app.selected_pair.accepted
        assert len(app.residuals.data[1]) == 1
        assert "Excluded from Sky match statistics" in app.residuals.selection_artists[-1].get_text()
        for kind in (app.residuals.PLOTS[0], app.residuals.PLOTS[1], app.residuals.PLOTS[3]):
            app.residuals.plot_kind.set(kind)
            app.residuals.render(); app.root.update()
            points = np.asarray(app.residuals.selection_points)
            for axis, bounds in enumerate([app.residuals.axes[0].get_xlim(), app.residuals.axes[0].get_ylim()]):
                low, high = sorted(bounds)
                assert ((points[:, axis] >= low) & (points[:, axis] <= high)).all()
        app.alignment = SimpleNamespace(pairs=pd.DataFrame({"reference_index": [1], "moving_index": [2],
                                                          "residual_x": [.0123456], "residual_y": [.0234567]}),
                                        model=SimpleNamespace(unit="pixel"))
        app.alignment_reference_xy = np.array([[0., 0.], [1., 1.]])
        app.residuals.source.set("Alignment"); app.residuals.render()
        assert "Pair absent from this alignment" in app.residuals.selection_artists[-1].get_text()
        assert len(app.residuals.selection_artists) == 1
        assert "0.012" in app.residuals.info.get()
        app._accept_catalogs([app.left, app.right]); app.root.update()
        assert app.selected_pair is None
        assert not app.residuals.selection_artists
    finally:
        app._close()


def test_candidate_only_result_has_highlight_but_no_fake_statistics(tk_root, tmp_path):
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    try:
        app._accept_catalogs([catalog(np.array([10.]), np.array([2.])),
                             catalog(np.array([10.+.01/3600, 10.+.02/3600]), np.array([2., 2.]))])
        app.match(); finish(app)
        assert len(app.result.matches) == 0
        app.match_table.selection_set(app.match_table.get_children()[0]); app.root.update()
        for kind in app.residuals.PAIR_PLOTS:
            app.residuals.plot_kind.set(kind); app.residuals.render(); app.root.update()
            assert app.residuals.data is not None
            assert len(app.residuals.data[1]) == 0
            assert "N=0 accepted" in app.residuals.info.get()
            assert "Excluded from Sky match statistics" in app.residuals.selection_artists[-1].get_text()
            if kind == app.residuals.PLOTS[3]:
                assert "Radial centre unavailable" in app.residuals.selection_artists[-1].get_text()
            else:
                assert app.residuals.selection_points
    finally:
        app._close()
