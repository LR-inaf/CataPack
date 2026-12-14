"""Delayed hover events, including captions and nested import inspectors."""
import time
import tkinter as tk
from tkinter import ttk

from catapack.gui import CataPackApp
from catapack.gui_help import FIELD_HELP
from catapack.gui_large import LargeCatalogDialog


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def pump(root, seconds=.12):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        root.update()
        time.sleep(.005)


def test_delayed_import_hovers_on_caption_and_input(tk_root,tmp_path,monkeypatch):
    root=tk.Toplevel(tk_root)
    app=CataPackApp(root,settings_path=tmp_path/'ui.json')
    try:
        root.deiconify();root.update()
        source=tmp_path/'input.csv';source.write_text('x,y\n1,2\n',encoding='utf-8')
        dialog=app.open_import([source]);root.update()
        labels=[w for w in descendants(dialog.window) if isinstance(w,ttk.Label) and w.cget('text') in ('Profile','HDU / dataset')]
        assert len(labels)==2
        for caption in labels:
            row=caption.master
            control=next(w for w in row.winfo_children() if isinstance(w,(ttk.Entry,ttk.Combobox)))
            for widget in (caption,control):
                root.update()
                tip=widget.tooltip;tip.delay=15
                # Do not move the user's desktop pointer. Control hit-testing
                # while exercising real Tk events, timers and popup mapping.
                with monkeypatch.context() as mouse:
                    # Every tooltip must see the same simulated pointer target;
                    # otherwise a real-pointer ancestor timer can replace this
                    # popup during the multi-control test on an active desktop.
                    mouse.setattr(tk.Misc,'winfo_containing',lambda *_:widget)
                    widget.event_generate('<Enter>',x=8,y=8)
                    deadline=time.monotonic()+2
                    while tip.window is None and time.monotonic()<deadline:
                        root.update()
                        time.sleep(.005)
                    assert tip.window is not None,caption.cget('text')
                    text=tip.window.winfo_children()[0].cget('text')
                    assert ('hugs' in text and 'auto' in text) or ('Header/Data Units' in text and '/stars' in text)
                    assert widget.winfo_toplevel()._active_tooltip is tip
                    widget.event_generate('<Leave>',x=0,y=0);pump(root,.035)
                    assert tip.window is None
    finally:
        app._close()


def test_parent_hover_cannot_cover_child_help(tk_root,monkeypatch):
    from catapack.gui_help import hint
    parent=ttk.Frame(tk_root);child=ttk.Label(parent,text='Field')
    hint(parent,'Parent help');hint(child,'Field help')
    tip=parent.tooltip
    monkeypatch.setattr(parent,'winfo_containing',lambda *_:child)
    try:
        tip.delay=1;tip.schedule()
        # Wait for the timer to fire (a fixed short pause was flaky under suite load).
        deadline=time.monotonic()+2
        while tip.job is not None and time.monotonic()<deadline:
            pump(tk_root,.01)
        assert tip.window is None
        assert tip.job is None
    finally:
        parent.destroy()


def test_contextual_labels_and_disk_controls(tk_root,tmp_path):
    root=tk.Toplevel(tk_root);app=CataPackApp(root,settings_path=tmp_path/'ui.json')
    try:
        labels=[w for w in descendants(app.visual_tab) if isinstance(w,ttk.Label) and w.cget('text') in ('Display plane','Aspect','Degree')]
        assert len(labels)==3
        for label in labels:
            assert hasattr(label,'tooltip'),label.cget('text')
        assert hasattr(app.tabs,'tooltip')
        dialog=LargeCatalogDialog(app)
        try:
            controls=[w for w in descendants(dialog.root) if isinstance(w,(ttk.Entry,ttk.Combobox,ttk.Button))]
            assert controls
            assert all(hasattr(w,'tooltip') for w in controls)
            operation=next(w for w in controls if isinstance(w,ttk.Combobox) and str(w.cget('textvariable'))==str(dialog.mode))
            assert 'Pixel → sky' in operation.tooltip.text
            assert 'CataComb' not in operation.tooltip.text
            for side in ('left','right'):
                ra=dialog.vars[side+'_ra_widget'].tooltip.text
                assert 'ICRS DEGREES' in ra and 'below' not in ra
        finally:
            dialog.root.destroy()
        # Keep the distinction between automatic FITS selection and an explicit
        # external HDF5 path: they do not have the same blank-field behavior.
        assert 'exactly one table' in FIELD_HELP['selector']
        assert 'External HDF5 files require this path' in FIELD_HELP['selector']
    finally:
        app._close()


def test_alignment_tolerances_are_ordered_and_explained_separately(tk_root,tmp_path):
    from catapack.gui_help import field_help
    root=tk.Toplevel(tk_root); root.withdraw()
    app=CataPackApp(root,settings_path=tmp_path/'ui.json')
    try:
        labels={w.cget('text'):w for w in descendants(app.align_tab) if isinstance(w,ttk.Label)}
        initial,fit=labels['Initial search tolerance'],labels['Fit tolerance']
        assert 'Plane tolerance' not in labels and initial.master.master is fit.master.master
        row=initial.master.master.pack_slaves()
        assert row.index(initial.master)<row.index(fit.master)  # left to right
        assert initial.tooltip.text==field_help('initial_tolerance')!=field_help('tolerance')==fit.tooltip.text
        assert 'first, rough solution' in initial.tooltip.text and 'Final pairing distance' in fit.tooltip.text
    finally:
        app._close()
