"""Execute the downloadable tutorial in this interpreter's isolated Jupyter kernel."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import nbformat
from nbclient import NotebookClient


def main():
    root=Path(__file__).resolve().parents[1]
    (root/'.tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='manual-notebook-',dir=root/'.tmp') as temporary:
        work=Path(temporary)
        kernel=work/'share/kernels/catapack-manual';kernel.mkdir(parents=True)
        (kernel/'kernel.json').write_text(json.dumps({'argv':[sys.executable,'-m','ipykernel_launcher','-f','{connection_file}'],
            'display_name':'CataPack manual test','language':'python'}),encoding='utf-8')
        os.environ['JUPYTER_PATH']=str(work/'share')+os.pathsep+os.environ.get('JUPYTER_PATH','')
        os.environ['JUPYTER_RUNTIME_DIR']=str(work/'runtime')
        shutil.copyfile(root/'examples/manual_workflow.py',work/'manual_workflow.py')
        notebook=nbformat.read(root/'examples/manual_workflow.ipynb',as_version=4)
        NotebookClient(notebook,timeout=180,kernel_name='catapack-manual',
            resources={'metadata':{'path':str(work)}}).execute()
        report=json.loads((work/'notebook-tutorial/tutorial-report.json').read_text())
        assert report['registered_matches']==100 and report['disk_registration']['pairs']==100
        nbformat.write(notebook,root/'.tmp/manual-notebook-executed.ipynb')
        print('Notebook executed successfully: 100 registered and disk pairs.')


if __name__=='__main__':main()
