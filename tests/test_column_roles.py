import time
import tkinter as tk

import numpy as np
import pandas as pd
import pytest
from astropy.table import Table
from astropy import units as u

from catapack import (Catalog, SkyColumns, read_catalog, open_catalog, write_catalog,
                      AssociationSet, CombinationRecipe, CombinationError, crossmatch)
from catapack.gui_combination import describe_source


@pytest.mark.parametrize("kind", ["csv", "tsv", "fits", "parquet", "h5"])
def test_unmapped_import_and_stable_chunk_ids(tmp_path, kind):
    table = pd.DataFrame({"_catapack_row_id": [4, 5, 6], "x": [1., 2., 3.], "y": [4., 5., 6.]})
    path = tmp_path / ("plain."+kind)
    options = {}
    if kind in ("csv", "tsv"):
        table.to_csv(path, index=False, sep="\t" if kind == "tsv" else ",")
    elif kind == "fits":
        Table.from_pandas(table).write(path)
    elif kind == "parquet":
        table.to_parquet(path)
    else:
        import h5py
        with h5py.File(path, "w") as handle:
            group = handle.create_group("stars")
            for col in table:
                group[col] = table[col].to_numpy()
        options["dataset"] = "stars"
    source = open_catalog(path, **options)
    cat = source.read()
    assert cat.sky is None and cat.metadata["generated_id"]
    assert cat.id_column == "_catapack_row_id_"
    assert cat.table[cat.id_column].tolist() == ["0", "1", "2"]
    chunks = list(source.iter_batches(batch_size=2))
    assert [v for b in chunks for v in b.table[b.id_column]] == ["0", "1", "2"]
    assert cat.take([2, 0]).table[cat.id_column].tolist() == ["2", "0"]
    assert source.inspect(scan=True)["duplicate_id_rows"] == 0
    projected = source.read(columns=[cat.id_column])
    assert projected.table.columns.tolist() == [cat.id_column]
    assert len(projected) == 3
    assert len(source.read(columns=["x"])) == 3


def test_late_id_assignment_is_exact_and_recipes_reload(tmp_path):
    path = tmp_path/"stars.csv"
    path.write_text("source_id,ra,dec,mag\n0000123,10,20,12.5\n9007199254740993,11,21,13.5\n", encoding="utf-8")
    raw = read_catalog(path)
    assert raw.sky is None
    cat = raw.with_columns(id_column="source_id", sky=SkyColumns("ra", "dec", "icrs"))
    assert cat.table.source_id.tolist() == ["0000123", "9007199254740993"]
    assert raw.id_column not in cat.table
    assert cat.source_id == raw.source_id
    assoc = AssociationSet.from_ids({"a": cat})
    recipe = CombinationRecipe.from_catacomb("a.mag+1; AVE(a.mag); a.source_id", selection="a.mag > 13")
    result = recipe.execute(assoc)
    assert result.table.column_1.tolist() == [14.5]
    assert result.table.column_2.tolist() == [13.5]
    assert result.table.column_3.tolist() == ["9007199254740993"]
    for expression in ("a.source_id+1", "AVE(a.source_id)", "(a.source_id,a.source_id)+1"):
        with pytest.raises(CombinationError):
            CombinationRecipe.from_catacomb(expression).execute(assoc)
    saved = tmp_path/"recipe.json"
    recipe.save(saved, assoc, sources={"a": describe_source(cat)})
    loaded, bound = CombinationRecipe.load(saved)
    pd.testing.assert_frame_equal(loaded.execute(bound).table, result.table)
    # Declaring sky coordinates never requires an astronomical source ID.
    sky_only = raw.with_columns(sky=cat.sky)
    assert crossmatch(sky_only, sky_only, radius=.3*u.arcsec).summary()["accepted_pairs"] == 2


def test_local_indices_cannot_silently_join_unrelated_stars(tmp_path):
    a = Catalog.from_dataframe(pd.DataFrame({"x": [3., 4.]}))
    b = Catalog.from_dataframe(pd.DataFrame({"x": [8., 9.]}))
    with pytest.raises(CombinationError, match="local row indices"):
        AssociationSet.from_ids({"a": a, "b": b})
    links = AssociationSet.from_links({"a": a, "b": b}, {"b": np.array([[0, 1]])})
    assert links.indices.b.tolist() == [1, -1]
    path = tmp_path/"export.parquet"
    write_catalog(a, path)
    restored = read_catalog(path)
    assert restored.metadata["generated_id"]
    assert restored.table[restored.id_column].tolist() == ["0", "1"]


def test_empty_and_missing_values_do_not_require_id(tmp_path):
    path = tmp_path/"empty.csv"
    path.write_text("id,ra,dec\n", encoding="utf-8")
    assert len(read_catalog(path)) == 0
    path.write_text("id,ra,dec\n,1,2\n,3,4\n", encoding="utf-8")
    cat = read_catalog(path)
    assert cat.table[cat.id_column].tolist() == ["0", "1"]
    with pytest.raises(ValueError, match="missing"):
        cat.with_columns(id_column="id")


def test_text_measurements_compare_numerically_without_changing_ids(tmp_path):
    path = tmp_path/"values.csv"
    path.write_text("id,v,w\n009,9,10\n010,11,2\n", encoding="utf-8")
    cat = read_catalog(path).with_columns(id_column="id")
    assoc = AssociationSet.from_ids({"a": cat})
    result = CombinationRecipe.from_catacomb("a.id", selection="a.v < a.w").execute(assoc)
    assert result.table.column_1.tolist() == ["009"]
    cat.metadata["units"] = {"v": "m", "w": "cm"}
    result = CombinationRecipe.from_catacomb("a.id", selection="a.v < a.w").execute(assoc)
    assert result.table.empty


@pytest.mark.parametrize("kind", ["fits", "parquet", "h5"])
def test_exported_local_id_can_be_overridden_with_external_id(tmp_path, kind):
    cat = Catalog.from_dataframe(pd.DataFrame({"name": ["a", "b"]}))
    path = tmp_path/("export."+kind)
    write_catalog(cat, path)
    restored = read_catalog(path, id_column="name")
    assert not restored.metadata.get("generated_id")
    assert len(AssociationSet.from_ids({"a": restored})) == 2


@pytest.mark.parametrize("selection, expected", [("a.flag", ["x"]), ("a.zero", ["x"]),
                                               ("!a.flag", ["y"]), ("!a.zero", ["y"])])
def test_lossless_text_quality_flags_preserve_boolean_semantics(tmp_path, selection, expected):
    path = tmp_path/"flags.csv"
    path.write_text("id,flag,zero\nx,True,1\ny,False,0\nz,,\n", encoding="utf-8")
    cat = read_catalog(path).with_columns(id_column="id")
    assoc = AssociationSet.from_ids({"a": cat})
    result = CombinationRecipe.from_catacomb("a.id", selection=selection).execute(assoc)
    assert result.table.column_1.tolist() == expected


def test_headerless_schema_and_late_roles_survive_recipe_reload(tmp_path):
    path = tmp_path/"stars.dat"
    path.write_text("001 10\n002 12\n", encoding="utf-8")
    cat = read_catalog(path, format="whitespace", names=["star", "mag"]).with_columns(id_column="star")
    assoc = AssociationSet.from_ids({"a": cat})
    recipe = CombinationRecipe.from_catacomb("a.mag+1")
    saved = tmp_path/"recipe.json"
    recipe.save(saved, assoc, sources={"a": describe_source(cat)})
    loaded, bound = CombinationRecipe.load(saved)
    assert loaded.execute(bound).table.column_1.tolist() == [11., 13.]


@pytest.mark.parametrize("batch_size", [1, 2, 100])
def test_mixed_text_interpretation_does_not_depend_on_batch_size(tmp_path, batch_size):
    path = tmp_path/"mixed.csv"
    path.write_text("id,flag,v,w\nx,False,9,10\ny,unknown,bad,zzz\nz,0,11,2\n", encoding="utf-8")
    cat = read_catalog(path).with_columns(id_column="id")
    assoc = AssociationSet.from_ids({"a": cat})
    flags = CombinationRecipe.from_catacomb("a.id", selection="a.flag").execute(assoc, batch_size=batch_size)
    assert flags.table.column_1.tolist() == ["y"]
    pairs = CombinationRecipe.from_catacomb("a.id", selection="a.v < a.w").execute(assoc, batch_size=batch_size)
    assert pairs.table.column_1.tolist() == ["x", "y"]


def test_gui_import_then_roles_invalidates_old_results(tk_root, tmp_path):
    from catapack.gui import CataPackApp
    from catapack.gui_columns import apply_roles
    path = tmp_path/"input.csv"
    path.write_text("name,ra,dec\n001,10,20\n002,11,21\n", encoding="utf-8")
    app = CataPackApp(tk.Toplevel(tk_root), paths=(path, path), settings_path=tmp_path/"ui.json")
    def wait():
        until = time.monotonic()+10
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.02)
        assert not app.busy
        assert app.last_error is None
    try:
        assert "left_id" not in app.fields and "left_ra" not in app.fields
        app.load_catalogs(); wait()
        assert app.left.sky is None and app.left.metadata["generated_id"]
        app.result = object()
        app.combinations.extra_catalogs["c"] = app.left
        mapping = {"id_column": "name", "sky": SkyColumns("ra", "dec", "icrs")}
        apply_roles(app, {"left": mapping, "right": mapping, "extra:c": mapping}); wait()
        assert app.left.table.name.tolist() == ["001", "002"]
        assert app.result is None and app.alignment is None
        assert app.combinations.extra_catalogs["c"].sky == mapping["sky"]
        app.match(); wait()
        assert app.result.summary()["accepted_pairs"] == 2
        # Reopening the mapping dialog preserves existing angular units.
        from catapack.gui_columns import choose_columns
        from tkinter import ttk
        sky = SkyColumns("ra", "dec", "icrs", ra_unit="hourangle", epoch="J2015.0")
        app.left = app.left.with_columns(sky=sky)
        window = choose_columns(app); app.root.update()
        def walk(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from walk(widget)
        apply_button = next(w for w in walk(window) if isinstance(w, ttk.Button) and w.cget("text") == "Apply column roles")
        assert apply_button.winfo_viewable()
        # Larger text may make the editor taller than the screen: Apply must stay reachable.
        inspector = app.catalog_layout.inspector
        inspector.reveal(apply_button); app.root.update()
        top = apply_button.winfo_rooty()-inspector.canvas.winfo_rooty()
        assert 0 <= top and top+apply_button.winfo_height() <= inspector.canvas.winfo_height()+1
        apply_button.invoke(); wait()
        assert app.left.sky == sky
    finally:
        app._close()
