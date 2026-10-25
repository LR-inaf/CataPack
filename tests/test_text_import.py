import json
import time
import tkinter as tk
from tkinter import ttk

import numpy as np
import pandas as pd
import pytest

from catapack import (read_catalog, open_catalog, preview_catalog, SkyColumns,
                      Catalog, AssociationSet, CombinationRecipe)
from catapack.gui import CataPackApp
from catapack.gui_combination import describe_source


@pytest.mark.parametrize("separator", [",", "\t", ";", "|"])
def test_separator_detection_ignores_extension_and_preserves_quoted_values(tmp_path, separator):
    import csv
    path = tmp_path/"catalog.unusual"
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream, delimiter=separator)
        writer.writerow(["id", "ra", "note"])
        writer.writerow(["00001", "10", "text, with spaces; pipes| and\ttabs\nand a newline"])
        writer.writerow(["9007199254740993", "11", "# literal data"])
    cat = read_catalog(path)
    assert cat.metadata["delimiter"] == separator
    assert cat.table.id.tolist() == ["00001", "9007199254740993"]
    assert "\n" in cat.table.note.iloc[0]
    assert cat.table.note.iloc[1] == "# literal data"


def test_mixed_whitespace_header_and_stream_rows(tmp_path):
    path = tmp_path/"cluster.CAT.v1"
    path.write_text("# provenance\n  ra(1) dec(2)\tx(3) y(4) id(5)\n 10 20\t100 200 0001\n 11 21\t110 210 0002\n", encoding="utf-8")
    source = open_catalog(path)
    assert source.format == "whitespace" and source.header
    cat = source.read().with_columns(id_column="id(5)", sky=SkyColumns("ra(1)", "dec(2)", "icrs"))
    assert cat.table["id(5)"].tolist() == ["0001", "0002"]
    np.testing.assert_allclose(cat.coordinates_deg(), [[10, 11], [20, 21]])
    assert [b.source_rows.tolist() for b in source.iter_batches(batch_size=1)] == [[0], [1]]
    assert cat.metadata["original_header"] == ["# provenance"]


def test_duplicate_and_blank_labels_are_lossless_and_collision_safe(tmp_path):
    path = tmp_path/"names.csv"
    path.write_text("SOURCE_ID,SOURCE_ID,SOURCE_ID__2,,column_4\n0001,0002,0003,A,B\n", encoding="utf-8")
    cat = read_catalog(path)
    assert list(cat.table.columns[:-1]) == ["SOURCE_ID", "SOURCE_ID__3", "SOURCE_ID__2", "column_4__2", "column_4"]
    assert cat.table.iloc[0, :5].tolist() == ["0001", "0002", "0003", "A", "B"]
    mapping = cat.metadata["column_name_mapping"]
    assert mapping[1] == {"position": 2, "original": "SOURCE_ID", "name": "SOURCE_ID__3"}
    assert "renamed" in cat.metadata["import_warnings"][0]


def test_header_override_and_explicit_schema_preserve_first_record(tmp_path):
    path = tmp_path/"ambiguous.csv"
    path.write_text("alpha,beta\ngamma,delta\n", encoding="utf-8")
    assert len(read_catalog(path, header=False)) == 2
    assert len(read_catalog(path, header=True)) == 1
    numeric = tmp_path/"numbers.txt"
    numeric.write_text("10 20\n11 21\n", encoding="utf-8")
    cat = read_catalog(numeric)
    assert cat.table.column_1.tolist() == ["10", "11"]
    assert not cat.metadata["header"]
    # Explicit schemas still mean no header unless told otherwise.
    assert len(read_catalog(numeric, names=["x", "y"])) == 2


def test_duplicate_header_recipe_preserves_parsing_choices_and_exact_ids(tmp_path):
    path = tmp_path/"input.data"
    path.write_text("# note\nid;id;mag\n0001;9007199254740993;12.5\n", encoding="utf-8")
    cat = read_catalog(path).with_columns(id_column="id__2")
    assoc = AssociationSet.from_ids({"a": cat})
    recipe = CombinationRecipe.from_catacomb("a.id__2; a.mag+1")
    saved = tmp_path/"recipe.json"
    recipe.save(saved, assoc, sources={"a": describe_source(cat)})
    loaded, bound = CombinationRecipe.load(saved)
    pd.testing.assert_frame_equal(recipe.execute(assoc).table, loaded.execute(bound).table)
    assert bound.catalogs["a"].table.id__2.tolist() == ["9007199254740993"]


def test_preview_is_bounded_and_exposes_renamed_columns(tmp_path):
    path = tmp_path/"large.csv"
    path.write_text("id,id,value\n"+"a,b,1\n"*1000, encoding="utf-8")
    sample = preview_catalog(path, limit=3)
    assert len(sample["preview"]) == 3
    assert sample["preview"].id__2.tolist() == ["b"]*3
    assert sample["metadata"]["column_name_mapping"][1]["position"] == 2


def test_preview_tokenization_matches_reader_quotes_comments_and_blank_rows(tmp_path):
    whitespace = tmp_path/"stars.txt"
    whitespace.write_text('id label ra\n001 "foo bar" 10 # star one\n002 "baz # qux" 11\n', encoding="utf-8")
    cat = read_catalog(whitespace, format="whitespace")
    assert cat.table.label.tolist() == ["foo bar", "baz # qux"]
    whitespace.write_text("001 10 20 # star one\n", encoding="utf-8")
    assert len(read_catalog(whitespace, format="whitespace", names=["id", "ra", "dec"])) == 1
    csv = tmp_path/"blank.csv"
    csv.write_text("id,x\na,1\n   \nb,2\n", encoding="utf-8")
    assert read_catalog(csv).table.id.tolist() == ["a", "b"]


@pytest.mark.parametrize("format, sep", [("csv", ","), ("whitespace", " ")])
def test_explicit_schema_allows_missing_trailing_first_record(tmp_path, format, sep):
    path = tmp_path/"partial.txt"
    path.write_text(f"001{sep}10\n002{sep}11{sep}21\n", encoding="utf-8")
    cat = read_catalog(path, format=format, names=["id", "ra", "dec"], id_column="id")
    assert cat.table.id.tolist() == ["001", "002"]
    assert pd.isna(cat.table.dec.iloc[0])
    assert float(cat.table.dec.iloc[1]) == 21


def test_import_preview_gui_and_field_aspect_preserve_data_and_zoom(tk_root, tmp_path):
    path = tmp_path/"input.v1"
    path.write_text("id x y\na 1 2\nb 3 5\n", encoding="utf-8")
    settings = tmp_path/"ui.json"
    app = CataPackApp(tk.Toplevel(tk_root), paths=(path, path), settings_path=settings)
    def wait():
        until = time.monotonic()+10
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.02)
        assert not app.busy and app.last_error is None
    def walk(widget):
        for child in widget.winfo_children():
            yield child
            yield from walk(child)
    try:
        dialog = app.configure_import("left"); wait()
        button = next(w for w in walk(dialog) if isinstance(w, ttk.Button) and w.cget("text") == "Use settings")
        button.invoke()
        assert app.import_paths["left"] == str(path)
        app.load_catalogs(); wait()
        workspace = app.workspace
        workspace.ax.set_xlim(1.1, 2.1); workspace.ax.set_ylim(2.2, 3.2)
        before = app.left.table.copy()
        limits = [workspace.ax.get_xlim(), workspace.ax.get_ylim()]
        for aspect in ("auto", "equal"):
            workspace.aspect.set(aspect); workspace.set_aspect(); app.root.update()
            assert workspace.ax.get_aspect() == ("auto" if aspect == "auto" else 1.)
            np.testing.assert_allclose([workspace.ax.get_xlim(), workspace.ax.get_ylim()], limits)
            pd.testing.assert_frame_equal(app.left.table, before)
        assert json.loads(settings.read_text())["field_aspect"] == "equal"
        app.fields["left_path"].set("different.csv")
        assert app.catalog_import_options("left") == {}
    finally:
        app._close()
