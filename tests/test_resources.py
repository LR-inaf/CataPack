"""Working memory: automatic from the RAM or the job's limit, adjustable, never changing results."""
import numpy as np
import pandas as pd
import pytest
from astropy import units as u

import catapack
from catapack import (
    Catalog,
    SkyColumns,
    crossmatch,
    crossmatch_to_disk,
    open_catalog,
    resources,
    write_catalog,
)
from catapack.cli import main
from catapack.parameters import ParameterError


@pytest.fixture(autouse=True)
def automatic_settings():
    catapack.set_working_memory(None)
    yield
    catapack.set_working_memory(None)


def test_cgroup_limits(tmp_path):
    membership = tmp_path/"cgroup"
    job = tmp_path/"fs"/"slurm"/"job_7"
    job.mkdir(parents=True)
    membership.write_text("0::/slurm/job_7\n")
    (job/"memory.max").write_text("8589934592\n")
    assert resources._cgroup_bytes(tmp_path/"fs", membership) == 8*1024**3
    (job/"memory.max").write_text("max\n")
    assert resources._cgroup_bytes(tmp_path/"fs", membership) is None
    v1 = tmp_path/"fs"/"memory"/"docker"
    v1.mkdir(parents=True)
    membership.write_text("4:memory:/docker\n")
    (v1/"memory.limit_in_bytes").write_text(str(2**63-4096))
    assert resources._cgroup_bytes(tmp_path/"fs", membership) is None
    (v1/"memory.limit_in_bytes").write_text(str(2*1024**3))
    assert resources._cgroup_bytes(tmp_path/"fs", membership) == 2*1024**3
    assert resources._cgroup_bytes(tmp_path/"missing", tmp_path/"missing") is None


@pytest.mark.parametrize("available, expected", [(64*1024., 8192.), (1024., 256.), (None, 256.)])
def test_automatic_memory_is_an_eighth_of_the_ram_at_least_256_mib(monkeypatch, available, expected):
    monkeypatch.setattr(resources, "available_memory_mb", lambda: available)
    assert resources.automatic_working_memory_mb() == expected
    assert resources.resolve_working_memory() == expected
    assert resources.rows_per_block(1024) == int(expected*1024)


def test_this_computer_is_detected():
    available = resources.available_memory_mb()
    assert available is None or available > 100
    assert resources.automatic_working_memory_mb() >= 256


def test_settings_and_precedence(monkeypatch):
    monkeypatch.setattr(resources, "available_memory_mb", lambda: 8*1024.)
    catapack.set_working_memory(4096)
    assert catapack.working_memory_settings() == {"working_memory_mb": 4096, "rows_per_block": None}
    assert resources.resolve_working_memory() == 4096 and resources.resolve_working_memory(64) == 64
    assert resources.rows_per_block(1024) == 4096*1024
    catapack.set_working_memory(4096, rows_per_block=1000)
    assert resources.rows_per_block(1024) == 1000 and resources.rows_per_block(1024, rows=7) == 7
    catapack.set_working_memory(None)
    assert resources.resolve_working_memory() == 1024
    with pytest.raises(ParameterError):
        catapack.set_working_memory(-1)
    with pytest.raises(ParameterError):
        catapack.set_working_memory(256, rows_per_block=0)


def test_reading_blocks_follow_the_memory(tmp_path):
    path = tmp_path/"cat.csv"
    pd.DataFrame({"id": np.arange(5000), "x": np.arange(5000.), "y": np.arange(5000.)}).to_csv(path, index=False)
    source = open_catalog(path, id_column="id")
    assert len(next(source.iter_batches())) == 5000
    catapack.set_working_memory(0.05)  # 52 KiB: 256 bytes per row read -> about 200 rows
    sizes = [len(b) for b in source.iter_batches()]
    assert max(sizes) < 1000 and sum(sizes) == 5000
    catapack.set_working_memory(None, rows_per_block=1234)
    assert len(next(source.iter_batches())) == 1234
    parquet = tmp_path/"cat.parquet"
    write_catalog(source.read(), parquet)
    assert len(next(open_catalog(parquet).iter_batches())) == 1234


def sky_pair(n=3000, seed=1):
    rng = np.random.default_rng(seed)
    ra, dec = rng.uniform(10, 10.2, n), rng.uniform(-5, -4.8, n)
    left = Catalog.from_dataframe(pd.DataFrame({"id": np.arange(n), "ra": ra, "dec": dec}), id_column="id")
    right = Catalog.from_dataframe(pd.DataFrame({"id": np.arange(n), "ra": ra+rng.normal(0, 1e-5, n),
                                                 "dec": dec+rng.normal(0, 1e-5, n)}), id_column="id")
    sky = SkyColumns("ra", "dec", "icrs")
    return left.with_columns(sky=sky), right.with_columns(sky=sky)


def test_block_size_never_changes_matches(tmp_path):
    left, right = sky_pair()
    automatic = crossmatch(left, right, radius=.5*u.arcsec)
    small = crossmatch(left, right, radius=.5*u.arcsec, batch_size=128)
    pd.testing.assert_frame_equal(automatic.matches, small.matches)
    assert automatic.config["working_memory_mb"] == resources.resolve_working_memory()
    assert automatic.config["batch_size"] > 20_000
    catapack.set_working_memory(0.2)
    assert crossmatch(left, right, radius=.5*u.arcsec).config["batch_size"] == 204
    disk_small = crossmatch_to_disk(left, right, tmp_path/"small", radius=.5*u.arcsec, working_memory_mb=16, batch_size=128)
    disk_large = crossmatch_to_disk(left, right, tmp_path/"large", radius=.5*u.arcsec, working_memory_mb=4096)
    frames = [pd.concat(list(r.iter_batches()), ignore_index=True) for r in (disk_small, disk_large)]
    pd.testing.assert_frame_equal(*frames)
    assert len(frames[0]) == len(automatic.matches)


def test_cli_memory_applies_to_one_command_only(tmp_path, capsys, monkeypatch):
    seen = {}
    real = resources.reading_rows

    def spy(columns, **options):
        seen.setdefault("memory", resources.working_memory_settings())
        return real(columns, **options)

    monkeypatch.setattr("catapack.io.reading_rows", spy)
    path = tmp_path/"in.csv"
    path.write_text("id,m1,m2\n1,19.0,19.2\n2,18.0,18.1\n", encoding="utf-8")
    catapack.set_working_memory(300)
    assert main(["convert", str(path), str(tmp_path/"out.parquet"), "--id", "id",
                 "--working-memory-mb", "8192", "--rows-per-block", "100"]) == 0
    assert seen["memory"] == {"working_memory_mb": 8192, "rows_per_block": 100}
    assert catapack.working_memory_settings() == {"working_memory_mb": 300, "rows_per_block": None}
