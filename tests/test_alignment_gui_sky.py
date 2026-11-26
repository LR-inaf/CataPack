import time
import tkinter as tk

import numpy as np
import pandas as pd
import pytest

from catapack import Catalog, SkyColumns, TangentPlane, align, AlignmentError
from catapack.gui import CataPackApp


def test_seeded_alignment_ignores_misleading_priorities_and_refines():
    rng = np.random.default_rng(16)
    moving = rng.uniform(-50, 50, (70, 2))
    reference = moving*1.1 + [10., -2.]
    result = align(moving, reference, tolerance=.001, degree=2,
                   initial_pairs=np.column_stack([np.arange(70), np.arange(70)]),
                   moving_priority=np.zeros(70), reference_priority=np.arange(70)[::-1])
    assert len(result.pairs) == 70
    assert result.trials == 0 and result.initialization == "supplied pairs"
    np.testing.assert_allclose(result.model.apply(moving), reference, atol=1e-10)
    with pytest.raises(AlignmentError, match="initial_pairs"):
        align(moving, reference, tolerance=1, initial_pairs=np.zeros((6, 2), dtype=int))


def test_tan_and_native_sky_controller_and_single_residual_views(tk_root, tmp_path):
    rng = np.random.default_rng(45)
    points = rng.uniform(-60, 60, (80, 2))
    plane = TangentPlane(286., 2.)
    reference = plane.unproject(points)
    moving = reference + [0.02/3600, -0.03/3600]
    sky = SkyColumns("ra", "dec", "icrs")
    def cat(values):
        # The priority is deliberately unsuitable; sky seeds should bypass it.
        return Catalog.from_dataframe(pd.DataFrame({"ra": values[:, 0], "dec": values[:, 1],
                                                    "priority": ["unusable"]*len(values)}), sky=sky)
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"prefs.json")
    def wait():
        deadline = time.monotonic()+15
        while app.busy and time.monotonic() < deadline:
            app.root.update(); time.sleep(.01)
        assert not app.busy and app.last_error is None, app.last_error
    try:
        app._accept_catalogs([cat(reference), cat(moving)])
        for field, value in {"moving_x": "ra", "moving_y": "dec", "reference_x": "ra", "reference_y": "dec",
                             "moving_priority": "priority", "reference_priority": "priority", "degree": "5",
                             "sample": "100", "tolerance": ".2"}.items():
            app.fields[field].set(value)
        app.tan.set(True); app.align_catalogs(); wait()
        assert app.alignment.initialization.startswith("sky matches")
        assert app.alignment.summary()["rms_x"] < 1e-6
        assert app.alignment.model.reference_plane is not None
        assert app.workspace.comparison_aligned
        np.testing.assert_allclose(app.workspace.plot_points["right"], reference, atol=1e-8)
        residual = app.residuals
        for kind in residual.PAIR_PLOTS:
            residual.plot_kind.set(kind); residual.render(); app.root.update()
            assert len(residual.axes) == 1
            assert len(residual.figure.axes) == 1 and (residual.colorbar is not None) == (kind == residual.PLOTS[0])
            assert len(residual.navigation.axes) == 1
            assert len(residual.data[1]) == 80
            assert np.max(np.abs(residual.data[1])) < 1e-6
            residual.figure.savefig(tmp_path/(kind.replace(" ", "_")+".png"))
        # Native celestial output is measured in degrees and actually displayed.
        app.tan.set(False); app.fields["tolerance"].set(".00005")
        app.align_catalogs(); wait()
        assert app.alignment.model.unit == "deg"
        assert app.alignment.model.reference_plane is None
        assert app.transformed.sky.ra == "ra_aligned"
        assert app.workspace.comparison_aligned
        np.testing.assert_allclose(app.workspace.plot_points["right"], reference, atol=1e-9)
        app.workspace.overlay.set(False); app.workspace.render()
        np.testing.assert_allclose(app.workspace.plot_points["right"], moving, atol=1e-10)
    finally:
        app._close()


def test_reference_wrap_is_rejected_natively_and_works_on_tan(tk_root, tmp_path):
    rng = np.random.default_rng(14)
    reference = np.column_stack([rng.uniform(.001, .1, 80), rng.uniform(1.99, 2.01, 80)])
    reference[0, 0] = 359.99999
    moving = reference.copy(); moving[:, 0] = (moving[:, 0]+.0001) % 360
    app = CataPackApp(tk.Toplevel(tk_root), settings_path=tmp_path/"ui.json")
    def cat(x):
        return Catalog.from_dataframe(pd.DataFrame({"ra": x[:, 0], "dec": x[:, 1]}), sky=SkyColumns("ra", "dec", "icrs"))
    def wait():
        until = time.monotonic()+15
        while app.busy and time.monotonic() < until:
            app.root.update(); time.sleep(.01)
        assert not app.busy
    try:
        app._accept_catalogs([cat(reference), cat(moving)])
        for key, value in {"moving_x": "ra", "moving_y": "dec", "reference_x": "ra", "reference_y": "dec",
                           "radius": "1", "degree": "2", "tolerance": ".00005"}.items():
            app.fields[key].set(value)
        app.tan.set(False); app.align_catalogs(); wait()
        assert "reference crosses the RA wrap" in app.last_error
        assert app.alignment is None
        app.tan.set(True); app.fields["tolerance"].set(".2"); app.align_catalogs(); wait()
        assert app.last_error is None, app.last_error
        assert len(app.alignment.pairs) > 60
        assert np.isfinite(app.workspace.plot_points["right"]).all()
        assert app.workspace.plot_points["right"].shape == (80, 2)
        np.testing.assert_allclose(app.workspace.plot_points["right"][0], app.workspace.plot_points["left"][0], atol=1e-6)
    finally:
        app._close()
