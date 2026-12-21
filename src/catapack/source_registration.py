"""Streaming refinement of catalog registration using stable QR least squares."""
from pathlib import Path
import json
import shutil
import tempfile
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from .alignment import MAX_DEGREE, PlateTransform, TangentPlane, align, _design, _powers, AlignmentError
from .catalog import Catalog
from .disk import crossmatch_to_disk, DiskMatchResult, checkpoint, publish
from .storage import DiskCatalog
from .resources import resolve_working_memory


def _sample(source, columns, priority, count=2000):
    frames, keys, rows = None, None, None
    rng = np.random.default_rng(0)
    for batch in source.iter_batches(columns=list(dict.fromkeys([*columns, *([priority] if priority else []),
                            source.id_column, *([source.sky.ra, source.sky.dec] if source.sky else [])]))):
        frame = batch.table
        xy = frame[list(columns)].to_numpy(float, na_value=np.nan)
        good = np.isfinite(xy).all(axis=1)
        rank = frame[priority].to_numpy(float, na_value=np.nan) if priority else rng.random(len(frame))
        good &= np.isfinite(rank)
        new = frame.loc[good].reset_index(drop=True)
        frames = new if frames is None else pd.concat([frames,new],ignore_index=True)
        keys = rank[good] if keys is None else np.r_[keys,rank[good]]
        rows = batch.source_rows[good] if rows is None else np.r_[rows,batch.source_rows[good]]
        take = np.argsort(keys,kind="stable")[:count]
        frames, keys, rows = frames.iloc[take].reset_index(drop=True),keys[take],rows[take]
    if frames is None or not len(frames): raise AlignmentError("No finite sample coordinates.")
    return Catalog(frames,source.id_column,source.sky,source.source_id,rows,source.metadata)


class _ProjectedSource:
    def __init__(self, source, plane, columns):
        self.source, self.plane, self.columns = source,plane,columns
        self.sky, self.id_column, self.source_id = source.sky,source.id_column,source.source_id
        self.metadata = source.metadata

    def iter_batches(self, *, batch_size=None, columns=None):
        for batch in self.source.iter_batches(batch_size=batch_size):
            xy = self.plane.project(*batch.coordinates_deg())
            frame = batch.table.copy()
            frame[self.columns[0]],frame[self.columns[1]] = xy.T
            yield Catalog(frame,batch.id_column,batch.sky,batch.source_id,batch.source_rows,batch.metadata)


class DiskRegistrationResult:
    """Published source registration: disk caches, transform, pair dataset and config.

    ``iter_pairs`` yields moving/reference correspondences; ``iter_transformed``
    applies the stored model in blocks. ``summary`` returns recorded configuration
    and convergence, not an independent astrometric accuracy certificate.
    """
    def __init__(self, directory):
        self.directory = Path(directory)
        self.model = PlateTransform.load(self.directory/"model.json")
        self.config = json.loads((self.directory/"registration.json").read_text(encoding="utf-8"))
        self.matches = DiskMatchResult(self.directory/"pairs")
        self.moving = DiskCatalog(self.directory/"moving")
        self.reference = DiskCatalog(self.directory/"reference")

    def summary(self):
        """Return recorded configuration, pair count, reference units and convergence metadata."""
        return self.config

    def iter_pairs(self, *, batch_size=None):
        """Yield accepted pairs with moving/reference indices, identities and reference-plane distances in blocks."""
        for frame in self.matches.iter_batches(batch_size=batch_size):
            yield frame.rename(columns={"left_index":"moving_index","right_index":"reference_index",
                                       "left_row":"moving_row","right_row":"reference_row",
                                       "left_id":"moving_id","right_id":"reference_id","separation_arcsec":"distance"})

    def iter_transformed(self, *, batch_size=None):
        """Yield transformed moving Catalog blocks using the stored model; no complete output collection is performed."""
        from .alignment import transform
        from .catalog import SkyColumns
        for batch in self.moving.iter_batches(batch_size=batch_size):
            result = transform(batch,self.model,columns=self.config["moving_columns"])
            if self.model.reference_plane:
                sky = self.model.apply_sky(batch.table[self.config["moving_columns"]].to_numpy(float))
                if {"ra_aligned","dec_aligned"} & set(result.table): raise AlignmentError("Sky output already exists.")
                result.table["ra_aligned"],result.table["dec_aligned"] = sky.T
                result.sky = SkyColumns("ra_aligned","dec_aligned","icrs")
            yield result


@threadpool_limits.wrap(limits=1, user_api="blas")
def register_sources(moving,reference,directory,*,moving_columns=("x","y"),reference_columns=("x","y"),
                     reference_sky=False,tolerance,degree=1,strategy="auto",initial_model=None,
                     moving_priority=None,reference_priority=None,batch_size=None,working_memory_mb=None,
                     workers=1,max_iter=10,max_candidates=100_000_000,cancel=None):
    """Cache sources, initialize from a bounded sample, refine all unique pairs.

    Caller-provided initial_model enables ICP with no triangle initialization.
    Priority column names select bounded bright samples; absent priorities use
    reservoir samples and may fail when common stars are underrepresented.
    """
    if (degree not in range(1,MAX_DEGREE+1) or max_iter < 1 or not np.isfinite(tolerance) or tolerance <= 0):
        raise AlignmentError("Invalid degree, iterations or tolerance.")
    directory = Path(directory)
    if directory.exists(): raise FileExistsError(directory)
    directory.parent.mkdir(parents=True,exist_ok=True)
    working_memory_mb = resolve_working_memory(working_memory_mb)
    stage = Path(tempfile.mkdtemp(prefix=".register-",dir=directory.parent))
    try:
        m = DiskCatalog.create(moving,stage/"moving",batch_size=batch_size,cancel=cancel)
        r = DiskCatalog.create(reference,stage/"reference",batch_size=batch_size,cancel=cancel)
        plane = None; ref = r
        if reference_sky:
            from .alignment import project_sky
            sky_sample = _sample(r,(r.sky.ra,r.sky.dec),reference_priority)
            _,plane = project_sky(sky_sample)
            reference_columns = ("_catapack_tan_x","_catapack_tan_y")
            if set(reference_columns) & set(r.manifest["columns"]): raise AlignmentError("Reserved TAN columns already exist.")
            ref = _ProjectedSource(r,plane,reference_columns)
        ms,rs = _sample(m,moving_columns,moving_priority),_sample(ref,reference_columns,reference_priority)
        if initial_model is None:
            result = align(ms.table[list(moving_columns)].to_numpy(float),rs.table[list(reference_columns)].to_numpy(float),
                    tolerance=tolerance,degree=1,strategy=strategy,max_stars=100,max_trials=3000,
                    moving_priority=ms.table[moving_priority].to_numpy(float) if moving_priority else None,
                    reference_priority=rs.table[reference_priority].to_numpy(float) if reference_priority else None,
                    unit="arcsec" if plane else "pixel",cancel=cancel,workers=workers)
            model = result.model
        else: model = initial_model
        # Keep normalization fixed across streaming QR batches.
        center,scale = ms.table[list(moving_columns)].to_numpy(float).mean(axis=0),ms.table[list(moving_columns)].to_numpy(float).std(axis=0)
        nterms = len(_powers(degree)); previous = None; converged = False
        for iteration in range(max_iter):
            checkpoint(cancel,stage)
            target = stage/f"pairs-{iteration}"
            matched = crossmatch_to_disk(m,ref,target,radius=tolerance,policy="unique",batch_size=batch_size,
                    working_memory_mb=working_memory_mb,max_candidates=max_candidates,cancel=cancel,workers=workers,
                    _planar=((moving_columns,model),(reference_columns,None)))
            R=B=None; count=0; low=np.full(2,np.inf); high=np.full(2,-np.inf)
            for block in matched.iter_batches(batch_size=batch_size):
                checkpoint(cancel)
                mc = m.get_rows(block.left_index.to_numpy())
                rc = r.get_rows(block.right_index.to_numpy())
                x = mc.table[list(moving_columns)].to_numpy(float)
                y = plane.project(*rc.coordinates_deg()) if plane else rc.table[list(reference_columns)].to_numpy(float)
                design = _design((x-center)/scale,degree)
                # Reject gross errors around the preceding geometry; preserve a fixed threshold.
                keep = np.linalg.norm(model.apply(x)-y,axis=1) <= tolerance
                design,y = design[keep],y[keep]
                if not len(y): continue
                low=np.minimum(low,x[keep].min(axis=0)); high=np.maximum(high,x[keep].max(axis=0))
                stack = design if R is None else np.vstack((R,design))
                targets = y if B is None else np.vstack((B,y))
                Q,R = np.linalg.qr(stack,mode="reduced"); B=Q.T@targets; count+=len(y)
            if R is None or count < max(6,nterms) or np.linalg.matrix_rank(R) < nterms:
                raise AlignmentError("Insufficient independent disk correspondences for model refinement.")
            coefficients = np.linalg.lstsq(R,B,rcond=None)[0]
            # Streamed pairs are not kept in memory: the valid domain is their bounding box.
            domain = {"bounds":[float(low[0]),float(high[0]),float(low[1]),float(high[1])],"hull":None}
            if degree > 1:
                # Leading QR block: least squares on the design columns 1, x, y alone (the affine fit).
                domain["affine"] = np.linalg.solve(R[:3,:3],B[:3]).tolist()
            new = PlateTransform(degree,center,scale,coefficients,"arcsec" if plane else "pixel",plane,domain)
            delta = np.max(np.linalg.norm(new.apply(ms.table[list(moving_columns)].to_numpy(float))-model.apply(ms.table[list(moving_columns)].to_numpy(float)),axis=1))
            model = new
            shutil.rmtree(target)
            if delta <= tolerance*1e-6 and previous == count:
                converged=True; break
            previous=count
        final = crossmatch_to_disk(m,ref,stage/"pairs",radius=tolerance,policy="unique",batch_size=batch_size,
                    working_memory_mb=working_memory_mb,max_candidates=max_candidates,cancel=cancel,workers=workers,
                    _planar=((moving_columns,model),(reference_columns,None)))
        model.reference_plane=plane; model.save(stage/"model.json")
        config={"moving_columns":list(moving_columns),"reference_columns":list(reference_columns),"degree":degree,
                "unit":model.unit,"iterations":iteration+1,"converged":converged,"pairs":final.summary()["accepted_pairs"],
                "working_memory_mb":working_memory_mb,"assignment":"unique","epoch_propagated":False}
        (stage/"registration.json").write_text(json.dumps(config,indent=2),encoding="utf-8")
        publish(stage,directory)
        return DiskRegistrationResult(directory)
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True); raise
