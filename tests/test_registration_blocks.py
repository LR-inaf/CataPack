"""Alignment in blocks (data on disk) follows the same rules as in memory, and finds the same pairs."""
import json
import sqlite3

import numpy as np
import pandas as pd
import pytest
from astropy.wcs import WCS

from catapack import (
    AlignmentError,
    Catalog,
    SkyColumns,
    fit_transform,
    register_catalogs,
    register_sources,
)
from catapack.source_registration import order_statistic, streaming_median


def field(n, seed=1, noise=.01, warp=0.):
    """A sky reference and the same stars in pixels; 10 mas of noise, optionally a quadratic distortion."""
    rng = np.random.default_rng(seed)
    wcs = WCS(naxis=2)
    wcs.wcs.crpix, wcs.wcs.cdelt, wcs.wcs.crval = [1000, 1000], [-5e-5, 5e-5], [150., 2.]
    wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    xy, mag = rng.uniform(0, 2000, (n, 2)), rng.uniform(15, 25, n)
    sky = np.asarray(wcs.all_pix2world(xy, 1))+rng.normal(0, noise/3600, (n, 2))
    order = rng.permutation(n)
    bent = xy+warp*((xy-1000)/1000)**2
    reference = Catalog(pd.DataFrame({"ra": sky[:, 0], "dec": sky[:, 1], "mag": mag}), sky=SkyColumns("ra", "dec", "icrs"))
    return Catalog(pd.DataFrame({"x": bent[order, 0], "y": bent[order, 1], "mag": mag[order]})), reference


@pytest.mark.parametrize("n, tolerance, degree, warp", [(3000, .1, 1, 0.), (20000, .4, 1, 0.), (3000, .1, 3, .3)])
def test_blocks_and_memory_agree(tmp_path, n, tolerance, degree, warp):
    """Sparse, dense (a third of the stars have several candidates) and distorted fields."""
    moving, reference = field(n, warp=warp)
    options = {"tolerance": tolerance, "degree": degree, "reference_columns": ("ra", "dec"), "reference_sky": True}
    memory = register_catalogs(moving, reference, moving_priority=moving.table["mag"].to_numpy(),
                               reference_priority=reference.table["mag"].to_numpy(), **options).alignment
    blocks = register_sources(moving, reference, tmp_path/"r", moving_priority="mag", reference_priority="mag",
                              batch_size=n//7, **options)
    pairs = pd.concat(blocks.iter_pairs())
    assert set(zip(pairs.moving_index, pairs.reference_index)) == set(zip(memory.pairs.moving_index,
                                                                          memory.pairs.reference_index))
    xy = moving.table[["x", "y"]].to_numpy()
    assert memory.model.reference_plane.dec_deg == blocks.model.reference_plane.dec_deg
    edge = np.array([[-200., -200.], [2300., 900.]])  # beyond the stars: the same continuation of the model
    np.testing.assert_allclose(blocks.model.apply(np.vstack([xy, edge])), memory.model.apply(np.vstack([xy, edge])),
                               atol=1e-6)  # arcsec: 0.001 mas
    summary, expected = blocks.summary(), memory.summary()
    assert summary["pairs"] == expected["pairs"] and summary["converged"]
    assert summary["rms_x"] == pytest.approx(expected["rms_x"], rel=1e-6)
    saved = pd.read_csv(tmp_path/"r"/"fit_pairs.csv").sort_values("moving_index").reset_index(drop=True)
    inside = memory.pairs.sort_values("moving_index").reset_index(drop=True)
    pd.testing.assert_frame_equal(saved, inside, check_exact=False, atol=1e-6)


def test_clipped_pairs_stay_as_candidates(tmp_path):
    moving, reference = field(3000)
    result = register_sources(moving, reference, tmp_path/"r", tolerance=.1, reference_columns=("ra", "dec"),
                              reference_sky=True, moving_priority="mag", reference_priority="mag")
    summary = result.matches.summary()
    assert summary["config"]["policy"] == "nearest" and summary["clipped_pairs"] > 0
    with sqlite3.connect(tmp_path/"r"/"pairs"/"results.sqlite") as db:
        accepted = db.execute("SELECT COUNT(*) FROM candidates WHERE accepted=1").fetchone()[0]
    db.close()
    assert accepted == summary["accepted_pairs"] == result.summary()["pairs"]
    left = pd.concat(result.matches.iter_batches(kind="candidates"))
    assert set(left.loc[~left.accepted, "reason"]) == {"not used by the fit"}
    assert sorted(p.name for p in (tmp_path/"r").iterdir()) == ["fit_pairs.csv", "model.json", "moving", "pairs",
                                                                "reference", "registration.json"]


def test_unit_and_sample_are_configurable(tmp_path):
    moving, reference = field(2000)
    plane = Catalog(reference.table.assign(x=(reference.table.ra-150)*-3600, y=(reference.table.dec-2)*3600))
    options = {"tolerance": .1, "moving_priority": "mag", "reference_priority": "mag"}
    result = register_sources(moving, plane, tmp_path/"r", unit="mm", **options)
    assert result.model.unit == "mm" and result.summary()["unit"] == "mm"
    with pytest.raises(AlignmentError, match="trial"):
        register_sources(moving, plane, tmp_path/"s", max_stars=300, **options)
    seen = {}
    from catapack import source_registration

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return original(*args, **kwargs)
    original = source_registration.align
    source_registration.align = spy
    try:
        register_sources(moving, plane, tmp_path/"t", max_stars=40, max_trials=500, **options)
    finally:
        source_registration.align = original
    assert seen["max_stars"] == 40 and seen["max_trials"] == 500


def test_initial_model_and_too_few_pairs(tmp_path):
    moving, reference = field(1000)
    plane = Catalog(reference.table.assign(x=(reference.table.ra-150)*-3600, y=(reference.table.dec-2)*3600))
    xy = moving.table[["x", "y"]].to_numpy()
    start = fit_transform(xy, (xy-1000)*[.18, .18], degree=1).model
    result = register_sources(moving, plane, tmp_path/"r", tolerance=.5, initial_model=start)
    assert result.summary()["pairs"] > 950 and json.loads((tmp_path/"r"/"registration.json").read_text())
    far = fit_transform(xy, (xy-1000)*[.18, .18]+1000, degree=1).model
    with pytest.raises(AlignmentError, match="Too few correspondences"):
        register_sources(moving, plane, tmp_path/"s", tolerance=.5, initial_model=far)
    assert [p.name for p in tmp_path.iterdir()] == ["r"]


def test_median_in_blocks_is_exact():
    rng = np.random.default_rng(0)
    for values in (rng.exponential(1, 10001), rng.exponential(1, 10000), np.round(rng.uniform(0, 1, 5000), 1),
                   np.full(5000, 2.5), np.array([3.])):
        def blocks(values=values):
            return iter(np.array_split(values, 7))
        for limit in (10, 100000):  # with a small limit the interval is narrowed in several passes
            assert streaming_median(blocks, len(values), limit=limit) == np.median(values)
            assert order_statistic(blocks, len(values)//3, limit=limit) == np.sort(values)[len(values)//3]
