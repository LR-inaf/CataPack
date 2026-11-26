"""Inspect actual Tk geometry at laptop and wider-window sizes."""
import tkinter as tk
from tkinter import ttk

import numpy as np
import pandas as pd
import pytest

from catapack import Catalog
from catapack.gui import CataPackApp


@pytest.fixture
def app(tk_root, tmp_path):
    root = tk.Toplevel(tk_root)
    instance = CataPackApp(root, settings_path=tmp_path/"ui.json")
    instance.left = Catalog.from_dataframe(pd.DataFrame({"id": ["a", "b"], "x": [1., 3.], "y": [2., 4.]}), id_column="id")
    instance.right = Catalog.from_dataframe(pd.DataFrame({"id": ["c"], "x": [2.], "y": [3.]}), id_column="id")
    instance.refresh_catalog_previews(); instance.workspace.reset_catalogs()
    root.update()
    yield instance
    instance._close()


@pytest.mark.parametrize("size", [(1050, 700), (1400, 850)])
def test_data_panes_occupy_most_of_each_tab(app, size):
    app.root.geometry(f"{size[0]}x{size[1]}"); app.root.update()
    if app.root.winfo_width() < size[0]-20 or app.root.winfo_height() < size[1]-20:
        pytest.skip(f"The screen cannot show a {size[0]}x{size[1]} window.")
    for tab, layout in ((app.catalog_tab, app.catalog_layout), (app.visual_tab, app.workspace.layout)):
        app.tabs.select(tab); app.root.update()
        assert layout.main.winfo_width() >= .60*tab.winfo_width()
        assert layout.main.winfo_height() >= .95*layout.winfo_height()
        assert layout.inspector.canvas.winfo_height() > 250
    app.tabs.select(app.catalog_tab); app.root.update()
    main = app.catalog_layout.main
    assert app.catalog_previews.winfo_height() >= .75*main.winfo_height()
    for table in app.catalog_tables.values():
        assert table.winfo_width() >= .85*main.winfo_width()
        assert table.winfo_height() >= .25*main.winfo_height()
    assert len(app.catalog_tables["left"].get_children()) == 2
    assert len(app.catalog_tables["right"].get_children()) == 1
    app.tabs.select(app.visual_tab); app.root.update()
    widget = app.workspace.canvas.get_tk_widget()
    assert widget.winfo_height() >= .75*app.visual_tab.winfo_height()  # toolbars are taller with some fonts
    assert widget.winfo_width() >= .60*app.visual_tab.winfo_width()


def test_sidebar_scroll_focus_and_theme_do_not_change_plot(app):
    app.root.geometry("1050x700"); app.tabs.select(app.visual_tab); app.root.update()
    sidebar = app.workspace.layout.inspector
    before = np.array([app.workspace.ax.get_xlim(), app.workspace.ax.get_ylim()])
    sidebar.canvas.yview_moveto(0); app.root.update()
    sidebar.canvas.event_generate("<MouseWheel>", delta=-120)
    app.root.update()
    assert sidebar.canvas.yview()[0] > 0
    np.testing.assert_allclose([app.workspace.ax.get_xlim(), app.workspace.ax.get_ylim()], before)
    sidebar.reveal(app.workspace.unit_entry); app.root.update()
    top = app.workspace.unit_entry.winfo_rooty()-sidebar.canvas.winfo_rooty()
    assert 0 <= top < sidebar.canvas.winfo_height()
    assert top+app.workspace.unit_entry.winfo_height() <= sidebar.canvas.winfo_height()
    # A list keeps its own wheel behavior rather than scrolling the inspector.
    assert not app.workspace.tree.bind("<MouseWheel>")
    app.theme_name.set("Light"); app.change_theme()
    assert sidebar.canvas.cget("background") == app.colors["bg"]
    assert app.catalog_layout.inspector.canvas.cget("background") == app.colors["bg"]


def test_import_window_controls_remain_reachable_with_values_preserved(app, tmp_path):
    for name in ("a.csv", "b.csv"):
        (tmp_path/name).write_text("x,y,mag\n1,2,15\n3,4,16\n", encoding="utf-8")
    app.root.geometry("1050x700"); app.root.deiconify(); app.root.update()
    app.left = app.right = None  # new session: the first file becomes the reference
    dialog = app.open_import([tmp_path/"a.csv", tmp_path/"b.csv"]); app.root.update()
    try:
        assert dialog.tree.get_children() == ("0", "1")
        assert [dialog.tree.item(i, "values")[0] for i in ("0", "1")] == ["reference", "comparison"]
        assert dialog.values["x"].get() == "x" and dialog.values["magnitude"].get() == "mag"
        dialog.tree.selection_set("1"); app.root.update()
        dialog.selector.set("catalog"); app.root.update()
        assert dialog.files[1]["selector"] == "catalog"
        assert dialog.import_button.winfo_viewable()
        assert all(w.winfo_viewable() for w in app.catalog_layout.inspector.footer.winfo_children())
    finally:
        dialog.window.destroy(); app.root.withdraw()