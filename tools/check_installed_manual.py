"""Smoke-check an installed distribution using runtime dependencies only.

Run this script with each clean test environment's Python. Sphinx must be absent.
"""
import importlib.util
import json
from pathlib import Path
import tempfile
import pandas as pd
import catapack
from catapack import Catalog, SkyColumns, write_catalog, read_export
from catapack.cli import main
from catapack.documentation import documentation_path, TOPICS


def check():
    assert importlib.util.find_spec('sphinx') is None,'Sphinx should not be needed'
    page=documentation_path()
    assert 'site-packages' in str(page),'Expected an installed package, not the checkout'
    manifest=json.loads((page.parent/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['version']==catapack.__version__
    assert all((page.parent/name).is_file() for name in manifest['files'])
    for topic in TOPICS:assert documentation_path(topic).is_file()
    api=(page.parent/'api.html').read_text(encoding='utf-8')
    for member in ('DiskCatalog.get_rows','PlateTransform.apply','AstrometricSolution.coordinates','MatchResult.joined'):
        assert 'id="catapack.'+member+'"' in api,member
    assert main(['docs','alignment','--path'])==0
    catalog=Catalog.from_dataframe(pd.DataFrame({'id':['001','002'],'ra':[6.,6.01],
        'dec':[-72.,-72.01],'x':[1.,2.],'y':[3.,4.],'mag':[18.,19.]}),
        id_column='id',sky=SkyColumns('ra','dec','icrs'))
    root=Path(__file__).resolve().parents[1]
    (root/'.tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='installed-manual-',dir=root/'.tmp') as temporary:
        for extension in ('csv','tsv','fits','parquet','h5'):
            target=Path(temporary)/('catalog.'+extension)
            write_catalog(catalog,target)
            restored=read_export(target)
            assert len(restored)==2 and restored.table.id.tolist()==['001','002']
        print('Runtime I/O smoke: CSV, TSV, FITS, Parquet, HDF5 passed.')
    print('Installed manual:',catapack.__version__,len(manifest['files']),'resources; no Sphinx.')


if __name__=='__main__':check()
