"""Run the public API on the supplied catalogs; outputs require --output.

ICRS is an explicit working assumption for this demonstration. The CSV source
epoch is unknown: no target motions or automatic epoch corrections are used.
Neither the match radius nor accepted pairs constitute a validated truth set.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

from astropy import units as u

import catapack as cp


def run(root: Path, *, radius_arcsec=.3, policy="unique"):
    started = time.perf_counter()
    left = cp.read_catalog(root / "47Tuc_200.csv", id_column="source_id",
                           sky=cp.SkyColumns("ra", "dec", "icrs"))
    right = cp.read_catalog(root / "hugs_cat.txt", profile="hugs",
                            sky=cp.SkyColumns("ra", "dec", "icrs", epoch="J2015.0"))
    loaded = time.perf_counter()
    result = cp.crossmatch(left, right, radius=radius_arcsec*u.arcsec, policy=policy)
    elapsed = {"read_seconds": loaded-started, "match_seconds": time.perf_counter()-loaded}
    return result, elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--radius-arcsec", type=float, default=.3)
    parser.add_argument("--policy", choices=["unique", "greedy", "all"], default="unique")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    result, elapsed = run(args.root, radius_arcsec=args.radius_arcsec, policy=args.policy)
    print(json.dumps({**result.summary(), **elapsed}, indent=2))
    if args.output:
        result.write(args.output, overwrite=args.overwrite)


if __name__ == "__main__":
    main()
