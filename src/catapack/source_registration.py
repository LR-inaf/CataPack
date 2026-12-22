"""Catalog registration in blocks, for catalogs larger than the working memory.

The rules are those of alignment.align: nearest one-to-one pairs within the
tolerance, 3-sigma clipping around the median residual, and the tangent point of
the whole reference. The data stay on disk and are read one block at a time.
"""
from pathlib import Path
import hashlib
import json
import shutil
import sqlite3
import tempfile
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from scipy.spatial import ConvexHull, QhullError
from .alignment import MAX_DEGREE, ROUNDING_FRACTION, PlateTransform, TangentPlane, align, clip_limit, domain_of, _design, _powers, AlignmentError
from .catalog import Catalog
from .disk import crossmatch_to_disk, DiskMatchResult, checkpoint, publish
from .storage import DiskCatalog
from .resources import resolve_working_memory, rows_per_block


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
    if frames is None or not len(frames): raise AlignmentError("No row has a position (and a finite sampling priority).")
    return Catalog(frames,source.id_column,source.sky,source.source_id,rows,source.metadata)


class ProjectedSource:
    def __init__(self, source, plane, columns):
        self.source, self.plane, self.columns = source,plane,columns
        self.sky, self.id_column, self.source_id = source.sky,source.id_column,source.source_id
        self.metadata = source.metadata

    def iter_batches(self, *, batch_size=None, columns=None):
        for batch in self.source.iter_batches(batch_size=batch_size):
            xy = self.plane.project_visible(*batch.coordinates_deg())
            frame = batch.table.copy()
            frame[self.columns[0]],frame[self.columns[1]] = xy.T
            yield Catalog(frame,batch.id_column,batch.sky,batch.source_id,batch.source_rows,batch.metadata)


def order_statistic(blocks, rank, *, limit=1_000_000):
    """Exact rank-th smallest value (from 0) of blocks(), an iterator of arrays, with at most about limit in memory."""
    low = min(float(b.min()) for b in blocks() if len(b))
    high = max(float(b.max()) for b in blocks() if len(b))
    below = 0
    while True:
        inside = sum(int(np.count_nonzero((b >= low) & (b <= high))) for b in blocks())
        if inside <= limit or low == high:
            if low == high:
                return low
            values = np.concatenate([b[(b >= low) & (b <= high)] for b in blocks()])
            return float(np.partition(values, rank-below)[rank-below])
        edges = np.linspace(low, high, 4097)
        total = np.cumsum(sum(np.histogram(b, edges)[0] for b in blocks()))
        i = int(np.searchsorted(total, rank-below, side="right"))
        below += int(total[i-1]) if i else 0
        narrowed = float(edges[i]), float(edges[i+1])
        if narrowed == (low, high) or narrowed[1] <= np.nextafter(narrowed[0], np.inf):
            return min(float(b[b >= narrowed[0]].min()) for b in blocks() if (b >= narrowed[0]).any())
        low, high = narrowed


def streaming_median(blocks, count, *, limit=1_000_000):
    """numpy.median of the count values in blocks()."""
    first = order_statistic(blocks, (count-1)//2, limit=limit)
    return first if count % 2 else (first+order_statistic(blocks, count//2, limit=limit))/2


def _tangent_plane(source, folder, memory):
    """project_sky's plane (circular mean RA, median Dec) for a source read in blocks."""
    sums, count, path = np.zeros(2), 0, folder/"dec.bin"
    with path.open("wb") as stream:
        for batch in source.iter_batches(columns=[source.id_column, source.sky.ra, source.sky.dec]):
            ra, dec = batch.coordinates_deg()
            valid = np.isfinite(ra) & np.isfinite(dec)
            ra, dec = ra[valid], dec[valid]
            if (np.abs(dec) > 90).any():
                raise AlignmentError("Declination is outside [-90, 90] degrees.")
            sums += np.sin(np.deg2rad(ra)).sum(), np.cos(np.deg2rad(ra)).sum()
            count += len(ra)
            np.asarray(dec, float).tofile(stream)
    if not count:
        raise AlignmentError("No row of the reference has a sky position.")
    median = streaming_median(lambda: _read_blocks(path, float, memory), count)
    path.unlink()
    return TangentPlane(float(np.rad2deg(np.arctan2(sums[0]/count, sums[1]/count)) % 360), median)


def _read_blocks(path, dtype, memory):
    """Blocks of a binary file, within memory MiB."""
    size = np.dtype(dtype).itemsize
    left, rows = path.stat().st_size//size, rows_per_block(4*size, working_memory_mb=memory)
    with path.open("rb") as stream:
        while left > 0:  # numpy allocates all the rows requested, even beyond the end of the file
            block = np.fromfile(stream, dtype, min(rows, left))
            left -= len(block)
            yield block


def _positions(source, columns, path):
    """Write the two coordinate columns to a file and return them as an (N, 2) memory map."""
    with path.open("wb") as stream:
        for batch in source.iter_batches():
            batch.table[list(columns)].to_numpy(float, na_value=np.nan).tofile(stream)
    return np.memmap(path, mode="r", dtype=float).reshape(-1, 2)


_PAIR = np.dtype([("moving", "i8"), ("reference", "i8"), ("x", "f8", (2,)), ("y", "f8", (2,))])


class _Pairs:
    """Corresponding positions of one iteration, in a file read in blocks; keep marks those not clipped."""

    def __init__(self, matched, moving_xy, reference_xy, path, memory):
        self.path, self.memory = path, memory
        db = sqlite3.connect(matched.directory/"results.sqlite")
        try:
            cursor = db.execute("SELECT l,r FROM candidates WHERE accepted=1 ORDER BY l")
            size = rows_per_block(16*_PAIR.itemsize, working_memory_mb=memory)  # Python tuples
            with path.open("wb") as stream:
                while rows := cursor.fetchmany(size):
                    index = np.array(rows, np.int64)
                    block = np.empty(len(index), _PAIR)
                    block["moving"], block["reference"] = index.T
                    block["x"], block["y"] = moving_xy[index[:, 0]], reference_xy[index[:, 1]]
                    block.tofile(stream)
        finally:
            db.close()
        self.keep = np.ones(path.stat().st_size//_PAIR.itemsize, bool)

    def blocks(self, *, kept=True):
        start = 0
        for block in _read_blocks(self.path, _PAIR, self.memory):
            keep = self.keep[start:start+len(block)]
            start += len(block)
            yield block[keep] if kept else block

    def fit(self, degree, center, scale):
        """Least-squares coefficients of the kept pairs, by streaming QR; the affine ones (first three terms) too."""
        R = B = None
        for block in self.blocks():
            if not len(block):
                continue
            design, y = _design((block["x"]-center)/scale, degree), block["y"]
            if R is not None:
                design, y = np.vstack((R, design)), np.vstack((B, y))
            Q, R = np.linalg.qr(design, mode="reduced")
            B = Q.T@y
        nterms = len(_powers(degree))
        if R is None or np.linalg.matrix_rank(R) < nterms:
            raise AlignmentError("Rank-deficient plate model; use independent pairs or lower degree.")
        affine = np.linalg.solve(R[:3, :3], B[:3]).tolist() if degree > 1 else None
        return np.linalg.lstsq(R, B, rcond=None)[0], affine

    def clip(self, degree, center, scale, *, clip_floor=0., sigma=3., max_iter=10):
        """The iterations of alignment.fit_transform with clip=True; return the final fit."""
        nterms = len(_powers(degree))
        extent = max(float(np.abs(block["y"]).max()) for block in self.blocks())
        for iteration in range(max_iter+1):
            coefficients, affine = self.fit(degree, center, scale)
            if iteration == max_iter or self.keep.sum() <= nterms:
                break

            def distances(kept=True, coefficients=coefficients):
                for block in self.blocks(kept=kept):
                    yield np.linalg.norm(_design((block["x"]-center)/scale, degree)@coefficients-block["y"], axis=1)
            count = int(self.keep.sum())
            median = streaming_median(distances, count)
            mad = 1.4826*streaming_median(lambda: (np.abs(d-median) for d in distances()), count)  # noqa: B023
            limit = clip_limit(median, mad, extent, sigma, clip_floor)
            new = self.keep & np.concatenate([d <= limit for d in distances(kept=False)])
            if np.array_equal(new, self.keep):
                break
            if new.sum() < nterms:
                raise AlignmentError("Clipping leaves insufficient independent pairs.")
            self.keep = new
        return coefficients, affine

    def domain(self):
        """domain_of the kept moving positions, whose hull is that of the hulls of the blocks."""
        corners = np.empty((0, 2))
        for block in self.blocks():
            corners = np.vstack((corners, block["x"]))
            if len(corners) > 3:
                try:
                    corners = corners[np.sort(ConvexHull(corners).vertices)]
                except (QhullError, ValueError):  # aligned points: keep the extremes
                    corners = corners[np.unique([f(corners[:, i]) for f in (np.argmin, np.argmax) for i in (0, 1)])]
        return domain_of(corners)

    def key(self):
        digest = hashlib.sha256()
        for block in self.blocks():
            digest.update(np.column_stack((block["moving"], block["reference"])).tobytes())
        return digest.hexdigest()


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
        from .registration import add_aligned_sky
        plane, columns = self.model.reference_plane, tuple(self.config["reference_columns"])
        on_sky = plane or (self.reference.sky is not None and columns == (self.reference.sky.ra, self.reference.sky.dec))
        for batch in self.moving.iter_batches(batch_size=batch_size):
            result = transform(batch,self.model,columns=self.config["moving_columns"])
            if on_sky:
                add_aligned_sky(result,plane,self.reference.sky,self.moving.sky.epoch if self.moving.sky else None)
            yield result


@threadpool_limits.wrap(limits=1, user_api="blas")
def register_sources(moving,reference,directory,*,moving_columns=("x","y"),reference_columns=("x","y"),
                     reference_sky=False,tolerance,degree=1,strategy="auto",initial_model=None,
                     moving_priority=None,reference_priority=None,batch_size=None,working_memory_mb=None,
                     workers=1,max_iter=10,max_candidates=100_000_000,cancel=None,unit="pixel",
                     max_stars=100,max_trials=3000):
    """Register catalogs larger than the memory, with the data on disk and the rules of ``align``.

    The initial geometry comes from a bounded sample (its triangles use max_stars and
    max_trials); every following iteration uses the nearest one-to-one pairs of the
    whole catalogs within the tolerance, clipped at 3 sigma, so that the result is that
    of register_catalogs. unit names the plane of native reference columns (TAN planes
    are in arcsec). A caller-provided initial_model replaces the search of the initial
    geometry. Priority column names select bounded bright samples; absent priorities use
    reservoir samples and may fail when common stars are underrepresented.
    """
    if (degree not in range(1,MAX_DEGREE+1) or max_iter < 1 or not np.isfinite(tolerance) or tolerance <= 0):
        raise AlignmentError("Invalid degree, iterations or tolerance.")
    directory = Path(directory)
    if directory.exists(): raise FileExistsError(directory)
    directory.parent.mkdir(parents=True,exist_ok=True)
    working_memory_mb = resolve_working_memory(working_memory_mb)
    stage = Path(tempfile.mkdtemp(prefix=".register-",dir=directory.parent))
    maps = []
    try:
        m = DiskCatalog.create(moving,stage/"moving",batch_size=batch_size,cancel=cancel)
        r = DiskCatalog.create(reference,stage/"reference",batch_size=batch_size,cancel=cancel)
        plane = None; ref = r
        if reference_sky:
            plane = _tangent_plane(r,stage,working_memory_mb)
            unit = "arcsec"
            reference_columns = ("_catapack_tan_x","_catapack_tan_y")
            if set(reference_columns) & set(r.manifest["columns"]): raise AlignmentError("Reserved TAN columns already exist.")
            ref = ProjectedSource(r,plane,reference_columns)
        ms,rs = _sample(m,moving_columns,moving_priority),_sample(ref,reference_columns,reference_priority)
        if initial_model is None:
            result = align(ms.table[list(moving_columns)].to_numpy(float),rs.table[list(reference_columns)].to_numpy(float),
                    tolerance=tolerance,degree=1,strategy=strategy,max_stars=max_stars,max_trials=max_trials,
                    moving_priority=ms.table[moving_priority].to_numpy(float) if moving_priority else None,
                    reference_priority=rs.table[reference_priority].to_numpy(float) if reference_priority else None,
                    unit=unit,cancel=cancel,workers=workers)
            model = result.model; initialization = result.initialization
        else: model = initial_model; initialization = "icp"
        # Keep normalization fixed across streaming QR batches.
        center,scale = ms.table[list(moving_columns)].to_numpy(float).mean(axis=0),ms.table[list(moving_columns)].to_numpy(float).std(axis=0)
        moving_xy = _positions(m,moving_columns,stage/"moving.bin"); maps.append(moving_xy)
        reference_xy = _positions(ref,reference_columns,stage/"reference.bin"); maps.append(reference_xy)
        previous = None; converged = False; target = None
        for iteration in range(max_iter):
            checkpoint(cancel,stage)
            if target is not None: shutil.rmtree(target)
            target = stage/f"pairs-{iteration}"
            matched = crossmatch_to_disk(m,ref,target,radius=tolerance,batch_size=batch_size,_nearest=True,
                    working_memory_mb=working_memory_mb,max_candidates=max_candidates,cancel=cancel,workers=workers,invalid="exclude",
                    _planar=((moving_columns,model),(reference_columns,None)),_plane_unit=unit)
            pairs = _Pairs(matched,moving_xy,reference_xy,stage/"pairs.bin",working_memory_mb)
            if len(pairs.keep) < max(6,len(_powers(degree))):
                raise AlignmentError("Too few correspondences to refine the requested model.")
            coefficients,affine = pairs.clip(degree,center,scale,clip_floor=ROUNDING_FRACTION*tolerance)
            domain = pairs.domain()
            if affine is not None: domain["affine"] = affine
            model = PlateTransform(degree,center,scale,coefficients,unit,plane,domain)
            key = pairs.key()
            if key == previous:
                converged=True; break
            previous=key
        squares = _finish_pairs(pairs,model,target,stage/"fit_pairs.csv")
        for part in maps: part._mmap.close()
        maps.clear()
        for name in ("moving.bin","reference.bin","pairs.bin"): (stage/name).unlink()
        target.rename(stage/"pairs")
        count = int(pairs.keep.sum())
        model.save(stage/"model.json")
        config={"moving_columns":list(moving_columns),"reference_columns":list(reference_columns),"degree":degree,
                "unit":model.unit,"iterations":iteration+1,"initialization":initialization,"converged":converged,"pairs":count,
                "rms_x":float(np.sqrt(squares[0]/count)),"rms_y":float(np.sqrt(squares[1]/count)),
                "working_memory_mb":working_memory_mb,"assignment":"nearest one-to-one, 3-sigma clipping",
                "epoch_propagated":False}
        (stage/"registration.json").write_text(json.dumps(config,indent=2),encoding="utf-8")
        publish(stage,directory)
        return DiskRegistrationResult(directory)
    except BaseException:
        for part in maps: part._mmap.close()
        shutil.rmtree(stage,ignore_errors=True); raise


def _finish_pairs(pairs,model,matched,path):
    """Write the pairs of the fit (columns of AlignmentResult.pairs), un-accept the clipped ones; sums of squares."""
    squares = np.zeros(2); clipped = 0; start = 0
    db = sqlite3.connect(matched/"results.sqlite")
    try:
        with path.open("w",newline="",encoding="utf-8") as stream:
            for block in pairs.blocks(kept=False):
                keep = pairs.keep[start:start+len(block)]; start += len(block)
                db.executemany("UPDATE candidates SET accepted=0 WHERE l=? AND accepted=1",
                               ((int(i),) for i in block["moving"][~keep]))
                clipped += int((~keep).sum())
                used = block[keep]
                residual = (model.apply(used["x"])-used["y"]) if len(used) else np.empty((0,2))
                squares += (residual**2).sum(axis=0)
                pd.DataFrame({"moving_index":used["moving"],"reference_index":used["reference"],
                              "residual_x":residual[:,0],"residual_y":residual[:,1],
                              "distance":np.linalg.norm(residual,axis=1)}).to_csv(stream,index=False,header=start == len(block))
        db.commit()
    finally:
        db.close()
    manifest = json.loads((matched/"manifest.json").read_text(encoding="utf-8"))
    manifest.update(accepted_pairs=int(pairs.keep.sum()),clipped_pairs=clipped)
    (matched/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    return squares
