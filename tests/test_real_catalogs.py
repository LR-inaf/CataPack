from pathlib import Path

import pytest
from astropy import units as u

from catapack import SkyColumns, crossmatch, read_catalog

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.integration
@pytest.mark.skipif(not (ROOT / "hugs_cat.txt").exists(), reason="User catalogs not bundled in the package")
def test_full_supplied_catalogs():
    a = read_catalog(ROOT / "47Tuc_200.csv", id_column="source_id", sky=SkyColumns("ra", "dec", "icrs"))
    b = read_catalog(ROOT / "hugs_cat.txt", profile="hugs", sky=SkyColumns("ra", "dec", "icrs", epoch="J2015.0"))
    assert len(a) == 14552 and len(b) == 204038
    assert b.summary()["duplicate_id_rows"] == 7
    assert int(b.table.F275W_mag.isna().sum()) == 76066
    result = crossmatch(a, b, radius=.3*u.arcsec)
    assert len(result.matches) > 0
    assert result.matches.left_row.is_unique and result.matches.right_row.is_unique
    assert result.matches.separation_arcsec.max() <= .3 + 1e-8
    assert len(result.unmatched_left) + result.matches.left_index.nunique() == len(a)
    assert len(result.unmatched_right) + result.matches.right_index.nunique() == len(b)
