"""Plain text (.txt) exports: aligned columns under a '#' header, exact round trips."""
import json

import astropy.units as u
import numpy as np
import pandas as pd
import pytest
from astropy.io import ascii

from catapack import Catalog, SkyColumns, crossmatch
from catapack.io import read_export, read_text_table, write_catalog, write_text_table


def table():
    return pd.DataFrame({
        "gid": pd.array(["4689627378372365440", "two words", "007"], dtype="string"),
        "ra": [10.123456789012345, np.nan, -1e-7],
        "n": pd.array([1, None, 3], dtype="Int64"),
        "ok": pd.array([True, None, False], dtype="boolean"),
        "note": pd.array([None, 'say "hi"', "#tag"], dtype="string"),
        "empty": ["", "a", "b"]})


def test_catalog_text_export_round_trips_exactly(tmp_path):
    catalog = Catalog.from_dataframe(table(), id_column="gid")
    write_catalog(catalog, tmp_path/"cat.txt")
    lines = (tmp_path/"cat.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0].split()[:3] == ["#", "gid", "ra"] and len(lines) == 4
    # Columns are aligned: every field starts where its header name starts.
    start = lines[0].index("ra")
    assert all(line[start-1] == " " and line[start] != " " for line in lines[1:])
    assert "nan" in lines[2] and '"two words"' in lines[2] and '"say ""hi"""' in lines[2]
    back = read_export(tmp_path/"cat.txt")
    assert back.table.equals(catalog.table) and back.id_column == "gid"
    assert back.table.gid.iloc[0] == "4689627378372365440"  # 64-bit IDs stay exact
    # Other tools read it as a commented-header ASCII table.
    other = ascii.read(tmp_path/"cat.txt", format="commented_header")
    assert other.colnames == list(catalog.table) and str(other["gid"][0]) == "4689627378372365440"


def test_text_table_names_with_spaces_and_empty_tables(tmp_path):
    frame = pd.DataFrame({"a b": [1.5, 2.], "c": ["x", "y"]})
    write_text_table(frame, tmp_path/"t.txt")
    pd.testing.assert_frame_equal(read_text_table(tmp_path/"t.txt"), frame)
    write_text_table(frame.iloc[:0], tmp_path/"empty.txt")
    assert (tmp_path/"empty.txt").read_text(encoding="utf-8") == '# "a b" c\n'


def test_match_results_can_be_written_as_text(tmp_path):
    def sky(ra, ids=None):
        frame = pd.DataFrame({"ra": ra, "dec": np.zeros(len(ra))})
        if ids is not None:
            frame["id"] = ids
        return Catalog.from_dataframe(frame, id_column="id" if ids is not None else None, sky=SkyColumns("ra", "dec", "icrs"))
    result = crossmatch(sky([10., 10.01], ["4689627378372365440", "4689627378372365441"]), sky([10., 10.02]),
                        radius=1*u.arcsec)
    result.write(tmp_path/"txt", format="txt")
    names = {p.name for p in (tmp_path/"txt").iterdir()}
    assert names == {"candidates.txt", "matches.txt", "unmatched_left.txt", "unmatched_right.txt", "manifest.json"}
    assert json.loads((tmp_path/"txt"/"manifest.json").read_text(encoding="utf-8"))["format"] == "txt"
    matches = read_text_table(tmp_path/"txt"/"matches.txt", dtype={"left_id": str})
    assert list(matches) == list(result.matches) and matches.left_id.tolist() == ["4689627378372365440"]
    with pytest.raises(ValueError):
        result.write(tmp_path/"other", format="xlsx")
