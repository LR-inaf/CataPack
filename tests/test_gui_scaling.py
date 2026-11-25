"""Per-monitor DPI changes rescale fonts, wrap lengths, styles and plots in one place."""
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


def test_monitor_dpi_change_rescales_the_whole_interface(app):
    from tkinter import ttk
    ui = app.ui
    ui.refresh(96); app.root.update_idletasks()
    body = ui.fonts["CataPackBody"].metrics("linespace")
    row = int(ttk.Style(app.root).lookup("Treeview", "rowheight"))
    label = next(w for w in _walk(app.root) if w.winfo_class() == "TLabel" and int(float(str(w.cget("wraplength")) or 0)) == 1040)
    ui.refresh(144); app.root.update_idletasks()
    assert float(app.root.tk.call("tk", "scaling")) == pytest.approx(2.0, rel=1e-3)
    assert ui.fonts["CataPackBody"].metrics("linespace") > body*1.3
    assert int(ttk.Style(app.root).lookup("Treeview", "rowheight")) > row*1.3
    assert int(float(str(label.cget("wraplength")))) == 1560
    assert app.workspace.canvas.device_pixel_ratio == pytest.approx(1.5)
    ui.refresh(96); app.root.update_idletasks()
    assert ui.fonts["CataPackBody"].metrics("linespace") == body
    assert int(float(str(label.cget("wraplength")))) == 1040
    assert app.workspace.canvas.device_pixel_ratio == pytest.approx(1.0)


def test_new_dialog_labels_are_scaled_when_shown(app):
    import tkinter as tk
    from tkinter import ttk
    app.ui.refresh(120)
    dialog = tk.Toplevel(app.root)
    label = ttk.Label(dialog, text="x", wraplength=400); label.pack()
    app.root.update()
    assert int(float(str(label.cget("wraplength")))) == 500
    dialog.destroy()


def test_monitor_change_keeps_apparent_window_size_within_work_area(app, monkeypatch):
    from catapack import gui_scaling
    monkeypatch.setattr(gui_scaling, "monitor_work_area", lambda widget: (0, 0, 1200, 1900))
    app.root.deiconify(); app.root.geometry("1600x900+10+10"); app.root.update()
    app.ui._resize_for_monitor(int(1600*.8), int(900*.8)); app.root.update()
    assert app.root.winfo_width() <= 1200-16 and app.root.winfo_height() == 720
    app.root.withdraw()


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)
