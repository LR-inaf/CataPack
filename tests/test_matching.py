import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from astropy.coordinates import SkyCoord

from catapack import (Catalog, SkyColumns, crossmatch, MatchError,
                      CandidateLimitError, CancelledError)


def catalog(ra, dec=None, ids=None, epoch=None):
    return Catalog.from_dataframe(pd.DataFrame({"id": ids if ids is not None else [str(i) for i in range(len(ra))],
                                               "ra": ra, "dec": dec if dec is not None else np.zeros(len(ra))}),
                                  id_column="id", sky=SkyColumns("ra", "dec", "icrs", epoch=epoch))


def test_spherical_search_matches_independent_astropy_oracle():
    rng = np.random.default_rng(75)
    ra = rng.uniform(0, 360, 70)
    dec = rng.uniform(-89, 89, 70)
    a = catalog(ra, dec)
    b = catalog(np.r_[ra[:40] + 1e-5, rng.uniform(0, 360, 20)],
                np.r_[dec[:40] - 2e-5, rng.uniform(-89, 89, 20)])
    result = crossmatch(a, b, radius=1 * u.arcsec, policy="all", batch_size=7)
    distances = SkyCoord(ra[:, None] * u.deg, dec[:, None] * u.deg).separation(
        SkyCoord(b.table.ra.to_numpy()[None, :] * u.deg, b.table.dec.to_numpy()[None, :] * u.deg)).arcsec
    expected = set(zip(*np.where(distances <= 1)))
    actual = set(zip(result.matches.left_index, result.matches.right_index))
    assert actual == expected
    for pair in result.matches.itertuples():
        assert pair.separation_arcsec == pytest.approx(distances[pair.left_index, pair.right_index], abs=1e-8)


def test_ra_wrap_and_poles():
    a, b = catalog([359.99999, 0], [0, 90]), catalog([0.00001, 180], [0, 90])
    result = crossmatch(a, b, radius=.1 * u.arcsec)
    assert len(result.matches) == 2
    assert result.matches.separation_arcsec.max() == pytest.approx(.072, abs=1e-7)


def test_ambiguity_policies_and_duplicates():
    a = catalog([0, .9 / 3600], ids=["repeated", "repeated"])
    b = catalog([.4 / 3600, 360 - .5 / 3600])
    conservative = crossmatch(a, b, radius=1 * u.arcsec)
    assert len(conservative.candidates) == 3
    assert conservative.matches.empty
    assert set(conservative.unmatched_left.reason) == {"ambiguous"}
    greedy = crossmatch(a, b, radius=1 * u.arcsec, policy="greedy")
    assert len(greedy.matches) == 1
    assert greedy.matches.iloc[0].left_index == 0
    assert len(crossmatch(a, b, radius=1 * u.arcsec, policy="all").matches) == 3


def test_batching_subsets_and_stable_ties():
    a, b = catalog([0, 0], ids=["a", "b"]), catalog([0, 0], ids=["x", "y"])
    expected = crossmatch(a, b, radius=1 * u.arcsec, policy="greedy", batch_size=1)
    reversed_result = crossmatch(a.take([1, 0]), b.take([1, 0]), radius=1 * u.arcsec, policy="greedy")
    assert list(zip(expected.matches.left_row, expected.matches.right_row)) == [(0, 0), (1, 1)]
    assert list(zip(reversed_result.matches.left_row, reversed_result.matches.right_row)) == [(0, 0), (1, 1)]
    assert reversed_result.joined()["left.id"].tolist() == ["a", "b"]


def test_empty_no_match_and_invalid_rows():
    a = catalog([0, np.nan])
    with pytest.raises(MatchError):
        crossmatch(a, catalog([0]), radius=1 * u.arcsec)
    result = crossmatch(a, catalog([0]), radius=1 * u.arcsec, invalid="exclude")
    assert len(result.matches) == 1
    assert result.unmatched_left.iloc[0].reason == "invalid_coordinates"
    assert crossmatch(catalog([]), catalog([0]), radius=1 * u.arcsec).matches.empty
    assert crossmatch(catalog([0]), catalog([]), radius=1 * u.arcsec).unmatched_left.iloc[0].reason == "no_candidate"
    assert crossmatch(catalog([0]), catalog([180]), radius=1 * u.arcsec).matches.empty


@pytest.mark.parametrize("radius", [1, 0*u.arcsec, -1*u.arcsec, np.nan*u.arcsec, 181*u.deg, 1*u.m, [1, 2]*u.arcsec])
def test_radius_validation(radius):
    with pytest.raises(MatchError):
        crossmatch(catalog([0]), catalog([0]), radius=radius)


def test_budget_progress_cancellation_and_no_mutation():
    a, b = catalog([0, 0]), catalog([0, 0])
    before = a.table.copy(deep=True)
    with pytest.raises(CandidateLimitError):
        crossmatch(a, b, radius=1*u.arcsec, max_candidates=3)
    with pytest.raises(CancelledError):
        crossmatch(a, b, radius=1*u.arcsec, cancel=lambda: True)
    progress = []
    result = crossmatch(a, b, radius=1*u.arcsec, progress=lambda done, total: progress.append((done, total)))
    assert progress == [(0, 2), (2, 2)]
    assert result.config["epoch_propagated"] is False
    pd.testing.assert_frame_equal(a.table, before)


def test_angular_units_and_output_protection(tmp_path):
    a = Catalog.from_dataframe(pd.DataFrame({"id": ["a"], "hours": [1.0], "radians": [0.0]}),
                               id_column="id", sky=SkyColumns("hours", "radians", "icrs", "hourangle", "rad"))
    result = crossmatch(a, catalog([15]), radius=.1*u.arcsec)
    assert len(result.matches) == 1
    result.write(tmp_path)
    with pytest.raises(FileExistsError):
        result.write(tmp_path)


def test_periodic_ra_conventions_match_in_memory_and_on_disk(tmp_path):
    """Regression: RA in [-180, 180) or exactly 360 deg is a valid sky position."""
    from catapack import crossmatch_to_disk
    a = catalog([-1e-4, 10.0, 360.0])
    b = catalog([359.9999, 10.0, 0.0])
    memory = crossmatch(a, b, radius=.1 * u.arcsec)
    assert len(memory.matches) == 3
    disk = crossmatch_to_disk(a, b, tmp_path / "disk", radius=.1 * u.arcsec)
    assert disk.summary()["accepted_pairs"] == 3
