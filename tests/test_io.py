import numpy as np
import pandas as pd
import pytest

from catapack import (Catalog, CatalogError, SkyColumns, open_catalog,
                      read_catalog, read_export, write_catalog)
from catapack.io import HUGS_COLUMNS


def test_csv_exact_ids_strings_and_batch_rows(tmp_path):
    path = tmp_path / "catalog.csv"
    path.write_text("id,ra,dec,mag\n4689639266848574081,0,0,-99\nNA,1,2,0\n4689639266848574081,2,3,12\n")
    source = open_catalog(path, id_column="id", sky=SkyColumns("ra", "dec", "icrs"), null_values={"mag": [-99]})
    batches = list(source.iter_batches(batch_size=1))
    assert [b.source_rows.tolist() for b in batches] == [[0], [1], [2]]
    result = source.read()
    assert result.table.id.tolist() == ["4689639266848574081", "NA", "4689639266848574081"]
    assert pd.isna(result.table.mag.iloc[0]) and result.table.mag.iloc[1] == 0
    assert source.inspect(scan=True)["duplicate_id_rows"] == 1
    assert result.take([2, 0]).source_rows.tolist() == [2, 0]
    assert source.read(columns=["id", "ra", "dec"]).table.columns.tolist() == ["id", "ra", "dec"]


def test_hugs_profile_masks_and_header(tmp_path):
    path = tmp_path / "hugs.txt"
    row = {name: "1" for name in HUGS_COLUMNS}
    row.update(id="R1", F275W_mag="-99.9999", F275W_rms="99.9999", F606W_n_found="99",
               F606W_rms="0", membership_probability="-1", ra="6", dec="-72")
    path.write_text("# custom provenance\n" + " ".join(row[name] for name in HUGS_COLUMNS) + "\n")
    result = read_catalog(path, profile="hugs")
    assert pd.isna(result.table.F275W_mag.iloc[0])
    assert pd.isna(result.table.F275W_rms.iloc[0])
    assert pd.isna(result.table.membership_probability.iloc[0])
    assert result.table.F606W_n_found.iloc[0] == 99
    assert result.table.F606W_rms.iloc[0] == 0
    assert result.metadata["original_header"] == ["# custom provenance"]
    assert result.sky is None  # No automatic inference of a coordinate frame.


@pytest.mark.parametrize("extension", ["csv", "tsv"])
def test_export_roundtrip_metadata_nulls_and_ids(tmp_path, extension):
    table = pd.DataFrame({"id": ["9007199254740993", "NA"], "ra": [1., 2.], "dec": [0., 1.], "v": [np.nan, 0.]})
    a = Catalog.from_dataframe(table, id_column="id", sky=SkyColumns("ra", "dec", "icrs", epoch="J2015.0"), metadata={"units": {"v": "mag"}}).take([1, 0])
    path = tmp_path / ("export." + extension)
    write_catalog(a, path)
    b = read_export(path)
    pd.testing.assert_frame_equal(a.table, b.table)
    assert b.sky == a.sky and b.metadata == a.metadata
    assert b.source_rows.tolist() == [1, 0] and b.source_id == a.source_id
    with pytest.raises(FileExistsError):
        write_catalog(a, path)


def test_input_validation(tmp_path):
    with pytest.raises(CatalogError):
        Catalog.from_dataframe(pd.DataFrame({"id": [1.0]}), id_column="id")
    with pytest.raises(CatalogError):
        SkyColumns("ra", "dec", "fk5")
    path = tmp_path / "catalog.txt"
    path.write_text("a 1 2\n")
    with pytest.raises(CatalogError):
        open_catalog(path, id_column="id")
    with pytest.raises(CatalogError):
        open_catalog(path, id_column="id", format="whitespace")
    assert len(read_catalog(path, id_column="id", format="whitespace", names=["id", "ra", "dec"])) == 1


def test_overwide_whitespace_is_not_silently_truncated(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_text("a 1 2 unexpected\n")
    with pytest.raises(CatalogError):
        read_catalog(path, id_column="id", format="whitespace", names=["id", "ra", "dec"])


def test_export_distinguishes_empty_text_null_text_and_literal_na(tmp_path):
    table = pd.DataFrame({"id": ["NA", "a", "b"], "text": pd.Series(["", pd.NA, "NA"], dtype="string")})
    a = Catalog.from_dataframe(table, id_column="id")
    path = tmp_path / "text.csv"
    write_catalog(a, path)
    b = read_export(path)
    pd.testing.assert_frame_equal(a.table, b.table)


def test_blank_numeric_csv_field_becomes_missing_but_literal_na_id_survives(tmp_path):
    path = tmp_path / "blank.csv"
    path.write_text("id,mag\nNA,\nb,12.5\n")
    catalog = read_catalog(path, id_column="id")
    assert catalog.table.id.tolist() == ["NA", "b"]
    assert np.isnan(catalog.table.mag.iloc[0]) and catalog.table.mag.iloc[1] == 12.5


def test_interrupted_csv_export_keeps_previous_files(tmp_path, monkeypatch):
    """Regression: a failed overwrite must not truncate the existing export or leave temporaries."""
    import pandas as pd
    from catapack import Catalog, write_catalog
    from catapack.io import read_export
    target = tmp_path / "out.csv"
    write_catalog(Catalog.from_dataframe(pd.DataFrame({"v": [1.0, 2.0]})), target)
    before = target.read_bytes(), (tmp_path / "out.csv.catapack.json").read_bytes()

    def broken(self, path, *args, **kwargs):
        with open(path, "w") as stream:
            stream.write("partial")
        raise OSError("disk full")
    monkeypatch.setattr(pd.DataFrame, "to_csv", broken)
    with pytest.raises(OSError):
        write_catalog(Catalog.from_dataframe(pd.DataFrame({"v": [3.0]})), target, overwrite=True)
    monkeypatch.undo()
    assert (target.read_bytes(), (tmp_path / "out.csv.catapack.json").read_bytes()) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.csv", "out.csv.catapack.json"]
    assert read_export(target).table["v"].tolist() == [1.0, 2.0]
