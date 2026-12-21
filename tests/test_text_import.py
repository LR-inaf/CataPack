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


def test_commented_column_names_are_found_automatically(tmp_path):
    # Common in astronomy: "#   n   RA   Dec   g   r" then a lone "#", then numeric rows.
    path = tmp_path/"sdss.dat"
    path.write_text("#    n           RA          Dec        g         r\n#\n"
                    "     1  181.3419647   52.1426392   17.137   16.421\n"
                    "     2  181.3726044   52.1500359   20.294   20.153\n", encoding="utf-8")
    cat = read_catalog(path)
    assert [c for c in cat.table.columns if not c.startswith("_")] == ["n", "RA", "Dec", "g", "r"]
    assert len(cat) == 2 and cat.metadata["header_line"] == 1
    assert any("comment on line 1" in w for w in cat.metadata["import_warnings"])
    # A comment that is not one label per column is not taken as names.
    other = tmp_path/"notes.dat"
    other.write_text("# made by a pipeline\n1 2 3 4 5\n6 7 8 9 10\n", encoding="utf-8")
    assert read_catalog(other).table.columns[0] == "column_1"
    # Explicit choices still win.
    assert read_catalog(path, header=False).table.columns[0] == "column_1"


def test_hash_n_names_line_is_found_automatically(tmp_path):
    # "#N id x y mag": the N marks the names line (IRAF/DAOPHOT text output and many
    # plain ASCII catalogs); it is not a column name.
    path = tmp_path/"phot.txt"
    path.write_text("#N id x y mag\n1 10.5 20.5 18.1\n2 11.5 21.5 19.2\n", encoding="utf-8")
    cat = read_catalog(path)
    assert [c for c in cat.table.columns if not c.startswith("_")] == ["id", "x", "y", "mag"]
    assert cat.metadata["header_line"] == 1 and not cat.metadata.get("names_mismatch")
    # Names over several "#N ... \" lines, followed by #U units and #F formats lines.
    iraf = tmp_path/"iraf.txt"
    iraf.write_text("#K IRAF = NOAO/IRAFV2.16\n"
                    "#N ID XCENTER YCENTER \\\n"
                    "#N MAG MERR\n"
                    "#U ## pixels pixels mag mag\n"
                    "#F %-9d %-10.3f %-10.3f %-7.3f %-6.3f\n"
                    "1 10.5 20.5 18.1 0.01\n2 11.5 21.5 19.2 0.02\n", encoding="utf-8")
    cat = read_catalog(iraf)
    assert [c for c in cat.table.columns if not c.startswith("_")] == ["ID", "XCENTER", "YCENTER", "MAG", "MERR"]
    assert cat.table["MERR"].astype(float).tolist() == [0.01, 0.02]
    # An explicit names line removes the marker too.
    assert list(read_catalog(path, header_line=1).table.columns[:4]) == ["id", "x", "y", "mag"]
    # The beta tester's catalog first read as "one name too many": N was the marker.
    real = tmp_path/"real.dat"
    real.write_text("#N ID nn RA Dec mag err\n"+ROWS, encoding="utf-8")
    cat = read_catalog(real)
    assert list(cat.table.columns[:6]) == ["ID", "nn", "RA", "Dec", "mag", "err"]
    assert cat.metadata["names_mismatch"] is None
    # A comment that merely starts with N is not a names marker.
    note = tmp_path/"note.txt"
    note.write_text("#Note x y z\n1 2 3\n4 5 6\n", encoding="utf-8")
    assert read_catalog(note).table.columns[0] == "column_1"


def test_header_line_comment_character_and_skipped_lines(tmp_path):
    path = tmp_path/"report.txt"
    path.write_text("Observation log, night 3\n"
                    "% id ra dec mag\n"
                    "% units: - deg deg mag\n"
                    "a 10.0 -5.0 18.1\n"
                    "b 10.1 -5.1 18.2 % saturated\n"
                    "c 10.2 -5.2 18.3\n"
                    "\n"
                    "Total: 3 stars\n", encoding="utf-8")
    options = dict(format="whitespace", comment="%", header_line=2, skip_footer=1)
    cat = read_catalog(path, id_column="id", **options)
    assert cat.table.columns.tolist()[:4] == ["id", "ra", "dec", "mag"]
    assert cat.table.id.tolist() == ["a", "b", "c"] and cat.table.mag.tolist() == [18.1, 18.2, 18.3]
    # Streaming in small batches reads the same records.
    batches = list(open_catalog(path, id_column="id", **options).iter_batches(batch_size=2))
    assert sum(len(b) for b in batches) == 3
    # Skipping lines at the start without a names line: generated names, same records.
    plain = read_catalog(path, format="whitespace", comment="%", skip_lines=1, skip_footer=1)
    assert len(plain) == 3 and plain.table.columns[0] == "column_1"
    # The layout replays from the catalog metadata (combination recipes, sessions).
    source = describe_source(cat)
    assert {k: source["options"][k] for k in ("comment", "header_line", "skip_footer")} == \
        {"comment": "%", "header_line": 2, "skip_footer": 1}
    again = read_catalog(source["path"], **source["options"])
    pd.testing.assert_frame_equal(again.table, cat.table)


@pytest.mark.parametrize("options, message", [
    (dict(header_line=0), "column-names line"),
    (dict(skip_lines=-1), "skip at the start"),
    (dict(skip_footer=5), "No data records remain"),
    (dict(comment="ab"), "comment character"),
    (dict(header_line=1, names=["a", "b"]), "either explicit names"),
    (dict(header_line=2), "No data records after"),
])
def test_text_layout_options_are_validated(tmp_path, options, message):
    path = tmp_path/"small.txt"
    path.write_text("# a b\n1 2\n", encoding="utf-8")
    with pytest.raises(Exception, match=message):
        read_catalog(path, **options)


def test_import_dialog_sets_names_line_skipped_lines_and_comment(tk_root, tmp_path):
    path = tmp_path/"night.txt"
    path.write_text("Observation log\n; id ra dec mag\na 10.0 -5.0 18.1\nb 10.1 -5.1 18.2\nend of table\n", encoding="utf-8")
    app = CataPackApp(tk.Toplevel(tk_root), paths=(path, path), settings_path=tmp_path/"ui.json")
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
        start = next(w for w in walk(dialog) if isinstance(w, tk.Text))
        assert start.get("1.0", "end").splitlines()[1].split() == ["2", ";", "id", "ra", "dec", "mag"]
        entries = [w for w in walk(dialog) if isinstance(w, ttk.Entry) and not isinstance(w, ttk.Combobox)]
        for entry, value in zip(entries, ("2", "", "1", ";")):
            entry.delete(0, "end"); entry.insert(0, value)
        button = lambda text: next(w for w in walk(dialog) if isinstance(w, ttk.Button) and w.cget("text") == text)
        button("Use settings").invoke()  # changed settings need a fresh preview first
        assert dialog.winfo_exists()
        button("Update preview").invoke(); wait()
        button("Use settings").invoke()
        options = app.import_options["left"]
        assert {k: options[k] for k in ("header_line", "skip_footer", "comment")} == {"header_line": 2, "skip_footer": 1, "comment": ";"}
        cat = read_catalog(path, **options)
        assert cat.table.columns.tolist()[:4] == ["id", "ra", "dec", "mag"] and len(cat) == 2
    finally:
        app._close()


NAMES_25 = "ID nn RA Dec mag err flag"  # one name too many for six data columns
ROWS = "1016 83133 15.7942788 -70.8808408 20.90878 0.00960\n89067 89083 15.7823128 -70.8723886 21.00378 0.00920\n"


@pytest.mark.parametrize("text, options, line_kind", [
    ("#"+NAMES_25+"\n"+ROWS, {}, "commented"),
    ("#"+NAMES_25+"\n"+ROWS, dict(comment=None), "first record"),
    (NAMES_25+"\n"+ROWS, {}, "first record"),
    ("#"+NAMES_25+"\n"+ROWS, dict(header_line=1), "commented"),
])
def test_names_line_with_wrong_count_is_not_shifted_onto_the_data(tmp_path, text, options, line_kind):
    path = tmp_path/"cat.dat"
    path.write_text(text, encoding="utf-8")
    cat = read_catalog(path, **options)
    names = [f"column_{i}" for i in range(1, 7)]
    assert [c for c in cat.table.columns if c.startswith("column_")] == names
    assert cat.table["column_3"].astype(float).tolist() == [15.7942788, 15.7823128]
    assert cat.table["column_4"].astype(float).tolist() == [-70.8808408, -70.8723886]
    assert cat.metadata["names_mismatch"] == {"line": 1, "names": 7, "columns": 6}
    warning = next(w for w in cat.metadata["import_warnings"] if "names would land on the wrong columns" in w)
    assert "7 names for 6 data columns" in warning and line_kind in warning and "Column names" in warning


def test_prose_comment_before_the_data_is_not_taken_for_names(tmp_path):
    path = tmp_path/"cat.dat"
    path.write_text("# This catalog was produced by the photometry pipeline of the survey\n"+ROWS, encoding="utf-8")
    cat = read_catalog(path)
    assert cat.metadata["names_mismatch"] is None
    assert not any("wrong columns" in w for w in cat.metadata["import_warnings"])


def test_typed_column_names_fix_a_wrong_names_line(tmp_path):
    names = ["N", "ID", "RA", "Dec", "mag", "err"]
    for text in ("#"+NAMES_25+"\n"+ROWS, NAMES_25+"\n"+ROWS):
        path = tmp_path/"cat.dat"
        path.write_text(text, encoding="utf-8")
        cat = read_catalog(path, names=names, comment=None if not text.startswith("#") else "#")
        assert [c for c in cat.table.columns if c in names] == names and len(cat) == 2
        assert cat.table["RA"].astype(float).tolist() == [15.7942788, 15.7823128]
        assert cat.metadata["names_mismatch"] is None
    assert any("is skipped" in w for w in cat.metadata["import_warnings"])
    with pytest.raises(Exception, match="5 column names given, but the data have 6 columns"):
        read_catalog(path, names=names[:5])
    extra = read_catalog(tmp_path/"cat.dat", names=[*names, "flag"])
    assert extra.table["flag"].isna().all()
    assert any("the last columns stay empty" in w for w in extra.metadata["import_warnings"])


def test_import_dialog_column_names_field_is_parsed():
    from catapack.gui_import import _layout_options, parse_names
    blank = dict(header_line="", skip_lines="", skip_footer="", comment="#")
    assert parse_names(" id, ra ,dec ") == ["id", "ra", "dec"]
    assert parse_names("id ra  dec") == ["id", "ra", "dec"]
    assert parse_names("  ") is None
    assert _layout_options({**blank, "names": "id, ra"}) == {"names": ["id", "ra"]}
    for value, message in (("id,,ra", "empty"), ("id, id", "different")):
        with pytest.raises(ValueError, match=message):
            _layout_options({**blank, "names": value})
    with pytest.raises(ValueError, match="not both"):
        _layout_options({**blank, "header_line": "1", "names": "id ra"})
    with pytest.raises(ValueError, match="whole numbers"):
        _layout_options({**blank, "skip_lines": "x", "names": ""})


def test_import_dialog_warns_and_accepts_typed_column_names(tk_root, tmp_path):
    path = tmp_path/"members.dat"
    path.write_text("#"+NAMES_25+"\n"+ROWS, encoding="utf-8")
    app = CataPackApp(tk.Toplevel(tk_root), paths=(path, path), settings_path=tmp_path/"ui.json")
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
        labels = " ".join(str(w.cget("text")) for w in walk(dialog) if isinstance(w, ttk.Label))
        assert "7 names for 6 data columns" in labels
        names = next(w for w in walk(dialog) if isinstance(w, ttk.Entry) and not isinstance(w, ttk.Combobox)
                     and str(w.cget("textvariable")) and w.winfo_manager() and w.master.winfo_children()[0].cget("text") == "Column names")
        names.insert(0, "N, ID, RA, Dec, mag, err")
        button = lambda text: next(w for w in walk(dialog) if isinstance(w, ttk.Button) and w.cget("text") == text)
        button("Update preview").invoke(); wait()
        button("Use settings").invoke()
        options = app.import_options["left"]
        assert options["names"] == ["N", "ID", "RA", "Dec", "mag", "err"]
        cat = read_catalog(path, **options)
        assert cat.table["Dec"].astype(float).tolist() == [-70.8808408, -70.8723886]
        dialog = app.configure_import("left"); wait()  # the names come back when the dialog is reopened
        assert any(isinstance(w, ttk.Entry) and w.get() == "N, ID, RA, Dec, mag, err" for w in walk(dialog))
        dialog.destroy()
    finally:
        app._close()
