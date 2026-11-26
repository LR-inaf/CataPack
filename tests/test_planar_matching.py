import time
import json
import tkinter as tk
import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from catapack import (Catalog,SkyColumns,TangentPlane,crossmatch_planar,MatchError,CandidateLimitError,CancelledError,AssociationSet)
from catapack.gui import CataPackApp
from catapack.gui_roles import ColumnRoles


@pytest.mark.parametrize("policy",["unique","greedy","all"])
def test_planar_global_policy_and_identity(tmp_path,policy):
    def cat(x):return Catalog.from_dataframe(pd.DataFrame(dict(id=["duplicate"]*len(x),x=x,y=np.zeros(len(x)))),id_column="id")
    a,b=cat([0.,.08,10.]),cat([.02,10.])
    result=crossmatch_planar(a,b,radius=.1,policy=policy,batch_size=1)
    assert len(result.candidates)==3
    assert len(result.matches)=={"unique":1,"greedy":2,"all":3}[policy]
    assert result.left is a and result.right is b and result.distance_unit=="pixel"
    assert "separation_arcsec" not in result.candidates
    result.write(tmp_path/"result")
    manifest=json.loads((tmp_path/"result/manifest.json").read_text())
    assert manifest["left_sky"] is None and manifest["summary"]["config"]["distance_unit"]=="pixel"
    if policy!="all":assert len(AssociationSet.from_links({"a":a,"b":b},{"b":result}))==3


def test_planar_invalid_budget_cancel_and_snapshots():
    c=Catalog.from_dataframe(pd.DataFrame(dict(x=[0.,1.,np.nan],y=[0.,0.,0.])))
    with pytest.raises(MatchError):crossmatch_planar(c,c,radius=.1)
    result=crossmatch_planar(c,c,radius=.1,invalid="exclude")
    assert len(result.matches)==2 and result.unmatched_left.reason.tolist()==["invalid_coordinates"]
    assert not result.left_xy.flags.writeable
    with pytest.raises(CandidateLimitError):crossmatch_planar(c,c,radius=10,invalid="exclude",max_candidates=1)
    with pytest.raises(CancelledError):crossmatch_planar(c,c,radius=.1,cancel=lambda:True)
    for radius in (True,np.bool_(True),"1",np.nan,0):
        with pytest.raises(MatchError):crossmatch_planar(c,c,radius=radius)


@pytest.mark.parametrize("policy",["unique","greedy","all"])
def test_planar_disk_and_cli_parity(tmp_path,policy,capsys):
    from catapack import crossmatch_planar_to_disk,open_catalog
    from catapack.cli import main
    a=Catalog.from_dataframe(pd.DataFrame(dict(x=[0.,.08,10.],y=[0.,0.,0.])))
    b=Catalog.from_dataframe(pd.DataFrame(dict(x=[.02,10.],y=[0.,0.])))
    expected=crossmatch_planar(a,b,radius=.1,policy=policy)
    disk=crossmatch_planar_to_disk(a,b,tmp_path/"disk",radius=.1,policy=policy,batch_size=1)
    assert disk.summary()["config"]["distance_unit"]=="pixel"
    actual=pd.concat(disk.iter_batches(kind="candidates"),ignore_index=True)
    for col in actual:
        if col in expected.candidates:np.testing.assert_array_equal(actual[col].to_numpy(),expected.candidates[col].to_numpy())
    for name,cat in (("a",a),("b",b)):cat.table.to_csv(tmp_path/f"{name}.csv",index=False)
    assert main(["match",str(tmp_path/"a.csv"),str(tmp_path/"b.csv"),"--plane","--radius",".1",
                 "--policy",policy,"--output",str(tmp_path/"cli")])==0
    assert (tmp_path/"cli/matches.csv").exists()
    if policy=="unique":
        assert main(["match",str(tmp_path/"a.csv"),str(tmp_path/"b.csv"),"--plane","--radius",".1",
                     "--disk","--output",str(tmp_path/"cli-disk")])==0
        assert (tmp_path/"cli-disk/results.sqlite").exists()


@pytest.mark.parametrize("sky_reference",[False,True])
def test_gui_registered_match_without_moving_sky_and_downstream(tk_root,tmp_path,sky_reference):
    from catapack import crossmatch
    rng=np.random.default_rng(85);xy=rng.uniform(-100,100,(50,2));target=xy*1.2+[10,-20]
    m=Catalog.from_dataframe(pd.DataFrame(dict(id=[str(i) for i in range(50)],x=xy[:,0],y=xy[:,1],mag=np.arange(50)*.1+15)),id_column="id")
    r=Catalog.from_dataframe(pd.DataFrame(dict(id=[str(i) for i in range(50)],x=target[:,0],y=target[:,1],mag=np.arange(50)*.1+15.2)),id_column="id")
    if sky_reference:
        sky=TangentPlane(359.999,-72).unproject(target)
        r.table["ra"],r.table["dec"]=sky.T;r=r.with_columns(sky=SkyColumns("ra","dec","icrs"))
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    def wait():
        deadline=time.monotonic()+20
        while app.busy and time.monotonic()<deadline:app.root.update();time.sleep(.01)
        assert not app.busy and app.last_error is None,app.last_error
    try:
        app._accept_catalogs([r,m]);app.fields["tolerance"].set(".01")
        app.align_catalogs();wait();assert len(app.alignment.pairs)>=30
        assert app.match_unit.get()==("arcsec" if sky_reference else "pixel")
        app.fields["radius"].set(".001");app.match();wait()
        assert len(app.result.matches)==50 and app.result.left is app.left and app.result.right is app.right
        assert app.right.sky is None
        app.same_band.set(True);app.combine();wait()
        expected=15+app.result.matches.left_index.to_numpy()*.1+.1
        np.testing.assert_allclose(app.photometry.table.value,expected)
        app.combinations.link_mode.set("Matching")
        from catapack import CombinationRecipe
        app.combinations.specs=CombinationRecipe.from_catacomb("a.mag",names=["reference_mag"]).columns
        recipe,build,options=app.combinations.capture();assert len(build())==50
        app.residuals.source.set("Matching")
        for kind in app.residuals.PAIR_PLOTS:
            app.residuals.plot_kind.set(kind);app.residuals.render()
            assert app.residuals.data is not None and app.residuals.data[2]==app.match_unit.get()
        app.match_table.selection_set(app.match_table.get_children()[0]);app._inspect_table_pair("Matching")
        assert app.selected_pair is not None and app.workspace.selection_artists and app.residuals.selection_artists
        app.align_catalogs();wait()
        assert app.result is None and app.photometry is None
        assert not app.match_table.get_children() and not app.photo_table.get_children()
        app.match_mode.set("Original sky");app.refresh_match_frame();app.match()
        assert not app.busy and "Original sky requires" in app.last_error
    finally:app._close()


def test_angular_seed_radius_survives_plane_units_and_rerun(tk_root,tmp_path):
    rng=np.random.default_rng(30)
    xy=rng.uniform(-50,50,(30,2));sky=TangentPlane(10.,-30.).unproject(xy)
    def cat(data):return Catalog.from_dataframe(pd.DataFrame(dict(ra=data[:,0],dec=data[:,1])),sky=SkyColumns("ra","dec","icrs"))
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    def wait():
        deadline=time.monotonic()+15
        while app.busy and time.monotonic()<deadline:app.root.update();time.sleep(.01)
        assert not app.busy and app.last_error is None,app.last_error
    try:
        moving=sky.copy();moving[:,0]+=.05/3600
        app._accept_catalogs([cat(sky),cat(moving)])
        app.tan.set(False);app.fields["tolerance"].set(".001")
        app.align_catalogs();wait()
        assert app.match_unit.get()=="deg"
        assert app.angular_match_radius()==pytest.approx(.3)
        app.align_catalogs();wait()
        assert len(app.alignment.pairs)>20
        app.match_unit.set("pixel");app.fields["radius"].set("2")
        assert app.angular_match_radius()==pytest.approx(.3)
    finally:app._close()


def test_explicit_native_search_without_sky_or_registration(tk_root,tmp_path):
    a=Catalog.from_dataframe(pd.DataFrame(dict(x=[0.,10.,20.],y=[0.,10.,20.])))
    b=Catalog.from_dataframe(pd.DataFrame(dict(x=[.01,10.01,20.01],y=[0.,10.,20.])))
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    try:
        app._accept_catalogs([a,b]);app.match_mode.set("Native plane");app.refresh_match_frame()
        app.fields["radius"].set(".05");app.match()
        deadline=time.monotonic()+10
        while app.busy and time.monotonic()<deadline:app.root.update();time.sleep(.01)
        assert app.last_error is None and len(app.result.matches)==3
        assert app.result.distance_unit=="pixel" and app.alignment is None
    finally:app._close()


def test_import_role_labels_and_dynamic_tab_hovers(tk_root,tmp_path):
    from tkinter import ttk
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    def walk(parent):
        for widget in parent.winfo_children():
            yield widget
            yield from walk(widget)
    try:
        for label in (w for w in walk(app.import_page) if isinstance(w,ttk.Label) and w.cget("text") in ("File","Profile","HDU / dataset","IMPORT SETTINGS")):
            assert hasattr(label,"tooltip"),label.cget("text")
        c=Catalog.from_dataframe(pd.DataFrame(dict(x=[1.,2.],y=[2.,3.])))
        app._accept_catalogs([c,c]);app.root.update()
        for label in (w for w in walk(app.column_editor.frame) if isinstance(w,(ttk.Label,ttk.LabelFrame)) and
                      w.cget("text") in ("Identity","Spatial reference","Photometry","Native X column","Native Y column","Use for alignment")):
            assert hasattr(label,"tooltip"),label.cget("text")
        tip=app.catalog_setup.tooltip;part=["Import instructions"]
        tip.text=lambda:part[0];tip.show();assert tip.window is not None
        part[0]="Column role instructions";tip.ensure_scheduled()
        assert tip.window is None and tip.job is not None
        tip.hide()
    finally:app._close()
