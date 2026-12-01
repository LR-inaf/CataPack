"""Controller smoke test: real widgets call the same API on a worker thread."""
import time

import numpy as np
import pandas as pd
import pytest
from astropy import units as u

from catapack import Catalog, SkyColumns


def test_gui_match_and_photometry_controller(tk_root):
    import tkinter as tk
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root)
    root.withdraw()
    try:
        app = CataPackApp(root)
        a = pd.DataFrame({"id": ["a", "b"], "ra": [1., 2.], "dec": [0., 0.], "mag": [10., 12.], "err": [.1, .2]})
        app.left = Catalog.from_dataframe(a, id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
        b = a.copy(); b["mag"] += .1
        app.right = Catalog.from_dataframe(b, id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
        def finish():
            deadline = time.monotonic()+15
            while app.busy and time.monotonic()<deadline:
                root.update(); time.sleep(.01)
            assert not app.busy and app.last_error is None, app.last_error
        app.match(); finish()
        assert len(app.result.matches) == 2
        combination = app.combinations
        combination.specs = [{"name": "mag", "expression": "WAVE(a.mag, b.mag)"}]
        combination.uncertainties.set("mag=err")
        combination.run(); finish()
        np.testing.assert_allclose(combination.result.table["mag"], [10.05, 12.05])
        assert len(combination.preview_table.get_children()) == 2 and "mag_ERR" in combination.result.table
        # The alignment tab can also run independently of celestial matching.
        rng = np.random.default_rng(25)
        xy = rng.uniform(-20, 20, (18, 2))
        ref = xy @ np.array([[0., -1.2], [1.2, 0.]]).T+[4, 9]
        app.right = Catalog.from_dataframe(pd.DataFrame({"id": np.arange(18), "x": xy[:, 0], "y": xy[:, 1]}), id_column="id")
        app.left = Catalog.from_dataframe(pd.DataFrame({"id": np.arange(18), "x": ref[:, 0], "y": ref[:, 1]}), id_column="id")
        app.tan.set(False)
        app.fields["tolerance"].set("0.01")
        app.align_catalogs(); finish()
        assert len(app.alignment.pairs) == 18
        np.testing.assert_allclose(app.transformed.table[["x_aligned", "y_aligned"]], ref, atol=1e-10)
    finally:
        app._close()
