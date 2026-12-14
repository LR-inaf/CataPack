"""Copying input columns into a combined catalog, and the one-click matched catalog."""
import time

import astropy.units as u
import numpy as np
import pandas as pd
import pytest

from catapack import (AssociationSet, Catalog, CombinationRecipe, SkyColumns, crossmatch, input_column_specs,
                      read_export, write_catalog)
from catapack.errors import MatchError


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


def comparison_with_extra_star():
    b = catalogs()["b"]
    table = pd.concat([b.table, pd.DataFrame({"ra": [11.], "dec": [-5.], "mag": [21.], "emag": [.3], "mag_b": [3.],
                                              "odd name": [9]})], ignore_index=True)
    table["gid"] = np.array([2**62+1, 2**62+3, 2**62+5], dtype=np.int64)
    return Catalog.from_dataframe(table, sky=SkyColumns("ra", "dec", "icrs"), metadata={"units": {"mag": "mag"}})


def test_matched_catalog_reference_and_outer_rows(tmp_path):
    a, b = catalogs()["a"], comparison_with_extra_star()
    result = crossmatch(a, b, radius=1*u.arcsec)
    common = result.matched_catalog(suffix="_b")
    assert len(common.table) == 2 and "match_status" not in common.table and common.metadata["rows"] == "common"

    reference = result.matched_catalog(suffix="_b", rows="reference")
    table = reference.table
    assert reference.id_column == "row_id" and table["name"].tolist() == ["s1", "s2", "s3"]
    assert table["match_status"].tolist() == ["matched", "matched", "reference_only"]
    np.testing.assert_allclose(table["mag_b"].iloc[:2], [18.1, 19.2])
    assert table["mag_b"].isna().iloc[2] and table["separation_arcsec"].isna().iloc[2]
    assert table["gid_b"].dtype == "Int64" and table["gid_b"].iloc[0] == 2**62+3  # exact, not rounded via float

    outer = result.matched_catalog(suffix="_b", rows="outer")
    table = outer.table
    assert len(table) == 4 and table["match_status"].tolist()[-1] == "comparison_only"
    assert table["name"].isna().iloc[3] and table["ra_b"].iloc[3] == 11. and table["gid_b"].iloc[3] == 2**62+5
    assert table["row_id"].is_unique and outer.metadata["rows"] == "outer"

    for name in ("outer.parquet", "outer.fits", "outer.h5", "outer.csv"):
        write_catalog(outer, tmp_path/name)
        back = read_export(tmp_path/name).table
        assert len(back) == 4 and int(back["gid_b"].iloc[3]) == 2**62+5 and back["name"].isna().iloc[3], name


def test_matched_catalog_rows_need_one_to_one_pairs():
    a, b = catalogs()["a"], comparison_with_extra_star()
    result = crossmatch(a, b, radius=10*u.arcsec, policy="all")
    assert len(result.matched_catalog(suffix="_b")) == len(result.matches)
    with pytest.raises(MatchError, match="one-to-one"):
        result.matched_catalog(suffix="_b", rows="reference")
    with pytest.raises(MatchError, match="common, reference or outer"):
        result.matched_catalog(rows="left")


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
        dialog = app.export_matched_catalog()
        assert dialog.choice.get() == "common"
        dialog.accept(); wait()
        exported = read_export(target).table
        assert "mag_b" in exported and "separation_arcsec" in exported and len(exported) == 2
        dialog = app.export_matched_catalog()
        dialog.choice.set("reference"); dialog.accept(); wait()
        exported = read_export(target).table
        assert len(exported) == 3 and exported["match_status"].tolist().count("reference_only") == 1
        # Match result tables: the format is chosen before the folder.
        from catapack import gui
        folder = tmp_path/"results"
        monkeypatch.setattr(gui.filedialog, "askdirectory", lambda **_: str(folder))
        dialog = app.export_matches()
        assert dialog.choice.get() == "csv"
        dialog.choice.set("txt"); dialog.accept(); wait()
        assert (folder/"matches.txt").is_file() and not (folder/"matches.csv").exists()
        # Combination: detail columns only on request.
        assert not any(c.endswith(".__row") for c in workspace.result.table)
        workspace.detail_columns.set(True); workspace.run(); wait()
        assert {"a.__row", "b.__row"} <= set(workspace.result.table)
    finally:
        app._close()
