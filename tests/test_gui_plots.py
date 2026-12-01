from types import SimpleNamespace
import time

import numpy as np
import pandas as pd
import pytest
from astropy import units as u

from catapack import Catalog, SkyColumns
from catapack.gui_plots import make_view


def test_view_ra_wrap_and_pixel_mapping():
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["a", "b"], "ra": [359.99, .01], "dec": [-72., -72.],
                                              "x": [10., 20.], "y": [30., 40.]}),
                                 id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    sky = make_view(cat, "RA/Dec")
    assert np.ptp(sky.display[:, 0]) < .03
    assert sky.unit == "arcsec" and np.isfinite(sky.fit).all()
    plane = make_view(cat, "TAN", plane=sky.plane)
    np.testing.assert_allclose(plane.display, sky.fit)
    pixels = make_view(cat, "Colonne", columns=("x", "y"))
    np.testing.assert_allclose(pixels.display, [[10, 30], [20, 40]])


def test_gui_manual_pick_zoom_residuals_and_theme(tmp_path, tk_root):
    import tkinter as tk
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root)
    root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"ui.json")
    try:
        rng = np.random.default_rng(16)
        moving = rng.uniform(-30, 30, (70, 2))
        reference = moving @ np.array([[.9, -.3], [.3, .9]]).T+[200, -100]
        def catalog(xy):
            return Catalog.from_dataframe(pd.DataFrame({"id": np.arange(len(xy)).astype(str), "x": xy[:, 0], "y": xy[:, 1]}), id_column="id")
        app.left, app.right = catalog(reference), catalog(moving)
        workspace = app.workspace
        workspace.reset_catalogs()
        workspace.point_limit.set("10"); workspace.render()
        assert len(workspace.rendered["left"]) == 10
        assert not hasattr(workspace, "toolbar")
        assert len(workspace.figure.axes) == 1
        # Picking uses screen coordinates of a rendered point and retains its row.
        workspace.selection_enabled.set(True)
        workspace.canvas.draw()
        index = int(workspace.rendered["left"][0])
        x, y = workspace.ax.transData.transform(reference[index])
        workspace._click(SimpleNamespace(inaxes=workspace.ax, x=x, y=y, button=1))
        assert workspace.pending["left"] == index
        workspace.select_star("right", index)
        for i in (11, 26, 53):
            workspace.select_star("left", i); workspace.select_star("right", i)
        assert len(workspace.controls.pairs) == 4
        workspace.fit_manual()
        end = time.monotonic()+20
        while app.busy and time.monotonic()<end:
            root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
        np.testing.assert_allclose(app.transformed.table[["x_aligned", "y_aligned"]], reference, atol=1e-10)
        app.residuals.render()
        assert app.residuals.data is not None
        assert np.max(np.abs(app.residuals.data[1])) < 1e-10
        image = tmp_path/"residuals.png"
        app.residuals.figure.savefig(image)
        assert image.stat().st_size > 1000
        app.theme_name.set("Light"); app.change_theme()
        assert app.colors["bg"] == "#eef3f9"
        assert '"theme": "Light"' in (tmp_path/"ui.json").read_text()
        app.theme_name.set("Dark"); app.change_theme()
        assert app.colors["bg"] == "#0d1523"
        # Zoom uses all input rows, not only the initial rendering sample.
        workspace.ax.set_xlim(reference[11, 0]-.001, reference[11, 0]+.001)
        workspace.ax.set_ylim(reference[11, 1]-.001, reference[11, 1]+.001)
        workspace._refresh_visible()
        assert 11 in workspace.rendered["left"]
        assert len(app.left) == len(app.right) == 70
    finally:
        app._close()


def test_manual_fit_offers_degrees_up_to_nine(tk_root, tmp_path):
    import tkinter as tk
    from tkinter import ttk
    from catapack.gui import CataPackApp
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    try:
        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)
        box = next(w for w in walk(app.visual_tab) if isinstance(w, ttk.Combobox) and str(w.cget("textvariable")) == str(app.workspace.degree))
        assert [int(v) for v in box.cget("values")] == list(range(1, 10))
    finally:
        app._close()
