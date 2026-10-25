import tkinter as tk
import numpy as np
import pandas as pd
from catapack.gui import CataPackApp


def test_large_dialog_preview_does_not_load_full_source(tk_root,tmp_path):
    table=pd.DataFrame(dict(id=np.arange(1000),ra=10+np.arange(1000)*.001,dec=np.zeros(1000)))
    path=tmp_path/"large.csv";table.to_csv(path,index=False)
    app=CataPackApp(tk.Toplevel(tk_root),settings_path=tmp_path/"prefs.json")
    try:
        app.fields["left_path"].set(str(path))
        dialog=app.open_large_catalogs();dialog.preview("left")
        assert len(dialog.tables["left"].get_children())==150
        assert app.left is None
        dialog.root.destroy()
    finally:app._close()
