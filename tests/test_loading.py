"""Catalogs of a configuration, opened with their roles, sky columns and missing-value markers."""
import numpy as np
import pandas as pd
import pytest
from test_config import job

from catapack import CatalogError, open_catalog, read_catalog, write_catalog
from catapack.catalog import SkyColumns
from catapack.config import load_config
from catapack.gui_roles import ColumnRoles, with_placeholders
from catapack.loading import (
    column_roles,
    estimated_mb,
    open_entry,
    sky_columns,
    use_disk,
)


def entry(folder, options="", name="stars.csv", frame=None):
    """The comparison catalog of a job made of a small reference and this file."""
    if frame is not None:
        frame.to_csv(folder/name, index=False)
    blocks = f"[[catalog]]\nfile = 'ref.csv'\nreference = true\n[[catalog]]\nfile = '{name}'\n{options}"
    return load_config(job(folder, catalogs=blocks)).comparisons[0]


def stars(n=1000, marked=30, seed=1):
    rng = np.random.default_rng(seed)
    mag = rng.uniform(15, 22, n).round(4)
    mag[:marked] = 99.999
    return pd.DataFrame({"id": np.arange(n), "x": rng.uniform(0, 1000, n), "y": rng.uniform(0, 1000, n),
                         "ra": rng.uniform(10, 11, n), "dec": rng.uniform(-5, -4, n), "mag": mag,
                         "magerr": np.where(mag > 90, 9.9999, .02), "counts": np.zeros(n)})


def test_roles_and_sky_from_an_entry(tmp_path):
    found = entry(tmp_path, "roles.spatial = 'xy'\nroles.unit = 'mm'\nroles.band = 'V'\nroles.dec_unit = 'deg'\n"
                  "roles.epoch = 'J2016.0'\nroles.pos_err = { form = 'circular', a = 'magerr', unit = 'mas' }\n"
                  "roles.priority_exclude = '0'\n", frame=stars())
    assert column_roles(found) == ColumnRoles("XY", "x", "y", "mm", "mag", "magerr", "", "0", "V", "circular", "magerr",
                                              pos_err_unit="mas")
    assert sky_columns(found) == SkyColumns("ra", "dec", "icrs", epoch="J2016.0")
    opened = open_entry(found)
    catalog = opened.read()
    assert ColumnRoles.from_catalog(catalog) == column_roles(found) and catalog.sky == sky_columns(found)
    assert ColumnRoles(**opened.source.metadata["gui_column_roles"]).band == "V"
    some = opened.read(["mag"])
    assert {"ra", "dec", "mag"} <= set(some.table) and "counts" not in some.table
    assert sky_columns(entry(tmp_path, "roles.ra = ''\n")) is None


def test_the_configuration_decides_the_roles_of_an_exported_catalog(tmp_path):
    """Files written by CataPack remember roles and sky columns: the job file wins."""
    catalog = read_catalog(entry(tmp_path, frame=stars()).path, id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    write_catalog(ColumnRoles("Sky", "x", "y", magnitude="counts").apply(catalog), tmp_path/"saved.parquet")
    opened = open_entry(entry(tmp_path, "id = 'id'\nroles.ra = ''\nroles.magnitude = 'mag'\n", name="saved.parquet"))
    assert opened.read().sky is None and ColumnRoles.from_catalog(opened.read()).magnitude == "mag"
    assert ColumnRoles.from_catalog(opened.read()).spatial == "XY"


def test_markers_are_found_and_recorded(tmp_path):
    found = entry(tmp_path, frame=stars())
    opened = open_entry(found)
    assert opened.null_values == {"mag": [99.999], "magerr": [9.9999]}
    mag = opened.read().table["mag"]
    assert mag.isna().sum() == 30 and "mag: 99.999 treated as missing (30 rows)" in opened.notes
    # A second opening with the recorded markers reads the same values, without searching.
    again = open_catalog(found.path, null_values=opened.null_values).read().table["mag"]
    pd.testing.assert_series_equal(again, mag)
    off = open_entry(entry(tmp_path, "read.find_null_values = false\n"))
    assert off.null_values == {} and off.notes == [] and off.read().table["mag"].notna().all()
    declared = open_entry(entry(tmp_path, "read.null_values = { mag = [-5.0], counts = [0] }\n"))
    assert declared.null_values["mag"] == [-5.0, 99.999] and declared.null_values["counts"] == [0]


@pytest.mark.parametrize("suffix", [".csv", ".fits"])
@pytest.mark.parametrize("options", ["", "id = 'id'\n"])
def test_markers_equal_the_gui_import(tmp_path, suffix, options, monkeypatch):
    frame = stars()
    frame.to_csv(tmp_path/"stars.csv", index=False)
    if suffix == ".fits":
        from astropy.table import Table
        Table.from_pandas(frame).write(tmp_path/"stars.fits")
    found = entry(tmp_path, options, name="stars"+suffix)
    gui, notes = with_placeholders(read_catalog(found.path, **found.read))
    # The search reads the file in blocks: their size does not change what is found.
    from catapack.resources import set_working_memory
    set_working_memory(rows_per_block=170)
    try:
        opened = open_entry(found)
    finally:
        set_working_memory()
    table = opened.read().table
    for column in ("mag", "magerr", "counts"):
        np.testing.assert_array_equal(table[column].isna(), gui.table[column].isna())
    assert sorted(opened.notes) == sorted(notes) and opened.null_values == gui.metadata["null_values"]


def test_storage_choice(tmp_path):
    first = open_entry(entry(tmp_path, frame=stars(20000)))
    size = estimated_mb(first)
    assert size == pytest.approx(3*(tmp_path/"stars.csv").stat().st_size/2**20)  # kept as text: no ID column
    assert estimated_mb(first, ["x", "y"]) == pytest.approx(size/2)  # RA and Dec are always read
    assert not use_disk(first, first, working_memory_mb=2.01*size)
    assert use_disk(first, first, working_memory_mb=1.99*size)
    from astropy.table import Table
    Table.from_pandas(stars(20000)).write(tmp_path/"stars.fits")
    assert estimated_mb(open_entry(entry(tmp_path, name="stars.fits"))) == pytest.approx(20000*8*8/2**20)


def test_wrong_roles_and_empty_catalogs_are_named(tmp_path):
    with pytest.raises(CatalogError, match="stars.csv.*no rows"):
        open_entry(entry(tmp_path, frame=stars(5).iloc[:0]))
    with pytest.raises(CatalogError, match="stars.csv.*two distinct X/Y"):
        open_entry(entry(tmp_path, "roles.y = 'x'\n", frame=stars(5)))
