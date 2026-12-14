"""Independent-review regressions: missing integers, flags, types and units."""
import numpy as np
import pandas as pd
import pytest

from catapack import AssociationSet, Catalog, CombinationRecipe, read_export


def make(ids, **columns):
    return Catalog.from_dataframe(pd.DataFrame({"id": ids, **columns}), id_column="id")


def test_missing_integer_arithmetic_and_photometry():
    objects = AssociationSet.from_ids({"a": make(["x", "y"], v=[1, 2], err=[1, 1]),
                                      "b": make(["x"], v=[3], err=[1])})
    recipe = CombinationRecipe.from_catacomb("a.v+b.v; a.v-b.v; b.v+1; b.v*1")
    table = recipe.execute(objects, batch_size=1).table
    assert table.iloc[0][["column_1", "column_2", "column_3", "column_4"]].tolist() == [4., -2., 4., 3.]
    assert table.iloc[1][["column_1", "column_2", "column_3", "column_4"]].isna().all()
    photometry = CombinationRecipe([{"name": "v", "photometry": {
        "values": ["a.v", "b.v"], "errors": ["a.err", "b.err"], "comparable": True,
        "band": "V", "system": "synthetic", "min_count": 1}}])
    np.testing.assert_allclose(photometry.execute(objects, batch_size=1).table.v, [2, 2])


def test_statistic_units_are_independent_of_final_expression():
    catalog = make(["x"], distance=[10.], time=[2.])
    catalog.metadata["units"] = {"distance": "m", "time": "s"}
    objects = AssociationSet.from_ids({"a": catalog})
    result = CombinationRecipe.from_catacomb("AVE(a.distance)^2; AVE(a.distance)/AVE(a.time)",
                                             detail_columns=True).execute(objects)
    units = result.catalog.metadata["units"]
    assert units["column_1"] == "m2"
    assert units["column_1.__stat1_value"] == "m"
    assert units["column_2"] == "m / s"
    assert units["column_2.__stat1_scatter"] == "m"
    assert units["column_2.__stat2_error"] == "s"
    assert result.table["column_1.__stat1_value"].iloc[0] == 10


def test_fallback_has_stable_integer_schema_in_empty_and_missing_blocks(tmp_path):
    objects = AssociationSet.from_ids({"a": make(["x", "y", "z"]), "b": make(["y"], n=[2]), "c": make(["z"], n=[3])})
    recipe = CombinationRecipe.from_catacomb("b.n,c.n")
    single = recipe.execute(objects, batch_size=1).table
    large = recipe.execute(objects, batch_size=100).table
    pd.testing.assert_frame_equal(single, large)
    assert str(single.column_1.dtype) == "Int64"
    manifest = recipe.write_dataset(objects, tmp_path/"parts", batch_size=1)
    blocks = [read_export(tmp_path/"parts"/p["path"]).table for p in manifest["parts"]]
    assert {str(b.column_1.dtype) for b in blocks} == {"Int64"}
    pd.testing.assert_frame_equal(pd.concat(blocks, ignore_index=True), large)
    assert str(recipe.execute(objects, limit=0).table.column_1.dtype) == "Int64"


@pytest.mark.parametrize("selection,expected", [("a.flag", ["0"]), ("!a.flag", ["1"]),
                                                ("a.flag && IN1", ["0"]), ("!!a.flag", ["0"])])
def test_missing_boolean_flags_do_not_crash_or_select_unknown(selection, expected):
    cat = make(["x", "y", "z"], flag=pd.array([True, False, pd.NA], dtype="boolean"))
    objects = AssociationSet.from_ids({"a": cat})
    result = CombinationRecipe.from_catacomb("a.flag", selection=selection).execute(objects, batch_size=1)
    assert result.table.object_id.tolist() == expected
    assert str(result.table.column_1.dtype) == "boolean"


def test_missing_integer_unit_conversion_and_fractional_fallback(tmp_path):
    a = make(["x", "y"], v=[1, 2]); a.metadata["units"] = {"v": "m"}
    b = make(["x"], v=[30]); b.metadata["units"] = {"v": "cm"}
    objects = AssociationSet.from_ids({"a": a, "b": b})
    recipe = CombinationRecipe.from_catacomb("a.v+b.v; AVE(a.v,b.v); a.v,b.v")
    result = recipe.execute(objects, batch_size=1)
    np.testing.assert_allclose(result.table.column_1, [1.3, np.nan])
    np.testing.assert_allclose(result.table.column_2, [.65, 2])
    np.testing.assert_allclose(result.table.column_3, [1, 2])
    converted = CombinationRecipe([{"name": "meters", "expression": "b.v", "unit": "m"}]).execute(objects, batch_size=1)
    np.testing.assert_allclose(converted.table.meters, [.3, np.nan])
    a = a.take([0])
    b = make(["x", "y"], v=[20, 30]); b.metadata["units"] = {"v": "cm"}
    objects = AssociationSet.from_ids({"a": a, "b": b}, join="outer")
    recipe = CombinationRecipe.from_catacomb("a.v,b.v")
    single = recipe.execute(objects, batch_size=1).table
    np.testing.assert_allclose(single.column_1, [1, .3])
    pd.testing.assert_frame_equal(single, recipe.execute(objects, batch_size=100).table)
    manifest = recipe.write_dataset(objects, tmp_path/"fractional", batch_size=1)
    assert {str(read_export(tmp_path/"fractional"/p["path"]).table.column_1.dtype) for p in manifest["parts"]} == {"float64"}


def test_derived_catalog_identity_is_unique_per_execution_and_shared_by_its_blocks(tmp_path):
    from catapack import ControlPairs, AlignmentError
    objects = AssociationSet.from_ids({"a": make(["x", "y"], v=[1., 2.])})
    recipe = CombinationRecipe.from_catacomb("a.v")
    first = recipe.execute(objects).catalog
    second = recipe.execute(objects).catalog
    assert first.source_id != second.source_id
    blocks = list(recipe.iter_batches(objects, batch_size=1))
    assert blocks[0].source_id == blocks[1].source_id
    controls = ControlPairs(); controls.add(0, 0)
    controls.save(tmp_path/"controls.json", first, first)
    with pytest.raises(AlignmentError, match="different catalog sources"):
        ControlPairs.load(tmp_path/"controls.json", second, second)
