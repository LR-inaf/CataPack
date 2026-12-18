"""Repeated missing-value markers (99.999, -99.99, 0.0 ...) must be missing everywhere,
never averaged as magnitudes (0.15.0: WAVE of 19.0 and 99.999 gave 59.4995)."""
import json
import time
import tkinter as tk

import numpy as np
import pandas as pd

from catapack import AssociationSet, Catalog, CombinationRecipe, read_catalog
from catapack.cli import main
from catapack.gui import CataPackApp
from catapack.gui_combination import describe_source
from catapack.gui_roles import ColumnRoles, mask_placeholders, photometric_columns


def wait(app):
    limit = time.monotonic()+15
    while app.busy and time.monotonic() < limit:
        app.root.update()
        time.sleep(.01)
    assert not app.busy


def frame(rng, n=200, *, mag="F606W_mag", err="F606W_err", marker=99.999, flags=None):
    mags = rng.uniform(15, 22, n)
    mags[:20] = marker
    errors = rng.uniform(.01, .05, n)
    errors[:20] = 9.999
    columns = {"x": rng.uniform(0, 1000, n), "y": rng.uniform(0, 1000, n)}
    columns[mag], columns[err] = mags, errors
    if flags is not None:
        columns["flag"] = flags
    return pd.DataFrame(columns)


def test_photometric_columns_follow_role_name_rules():
    names = ["id", "x", "y", "F606W_mag", "F606W_err", "Vmag", "e_V", "g_psf", "e_g", "flag", "sharp", "chi"]
    assert photometric_columns(names) == ["F606W_mag", "F606W_err", "Vmag", "e_V", "g_psf", "e_g"]


def test_mask_placeholders_masks_markers_and_records_them():
    rng = np.random.default_rng(1)
    flags = np.zeros(200)
    cat = Catalog.from_dataframe(frame(rng, flags=flags))
    masked, found = mask_placeholders(cat, photometric_columns(cat.table.columns))
    assert found == {"F606W_mag": ([99.999], 20), "F606W_err": ([9.999], 20)}
    assert masked.table["F606W_mag"].isna().sum() == masked.table["F606W_err"].isna().sum() == 20
    # A flag column full of zeros is not photometric and stays as it is.
    assert (masked.table["flag"] == 0).all()
    assert masked.metadata["null_values"] == {"F606W_mag": [99.999], "F606W_err": [9.999]}
    assert cat.table["F606W_mag"].notna().all()  # the input catalog is not changed
    again, none = mask_placeholders(masked, ["F606W_mag"])
    assert none == {} and again is masked


def test_masked_markers_are_missing_in_averages():
    a = Catalog.from_dataframe(pd.DataFrame({"id": [1], "mag": [19.0]}), id_column="id")
    b = Catalog.from_dataframe(pd.DataFrame({"id": [1]*6, "mag": [99.999]*6}).assign(id=range(6)), id_column="id")
    b, found = mask_placeholders(b, ["mag"])
    assert found == {"mag": ([99.999], 6)}
    result = CombinationRecipe.from_catacomb("AVE(mag); WAVE(mag)", names=["ave", "wave"]).execute(
        AssociationSet.from_links({"a": a, "b": b}, {"b": np.array([[0, 0]])}))
    np.testing.assert_allclose(result.table[["ave", "wave"]].iloc[0], [19.0, 19.0])


def test_gui_import_masks_markers_and_recipes_replay_them(tk_root, tmp_path):
    rng = np.random.default_rng(2)
    for name in ("a", "b"):
        frame(rng).to_csv(tmp_path/f"{name}.csv", index=False)
    app = CataPackApp(tk.Toplevel(tk_root), paths=(tmp_path/"a.csv", tmp_path/"b.csv"),
                      settings_path=tmp_path/"prefs.json")
    try:
        app.load_catalogs()
        wait(app)
        for cat in (app.left, app.right):
            assert cat.table["F606W_mag"].isna().sum() == 20
            assert cat.metadata["null_values"]["F606W_mag"] == [99.999]
        assert "99.999 treated as missing" in app.status.get()
        source = describe_source(app.right)
        replay = read_catalog(source["path"], **source["options"])
        assert replay.table["F606W_mag"].isna().sum() == 20
    finally:
        app._close()


def test_declared_magnitude_column_is_masked_when_roles_are_applied(tk_root, tmp_path):
    rng = np.random.default_rng(3)
    for name in ("a", "b"):
        frame(rng, mag="col4", err="col5", marker=-99.99).to_csv(tmp_path/f"{name}.csv", index=False)
    app = CataPackApp(tk.Toplevel(tk_root), paths=(tmp_path/"a.csv", tmp_path/"b.csv"),
                      settings_path=tmp_path/"prefs.json")
    try:
        app.load_catalogs()
        wait(app)
        assert app.right.table["col4"].notna().all()  # not named like a magnitude
        for side in ("left", "right"):
            app.column_editor.fields[side]["magnitude"].set("col4")
        app.column_editor.apply()
        wait(app)
        assert app.last_error is None
        for cat in (app.left, app.right):
            assert cat.table["col4"].isna().sum() == 20
            assert cat.metadata["null_values"]["col4"] == [-99.99]
            assert ColumnRoles.from_catalog(cat).magnitude == "col4"
        assert "-99.99 treated as missing" in app.status.get()
    finally:
        app._close()


def test_cli_combine_treats_markers_as_missing(tmp_path, capsys):
    table = pd.DataFrame({"id": range(10), "m1": [19.0]*10, "m2": [99.999]*10, "m3": [19.2]*10})
    table.to_csv(tmp_path/"in.csv", index=False)
    assert main(["combine", str(tmp_path/"in.csv"), str(tmp_path/"out.csv"), "--id", "id",
                 "--columns", "m1", "m2", "m3", "--space", "magnitude"]) == 0
    captured = capsys.readouterr()
    assert "m2: 99.999 treated as missing (10 rows)" in captured.err
    json.loads(captured.out)
    out = pd.read_csv(tmp_path/"out.csv")
    np.testing.assert_allclose(out["value"], 19.1)
    assert (out["n_used"] == 2).all()


def test_text_markers_are_replayed_by_value(tmp_path):
    """A recipe replay compares by value: "99.9990" and "+99.999" are the marker 99.999."""
    rows = ["mag", *["99.9990"]*3, *["+99.999"]*3, "18.1230"]
    (tmp_path/"a.csv").write_text("\n".join(rows)+"\n")
    for preserve in (True, False):
        replay = read_catalog(tmp_path/"a.csv", preserve_text=preserve, null_values={"mag": [99.999]})
        assert replay.table["mag"].isna().sum() == 6
        assert replay.table["mag"].notna().sum() == 1
