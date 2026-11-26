"""Duplicate detections: close pairs with identical measurements, sentinels ignored."""
import time
import tkinter as tk

import numpy as np
import pandas as pd
import pytest

from catapack import Catalog, CatalogError, find_duplicates
from catapack.gui_roles import ColumnRoles


def catalog_with_duplicates(rng, n=5000, copies=25):
    xy = rng.uniform(0, 1000, (n, 2)); mag = np.round(rng.uniform(15, 24, n), 4); err = np.round(rng.uniform(.01, .1, n), 4)
    mag[:40] = 0.  # missing-value sentinel, shared by many rows
    pick = rng.choice(np.arange(40, n), copies, replace=False)
    xy = np.vstack([xy, xy[pick]+rng.normal(0, .15, (copies, 2))])
    mag, err = np.r_[mag, mag[pick]], np.r_[err, err[pick]]
    near = np.flatnonzero(mag == 0)[:10]  # sentinel rows placed next to each other: not duplicates
    xy[near[1::2]] = xy[near[::2]]+.2
    return xy, mag, err, pick


def test_identical_measurements_flag_duplicates():
    xy, mag, err, pick = catalog_with_duplicates(np.random.default_rng(1))
    report = find_duplicates(xy, radius=1., measurements=pd.DataFrame({"mag": mag, "err": err}))
    assert report.measurements == ("mag", "err") and report.summary()["probable_duplicates"] >= 25
    assert set(pick) <= set(report.probable.first_index)
    assert report.expected_chance_pairs == pytest.approx(5025**2*np.pi/(2*1e6), rel=.1)
    assert "probable duplicates" in report.describe()
    positions = find_duplicates(xy, radius=1.)
    assert not positions.measurements and positions.pairs.identical.sum() == 0 and len(positions.pairs) >= 25
    with pytest.raises(CatalogError):
        find_duplicates(xy, radius=0.)


def test_gui_check_duplicates_ignores_declared_sentinels(tk_root, tmp_path):
    from catapack.gui import CataPackApp
    xy, mag, err, pick = catalog_with_duplicates(np.random.default_rng(2))
    frame = pd.DataFrame({"x": xy[:, 0], "y": xy[:, 1], "mag": mag, "err": err})
    roles = ColumnRoles("XY", "x", "y", "pixel", "mag", "err", "mag", "0", "")
    catalog = roles.apply(Catalog.from_dataframe(frame))
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json"); app.root.withdraw()
    try:
        app._accept_catalogs([catalog, catalog], names=["a", "b"])
        report = app.duplicate_report(catalog, radius=1.)
        assert set(report.probable.first_index) == set(pick)  # zeros are sentinels, never identical
        app.check_duplicates()
        until = time.monotonic()+30
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.01)
        assert app.last_error is None and "probable duplicates" in app.catalog_info.get()
        dialogs = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
        assert dialogs and dialogs[-1].title() == "Duplicate detections"
    finally:
        app._close()
