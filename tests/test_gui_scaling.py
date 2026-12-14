"""Per-monitor DPI changes rescale fonts, wrap lengths, styles and plots in one place."""
import sys

import pytest


@pytest.fixture
def app(tk_root, tmp_path):
    import tkinter as tk
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root); root.withdraw()
    instance = CataPackApp(root, settings_path=tmp_path/"ui.json")
    original = instance.ui.dpi
    yield instance
    instance.ui.refresh(original)
    instance._close()


@pytest.mark.skipif(sys.platform == "darwin", reason="Aqua Tk sizes fonts in points regardless of tk scaling; "
                                                    "macOS scales for Retina displays itself")
def test_monitor_dpi_change_rescales_the_whole_interface(app):
    from tkinter import ttk
    ui = app.ui
    ui.refresh(96); app.root.update_idletasks()
    body = ui.fonts["CataPackBody"].metrics("linespace")
    row = int(ttk.Style(app.root).lookup("Treeview", "rowheight"))
    label = next(w for w in _walk(app.root) if ui._base.get(str(w)) == 350)  # fixed-width label (wide ones follow their page)
    ui.refresh(144); app.root.update_idletasks()
    # Tk derives its scaling from whole screen millimetres: within 1% of 144/72 on every platform.
    assert float(app.root.tk.call("tk", "scaling")) == pytest.approx(2.0, rel=1e-2)
    assert ui.fonts["CataPackBody"].metrics("linespace") > body*1.3
    assert int(ttk.Style(app.root).lookup("Treeview", "rowheight")) > row*1.3
    assert int(float(str(label.cget("wraplength")))) == round(350*1.5*ui.text_factor)
    assert app.workspace.canvas.device_pixel_ratio == pytest.approx(1.5)
    ui.refresh(96); app.root.update_idletasks()
    assert ui.fonts["CataPackBody"].metrics("linespace") == body
    assert int(float(str(label.cget("wraplength")))) == round(350*ui.text_factor)
    assert app.workspace.canvas.device_pixel_ratio == pytest.approx(1.0)


def test_new_dialog_labels_are_scaled_when_shown(app):
    import tkinter as tk
    from tkinter import ttk
    app.ui.refresh(120)
    dialog = tk.Toplevel(app.root)
    label = ttk.Label(dialog, text="x", wraplength=400); label.pack()
    app.root.update()
    assert int(float(str(label.cget("wraplength")))) == round(400*1.25*app.ui.text_factor)
    dialog.destroy()


def test_monitor_change_keeps_apparent_window_size_within_work_area(app, monkeypatch):
    from catapack import gui_scaling
    # Sizes fit the real screen (CI runners can be 1024x768); the patched work area is narrower
    # than the rescaled width, so the width must be clamped while the height is kept.
    width = min(1600, app.root.winfo_screenwidth()-40)
    height = min(900, app.root.winfo_screenheight()-120)
    work = int(width*.8)-80
    monkeypatch.setattr(gui_scaling, "monitor_work_area", lambda widget: (0, 0, work, 1900))
    app.root.deiconify(); app.root.geometry(f"{width}x{height}+10+10"); app.root.update()
    app.ui._resize_for_monitor(int(width*.8), int(height*.8)); app.root.update()
    assert app.root.winfo_width() <= work-app.ui.px(16) and app.root.winfo_height() == int(height*.8)
    app.root.withdraw()


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def test_sidebar_steps_drive_the_workflow_pages(app):
    labels = [app.step_buttons[str(tab)][0].cget("text") for tab in app.tabs.tabs()]
    assert labels[0].endswith("Catalogs") and labels[-1].endswith("Combination") and len(labels) == 6
    button, marker = app.step_buttons[str(app.align_tab)]
    button.invoke(); app.root.update()
    assert app.tabs.select() == str(app.align_tab)
    assert button.cget("style") == "StepActive.TButton" and marker.cget("style") == "StepMarkerActive.TFrame"
    assert app.step_title.get().endswith("Alignment") and app.step_caption.get()
    others = [b for tab, (b, _) in app.step_buttons.items() if tab != str(app.align_tab)]
    assert all(b.cget("style") == "Step.TButton" for b in others)


def test_text_size_rescales_fonts_and_plots_and_is_saved(app, tmp_path):
    import json
    from tkinter import font as tkfont
    app.text_size.set("100%"); app.change_text_size()
    small = tkfont.nametofont("CataPackBody", root=app.root).actual("size")
    ticks = app.workspace.ax.xaxis.get_ticklabels()[0].get_fontsize() if app.workspace.ax.xaxis.get_ticklabels() else None
    app.text_size.set("150%"); app.change_text_size()
    assert tkfont.nametofont("CataPackBody", root=app.root).actual("size") >= small*1.4
    assert tkfont.nametofont("TkDefaultFont", root=app.root).actual("size") == tkfont.nametofont("CataPackBody", root=app.root).actual("size")
    app.workspace.theme_changed()
    if ticks is not None:
        assert app.workspace.ax.xaxis.get_ticklabels()[0].get_fontsize() == pytest.approx(ticks*1.5)
    assert json.loads((tmp_path/"ui.json").read_text(encoding="utf-8"))["text_size"] == "150%"
    app.text_size.set("115%"); app.change_text_size()


def test_logo_assets_are_packaged_and_used(app):
    from catapack.gui_assets import asset_path, SIZES
    for size in SIZES:
        assert asset_path(f"catapack-mark-{size}.png").is_file()
    assert asset_path("catapack.ico").is_file() and asset_path("catapack-mark.svg").is_file()
    assert app.brand.cget("image") and len(app._icon_images) == 5
    small = app._brand_image.width()
    app.ui.refresh(app.ui.dpi*2)
    assert app._brand_image.width() > small


def test_midnight_sky_blues_theme_is_selectable_and_saved(app, tmp_path):
    import json
    from tkinter import ttk
    from catapack.gui_theme import THEMES, PALETTES
    assert THEMES == ("Dark", "Light", "Midnight Sky Blues")
    view = app.menus["view"]
    theme_menu = app.root.nametowidget(view.entrycget(view.index("Theme"), "menu"))
    labels = [theme_menu.entrycget(i, "label") for i in range(theme_menu.index("end")+1)]
    assert labels == list(THEMES)
    app.theme_name.set("Midnight Sky Blues"); app.change_theme(); app.root.update_idletasks()
    palette = PALETTES["Midnight Sky Blues"]
    assert app.colors == palette
    assert ttk.Style(app.root).lookup("Sidebar.TFrame", "background") == palette["panel"]
    assert app.workspace.figure.get_facecolor()[:3] == pytest.approx(tuple(int(palette["bg"][i:i+2], 16)/255 for i in (1, 3, 5)))
    assert json.loads((tmp_path/"ui.json").read_text(encoding="utf-8"))["theme"] == "Midnight Sky Blues"
    app.theme_name.set("Dark"); app.change_theme()


def test_sidebar_width_is_draggable_and_remembered(tk_root, tmp_path):
    import json
    import tkinter as tk
    import pandas as pd
    from catapack import Catalog
    from catapack.gui import CataPackApp
    settings = tmp_path/"ui.json"
    def open_app():
        root = tk.Toplevel(tk_root); root.geometry("1400x800+0+0")
        app = CataPackApp(root, settings_path=settings)
        for _ in range(5):
            root.update(); root.update_idletasks()
        return app
    app = open_app()
    try:
        name = "a_rather_long_catalog_file_name_for_the_sidebar.dat"
        cats = [Catalog.from_dataframe(pd.DataFrame({"id": ["s"], "x": [1.], "y": [2.]}), id_column="id") for _ in range(2)]
        app._accept_catalogs(cats, names=["reference.dat", name])
        app.root.update()
        narrow = app.catalog_list.tree.item("c0", "text")
        app.shell.sashpos(0, app.ui.px(420))
        for _ in range(5):
            app.root.update(); app.root.update_idletasks()
        assert app.sidebar_width() == 420
        assert len(app.catalog_list.tree.item("c0", "text")) > len(narrow)  # less elided when wider
        app.shell.sashpos(0, app.ui.px(5000))
        app.root.update()
        assert app.sidebar_width() <= app.SIDEBAR_WIDTH[1]
        app.shell.sashpos(0, app.ui.px(420)); app.root.update()
    finally:
        app._close()
    assert json.loads(settings.read_text())["sidebar_width"] == 420
    again = open_app()
    try:
        assert again.sidebar_width() == 420
    finally:
        again._close()


def test_saved_placement_returns_to_a_connected_monitor(tk_root, monkeypatch):
    from catapack import gui_scaling
    screens = [((0, 0, 1920, 1020), 120), ((1920, -1080, 5760, 1080), 144)]
    monkeypatch.setattr(gui_scaling, "monitors", lambda widget: screens)
    place = gui_scaling.saved_placement
    saved = {"x": 2200, "y": -900, "width": 1600, "height": 900, "dpi": 144, "maximized": True}
    assert place(tk_root, saved) == (2200, -900, 1600, 900, screens[1][0], 144, True, False)
    # A rectangle with its frame may overhang the work area by the invisible resize border.
    framed = place(tk_root, {"x": -11, "y": 0, "width": 1942, "height": 1031, "dpi": 120, "frame": True})
    assert framed == (-10, 0, 1940, 1030, screens[0][0], 120, False, True)
    # The monitor that shows most of the window wins; the window is kept inside its work area.
    spanning = place(tk_root, {"x": 1000, "y": 100, "width": 1500, "height": 800, "dpi": 120})
    assert spanning.area == screens[0][0] and spanning.x+spanning.width <= 1920 and not spanning.maximized
    # Scaling changed since the window was saved: same apparent size.
    rescaled = place(tk_root, {**saved, "dpi": 96})
    assert (rescaled.width, rescaled.height) == (2400, 1350)
    # Disconnected monitor or unreadable preference: default placement.
    assert place(tk_root, {**saved, "x": -5000}) is None
    for broken in (None, "x", {}, {"x": "a", "y": 0, "width": 800, "height": 600}, {**saved, "width": 10}):
        assert place(tk_root, broken) is None


def test_monitor_change_waits_until_the_window_is_dropped(app, monkeypatch):
    from catapack import gui_scaling
    ui, held = app.ui, [True]
    original = ui.dpi
    monkeypatch.setattr(gui_scaling, "pointer_held", lambda: held[0])
    monkeypatch.setattr(gui_scaling, "window_dpi", lambda widget: original*2)
    monkeypatch.setattr(gui_scaling, "DRAG_POLL_MS", 5)
    resized = []
    monkeypatch.setattr(ui, "_resize_for_monitor", lambda width, height: resized.append((width, height)))
    ui._pending = True
    ui._monitor_changed()
    app.root.after(30); app.root.update()
    assert ui.dpi == original and ui._pending and not resized  # still dragging
    held[0] = False
    for _ in range(20):
        app.root.after(10); app.root.update()
        if not ui._pending:
            break
    assert ui.dpi == original*2 and not ui._pending and len(resized) == 1


def test_window_placement_is_remembered(tk_root, tmp_path, monkeypatch):
    import json
    import tkinter as tk
    from catapack import gui_scaling
    from catapack.gui import CataPackApp
    settings = tmp_path/"ui.json"
    width = min(1300, tk_root.winfo_screenwidth()-100)
    height = min(800, tk_root.winfo_screenheight()-150)
    def open_app():
        root = tk.Toplevel(tk_root)
        app = CataPackApp(root, settings_path=settings)
        for _ in range(5):
            root.update(); root.update_idletasks()
        return app
    app = open_app()
    try:
        app.root.minsize(200, 200)
        app.root.geometry(f"{width}x{height}+30+40")
        for _ in range(5):
            app.root.update(); app.root.update_idletasks()
        dpi, before = app.ui.dpi, app._window_rect()
    finally:
        app._close()
    saved = json.loads(settings.read_text())["window"]
    x, y, w, h, frame = before
    assert saved == {"x": x, "y": y, "width": w, "height": h, "dpi": dpi, "frame": frame, "maximized": False}
    monkeypatch.setattr(gui_scaling, "monitors", lambda widget: [((0, 0, width+500, height+400), dpi)])
    again = open_app()
    try:
        assert again._window_rect() == before
    finally:
        again._close()
    assert CataPackApp._parse_geometry("1834x965+-1200+-833") == (-1200, -833, 1834, 965)
