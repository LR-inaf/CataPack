import time

import numpy as np
import pandas as pd

from catapack import Catalog


def test_gui_recipe_builder_worker_and_loaded_binding(tk_root, tmp_path):
    import tkinter as tk
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root)
    root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"prefs.json")
    try:
        app.left = Catalog.from_dataframe(pd.DataFrame({"id": ["x", "y"], "mag": [10., 12.], "err": [.1, .2]}), id_column="id")
        app.right = Catalog.from_dataframe(pd.DataFrame({"id": ["x", "y"], "mag": [10.2, 12.2], "err": [.1, .2]}), id_column="id")
        workspace = app.combinations
        workspace.link_mode.set("Explicit IDs")
        workspace.values["name"].set("mean")
        workspace.values["operation"].set("Weighted mean")
        workspace.values["values"].set("a.mag,b.mag")
        workspace.uncertainties.set("mag=err")
        workspace.add_column()
        def finish():
            deadline = time.monotonic()+15
            while app.busy and time.monotonic() < deadline:
                root.update(); time.sleep(.01)
            assert not app.busy and app.last_error is None, app.last_error
        workspace.run(preview=True); finish()
        assert workspace.result is None
        assert len(workspace.preview_table.get_children()) == 2
        workspace.run(); finish()
        np.testing.assert_allclose(workspace.result.table["mean"], [10.1, 12.1])
        np.testing.assert_allclose(workspace.result.table["mean_ERR"], [.1/np.sqrt(2), .2/np.sqrt(2)])
        workspace.selection.set("a.mag < 11")
        assert workspace.result is None  # never export a stale result after changing a recipe
        workspace.run(); finish()
        assert len(workspace.result.table) == 1
        recipe, build, _ = workspace.capture()
        file = tmp_path/"recipe.json"
        recipe.save(file, build())
        # Load an unbound definition through the same desktop controller.
        recipe.save(tmp_path/"definition.json")
        workspace.load_recipe(tmp_path/"definition.json"); finish()
        assert workspace.loaded_recipe.selection == "a.mag < 11"
        assert workspace.uncertainties.get() == "mag=err"
        workspace.run(); finish()
        assert len(workspace.result.table) == 1
        app.change_theme()
    finally:
        app._close()


def test_gui_changes_while_worker_runs_cannot_export_old_result(tk_root, tmp_path, monkeypatch):
    import threading
    import tkinter as tk
    from catapack import CombinationRecipe
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"prefs.json")
    release = threading.Event()
    original = CombinationRecipe.execute
    def held(*args, **kwargs):
        release.wait(5)
        return original(*args, **kwargs)
    monkeypatch.setattr(CombinationRecipe, "execute", held)
    try:
        cat = Catalog.from_dataframe(pd.DataFrame({"id": ["x"], "v": [1.]}), id_column="id")
        app.left = app.right = cat
        workspace = app.combinations
        workspace.link_mode.set("Explicit IDs")
        workspace.specs = [{"name": "v", "expression": "a.v"}]
        workspace.run()
        workspace.selection.set("a.v > 2")
        release.set()
        deadline = time.monotonic()+10
        while app.busy and time.monotonic()<deadline:
            root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None
        assert workspace.result is None
        assert "changed" in workspace.info.get()
    finally:
        release.set()
        app._close()
