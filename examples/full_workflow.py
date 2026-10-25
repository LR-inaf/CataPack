"""Real data: three binary formats, celestial matches, plate validation, photometry.

The measured associations are exploratory. The fitted HUGS pixel→TAN model is
validated on held-out pairs; it does not independently establish Gaia/HST truth.
Photometry is demonstrated on TWO SYNTHETIC repeated F606W measurements, never
by averaging Gaia G with an HST band.
"""
from pathlib import Path
import json

import numpy as np
import pandas as pd
from astropy import units as u

import catapack as cp


def run(root, output):
    root, output = Path(root), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    gaia = cp.read_catalog(root/"47Tuc_200.csv", id_column="source_id", sky=cp.SkyColumns("ra", "dec", "icrs"))
    hugs = cp.read_catalog(root/"hugs_cat.txt", profile="hugs", sky=cp.SkyColumns("ra", "dec", "icrs", epoch="J2015.0"))
    roundtrips = {}
    for extension in ("fits", "parquet", "h5"):
        path = output/f"hugs.{extension}"
        cp.write_catalog(hugs, path, overwrite=True)
        restored = cp.read_export(path)
        pd.testing.assert_frame_equal(hugs.table, restored.table)
        np.testing.assert_array_equal(hugs.source_rows, restored.source_rows)
        roundtrips[extension] = {"rows": len(restored), "bytes": path.stat().st_size}
    matches = cp.crossmatch(gaia, hugs, radius=.3*u.arcsec)
    pairs = matches.matches
    xy = hugs.table.iloc[pairs.right_index.to_numpy()][["x", "y"]].to_numpy(float)
    all_tan, plane = cp.project_sky(gaia)
    target = all_tan[pairs.left_index.to_numpy()]
    train = np.arange(len(pairs)) % 4 != 0
    plate = cp.fit_transform(xy[train], target[train], degree=2, unit="arcsec")
    plate.model.reference_plane = plane
    holdout = plate.model.apply(xy[~train])-target[~train]
    # Exercise triangle initialization on corresponding input sets WITHOUT IDs
    # and with reference order deliberately shuffled, then refine all pairs.
    subset = np.linspace(0, len(xy)-1, 90, dtype=int)
    reference_order = np.random.default_rng(47).permutation(len(subset))
    triangle = cp.align(xy[subset], target[subset][reference_order], tolerance=.15,
                        max_stars=50, min_matches=15, degree=2, unit="arcsec", max_trials=2500)
    blind = cp.align(hugs.table[["x", "y"]].to_numpy(float), all_tan, tolerance=.2,
                     max_stars=80, max_trials=3000, min_matches=10, degree=2, unit="arcsec",
                     moving_priority=hugs.table.F606W_mag.to_numpy(float, na_value=np.nan),
                     reference_priority=gaia.table.phot_g_mean_mag.to_numpy(float, na_value=np.nan))
    blind.model.reference_plane = plane
    blind.model.save(output/"blind_triangle_plate.json", overwrite=True)
    blind.pairs.to_csv(output/"blind_triangle_pairs.csv", index=False)
    calibrated = cp.transform(hugs, plate.model)
    ra_dec = plane.unproject(calibrated.table[["x_aligned", "y_aligned"]].to_numpy(float))
    calibrated.table["ra_aligned"], calibrated.table["dec_aligned"] = ra_dec.T
    calibrated.sky = cp.SkyColumns("ra_aligned", "dec_aligned", "icrs")
    calibrated.metadata["tangent_plane"] = {"ra_deg": plane.ra_deg, "dec_deg": plane.dec_deg}
    cp.write_catalog(calibrated, output/"hugs_aligned.parquet", overwrite=True)
    plate.model.save(output/"plate.json", overwrite=True)
    matches.write(output/"matches", overwrite=True)
    base = hugs.table.F606W_mag.dropna().to_numpy()[:1000]
    rng = np.random.default_rng(104)
    repeats = np.column_stack([base+rng.normal(0, .01, len(base)), base+rng.normal(0, .02, len(base))])
    combined = cp.combine_photometry(repeats, errors=np.broadcast_to([.01, .02], repeats.shape),
                                     sigma=None, min_count=2, space="flux")
    combined.table.to_csv(output/"photometry_synthetic_repeats.csv", index=False)
    report = {"version": cp.__version__, "roundtrips": roundtrips, "matching": matches.summary(),
              "plate_training": plate.summary(), "holdout_pairs": int((~train).sum()),
              "holdout_rms_arcsec": np.sqrt(np.mean(holdout**2, axis=0)).tolist(),
              "triangle_subset": triangle.summary(), "blind_triangle_full_catalogs": blind.summary(),
              "synthetic_photometry_rows": len(combined.table),
              "caveat": "No epoch propagation. Blind triangle initialization uses only geometry and explicit brightness ranking; associations are not independently validated astrophysical truth."}
    (output/"validation.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(report, indent=2, allow_nan=False))
    return report


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    run(root, root/"outputs"/"v02")
