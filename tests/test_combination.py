import json

import numpy as np
import pandas as pd
import pytest

from catapack import (AssociationSet, Catalog, CombinationError, CombinationRecipe,
                      CancelledError, write_catalog)


def catalogs():
    def cat(ids, mag):
        return Catalog.from_dataframe(pd.DataFrame({"id": ids, "mag": mag, "err": [.2]*len(ids)}), id_column="id")
    return {"a": cat(["a", "b", "c"], [10., 12., 14.]),
            "b": cat(["a", "b", "d"], [11., np.nan, 16.]),
            "c": cat(["c", "a"], [15., 12.])}


def test_reference_common_outer_and_id_conflicts():
    cats = catalogs()
    links = {"b": np.array([[0, 0], [1, 1]]), "c": np.array([[0, 1], [2, 0]])}
    ref = AssociationSet.from_links(cats, links)
    assert ref.indices.to_numpy().tolist() == [[0, 0, 1], [1, 1, -1], [2, -1, 0]]
    assert len(AssociationSet.from_links(cats, links, join="common")) == 1
    assert len(AssociationSet.from_links(cats, links, join="outer")) == 4
    ids = AssociationSet.from_ids(cats, join="outer")
    assert ids.indices.to_numpy().tolist()[-1] == [-1, 2, -1]
    with pytest.raises(CombinationError, match="ambiguous"):
        AssociationSet.from_links(cats, {**links, "b": np.array([[0, 0], [0, 1]])})
    cats["a"].table.loc[1, "id"] = "a"
    with pytest.raises(CombinationError, match="unique IDs"):
        AssociationSet.from_ids(cats)
    # Explicit links remain safe when external IDs repeat.
    assert len(AssociationSet.from_links(cats, links)) == 3


def test_legacy_lists_weighting_ranges_presence_and_diagnostics():
    assoc = AssociationSet.from_ids(catalogs(), join="outer")
    recipe = CombinationRecipe.from_catacomb(
        "ID; NS; mag_[1-3]; AVE(mag_[1-3]); WAVE(C2_[1-3]:C3_[1-3]); STDEV(mag); STERR(mag)",
        names=["legacy_id", "mask", "first", "mean", "weighted", "scatter", "sem"],
        selection="IN2_[1-3] && !(a.mag > 13)", detail_columns=True)
    result = recipe.execute(assoc, batch_size=1)
    assert result.table.object_id.tolist() == ["0", "1"]
    np.testing.assert_allclose(result.table["first"], [10, 12])
    np.testing.assert_allclose(result.table["mean"], [11, 12])
    np.testing.assert_allclose(result.table.weighted, [11, 12])
    np.testing.assert_allclose(result.table.scatter.iloc[0], 1.)
    np.testing.assert_allclose(result.table["sem"].iloc[0], 1/np.sqrt(3))
    assert result.table["mask"].tolist() == [7, 3]
    assert result.table["mean.__stat1_n_used"].tolist() == [3, 1]
    # Historical next-physical-column convention for implicit uncertainties.
    implicit = CombinationRecipe.from_catacomb("WAVE(mag)").execute(assoc)
    np.testing.assert_allclose(implicit.table.column_1, [11, 12, 14.5, 16])


def test_independent_weighted_expected_and_invalid_errors():
    cats = catalogs()
    cats["b"].table["err"] = [.4, 0, .1]
    assoc = AssociationSet.from_ids(cats)
    r = CombinationRecipe.from_catacomb("WAVE(a.mag,b.mag:a.err,b.err); WSTERR(a.mag,b.mag:a.err,b.err)").execute(assoc)
    np.testing.assert_allclose(r.table.column_1, [10.2, 12., 14.])
    np.testing.assert_allclose(r.table.column_2.iloc[0], np.sqrt(1/(25+6.25)))


@pytest.mark.parametrize("expression", ["__import__('os')", "a.mag[0]", "a.mag.__class__", "AVE(a.mag: b.err)",
    "WAVE(a.mag,b.mag:a.err)", "unknown", "C0_1", "mag_[0-2]", "IN4", "SQRT()", "a.mag +", "1e999"])
def test_parser_rejects_bad_input(expression):
    with pytest.raises(CombinationError):
        CombinationRecipe.from_catacomb(expression).execute(AssociationSet.from_ids(catalogs()))


def test_precedence_domain_strings_and_units():
    cats = catalogs()
    cats["a"].metadata["units"] = {"mag": "mag", "err": "mag"}
    cats["b"].metadata["units"] = {"mag": "mag", "err": "mag"}
    assoc = AssociationSet.from_ids(cats)
    r = CombinationRecipe.from_catacomb("2+3*4; 2^3^2; SQRT(-1); a.id; a.mag-b.mag").execute(assoc)
    assert r.table.column_1.tolist() == [14]*3
    assert r.table.column_2.tolist() == [64]*3  # C left-associative power
    assert r.table.column_3.isna().all()
    assert r.table.column_4.tolist() == ["a", "b", "c"]
    assert r.catalog.metadata["units"]["column_5"] == "mag"
    cats["b"].metadata["units"]["mag"] = "deg"
    with pytest.raises(CombinationError, match="Incompatible units"):
        CombinationRecipe.from_catacomb("a.mag-b.mag").execute(assoc)
    with pytest.raises(CombinationError, match="strings"):
        CombinationRecipe.from_catacomb("a.id+1").execute(assoc)


def test_photometry_returns_used_masks_and_errors_without_declarations():
    assoc = AssociationSet.from_ids(catalogs())
    config = {"values": ["a.mag", "b.mag"], "errors": ["a.err", "b.err"],
              "band": "V", "system": "Vega", "comparable": True, "min_count": 2, "space": "flux"}
    recipe = CombinationRecipe([{"name": "V", "photometry": config}], detail_columns=True)
    result = recipe.execute(assoc, batch_size=1)
    expected = -2.5*np.log10((10**(-4)/(.2*10**(-4))**2+10**(-4.4)/(.2*10**(-4.4))**2)/
                             (1/(.2*10**(-4))**2+1/(.2*10**(-4.4))**2))
    np.testing.assert_allclose(result.table.V.iloc[0], expected)
    assert result.table.V.iloc[1:].isna().all()
    assert result.table["V.__n_used"].tolist() == [2, 1, 1]
    assert result.table["V_ERR"].iloc[1:].isna().all() and np.isfinite(result.table["V_ERR"].iloc[0])
    # Band/system labels are optional documentation: choosing comparable measurements is the user's call.
    bare = {k: v for k, v in config.items() if k not in ("band", "system", "comparable")}
    again = CombinationRecipe([{"name": "V", "photometry": bare}]).execute(assoc, batch_size=1)
    pd.testing.assert_series_equal(again.table.V, result.table.V)


def test_recipe_roundtrip_binding_changes_and_empty(tmp_path):
    cats = catalogs()
    assoc = AssociationSet.from_ids(cats)
    recipe = CombinationRecipe.from_catacomb("AVE(mag);a.id")
    path = tmp_path/"recipe.json"
    recipe.save(path, assoc)
    loaded, bound = CombinationRecipe.load(path, catalogs=cats)
    pd.testing.assert_frame_equal(loaded.execute(bound).table, recipe.execute(assoc, batch_size=1).table)
    with pytest.raises(FileExistsError):
        recipe.save(path)
    cats["a"].table.loc[0, "mag"] += 1
    with pytest.raises(CombinationError, match="changed"):
        CombinationRecipe.load(path, catalogs=cats)
    empty = AssociationSet.from_links({"a": cats["a"], "b": cats["b"]}, {"b": []}, join="common")
    assert len(recipe.execute(empty).table) == 0


def test_saved_sources_reopen_cli_style_and_budget(tmp_path):
    cats = catalogs()
    sources = {}
    for alias, cat in cats.items():
        file = tmp_path/f"{alias}.csv"
        write_catalog(cat, file)
        sources[alias] = {"path": file.name, "exported": True}
    assoc = AssociationSet.from_ids(cats)
    recipe = CombinationRecipe.from_catacomb("AVE(mag)")
    path = tmp_path/"recipe.json"
    recipe.save(path, assoc, sources=sources)
    loaded, bound = CombinationRecipe.load(path)
    pd.testing.assert_frame_equal(loaded.execute(bound).table, recipe.execute(assoc).table)
    batches = list(recipe.iter_batches(assoc, working_memory_mb=.01))
    assert sum(map(len, batches)) == 3
    with pytest.raises(CancelledError):
        list(recipe.iter_batches(assoc, cancel=lambda: True))
    with pytest.raises(CombinationError, match="too small"):
        recipe.inspect(assoc, working_memory_mb=1e-9)


def test_streaming_is_equal_to_collected_and_preserves_existing_output(tmp_path):
    from catapack import read_export
    assoc = AssociationSet.from_ids(catalogs(), join="outer")
    recipe = CombinationRecipe.from_catacomb("AVE(mag); WSTERR(mag:err)")
    destination = tmp_path/"dataset"
    manifest = recipe.write_dataset(assoc, destination, format="csv", batch_size=1)
    assert manifest["objects_output"] == 4
    blocks = [read_export(destination/p["path"]).table for p in manifest["parts"]]
    pd.testing.assert_frame_equal(pd.concat(blocks, ignore_index=True), recipe.execute(assoc).table, check_dtype=False)
    with pytest.raises(FileExistsError):
        recipe.write_dataset(assoc, destination, format="csv")
    assert json.loads((destination/"manifest.json").read_text())["complete"]
    with pytest.raises(CancelledError):
        recipe.write_dataset(assoc, tmp_path/"cancelled", format="csv", cancel=lambda: True)
    assert not (tmp_path/"cancelled").exists()


def test_presence_beyond_64_catalogs_and_quoted_columns():
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["x"], "mag special": [12.]}), id_column="id")
    assoc = AssociationSet.from_ids({f"cat{i}": cat for i in range(70)})
    result = CombinationRecipe.from_catacomb("NS; `cat0.mag special`; N_PRESENT", selection="IN70").execute(assoc)
    assert result.table.column_1.iloc[0] == str(2**70-1)
    assert result.table.column_2.iloc[0] == 12
    assert result.table.column_3.iloc[0] == 70


def test_historical_integer_membership_and_prefix_not_equal():
    assoc = AssociationSet.from_ids(catalogs(), join="outer")
    recipe = CombinationRecipe.from_catacomb("a.id,b.id,c.id", selection="1 && !=(3)")
    assert recipe.execute(assoc).table.column_1.tolist() == ["b"]
    modern = CombinationRecipe.from_catacomb("ID", selection="a.mag != 12 && a.mag < 20")
    assert modern.execute(assoc).table.object_id.tolist() == ["0", "2"]


def test_integer_extraction_is_exact_with_missing_rows(tmp_path):
    from catapack import read_export
    cats = catalogs()
    big = 2**63+21
    cats["b"].table["large_integer"] = pd.array([big, big+1, big+2], dtype="UInt64")
    assoc = AssociationSet.from_ids(cats)
    result = CombinationRecipe.from_catacomb("b.large_integer; NS").execute(assoc)
    assert result.table.column_1.iloc[0] == big
    assert result.table.column_1.iloc[1] == big+1
    assert pd.isna(result.table.column_1.iloc[2])
    result.write(tmp_path/"exact.h5")
    assert read_export(tmp_path/"exact.h5").table.column_1.iloc[0] == big


def test_cli_recipe_and_expression_override(tmp_path, capsys):
    from catapack import read_export
    from catapack.cli import main
    cats = catalogs()
    sources = {}
    for alias, cat in cats.items():
        name = f"{alias}.csv"
        write_catalog(cat, tmp_path/name)
        sources[alias] = {"path": name, "exported": True}
    recipe = CombinationRecipe.from_catacomb("AVE(mag)")
    file = tmp_path/"recipe.json"
    recipe.save(file, AssociationSet.from_ids(cats), sources=sources)
    assert main(["run-recipe", str(file), "--inspect"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["required_columns"]["a"] == ["mag"]
    output = tmp_path/"result.csv"
    assert main(["run-recipe", str(file), str(output), "--expression", "a.mag-b.mag", "--names", "difference"]) == 0
    assert read_export(output).table.difference.iloc[0] == -1
    assert main(["run-recipe", str(file), str(tmp_path/"parts"), "--stream", "--part-format", "csv", "--batch-size", "1"]) == 0
    assert (tmp_path/"parts"/"manifest.json").exists()


def test_detail_columns_are_opt_in_and_saved_with_the_recipe(tmp_path):
    assoc = AssociationSet.from_ids(catalogs())
    spec = [{"name": "mean", "expression": "AVE(a.mag, b.mag)"}]
    compact = CombinationRecipe(spec).execute(assoc, batch_size=1).table
    assert list(compact) == ["object_id", "a.__id", "b.__id", "c.__id", "mean"]
    detailed = CombinationRecipe(spec, detail_columns=True).execute(assoc, batch_size=1)
    assert {"a.__row", "c.__row", "mean.__stat1_value", "mean.__stat1_n_used"} <= set(detailed.table)
    assert CombinationRecipe(**CombinationRecipe(spec, detail_columns=True).to_dict()).detail_columns
    with pytest.raises(CombinationError):
        CombinationRecipe(spec, detail_columns="yes")
