import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from catapack import (Catalog,SkyColumns,DiskCatalog,DiskAssociations,AssociationSet,CombinationRecipe,
                      crossmatch_to_disk,register_catalogs,register_sources,fit_transform,open_catalog)


@pytest.mark.parametrize("join",["reference","common","outer"])
def test_store_row_access_and_disk_combination(tmp_path,join):
    def cat(n,shift=0):
        return Catalog.from_dataframe(pd.DataFrame(dict(id=[str(2**60+i) for i in range(n)],
            ra=10+np.arange(n)*.001+shift,dec=np.zeros(n),mag=15+np.arange(n)*.1)),
            id_column="id",sky=SkyColumns("ra","dec","icrs"))
    a,b=cat(80),cat(85)
    stores={alias:DiskCatalog.create(c,tmp_path/alias,batch_size=17) for alias,c in (("a",a),("b",b))}
    selected=stores["b"].get_rows(np.array([70,0,12]))
    np.testing.assert_array_equal(selected.source_rows,[70,0,12])
    assert selected.table.id.iloc[0] == str(2**60+70)
    matched=crossmatch_to_disk(stores["a"],stores["b"],tmp_path/"matches",radius=.1*u.arcsec)
    disk=DiskAssociations.from_matches(stores,{"b":matched},tmp_path/"associations",join=join)
    memory=AssociationSet.from_links({"a":a,"b":b},{"b":np.column_stack((np.arange(80),np.arange(80)))},join=join)
    recipe=CombinationRecipe.from_catacomb("AVE(mag)",names=["mean"])
    expected=recipe.execute(memory).table
    actual=pd.concat([c.table for c in disk.combine(recipe,batch_size=13)],ignore_index=True)
    np.testing.assert_allclose(actual["mean"],expected["mean"])
    assert actual.object_id.is_unique
    np.testing.assert_array_equal(actual.object_id.astype(str),expected.object_id.astype(str))


def test_reordered_store_rejects_positional_links(tmp_path):
    from catapack import CombinationError
    c=Catalog.from_dataframe(pd.DataFrame(dict(id=["a","b"],ra=[10.,20.],dec=[0.,0.])),id_column="id",sky=SkyColumns("ra","dec","icrs"))
    matched=crossmatch_to_disk(c,c,tmp_path/"match",radius=.1*u.arcsec)
    stores={"a":DiskCatalog.create(c.take([1,0]),tmp_path/"a"),"b":DiskCatalog.create(c,tmp_path/"b")}
    with pytest.raises(CombinationError,match="row ordering"):
        DiskAssociations.from_matches(stores,{"b":matched},tmp_path/"bad")


def test_streaming_registration_and_file_sources(tmp_path):
    rng=np.random.default_rng(13); x=rng.uniform(0,100,(180,2)); y=x*1.2+[8,-12]
    a=Catalog.from_dataframe(pd.DataFrame(dict(x=x[:,0],y=x[:,1])))
    b=Catalog.from_dataframe(pd.DataFrame(dict(x=y[:,0],y=y[:,1])))
    initial=fit_transform(x[:10],y[:10],clip=False).model
    result=register_sources(a,b,tmp_path/"registration",initial_model=initial,tolerance=.01,batch_size=30)
    assert result.summary()["pairs"] == 180
    assert sum(len(c) for c in result.iter_transformed(batch_size=25)) == 180
    np.testing.assert_allclose(result.model.apply(x),y,atol=1e-10)
    # Streamed fits record the bounding box of the pairs used as valid domain (also after reload).
    assert result.model.domain["bounds"] == pytest.approx([x[:,0].min(),x[:,0].max(),x[:,1].min(),x[:,1].max()])
    assert not result.model.outside_domain(x).any()
    table=pd.DataFrame(dict(id=[str(2**60+i) for i in range(40)],ra=10+np.arange(40)*.01,dec=np.zeros(40)))
    table.to_csv(tmp_path/"input.csv",index=False)
    source=open_catalog(tmp_path/"input.csv",id_column="id",sky=SkyColumns("ra","dec","icrs"))
    matched=crossmatch_to_disk(source,source,tmp_path/"filematch",radius=.01*u.arcsec,batch_size=7)
    assert matched.summary()["accepted_pairs"] == 40


def test_source_pixel_to_sky(tmp_path):
    from catapack import TangentPlane
    rng=np.random.default_rng(95);xy=rng.uniform(0,1000,(80,2))
    sky=TangentPlane(359.999,-72).unproject((xy-500)*.05)
    m=Catalog.from_dataframe(pd.DataFrame(dict(x=xy[:,0],y=xy[:,1])))
    r=Catalog.from_dataframe(pd.DataFrame(dict(ra=sky[:,0],dec=sky[:,1])),sky=SkyColumns("ra","dec","icrs"))
    result=register_sources(m,r,tmp_path/"skyregistration",reference_sky=True,tolerance=.01,batch_size=19)
    # Without noise the 3-sigma clipping acts on rounding errors: the pairs kept are those kept in memory.
    memory=register_catalogs(m,r,reference_columns=("ra","dec"),reference_sky=True,tolerance=.01).alignment
    assert set(result.iter_pairs().__next__().moving_index)==set(memory.pairs.moving_index)
    assert result.matches.summary()["candidate_pairs"]==80
    pred=result.model.apply_sky(xy)
    from astropy.coordinates import SkyCoord
    assert np.max(SkyCoord(*pred.T,unit="deg").separation(SkyCoord(*sky.T,unit="deg")).arcsec)<.001
