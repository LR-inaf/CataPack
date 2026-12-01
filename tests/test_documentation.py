"""Installed manual contract, navigation and executable tutorial checks."""
import importlib.util
import inspect
import json
from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import unquote, urlsplit

import pytest
import catapack
from catapack import documentation as docs
from catapack.cli import main


class Links(HTMLParser):
    def __init__(self):
        super().__init__();self.links=[];self.ids=set()
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if 'id' in attrs:self.ids.add(attrs['id'])
        for key in ('href','src'):
            if key in attrs:self.links.append(attrs[key])


def test_bundle_links_topics_assets_and_public_api():
    bundle=docs.documentation_path().parent
    pages={p:Links() for p in bundle.rglob('*.html')}
    for page,parser in pages.items():parser.feed(page.read_text(encoding='utf-8'))
    for page,parser in pages.items():
        for link in parser.links:
            split=urlsplit(link)
            if split.scheme or split.netloc or not split.path and not split.fragment:continue
            target=(page.parent/unquote(split.path)).resolve() if split.path else page
            assert target.is_relative_to(bundle.resolve()),(page,link)
            assert target.is_file(),(page,link)
            if split.fragment and target in pages:
                assert unquote(split.fragment) in pages[target].ids,(page,link)
    for topic,target in docs.TOPICS.items():
        page=docs.documentation_path(topic)
        if '#' in target:assert target.split('#')[1] in pages[page].ids
    api_ids=pages[bundle/'api.html'].ids
    manifest=json.loads((bundle/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['version']==catapack.__version__
    assert manifest['api_exports']==catapack.__all__
    for name in catapack.__all__:
        assert 'catapack.'+name in api_ids,name
        obj=getattr(catapack,name)
        assert inspect.getdoc(obj),name
        if inspect.isclass(obj) and not issubclass(obj,Exception):
            for member,value in inspect.getmembers(obj):
                if member.startswith('_') or member not in obj.__dict__:continue
                if inspect.isfunction(value) or inspect.ismethod(value) or isinstance(value,property):
                    assert f'catapack.{name}.{member}' in api_ids,(name,member)
    assert (bundle/'searchindex.js').is_file()
    notices=(bundle/'_static/third-party-notices.txt').read_text(encoding='utf-8')
    assert all(name in notices for name in ('sphinx','furo','sphinx-basic-ng','Pygments','snowballstemmer'))
    assert 'Permission is hereby granted' in notices
    assert 'Redistribution and use in source and binary forms' in notices
    # No CDN dependencies in page assets. External reference hyperlinks are fine.
    for page in pages:
        text=page.read_text(encoding='utf-8')
        assert 'src="https://' not in text and 'src="http://' not in text


def test_docs_cli_browser_and_paths(monkeypatch,capsys):
    opened=[];monkeypatch.setattr(docs.webbrowser,'open',lambda uri,**kw:opened.append(uri) or True)
    assert main(['docs'])==0 and opened[-1].endswith('/index.html')
    assert main(['docs','roles'])==0 and opened[-1].endswith('/catalogs.html#column-roles')
    assert main(['docs','alignment','--path'])==0
    assert str(docs.documentation_path('alignment')) in capsys.readouterr().out
    count=len(opened)
    assert main(['docs','--list'])==0
    assert 'large-catalogs' in capsys.readouterr().out and len(opened)==count
    monkeypatch.setattr(docs.webbrowser,'open',lambda *a,**kw:False)
    assert main(['docs','wcs'])==1
    assert 'manually: file:' in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:main(['docs','../other'])
    assert exc.value.code==2


def test_manual_missing_mismatch_and_spaces(tmp_path,monkeypatch):
    package=tmp_path/'with spaces'/'catapack';package.mkdir(parents=True)
    monkeypatch.setattr(docs,'__file__',str(package/'documentation.py'))
    with pytest.raises(RuntimeError,match='missing or damaged'):docs.documentation_path()
    bundle=package/'_docs';bundle.mkdir()
    (bundle/'manifest.json').write_text('[]')
    with pytest.raises(RuntimeError,match='manifest is damaged'):docs.documentation_path()
    (bundle/'manifest.json').write_text(json.dumps({'version':'bad'}))
    with pytest.raises(RuntimeError,match='does not match'):docs.documentation_path()
    (bundle/'manifest.json').write_text(json.dumps({'version':catapack.__version__}))
    (bundle/'index.html').write_text('manual')
    assert '%20' in docs.documentation_uri()
    with pytest.raises(RuntimeError,match='page is missing'):docs.documentation_path('wcs')


def test_generated_cli_uses_the_installed_command():
    source=Path(__file__).resolve().parents[1]/'docs/manual/cli.md'
    text=source.read_text(encoding='utf-8')
    assert 'usage: catapack match' in text
    assert 'build_manual.py match' not in text


def test_notebook_changes_invalidate_manual_fingerprint(tmp_path,monkeypatch):
    script=Path(__file__).resolve().parents[1]/'tools/build_manual.py'
    spec=importlib.util.spec_from_file_location('build_manual',script)
    builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
    (tmp_path/'docs/manual').mkdir(parents=True)
    (tmp_path/'tools').mkdir();shutil.copyfile(script,tmp_path/'tools/build_manual.py')
    (tmp_path/'examples').mkdir()
    for name in ('manual_workflow.py','manual_workflow.ipynb'):
        (tmp_path/'examples'/name).write_text('first')
    monkeypatch.setattr(builder,'ROOT',tmp_path)
    monkeypatch.setattr(builder,'SOURCE',tmp_path/'docs/manual')
    monkeypatch.setattr(builder,'__file__',str(tmp_path/'tools/build_manual.py'))
    first=builder.fingerprint()
    (tmp_path/'examples/manual_workflow.ipynb').write_text('changed')
    assert builder.fingerprint()!=first


def test_gui_documentation_routes(tk_root,tmp_path,monkeypatch):
    import tkinter as tk
    from tkinter import ttk
    from catapack.gui import CataPackApp
    from catapack.gui_large import LargeCatalogDialog
    seen=[];monkeypatch.setattr(docs,'open_documentation',lambda topic:seen.append(topic))
    root=tk.Toplevel(tk_root);app=CataPackApp(root,settings_path=tmp_path/'settings.json')
    try:
        def walk(w):
            yield w
            for child in w.winfo_children():yield from walk(child)
        menu=app.menus['help']
        manual=next(i for i in range(menu.index('end')+1) if menu.type(i)=='command' and menu.entrycget(i,'label')=='Manual')
        menu.invoke(manual);assert seen[-1]=='index'
        for tab,topic in ((app.align_tab,'alignment'),(app.match_tab,'matching'),(app.combination_tab,'combination')):
            app.tabs.select(tab);root.update();app.show_documentation();assert seen[-1]==topic
        assert root.bind('<F1>')
        large=LargeCatalogDialog(app)
        try:assert large.root.bind('<F1>')
        finally:large.root.destroy()
    finally:app._close()


def test_executable_tutorial_and_cli(tmp_path):
    script=Path(__file__).resolve().parents[1]/'examples/manual_workflow.py'
    spec=importlib.util.spec_from_file_location('manual_workflow',script)
    tutorial=importlib.util.module_from_spec(spec);spec.loader.exec_module(tutorial)
    output=tmp_path/'tutorial with spaces'
    report=tutorial.run(output)
    assert report['registered_matches']==report['sky_matches']==100
    assert report['disk_registration']['pairs']==100
    assert report['wcs_validation']['available']
    assert main(['match',str(output/'reference.csv'),str(output/'sky-comparison.csv'),
        '--frame','icrs','--radius-arcsec','0.05','--output',str(tmp_path/'cli-result')])==0
    assert main(['align',str(output/'detector.csv'),str(output/'reference.csv'),
        '--reference-sky','--reference-x','ra','--reference-y','dec','--tolerance','0.05',
        '--degree','1','--strategy','auto','--output',str(tmp_path/'cli-registered.parquet'),
        '--model',str(tmp_path/'cli-model.json'),'--pairs',str(tmp_path/'cli-pairs.csv')])==0
    with pytest.raises(FileExistsError):tutorial.run(output)
