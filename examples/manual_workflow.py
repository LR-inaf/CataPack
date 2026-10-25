"""Small deterministic tutorial; requires no downloads or private catalogs.

Run: python manual_workflow.py --output new-tutorial
All files are created below a new directory; existing directories are protected.
"""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from astropy import units as u
from catapack import (Catalog, SkyColumns, TangentPlane, register_catalogs,
    crossmatch, crossmatch_planar, project_sky, solve_wcs, align_from_pairs,
    combine_matched_photometry, AssociationSet, CombinationRecipe,
    write_catalog, open_catalog, crossmatch_to_disk, register_sources)


def run(output):
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    rng=np.random.default_rng(72)
    xy=rng.uniform(50,950,(100,2))
    angle=.17
    matrix=.04*np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
    tangent=(xy-500)@matrix.T
    ra,dec=TangentPlane(6.,-72.).unproject(tangent).T
    sky=SkyColumns("ra","dec","icrs",epoch="J2015.0")
    reference=Catalog.from_dataframe(pd.DataFrame({"star":np.arange(100),"ra":ra,"dec":dec,
        "x":tangent[:,0],"y":tangent[:,1],"mag":rng.uniform(16,20,100),"err":.02}),id_column="star",sky=sky)
    detector=Catalog.from_dataframe(pd.DataFrame({"x":xy[:,0],"y":xy[:,1],
        "mag":reference.table.mag.to_numpy()+rng.normal(0,.01,100),"err":.02}))
    second=Catalog.from_dataframe(reference.table.copy(),id_column="star",sky=sky)
    second.table["ra"]+=.002/3600
    for name,catalog in (("reference",reference),("detector",detector),("sky-comparison",second)):
        write_catalog(catalog,output/f"{name}.csv")
    sky_match=crossmatch(reference,second,radius=.05*u.arcsec)
    registration=register_catalogs(detector,reference,reference_sky=True,tolerance=.05,
        max_stars=40,strategy="auto",degree=1)
    rxy,_=project_sky(reference)
    match=crossmatch_planar(reference,detector,radius=.05,left_xy=rxy,
        right_xy=registration.catalog.table[["x_aligned","y_aligned"]].to_numpy(),unit="arcsec")
    match.write(output/"matches")
    registration.alignment.model.save(output/"model.json")
    write_catalog(registration.catalog,output/"registered.parquet")
    # The controlled identities are known only because these data are synthetic.
    controls=np.column_stack((np.arange(12),np.arange(12)))
    manual=align_from_pairs(xy,rxy,controls,unit="arcsec")
    native=register_catalogs(detector,reference,tolerance=.05,strategy="auto",max_stars=40)
    solution=solve_wcs(detector,reference,pixel_origin=0,tolerance=.05,strategy="auto",max_stars=40)
    solution.write(output/"wcs")
    calibrated=solution.transform(detector)
    write_catalog(calibrated,output/"calibrated.parquet")
    photo=combine_matched_photometry(match,left_column="mag",right_column="mag",left_error="err",right_error="err")
    photo.table.to_csv(output/"photometry.csv",index=False)
    links=AssociationSet.from_links({"a":reference,"b":detector},{"b":match},join="common")
    recipe=CombinationRecipe([{"name":"reference_mag","expression":"a.mag"},
                              {"name":"comparison_mag","expression":"b.mag"},
                              {"name":"difference","expression":"a.mag-b.mag"}])
    recipe.execute(links).write(output/"combined.parquet")
    # Use file-backed sources for an equivalent small disk demonstration.
    a=open_catalog(output/"reference.csv",sky=sky)
    b=open_catalog(output/"sky-comparison.csv",sky=sky)
    disk=crossmatch_to_disk(a,b,output/"disk-matches",radius=.05*u.arcsec,working_memory_mb=16)
    registered_disk=register_sources(open_catalog(output/"detector.csv"),a,output/"disk-registration",
        reference_sky=True,tolerance=.05,working_memory_mb=16)
    summary={"sky_matches":len(sky_match.matches),"registered_matches":len(match.matches),
        "manual_pairs":len(manual.pairs),"native_pairs":len(native.alignment.pairs),
        "wcs_validation":solution.validation,"disk_matches":disk.summary(),
        "disk_registration":registered_disk.summary()}
    (output/"tutorial-report.json").write_text(json.dumps(summary,indent=2,default=str),encoding="utf-8")
    assert len(match.matches)==100 and len(sky_match.matches)==100
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",default="catapack-tutorial")
    args=parser.parse_args()
    print(json.dumps(run(args.output),indent=2,default=str))
