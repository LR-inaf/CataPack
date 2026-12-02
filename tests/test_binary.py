import numpy as np
import pandas as pd
import pytest
from astropy.io import fits
from astropy.table import Table, MaskedColumn

from catapack import Catalog, CatalogError, SkyColumns, open_catalog, read_catalog, read_export, write_catalog


@pytest.mark.parametrize("extension", ["fits", "parquet", "h5"])
def test_binary_roundtrip_rows_masks_and_metadata(tmp_path, extension):
    table = pd.DataFrame({"id": pd.Series(["4689639266848574081", "NA", "a"], dtype="string"),
                          "ra": [359.99, 0., 1.], "dec": [-72., -72., -71.],
                          "mag": [12., np.nan, 0.], "text": pd.Series(["", pd.NA, "NA"], dtype="string"),
                          "integer": pd.Series([2**60+1, pd.NA, 3], dtype="Int64"),
                          "flag": pd.Series([True, pd.NA, False], dtype="boolean")})
    catalog = Catalog.from_dataframe(table, id_column="id", sky=SkyColumns("ra", "dec", "icrs", epoch="J2015.0"),
                                    metadata={"units": {"mag": "mag", "ra": "deg"}, "note": "metadati à"}).take([2, 0, 1])
    path = tmp_path / ("test." + extension)
    write_catalog(catalog, path)
    result = read_export(path)
    pd.testing.assert_frame_equal(catalog.table, result.table)
    assert result.source_id == catalog.source_id
    assert result.source_rows.tolist() == [2, 0, 1]
    assert result.sky == catalog.sky
    assert result.metadata["note"] == "metadati à"
    batches = list(open_catalog(path).iter_batches(batch_size=1, columns=["id", "ra", "dec"]))
    assert [int(b.source_rows[0]) for b in batches] == [2, 0, 1]
    assert open_catalog(path).inspect(scan=True)["rows"] == 3
    with pytest.raises(FileExistsError):
        write_catalog(catalog, path)


def test_external_fits_hdu_and_masks(tmp_path):
    tab = Table({"id": [2**60+1, 2**60+2], "value": MaskedColumn([4, 5], mask=[False, True])})
    path = tmp_path / "external.fits"
    tab.write(path)
    with fits.open(path) as hdus:
        hdus.append(fits.BinTableHDU.from_columns([fits.Column(name="id", format="K", array=[4])], name="OTHER"))
        hdus.writeto(tmp_path / "multiple.fits")
    with pytest.raises(CatalogError):
        read_catalog(tmp_path / "multiple.fits", id_column="id")
    result = read_catalog(path, id_column="id")
    assert result.table.id.iloc[0] == str(2**60+1)
    assert pd.isna(result.table.value.iloc[1])
    assert len(read_catalog(tmp_path / "multiple.fits", id_column="id", hdu="OTHER")) == 1


def test_external_hdf5_layouts(tmp_path):
    import h5py
    path = tmp_path / "external.h5"
    with h5py.File(path, "w") as handle:
        handle.create_dataset("matrix", data=np.array([[1, 2.], [3, 4.]]))
        handle.create_dataset("stars", data=np.array([(b"a", 2.), (b"b", 3.)], dtype=[("id", "S2"), ("ra", "f8")]))
        group = handle.create_group("columns")
        group.create_dataset("id", data=np.array([b"x", b"y"]))
        group.create_dataset("ra", data=[1., 2.])
    with pytest.raises(CatalogError):
        read_catalog(path, id_column="id")
    assert read_catalog(path, id_column="id", dataset="stars").table.id.tolist() == ["a", "b"]
    assert read_catalog(path, id_column="id", dataset="columns").table.id.tolist() == ["x", "y"]
    # Numeric matrix IDs are deliberately rejected as floats rather than rounded.
    with pytest.raises(CatalogError):
        read_catalog(path, id_column="id", dataset="matrix", names=["id", "ra"])


@pytest.mark.parametrize("extension", ["fits", "parquet", "h5"])
def test_binary_empty_catalog(tmp_path, extension):
    tab = pd.DataFrame({"id": pd.Series(dtype="string"), "x": pd.Series(dtype=float)})
    path = tmp_path / ("empty." + extension)
    write_catalog(Catalog.from_dataframe(tab, id_column="id"), path)
    assert len(read_export(path)) == 0


@pytest.mark.parametrize("extension", ["parquet", "h5"])
def test_unicode_binary_text(tmp_path, extension):
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["α", "β"], "note": ["città", "星"]}), id_column="id")
    path = tmp_path / ("unicode." + extension)
    write_catalog(cat, path)
    pd.testing.assert_frame_equal(cat.table, read_export(path).table)


def test_failed_binary_write_preserves_existing_destination(tmp_path):
    path = tmp_path / "protected.fits"
    path.write_bytes(b"previous artifact")
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["α"]}), id_column="id")
    with pytest.raises(CatalogError):
        write_catalog(cat, path, overwrite=True)
    assert path.read_bytes() == b"previous artifact"
    assert not list(tmp_path.glob(".catapack-*"))


def test_compressed_fits(tmp_path):
    cat = Catalog.from_dataframe(pd.DataFrame({"id": ["a"], "value": [12.5]}), id_column="id")
    path = tmp_path / "table.fits.gz"
    write_catalog(cat, path)
    pd.testing.assert_frame_equal(cat.table, read_export(path).table)


def test_fits_files_are_released_after_reading(tmp_path):
    # On Windows a memory-mapped FITS stayed locked while the catalog lived: it could not be
    # overwritten or deleted (and a temporary folder holding it could not be removed).
    import os
    from astropy.table import Table
    from catapack import Catalog, read_catalog, read_export, write_catalog
    catalog = Catalog.from_dataframe(pd.DataFrame({"id": ["001", "002"], "mag": [18., 19.]}), id_column="id")
    write_catalog(catalog, tmp_path/"export.fits")
    Table({"id": ["001", "002"], "mag": [18., 19.]}).write(tmp_path/"plain.fits")
    exported, plain = read_export(tmp_path/"export.fits"), read_catalog(tmp_path/"plain.fits")
    os.remove(tmp_path/"export.fits")
    os.remove(tmp_path/"plain.fits")
    assert exported.table.id.tolist() == ["001", "002"] and plain.table.mag.tolist() == [18., 19.]
