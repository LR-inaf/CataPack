"""Known-truth scale check: both inputs exceed the initial 100k requirement."""
import numpy as np
import pandas as pd
from astropy import units as u

from catapack import Catalog, SkyColumns, crossmatch


def test_one_hundred_thousand_known_pairs():
    n = 100_000
    index = np.arange(n)
    table = pd.DataFrame({"id": index, "ra": 10 + (index % 1000) * .001,
                          "dec": -30 + (index // 1000) * .001})
    left = Catalog.from_dataframe(table, id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    table["ra"] += .01 / 3600
    right = Catalog.from_dataframe(table, id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    result = crossmatch(left, right, radius=.1*u.arcsec, batch_size=10_000)
    assert len(result.matches) == n
    assert np.array_equal(result.matches.left_row, result.matches.right_row)
    assert result.unmatched_left.empty and result.unmatched_right.empty


def test_three_catalog_combination_100k_in_blocks():
    from catapack import AssociationSet, CombinationRecipe
    n = 100_000
    index = np.arange(n)
    base = 15+index/100_000
    cats = {}
    for i, alias in enumerate(("a", "b", "c")):
        table = pd.DataFrame({"id": index[::-1] if i == 1 else index,
                              "mag": (base[::-1] if i == 1 else base)+i*.1,
                              "err": np.full(n, .1)})
        cats[alias] = Catalog.from_dataframe(table, id_column="id")
    associations = AssociationSet.from_ids(cats)
    recipe = CombinationRecipe.from_catacomb("WAVE(mag:err); STDEV(mag)", names=["mean", "scatter"], detail_columns=True)
    count = 0
    plan = recipe.inspect(associations, batch_size=2048, working_memory_mb=8)
    for block in recipe.iter_batches(associations, batch_size=2048, working_memory_mb=8):
        assert len(block) <= plan["batch_size"]
        np.testing.assert_allclose(block.table["mean"], base[block.source_rows]+.1, atol=1e-12)
        np.testing.assert_allclose(block.table.scatter, .1, atol=1e-12)
        assert block.table["mean.__stat1_n_used"].eq(3).all()
        count += len(block)
    assert count == n
