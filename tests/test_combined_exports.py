"""Copying input columns into a combined catalog, and the one-click matched catalog."""
import time

import astropy.units as u
import numpy as np
import pandas as pd

from catapack import (AssociationSet, Catalog, CombinationRecipe, SkyColumns, crossmatch, input_column_specs,
                      read_export)


def catalogs():
    a = Catalog.from_dataframe(pd.DataFrame({"name": ["s1", "s2", "s3"], "ra": [10., 10.001, 10.002],
                                             "dec": [-5., -5., -5.], "mag": [18., 19., 20.], "emag": [.1, .1, .2],
                                             "flag": ["ok", "bad", "ok"]}),
                               id_column="name", sky=SkyColumns("ra", "dec", "icrs"),
                               metadata={"units": {"mag": "mag"}})
    a.metadata["gui_column_roles"] = {"magnitude": "mag", "error": "emag", "band": "V"}
    b = Catalog.from_dataframe(pd.DataFrame({"ra": [10.0010001, 10.], "dec": [-5., -5.0000001], "mag": [19.2, 18.1],
                                             "emag": [.2, .1], "mag_b": [1., 2.], "odd name": [7, 8]}),
                               sky=SkyColumns("ra", "dec", "icrs"), metadata={"units": {"mag": "mag"}})
    return {"a": a, "b": b}


def test_input_column_specs_names_and_quotes():
    cats = catalogs()
    specs = input_column_specs({"a": ["name", "mag", "emag"], "b": ["mag", "mag_b", "odd name", "_catapack_row_id"]},
                               cats, taken={"mag"})
    assert [s["name"] for s in specs] == ["name", "mag_2", "emag", "mag_b", "mag_b_b", "odd name_b"]
    assert specs[-1]["expression"] == "`b.odd name`" and all(s["uncertainty"] is False for s in specs)
    assert [s["name"] for s in input_column_specs({"a": ["mag", "mag_ERR"]}, {"a": Catalog.from_dataframe(
        pd.DataFrame({"mag": [1.], "mag_ERR": [.1]}))})] == ["mag", "mag_ERR_input"]


def test_reference_columns_plus_an_expression_keep_types_and_add_no_duplicate_errors():
    cats = catalogs()
    links = {"b": crossmatch(cats["a"], cats["b"], radius=1*u.arcsec)}
    specs = input_column_specs({"a": ["name", "mag", "emag", "flag"], "b": ["mag"]}, cats)
    recipe = CombinationRecipe(specs+[{"name": "mean", "expression": "WAVE(a.mag, b.mag)"}], uncertainties={"mag": "emag"})
    for join, rows in (("reference", 3), ("common", 2)):
        table = recipe.execute(AssociationSet.from_links(cats, links, join=join)).table
        assert len(table) == rows
        assert table["flag"].tolist()[:2] == ["ok", "bad"] and table["name"].iloc[0] == "s1"
        assert "mag_ERR" not in table and "mag_b_ERR" not in table and "mean_ERR" in table
    np.testing.assert_allclose(table["mag_b"], [18.1, 19.2])


def test_matched_catalog_has_every_column_once_per_pair():
    cats = catalogs()
    result = crossmatch(cats["a"], cats["b"], radius=1*u.arcsec)
    matched = result.matched_catalog(suffix="_c")
    table = matched.table
    assert list(table.columns) == ["pair_id", "name", "ra", "dec", "mag", "emag", "flag", "ra_c", "dec_c", "mag_c",
                                   "emag_c", "mag_b_c", "odd name_c", "separation_arcsec"]
    table = table.sort_values("name").reset_index(drop=True)
    assert len(table) == 2 and table["name"].tolist() == ["s1", "s2"]
    np.testing.assert_allclose(table["mag_c"], [18.1, 19.2])
    assert matched.metadata["units"]["separation_arcsec"] == "arcsec" and matched.metadata["units"]["mag"] == "mag"
    assert matched.sky.ra == "ra"


def test_gui_input_columns_dialog_and_matched_export(tk_root, tmp_path, monkeypatch):
    import tkinter as tk
    from catapack.gui import CataPackApp
    root = tk.Toplevel(tk_root); root.withdraw()
    app = CataPackApp(root, settings_path=tmp_path/"prefs.json")
    def wait():
        deadline = time.monotonic()+15
        while app.busy and time.monotonic() < deadline:
            root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
    try:
        cats = catalogs()
        app._accept_catalogs([cats["a"], cats["b"]], names=["ref.dat", "cmp.dat"])
        app.fields["radius"].set("1"); app.match(); wait()
        workspace = app.combinations
        workspace.use_current()
        window = workspace.add_input_columns_dialog()
        window.select_all()                       # every column of a
        window.chooser.set(window.chooser["values"][1]); window.show()
        window.listbox.selection_set(2); window.store()  # b.mag
        root.update()
        window.add()
        assert [s["name"] for s in workspace.specs] == ["name", "ra", "dec", "mag", "emag", "flag", "mag_b"]
        workspace.join.set("common")
        workspace.run(); wait()
        assert len(workspace.result.table) == 2 and workspace.result.table["mag_b"].tolist() == [18.1, 19.2]
        target = tmp_path/"matched.csv"
        monkeypatch.setattr(app, "_save_path", lambda title: str(target))
        app.export_matched_catalog(); wait()
        exported = read_export(target).table
        assert "mag_b" in exported and "separation_arcsec" in exported and len(exported) == 2
    finally:
        app._close()
