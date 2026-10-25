"""Small executable example shared with the backend notebook; no external catalogs."""
from pathlib import Path
import tempfile
import numpy as np
import pandas as pd
from astropy import units as u
from catapack import Catalog,SkyColumns,TangentPlane,solve_wcs,open_catalog,write_catalog,crossmatch_to_disk

rng=np.random.default_rng(42)
xy=rng.uniform(0,1000,(100,2))
sky=TangentPlane(359.999,-72).unproject((xy-500)*.05)
detector=Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:,0],y=xy[:,1])))
reference=Catalog.from_dataframe(pd.DataFrame(dict(ra=sky[:,0],dec=sky[:,1])),sky=SkyColumns("ra","dec","icrs"))
solution=solve_wcs(detector,reference,pixel_origin=0,tolerance=.01,strategy="local",validation_threshold=.001)
assert solution.validation["accepted"]
print(solution.validation)
workspace=Path.cwd()/".tmp";workspace.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=workspace) as folder:
    folder=Path(folder)
    calibrated=solution.transform(detector)
    write_catalog(calibrated,folder/"calibrated.parquet")
    write_catalog(reference,folder/"reference.fits")
    source=open_catalog(folder/"calibrated.parquet")
    target=open_catalog(folder/"reference.fits")
    matched=crossmatch_to_disk(source,target,folder/"matches",radius=.01*u.arcsec)
    assert matched.summary()["accepted_pairs"] == 100
    print(matched.summary()["timings"])
