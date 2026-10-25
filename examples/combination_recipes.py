"""Reproducible API/CLI recipes: three synthetic catalogs, optional real field.

Run from the project root:
    python examples/combination_recipes.py
    python examples/combination_recipes.py --real
Outputs are protected; choose a fresh --output directory to rerun.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from astropy import units as u

from catapack import (AssociationSet, Catalog, CombinationRecipe, SkyColumns,
                      crossmatch, read_catalog, read_export, write_catalog)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("outputs/v04"))
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    catalogs, sources = {}, {}
    for alias, ids, mags in (("a", ["s1", "s2", "s3"], [18., 19., 20.]),
                              ("b", ["s3", "s1", "s4"], [20.2, 18.1, 21.]),
                              ("c", ["s2", "s1"], [19.1, 17.9])):
        cat = Catalog.from_dataframe(pd.DataFrame({"id": ids, "V": mags, "errV": [.1]*len(ids)}),
                                     id_column="id", metadata={"units": {"V": "mag", "errV": "mag"}})
        catalogs[alias] = cat
        file = output/f"synthetic_{alias}.parquet"
        write_catalog(cat, file)
        sources[alias] = {"path": file.name, "exported": True}
    associated = AssociationSet.from_ids(catalogs, join="outer")
    recipe = CombinationRecipe([
        {"name": "first_V", "expression": "V_[1-3]"},
        {"name": "mean_V", "expression": "WAVE(V_[1-3]:errV_[1-3])"},
        {"name": "flux_mean_V", "photometry": {"values": ["a.V", "b.V", "c.V"],
            "errors": ["a.errV", "b.errV", "c.errV"], "band": "V", "system": "synthetic Vega",
            "comparable": True, "space": "flux", "min_count": 2}},
        {"name": "n_catalogs", "expression": "N_PRESENT"}], selection="IN2")
    recipe.save(output/"synthetic_recipe.json", associated, sources=sources)
    result = recipe.execute(associated, batch_size=2)
    result.write(output/"synthetic_result.parquet")
    np.testing.assert_allclose(result.table.mean_V, [18., 19.05, 20.1])
    reopened, bound = CombinationRecipe.load(output/"synthetic_recipe.json")
    pd.testing.assert_frame_equal(reopened.execute(bound, batch_size=1).table, result.table)
    recipe.write_dataset(associated, output/"synthetic_blocks", batch_size=1)
    summary = {"synthetic": result.summary}
    if args.real:
        root = Path(__file__).resolve().parents[1]
        a_sky = SkyColumns("ra", "dec", "icrs")  # effective epoch still requires clarification
        b_sky = SkyColumns("ra", "dec", "icrs", epoch="J2015.0")
        a = read_catalog(root/"47Tuc_200.csv", id_column="source_id", sky=a_sky)
        b = read_catalog(root/"hugs_cat.txt", profile="hugs", sky=b_sky)
        match = crossmatch(a, b, radius=.3*u.arcsec, policy="unique")
        real = AssociationSet.from_links({"a": a, "b": b}, {"b": match}, join="common")
        recipe = CombinationRecipe([
            {"name": "gaia_id", "expression": "a.source_id"},
            {"name": "Gaia_G", "expression": "a.phot_g_mean_mag", "unit": "mag"},
            {"name": "HST_F606W", "expression": "b.F606W_mag", "unit": "mag"},
            {"name": "HST_F814W", "expression": "b.F814W_mag", "unit": "mag"},
            {"name": "HST_F606W_minus_F814W", "expression": "b.F606W_mag-b.F814W_mag", "unit": "mag"}])
        sources = {"a": {"path": str(root/"47Tuc_200.csv"), "options": {"id_column": "source_id", "sky": asdict(a_sky)}},
                   "b": {"path": str(root/"hugs_cat.txt"), "options": {"profile": "hugs", "sky": asdict(b_sky)}}}
        recipe.save(output/"47tuc_recipe.json", real, sources=sources)
        result = recipe.execute(real, batch_size=1000, working_memory_mb=32)
        result.write(output/"47tuc_combined.parquet")
        recipe.write_dataset(real, output/"47tuc_blocks", batch_size=1000)
        summary["real"] = {"matching": match.summary(), "combination": result.summary}
    (output/"validation.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v.get("objects_output", v.get("combination", {}).get("objects_output")) for k,v in summary.items()}))


if __name__ == "__main__":
    main()
