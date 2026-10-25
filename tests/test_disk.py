import numpy as np
import pandas as pd
import pytest
from astropy import units as u
from catapack import Catalog, SkyColumns, crossmatch, crossmatch_to_disk, CandidateLimitError, CancelledError


@pytest.mark.parametrize("policy", ["unique", "greedy", "all"])
def test_global_assignment_disk_equivalence(tmp_path, policy):
    rng = np.random.default_rng(6)
    ra = np.r_[rng.uniform(0, 360, 1100), 359.99999, .00001, 20, 30]
    dec = np.r_[rng.uniform(-89, 89, 1100), 1, 1, 89.99999, 89.99999]
    def cat(ra, dec):
        return Catalog.from_dataframe(pd.DataFrame(dict(id=[str(i//2) for i in range(len(ra))], ra=ra, dec=dec)),
                                      id_column="id", sky=SkyColumns("ra", "dec", "icrs"))
    l, r = cat(ra, dec), cat(ra+.000001, dec)
    l = l.take(rng.permutation(len(l))); r = r.take(rng.permutation(len(r)))
    radius = .3*u.arcsec
    expected = crossmatch(l, r, radius=radius, policy=policy)
    actual = crossmatch_to_disk(l, r, tmp_path/"disk", radius=radius, policy=policy, batch_size=47, working_memory_mb=16)
    for kind in ("candidates", "matches", "unmatched_left", "unmatched_right"):
        e = getattr(expected, kind)
        a = pd.concat(list(actual.iter_batches(kind=kind, batch_size=100)), ignore_index=True)
        assert list(a.columns) == list(e.columns)
        pd.testing.assert_frame_equal(a, e, check_dtype=False, atol=1e-8)
    assert actual.summary()["accepted_pairs"] == len(expected.matches)


def test_disk_budget_and_cancel_cleanup(tmp_path):
    c = Catalog.from_dataframe(pd.DataFrame(dict(ra=[1]*10, dec=[2]*10)), sky=SkyColumns("ra", "dec", "icrs"))
    with pytest.raises(CandidateLimitError):
        crossmatch_to_disk(c, c, tmp_path/"fail", radius=1*u.arcsec, max_candidates=2)
    with pytest.raises(CancelledError):
        crossmatch_to_disk(c, c, tmp_path/"cancel", radius=1*u.arcsec, cancel=lambda: True)
    assert not list(tmp_path.iterdir())


def test_greedy_cancel_closes_bitmaps(tmp_path,monkeypatch):
    import catapack.disk as disk
    cancelled=[False];original=disk.np.memmap
    def mapped(path,*args,**kwargs):
        result=original(path,*args,**kwargs)
        if str(path).endswith("used_r.bin"):cancelled[0]=True
        return result
    monkeypatch.setattr(disk.np,"memmap",mapped)
    c=Catalog.from_dataframe(pd.DataFrame(dict(ra=[1.,2.],dec=[0.,0.])),sky=SkyColumns("ra","dec","icrs"))
    with pytest.raises(CancelledError):
        crossmatch_to_disk(c,c,tmp_path/"greedy",radius=.01*u.arcsec,policy="greedy",cancel=lambda:cancelled[0])
    assert not list(tmp_path.iterdir())


def test_many_leaves_have_global_ambiguities(tmp_path,monkeypatch):
    import catapack.disk as disk
    original=disk._partition
    monkeypatch.setattr(disk,"_partition",lambda rec,leaf,cancel:original(rec,10,cancel))
    rng=np.random.default_rng(63)
    c=Catalog.from_dataframe(pd.DataFrame(dict(ra=10+rng.uniform(0,.001,200),dec=rng.uniform(0,.001,200))),sky=SkyColumns("ra","dec","icrs"))
    e=crossmatch(c,c,radius=.3*u.arcsec,policy="unique")
    a=crossmatch_to_disk(c,c,tmp_path/"leaves",radius=.3*u.arcsec,working_memory_mb=16,batch_size=31)
    actual=pd.concat(a.iter_batches(kind="candidates"),ignore_index=True)
    pd.testing.assert_frame_equal(actual,e.candidates,check_dtype=False,atol=1e-8)


@pytest.mark.parametrize("policy",["unique","all","greedy"])
def test_cancel_after_last_query_never_publishes(tmp_path,policy):
    cancelled=[False]
    c=Catalog.from_dataframe(pd.DataFrame(dict(ra=[1.,2.],dec=[0.,0.])),sky=SkyColumns("ra","dec","icrs"))
    def progress(done,total):cancelled[0]=done==total
    with pytest.raises(CancelledError):
        crossmatch_to_disk(c,c,tmp_path/"cancelled",radius=.1*u.arcsec,policy=policy,
                          progress=progress,cancel=lambda:cancelled[0])
    assert not list(tmp_path.iterdir())
