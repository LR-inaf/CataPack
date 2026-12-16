import time
import pytest
from dataclasses import asdict
import numpy as np
import pandas as pd
import tkinter as tk
from tkinter import ttk
from catapack import Catalog,SkyColumns,TangentPlane,write_catalog,read_catalog
from catapack.gui import CataPackApp
from catapack.gui_roles import ColumnRoles
from catapack.gui_columns import apply_roles


def wait(app):
    limit=time.monotonic()+15
    while app.busy and time.monotonic()<limit:
        app.root.update();time.sleep(.01)
    assert not app.busy


def walk(parent):
    for child in parent.winfo_children():
        yield child
        yield from walk(child)


def test_one_post_import_assignment_drives_all_consumers(tk_root,tmp_path,monkeypatch):
    rng=np.random.default_rng(94);xy=rng.uniform(0,100,(30,2));sky=TangentPlane(10,-30).unproject(xy*.1)
    for side,coords,offset in (("a",xy,0),("b",(xy-[4,-9])/1.2,.1)):
        pd.DataFrame(dict(star=[f"00{i:03d}" for i in range(30)],det_u=coords[:,0],det_v=coords[:,1],
            longitude=sky[:,0],latitude=sky[:,1],phot=15+np.arange(30)*.1+offset,unc=np.full(30,.05))).to_csv(tmp_path/f"{side}.csv",index=False)
    app=CataPackApp(tk.Toplevel(tk_root),paths=(tmp_path/"a.csv",tmp_path/"b.csv"),settings_path=tmp_path/"prefs.json")
    try:
        assert not app.roles_page.winfo_manager() and app.import_page.winfo_manager()
        assert app.column_editor.apply_button.instate(["disabled"])
        app.load_catalogs();wait(app);assert app.last_error is None
        assert app.roles_page.winfo_manager() and not app.import_page.winfo_manager()
        assert app.left.sky is None
        for side in ("left","right"):
            values=dict(id_column="star",spatial="XY",x="det_u",y="det_v",ra="longitude",dec="latitude",
                        magnitude="phot",error="unc",priority="phot")
            for key,value in values.items():app.column_editor.fields[side][key].set(value)
        app.column_editor.apply();wait(app);assert app.last_error is None
        assert app.fields["moving_x"].get()=="det_u"
        assert app.workspace.views["left"].columns==("det_u","det_v")
        assert not app.tan.get()
        assert app.left.table.star.iloc[0]=="00000"
        assert not any(isinstance(w,ttk.Combobox) and w.get() in ("det_u","det_v","phot","unc") for panel in (app.align_tab,) for w in walk(panel))
        app.fields["tolerance"].set(".01");app.align_catalogs();wait(app)
        assert app.last_error is None and len(app.alignment.pairs)==30
        app.fields["radius"].set(".001");app.match();wait(app);assert len(app.result.matches)==30
        # Column roles pair each magnitude with its uncertainty in the combination too.
        app.combinations.specs=[{"name":"phot","expression":"WAVE(a.phot, b.phot)"}]
        app.combinations.run();wait(app)
        assert app.last_error is None and "phot_ERR" in app.combinations.result.table
        matched=app.combinations.result.table.dropna(subset=["phot"])
        assert len(matched)==30
        for side in ("left","right"):app.column_editor.fields[side]["spatial"].set("Sky")
        app.column_editor.apply();wait(app)
        assert app.result is None and app.alignment is None
        assert app.tan.get() and app.workspace.mode["left"].get()=="TAN"
        app.workspace.display_mode.set("Columns");app.workspace._display_changed()
        assert app.workspace.mode["left"].get()=="TAN"
        path=tmp_path/"configured.parquet";write_catalog(app.left,path)
        restored=read_catalog(path)
        assert ColumnRoles.from_catalog(restored)==ColumnRoles.from_catalog(app.left)
        # WCS always uses the declared native columns, even when alignment uses sky.
        monkeypatch.setattr("catapack.gui.filedialog.asksaveasfilename",lambda **_:str(tmp_path/"wcs"))
        app.solve_wcs_dialog();app.root.update()
        dialog=next(w for w in app.root.winfo_children() if isinstance(w,tk.Toplevel) and w.title()=="Catalog WCS calibration")
        origin=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox) and tuple(w.cget("values"))==("0","1"))
        origin.set("0")
        next(w for w in walk(dialog) if isinstance(w,ttk.Button) and w.cget("text")=="Solve and export").invoke()
        wait(app);assert app.last_error is None
        assert app.astrometry.moving_columns==("det_u","det_v")
        assert (tmp_path/"wcs"/"calibrated.parquet").exists()
    finally:app._close()


def test_invalid_roles_are_atomic_and_drafts_survive_navigation(tk_root,tmp_path):
    cat=Catalog.from_dataframe(pd.DataFrame(dict(x=[1.,3.,4.],y=[2.,4.,7.],mag=[10.,11.,12.])))
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    try:
        app._accept_catalogs([cat,cat]);app.column_editor.fields["left"]["priority"].set("y")
        app.tabs.select(app.align_tab);app.choose_columns()
        assert app.column_editor.fields["left"]["priority"].get()=="y"
        previous=app.left;app.result=object();old_result=app.result
        roles=asdict(ColumnRoles.from_catalog(cat));roles["x"]="missing"
        apply_roles(app,{"left":{"roles":roles},"right":{}});wait(app)
        assert "Column does not exist" in app.last_error
        assert app.left is previous and app.result is old_result
    finally:app._close()


def test_tooltips_show_on_readonly_choices_and_all_exports(tk_root,tmp_path):
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    try:
        app.tabs.select(app.align_tab);app.root.update()
        choices=[w for w in walk(app.align_tab) if isinstance(w,ttk.Combobox)]
        strategy=next(w for w in choices if "local" in w.cget("values"))
        assert all(term in strategy.tooltip.text for term in ("local","auto","RANSAC","triangles"))
        strategy.tooltip.show();app.root.update()
        assert strategy.tooltip.window is not None
        text=strategy.tooltip.window.winfo_children()[0].cget("text")
        assert "Current selection: triangles" in text
        strategy.tooltip.hide();strategy.tooltip.ensure_scheduled()
        assert strategy.tooltip.job is not None
        for button in (w for w in walk(app.root) if isinstance(w,ttk.Button)):
            if button.cget("text").startswith(("Save","Export")):
                assert hasattr(button,"tooltip"),button.cget("text")
                assert len(button.tooltip.text)>100
    finally:app._close()


def test_none_spatial_disables_fit_but_keeps_display_and_sky_matching(tk_root,tmp_path):
    xy=np.array([[1.,2.],[3.,5.],[4.,7.],[9.,3.]])
    cat=Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:,0],y=xy[:,1],ra=10+xy[:,0]*.001,dec=xy[:,1]*.001)),sky=SkyColumns("ra","dec","icrs"))
    cat=ColumnRoles("None","x","y").apply(cat)
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    try:
        app._accept_catalogs([cat,cat])
        app.align_catalogs();assert not app.busy and app.alignment is None
        assert "Assign a spatial reference" in app.last_error
        app.workspace.controls.add(0,0);app.workspace.controls.add(1,1);app.workspace.controls.add(2,2)
        app.workspace.fit_manual();assert not app.busy and app.alignment is None
        app.workspace.display_mode.set("RA/Dec");app.workspace.render()
        assert app.workspace.plot_points
        app.fields["radius"].set(".01");app.match();wait(app)
        assert app.last_error is None and len(app.result.matches)==4
    finally:app._close()


def test_pair_load_cannot_change_applied_sky_roles_or_fit_settings(tk_root,tmp_path,monkeypatch):
    from catapack import ControlPairs
    cat=Catalog.from_dataframe(pd.DataFrame(dict(ra=[10.,11.,12.],dec=[0.,.1,-.1])),sky=SkyColumns("ra","dec","icrs"))
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    try:
        app._accept_catalogs([cat,cat])
        roles=ColumnRoles.from_catalog(cat).spatial_spec(cat)
        roles["sky"]["ra_unit"]="hourangle"
        path=tmp_path/"controls.json"
        ControlPairs([(0,0),(1,1),(2,2)]).save(path,cat,cat,views={
            "catalog_roles":{"left":roles,"right":roles},"fit":{"degree":3,"tolerance":20,"refine":True}})
        monkeypatch.setattr("catapack.gui_plots.filedialog.askopenfilename",lambda **_:str(path))
        app.workspace.load_pairs()
        assert app.workspace.controls.pairs==[]
        assert app.workspace.degree.get()=="1" and not app.workspace.refine.get()
        assert app.left.sky.ra_unit=="deg"
        assert "different spatial roles" in app.status.get()
    finally:app._close()


def test_explicit_priority_exclusions_preserve_measurements():
    from catapack import CatalogError
    import pytest
    c=Catalog.from_dataframe(pd.DataFrame(dict(x=[1.,2.,3.],y=[3.,1.,4.],mag=[0.,15.,16.])))
    default=ColumnRoles(priority="mag")
    np.testing.assert_array_equal(default.priority_values(c),[0,15,16])
    filtered=ColumnRoles(priority="mag",priority_exclude="0, 99.999")
    filtered.validate(c)
    assert np.isnan(filtered.priority_values(c)[0])
    assert c.table.mag.iloc[0]==0 and len(c)==3
    np.testing.assert_array_equal(filtered.priority_values(c,"x"),[1,2,3])
    with pytest.raises(CatalogError):ColumnRoles(priority="mag",priority_exclude="nan").validate(c)
    with pytest.raises(CatalogError):ColumnRoles(priority_exclude="0").validate(c)


def test_magnitude_ranks_initialization_and_sentinels_are_suggested():
    """Regression (NGC6749): a manually chosen magnitude must rank the triangle sample,
    and a repeated 0.0 missing-value marker must not rank first."""
    from catapack.gui_roles import ColumnRoles, suggest_sentinels
    mags=np.r_[np.zeros(200),np.linspace(14,27,800)]
    c=Catalog.from_dataframe(pd.DataFrame({"x":np.arange(1000.),"y":np.arange(1000.),"m6061c(6)":mags}))
    roles=ColumnRoles("XY","x","y",magnitude="m6061c(6)")
    assert roles.sampling=="m6061c(6)" and "m6061c(6) (magnitude)" in roles.description(c)
    assert suggest_sentinels(mags)==[0.]
    assert suggest_sentinels(np.linspace(14,27,800))==[]
    ranked=ColumnRoles("XY","x","y",magnitude="m6061c(6)",priority_exclude="0").priority_values(c)
    assert np.isnan(ranked[:200]).all() and np.nanmin(ranked)==14
    assert np.isfinite(ColumnRoles("XY","x","y",magnitude="m6061c(6)",priority_exclude="none").priority_values(c)).all()


def test_missing_priority_failure_explains_the_cause():
    from catapack import align, AlignmentError
    rng=np.random.default_rng(1)
    with pytest.raises(AlignmentError, match="No sampling priority"):
        align(rng.uniform(0,100,(60,2)),rng.uniform(500,900,(60,2)),tolerance=.1,strategy="triangles")
    priority=np.r_[np.zeros(40),np.arange(20.)]
    with pytest.raises(AlignmentError, match="missing-value marker"):
        align(rng.uniform(0,100,(60,2)),rng.uniform(500,900,(60,2)),tolerance=.1,strategy="triangles",
              moving_priority=priority,reference_priority=priority)


def test_editor_prefills_repeated_sentinels_visibly(tk_root,tmp_path):
    rng=np.random.default_rng(4)
    for name,mag in (("a",rng.uniform(14,20,60)),("b",np.r_[np.zeros(20),rng.uniform(14,20,40)])):
        pd.DataFrame(dict(x=rng.uniform(0,100,60),y=rng.uniform(0,100,60),phot=mag)).to_csv(tmp_path/f"{name}.csv",index=False)
    app=CataPackApp(tk.Toplevel(tk_root),paths=(tmp_path/"a.csv",tmp_path/"b.csv"),settings_path=tmp_path/"prefs.json")
    try:
        app.load_catalogs();wait(app)
        for side in ("left","right"):
            app.column_editor.fields[side]["magnitude"].set("phot")
        app.column_editor.apply();wait(app);assert app.last_error is None
        assert ColumnRoles.from_catalog(app.right).priority_exclude=="0"
        assert ColumnRoles.from_catalog(app.left).priority_exclude==""
        assert "ignoring 0" in app.status.get() and "(ignore 0)" in app.role_info.get()
    finally:
        app._close()
