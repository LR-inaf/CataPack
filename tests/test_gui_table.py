"""Paged tables: sorting the whole table, Find by value, filters and pages."""
import tkinter as tk

import numpy as np
import pandas as pd
import pytest

from catapack.gui_table import TableModel, search_column


def data():
    return pd.DataFrame({"id": ["10", "9", "100", "2", None], "mag": [18.5, np.nan, 17.0, 19.0, 16.0],
                         "flag": ["b", "a", "c", "a", "b"], "gid": np.array([5, 4, 3, 2, 1], dtype=np.int64)})


def test_sort_whole_table_numeric_text_and_missing_last():
    model = TableModel(page_size=2)
    model.load(data())
    assert model.rows == 5 and model.pages == 3 and model.describe() == "1–2 of 5"
    model.sort_by("id")  # IDs read as text still sort as numbers
    assert model.data["id"].iloc[model.order].tolist()[:4] == ["2", "9", "10", "100"] and model.order[-1] == 4
    model.sort_by("id")  # second click: descending, missing still last
    assert model.data["id"].iloc[model.order].tolist()[:4] == ["100", "10", "9", "2"] and model.order[-1] == 4
    model.sort_by("mag")
    assert model.order.tolist() == [4, 2, 0, 3, 1]
    model.sort_by("flag")  # ties keep the catalog order
    assert model.order.tolist() == [1, 3, 0, 4, 2]
    model.go(2)
    assert model.page_positions().tolist() == [2] and model.describe() == "5–5 of 5"


def test_filters_and_reveal():
    model = TableModel(page_size=2)
    frame = data()
    model.load(frame, {"All": None, "Flag a": (frame["flag"] == "a").to_numpy()})
    assert model.filter == "All"
    model.set_filter("Flag a")
    assert model.order.tolist() == [1, 3] and model.reveal(0) is None
    model.set_filter("All")
    assert model.reveal(4) == 0 and model.page == 2


def test_find_exact_number_substring_and_next():
    model = TableModel()
    frame = pd.DataFrame({"id": ["a10", "a1", "b1", "a1"], "gid": np.array([2**62+1, 7, 7, 9], dtype=np.int64)})
    model.load(frame)
    assert model.find("id", "a1") == 1                 # exact match beats "a10"
    assert model.find("id", "a1", after=1) == 3        # next row with the same value
    assert model.find("id", "a1", after=3) == 1        # wraps around
    assert model.find("id", "B") == 2                  # otherwise: contains, case ignored
    assert model.find("gid", "7.0") == 1               # numbers compare by value
    assert model.find("gid", str(2**62+1)) == 0        # 64-bit IDs exactly
    assert model.find("id", "zzz") is None and model.find("missing", "a") is None
    model.sort_by("gid"); model.sort_by("gid")         # find follows the display order
    assert model.find("id", "a1") == 3


def test_search_column_prefers_the_catalog_id():
    assert search_column(["ra", "dec", "name"], "name") == "name"
    assert search_column(["left_index", "left_id", "right_id"]) == "left_id"
    assert search_column(["ra", "dec"]) == "ra"


@pytest.fixture
def app(tk_root, tmp_path):
    from catapack import Catalog, SkyColumns, crossmatch
    from catapack.gui import CataPackApp
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    n = 450
    ra = 10+np.arange(n)*1e-3
    left = Catalog.from_dataframe(pd.DataFrame({"name": [f"s{i}" for i in range(n)], "ra": ra, "dec": np.full(n, -5.),
                                                "mag": np.linspace(20, 15, n)}),
                                  id_column="name", sky=SkyColumns("ra", "dec", "icrs"))
    right = Catalog.from_dataframe(pd.DataFrame({"cid": [f"c{i}" for i in range(n-50)], "ra": ra[:n-50]+1e-6,
                                                 "dec": np.full(n-50, -5.)}),
                                   id_column="cid", sky=SkyColumns("ra", "dec", "icrs"))
    app._accept_catalogs([left, right], names=["ref.dat", "cmp.dat"])
    app.root.update()
    app.crossmatch_result = crossmatch(left, right, radius=1*u_arcsec())
    yield app
    app._close()


def u_arcsec():
    import astropy.units as u
    return u.arcsec


def test_catalog_preview_shows_every_row_sorted_and_found(app):
    table = app.catalog_tables["left"]
    pager = table.pager
    assert len(table.get_children()) == 200 and pager.model.rows == 450
    assert pager.status.get() == "1–200 of 450" and pager.column.get() == "name"
    pager.go(2)
    assert len(table.get_children()) == 50
    pager.sort_by("mag")  # whole catalog, not the page: the faintest-last order starts from row 449
    first = table.item(table.get_children()[0], "values")
    assert first[0] == "s449" and "▲" in table.heading("mag", "text")
    pager.query.set("s321")
    assert pager.find() == 321
    selected = table.selection()[0]
    assert table.item(selected, "values")[0] == "s321" and pager.model.page == (449-321)//200
    pager.query.set("nobody"); assert pager.find() is None and "Not found" in pager.message.get()
    assert app.left.table["name"].iloc[0] == "s0"  # the catalog itself is not reordered


def test_match_table_filters_find_and_select_pair(app):
    app.result = app.crossmatch_result
    app._show_match(app.result)
    pager = app.match_table.pager
    assert pager.model.rows == 400 and list(pager.model.filters)[:3] == ["All candidates", "Accepted", "Not accepted"]
    pager.query.set("s350")
    assert pager.find() is not None
    app.root.update()
    assert app.selected_pair is not None and app.selected_pair.reference == 350
    pager.set_filter("Not accepted")
    assert pager.filter.get() == "Not accepted"
    assert pager.model.rows == 0 and not app.match_table.get_children()
    pager.set_filter("Accepted")
    pager.sort_by("left_id")
    first = app.match_table.get_children()[0]
    assert pager.model.data["left_id"].iat[pager.position(first)] == "s0" and pager.model.rows == 400
