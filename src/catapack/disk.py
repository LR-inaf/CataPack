"""Exact spherical matching with adaptive on-disk spatial partitions.

Only a query batch and one reference leaf are resident. Assignment is global,
including ambiguous neighbors in different partitions. Results use SQLite so
inspection, selected-row access and exports never require a full DataFrame.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import time
import hashlib
import numpy as np
import pandas as pd
from astropy import units as u
from scipy.spatial import cKDTree
from threadpoolctl import threadpool_limits
from .catalog import Catalog
from .errors import MatchError, CandidateLimitError, CancelledError
from .matching import _vectors
from .parameters import ParameterError
from .resources import MATCH_BYTES_PER_ROW, reading_rows, resolve_working_memory, rows_per_block

RECORD = np.dtype([(f"v{i}", "f8") for i in range(3)]+[("pos", "i8"), ("row", "i8")])


def identity_update(digest, batch):
    ids = batch.table[batch.id_column].to_numpy(str).astype(object)
    hashed = pd.util.hash_array(ids,categorize=False).astype("<u8")
    digest.update(np.column_stack((batch.source_rows.astype("<u8"),hashed)).astype("<u8").tobytes())


def remove_folder(path):
    """Remove an empty folder, also one marked read-only (Windows refuses it, and sync programs mark folders)."""
    if os.name == "nt":
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    os.rmdir(path)


def remove_tree(path, *, ignore_errors=False):
    """shutil.rmtree for the working folders of CataPack, also when Windows marks them read-only."""
    if os.name == "nt":
        for folder, _, _ in os.walk(path):
            try:
                os.chmod(folder, stat.S_IREAD | stat.S_IWRITE)
            except OSError:
                pass  # rmtree reports it, unless errors are ignored
    shutil.rmtree(path, ignore_errors=ignore_errors)


def publish(stage, directory):
    """Allow brief Windows antivirus locks after closing temporary files."""
    for attempt in range(20):
        if Path(directory).exists(): raise FileExistsError(directory)
        try:
            return Path(stage).rename(directory)
        except PermissionError:
            if attempt == 19: raise
            time.sleep(min(1.,.1*(attempt+1)))


def batches(source, *, batch_size=None, columns=None):
    if isinstance(source, Catalog):
        if batch_size is None:
            batch_size = reading_rows(len(source.table.columns))
        for start in range(0, len(source), batch_size):
            batch = source.take(slice(start, start+batch_size))
            if columns is not None:
                keep = list(dict.fromkeys([*columns, batch.id_column]))
                if batch.sky:
                    keep = list(dict.fromkeys([*keep, batch.sky.ra, batch.sky.dec]))
                batch = Catalog(batch.table[keep], batch.id_column, batch.sky, batch.source_id, batch.source_rows, batch.metadata)
            yield batch
    else:
        if columns is not None:
            columns = list(dict.fromkeys([*columns, source.id_column,
                       *([source.sky.ra, source.sky.dec] if source.sky else [])]))
        yield from source.iter_batches(batch_size=batch_size, columns=columns)


def checkpoint(cancel, folder=None, reserve=16*1024*1024):
    if cancel and cancel():
        raise CancelledError("Disk operation cancelled.")
    if folder is not None and shutil.disk_usage(folder).free < reserve:
        raise MatchError("Insufficient free temporary disk space.")


def _stage_sky(source, path, db, side, batch_size, invalid, cancel, planar=None):
    if source.sky is None and planar is None:
        raise MatchError("Declare SkyColumns on both disk sources.")
    offset = count = 0
    identity = hashlib.sha256()
    with path.open("wb") as stream:
        columns = planar[0] if planar else [source.sky.ra, source.sky.dec]
        for batch in batches(source, batch_size=batch_size, columns=columns):
            checkpoint(cancel, path.parent)
            identity_update(identity,batch)
            if planar:
                xy = batch.table[list(columns)].to_numpy(float, na_value=np.nan, copy=True)
                valid = np.isfinite(xy).all(axis=1)
                if planar[1] is not None:
                    xy[valid] = planar[1].apply(xy[valid])
                    valid &= np.isfinite(xy).all(axis=1)
                vectors = np.column_stack((xy[valid], np.zeros(int(valid.sum()))))
            else:
                ra, dec = batch.coordinates_deg()
                ra = np.mod(ra, 360.)  # periodic RA, as in the in-memory search
                valid = np.isfinite(ra) & np.isfinite(dec) & (np.abs(dec) <= 90)
                vectors = _vectors(ra[valid], dec[valid])
            if invalid == "error" and not valid.all():
                raise MatchError("Invalid sky coordinates in disk source.")
            ids = batch.table[batch.id_column].to_numpy(str)
            db.executemany(f"INSERT INTO {side}_rows VALUES (?,?,?,?)",
                ((offset+i, int(row), str(name), int(ok)) for i, (row, name, ok) in enumerate(zip(batch.source_rows, ids, valid))))
            record = np.empty(int(valid.sum()), RECORD)
            for axis in range(3):
                record[f"v{axis}"] = vectors[:, axis]
            record["pos"] = offset+np.flatnonzero(valid)
            record["row"] = batch.source_rows[valid]
            record.tofile(stream)
            count += len(record); offset += len(batch)
            db.commit()
    return offset, count, identity.hexdigest()


def _partition(records, leaf_size, cancel):
    leaves = []
    def visit(start, stop):
        checkpoint(cancel)
        view = records[start:stop]
        low = np.array([view[f"v{i}"].min() for i in range(3)])
        high = np.array([view[f"v{i}"].max() for i in range(3)])
        if stop-start <= leaf_size:
            leaves.append((start, stop, low, high)); return
        axis = int(np.argmax(high-low)); mid = (stop-start)//2
        view.partition(mid, order=f"v{axis}")
        visit(start, start+mid); visit(start+mid, stop)
    if len(records):
        visit(0, len(records))
    return leaves


@dataclass
class DiskMatchResult:
    """Disk-backed candidate/assignment dataset published in a result directory.

    The manifest records metric, units, identity and settings; results.sqlite
    holds globally assigned candidates. Iterate named result tables rather than
    collecting the entire dataset. get_pair uses positional left/right indices.
    """
    directory: Path

    def __post_init__(self):
        self.directory = Path(self.directory)

    def summary(self):
        """Read the published manifest with counts, configuration, source provenance and timings."""
        return json.loads((self.directory/"manifest.json").read_text(encoding="utf-8"))

    def iter_batches(self, *, kind="matches", batch_size=None):
        """Yield a result table in bounded pandas blocks.

        kind is matches, candidates, unmatched_left or unmatched_right; by default batch_size follows the working memory. Accepted matches and candidates are distance ordered. Sky distances use separation_arcsec; planar results expose their recorded metric and unit."""
        if kind not in ("matches", "candidates", "unmatched_left", "unmatched_right"):
            raise MatchError("Unknown result table.")
        if batch_size is None:
            batch_size = rows_per_block(MATCH_BYTES_PER_ROW)
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
            raise MatchError("batch_size must be a positive integer.")
        reason = {"unique": "ambiguous", "nearest": "not used by the fit"}.get(self.summary()["config"]["policy"],
                                                                              "assignment_conflict")
        db = sqlite3.connect(self.directory/"results.sqlite")
        try:
            if kind.startswith("unmatched"):
                side = "left" if kind.endswith("left") else "right"
                short = "l" if side == "left" else "r"
                query = f'''SELECT t.pos AS "index", t.source_row, t.id, COALESCE(c.n,0) AS candidate_count,
                    CASE WHEN NOT t.valid THEN 'invalid_coordinates' WHEN c.n IS NULL THEN 'no_candidate'
                         ELSE ? END AS reason FROM {side}_rows t
                    LEFT JOIN {short}_counts c ON c.pos=t.pos
                    WHERE NOT EXISTS(SELECT 1 FROM candidates p WHERE p.{short}=t.pos AND p.accepted=1)
                    ORDER BY t.pos'''
                params = (reason,)
            else:
                query = '''SELECT p.l AS left_index,p.r AS right_index,a.source_row AS left_row,b.source_row AS right_row,
                    a.id AS left_id,b.id AS right_id,p.sep AS separation_arcsec,lc.n AS left_candidate_count,
                    rc.n AS right_candidate_count,(lc.n>1 OR rc.n>1) AS ambiguous,p.accepted,
                    CASE WHEN p.accepted THEN 'accepted' ELSE ? END AS reason
                    FROM candidates p JOIN left_rows a ON a.pos=p.l JOIN right_rows b ON b.pos=p.r
                    JOIN l_counts lc ON lc.pos=p.l JOIN r_counts rc ON rc.pos=p.r'''
                if kind == "matches": query += " WHERE p.accepted=1"
                query += " ORDER BY p.sep,p.lr,p.rr"
                params = (reason,)
            for frame in pd.read_sql_query(query, db, params=params, chunksize=batch_size):
                if self.summary()["config"].get("plane_tolerance") is not None:
                    frame=frame.rename(columns={"separation_arcsec":"distance"})
                for name in ("accepted", "ambiguous"):
                    if name in frame: frame[name] = frame[name].astype(bool)
                yield frame
        finally:
            db.close()

    def get_pair(self, left_index, right_index):
        """Return a candidate by its left/right positional input indices.

        Reads one indexed pair without loading the full table. Inspect its
        accepted flag; a candidate is not necessarily an accepted match.
        """
        with sqlite3.connect(self.directory/"results.sqlite") as db:
            return pd.read_sql_query("SELECT * FROM candidates WHERE l=? AND r=?", db,
                                    params=(int(left_index), int(right_index)))

    def write_csv(self, path, *, kind="matches", batch_size=None):
        """Stream a selected result table to CSV; consult kind for matches, candidates or unmatched tables."""
        with Path(path).open("x", newline="", encoding="utf-8") as stream:
            for number, batch in enumerate(self.iter_batches(kind=kind, batch_size=batch_size)):
                batch.to_csv(stream, index=False, header=number == 0)


@threadpool_limits.wrap(limits=1, user_api="blas")
def crossmatch_to_disk(left, right, directory, *, radius, policy="unique", invalid="error",
                       batch_size=None, working_memory_mb=None, max_candidates=100_000_000,
                       workers=1, progress=None, cancel=None, _planar=None, _plane_unit=None, _nearest=False):
    """Exact counterpart of crossmatch for Catalog or CatalogSource inputs.

    The budget controls explicit numeric buffers/SQLite cache, not OS page cache
    or a caller's already resident Catalog. Temporary data lives beside output.
    ``working_memory_mb`` defaults to catapack.set_working_memory or the automatic
    value (at least 16 MiB); ``batch_size`` rows per block, when given, take precedence.
    ``_nearest`` (registration only) accepts the nearest right star of each left star,
    one to one, as alignment.align does.
    """
    if _planar is not None:
        rad = float(radius)
    elif not isinstance(radius, u.Quantity) or not radius.isscalar:
        raise MatchError("radius must be a scalar angular Quantity.")
    else:
        try: rad = float(radius.to_value(u.rad))
        except u.UnitConversionError as exc: raise MatchError("radius must have angular units.") from exc
    if not np.isfinite(rad) or rad <= 0 or (_planar is None and rad > np.pi):
        raise MatchError("radius must be positive and at most 180 degrees.")
    if policy == "probabilistic":
        raise MatchError("Probabilistic acceptance is available for in-memory matching only.")
    if policy not in ("unique", "greedy", "all") or invalid not in ("error", "exclude"):
        raise MatchError("Unknown assignment or invalid-coordinate policy.")
    try:
        working_memory_mb = resolve_working_memory(working_memory_mb)
    except ParameterError as exc:
        raise MatchError(str(exc)) from None
    if batch_size is None:
        batch_size = rows_per_block(MATCH_BYTES_PER_ROW, working_memory_mb=working_memory_mb)
    if (not np.isfinite(working_memory_mb) or working_memory_mb < 16 or
        any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in (batch_size, max_candidates)) or
        isinstance(workers, bool) or not isinstance(workers, int) or workers == 0 or workers < -1):
        raise MatchError("Invalid disk budget, batch size, candidate limit or workers.")
    directory = Path(directory)
    if directory.exists(): raise FileExistsError(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".match-", dir=directory.parent))
    started = time.perf_counter(); timings = {}
    db = None; records = None; left_records = None; used = []; cursor = None
    try:
        db = sqlite3.connect(stage/"results.sqlite")
        if cancel is not None:
            db.set_progress_handler(lambda: int(bool(cancel())),10000)
        db.execute("PRAGMA temp_store=FILE")
        db.execute(f"PRAGMA cache_size=-{int(working_memory_mb*128)}")
        for side in ("left", "right"):
            db.execute(f"CREATE TABLE {side}_rows(pos INTEGER PRIMARY KEY,source_row INTEGER,id TEXT,valid INTEGER)")
        db.execute("CREATE TABLE candidates(l INTEGER,r INTEGER,sep REAL,lr INTEGER,rr INTEGER,accepted INTEGER DEFAULT 0)")
        bounded_batch = min(batch_size, max(128, int(working_memory_mb*1024)))
        rn, valid_r, right_identity = _stage_sky(right, stage/"reference.bin", db, "right", bounded_batch, invalid, cancel,
                                _planar[1] if _planar else None)
        leaf_size = max(256, min(200_000, int(working_memory_mb*1024*1024/512)))
        leaves = []
        if valid_r:
            records = np.memmap(stage/"reference.bin", dtype=RECORD, mode="r+", shape=(valid_r,))
            leaves = _partition(records, leaf_size, cancel)
        timings["reference_read_and_index_seconds"] = time.perf_counter()-started
        phase = time.perf_counter()
        ln, valid_l, left_identity = _stage_sky(left, stage/"left.bin", db, "left", bounded_batch, invalid, cancel,
                                _planar[0] if _planar else None)
        total = processed = 0
        if valid_l:
            left_records = np.memmap(stage/"left.bin", dtype=RECORD, mode="r+", shape=(valid_l,))
            _partition(left_records, leaf_size, cancel)
        timings["query_read_and_partition_seconds"] = time.perf_counter()-phase
        phase = time.perf_counter()
        chord = rad if _planar else 2*np.sin(rad/2)+8*np.finfo(float).eps
        for offset in range(0, valid_l, bounded_batch):
            checkpoint(cancel, stage)
            left_view = left_records[offset:offset+bounded_batch]
            vectors = np.column_stack([left_view[f"v{i}"] for i in range(3)])
            for start, stop, low, high in leaves:
                checkpoint(cancel)
                delta = np.maximum(np.maximum(low-vectors, vectors-high), 0)
                selected = np.flatnonzero(np.einsum("ij,ij->i", delta, delta) <= chord*chord)
                if not len(selected): continue
                view = records[start:stop]
                coords = np.column_stack([view[f"v{i}"] for i in range(3)])
                tree = cKDTree(coords)
                counts = tree.query_ball_point(vectors[selected], chord, return_length=True, workers=workers)
                if total+int(counts.sum()) > max_candidates:
                    raise CandidateLimitError("Disk candidate budget exceeded; reduce radius or increase max_candidates.")
                # Query one star at a time when a dense neighborhood would exceed numeric workspace.
                cap = max(1, int(working_memory_mb*1024*1024/128))
                step = max(1, min(len(selected), cap//max(1, int(counts.max()))))
                for begin in range(0, len(selected), step):
                    subset = selected[begin:begin+step]
                    groups = tree.query_ball_point(vectors[subset], chord, return_sorted=True, workers=workers)
                    for qi, neighbors in zip(subset, groups):
                        if not neighbors: continue
                        idx = np.asarray(neighbors, np.int64)
                        a, b = vectors[qi], coords[idx]
                        sep = np.linalg.norm(b-a, axis=1) if _planar else np.arctan2(
                            np.linalg.norm(np.cross(a, b), axis=1), np.einsum("ij,ij->i",np.broadcast_to(a,b.shape),b))
                        within = sep <= rad+8*np.finfo(float).eps
                        indices = idx[within]
                        distances = sep[within] if _planar else np.rad2deg(sep[within])*3600
                        lp = int(left_view["pos"][qi]); lr = int(left_view["row"][qi])
                        db.executemany("INSERT INTO candidates(l,r,sep,lr,rr) VALUES (?,?,?,?,?)",
                            ((lp, int(view['pos'][j]), float(d), lr, int(view['row'][j])) for j, d in zip(indices, distances)))
                        total += len(indices)
            processed += len(left_view); db.commit()
            if progress: progress(processed, valid_l)
        timings["candidate_search_and_write_seconds"] = time.perf_counter()-phase
        checkpoint(cancel,stage)
        phase = time.perf_counter()
        for short in ("l", "r"):
            db.execute(f"CREATE TABLE {short}_counts AS SELECT {short} AS pos,COUNT(*) AS n FROM candidates GROUP BY {short}")
            db.execute(f"CREATE UNIQUE INDEX {short}_count_idx ON {short}_counts(pos)")
            db.execute(f"CREATE INDEX {short}_candidate_idx ON candidates({short},accepted)")
        db.execute("CREATE INDEX pair_order ON candidates(sep,lr,rr)")
        if _nearest:
            # SQLite: with a single MIN(), the other columns come from the row that holds the minimum.
            db.execute("""UPDATE candidates SET accepted=1 WHERE rowid IN (SELECT c FROM (SELECT c,r,MIN(sep) FROM
                (SELECT rowid AS c,l,r,MIN(sep) AS sep FROM candidates GROUP BY l) GROUP BY r))""")
        elif policy == "all": db.execute("UPDATE candidates SET accepted=1")
        elif policy == "unique":
            db.execute("UPDATE candidates SET accepted=1 WHERE l IN (SELECT pos FROM l_counts WHERE n=1) AND r IN (SELECT pos FROM r_counts WHERE n=1)")
        else:
            # Disk-backed bitmaps avoid Python sets proportional to total row count.
            used = []
            for side, n in (("l", ln), ("r", rn)):
                arr = np.memmap(stage/f"used_{side}.bin", mode="w+", dtype="u1", shape=(max(1, n),))
                arr[:] = 0; used.append(arr)
            cursor = db.execute("SELECT rowid,l,r FROM candidates ORDER BY sep,lr,rr")
            pending = []
            for scanned, (rowid, l, r) in enumerate(cursor):
                if scanned % 10000 == 0: checkpoint(cancel, stage)
                if not used[0][l] and not used[1][r]:
                    used[0][l] = used[1][r] = 1; pending.append((rowid,))
                if len(pending) >= 10000:
                    checkpoint(cancel, stage); db.executemany("UPDATE candidates SET accepted=1 WHERE rowid=?", pending); pending.clear()
            db.executemany("UPDATE candidates SET accepted=1 WHERE rowid=?", pending)
            cursor.close(); cursor = None
            for arr in used: arr._mmap.close()
            used.clear()
        accepted = db.execute("SELECT COUNT(*) FROM candidates WHERE accepted=1").fetchone()[0]
        timings["global_assignment_seconds"] = time.perf_counter()-phase
        timings["total_seconds"] = time.perf_counter()-started
        db.commit(); db.close(); db = None
        if records is not None: records._mmap.close(); records = None
        if left_records is not None: left_records._mmap.close(); left_records = None
        for file in stage.glob("*.bin"): file.unlink()
        manifest = {"schema_version": 1, "timings": timings, "left_rows": ln, "right_rows": rn,
                    "left_without_position": ln-valid_l, "right_without_position": rn-valid_r, "candidate_pairs": total,
                    "accepted_pairs": accepted, "spatial_partitions": len(leaves),
                    "left_source": left.source_id, "right_source": right.source_id,
                    "left_identity": left_identity,"right_identity": right_identity,
                    "left_sky": asdict(left.sky) if left.sky else None, "right_sky": asdict(right.sky) if right.sky else None,
                    "config": {"policy": "nearest" if _nearest else policy, "invalid": invalid, "radius_arcsec": radius.to_value(u.arcsec) if not _planar else None,
                               "plane_tolerance": rad if _planar else None,
                               "distance_unit": (_plane_unit or next((item[1].unit for item in _planar if item[1] is not None),"pixel")) if _planar else "arcsec",
                               "left_columns":list(_planar[0][0]) if _planar else None,
                               "right_columns":list(_planar[1][0]) if _planar else None,
                               "working_memory_mb": working_memory_mb, "workers": workers, "epoch_propagated": False}}
        (stage/"manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        checkpoint(cancel,stage)
        publish(stage,directory)
        return DiskMatchResult(directory)
    except BaseException as exc:
        if cursor is not None: cursor.close()
        for arr in used:
            if not arr._mmap.closed: arr._mmap.close()
        if db is not None: db.close()
        if records is not None: records._mmap.close()
        if left_records is not None: left_records._mmap.close()
        remove_tree(stage, ignore_errors=True)
        if isinstance(exc,sqlite3.OperationalError):
            if "interrupted" in str(exc):raise CancelledError("Disk assignment cancelled.") from exc
            raise MatchError(f"Disk database operation failed: {exc}") from exc
        raise


def crossmatch_planar_to_disk(left,right,directory,*,radius,left_columns=("x","y"),right_columns=("x","y"),unit="pixel",**options):
    """Match source columns already in one common plane, with global disk policies."""
    if not isinstance(unit,str) or not unit.strip():raise MatchError("Declare the shared plane unit.")
    if isinstance(radius,(bool,np.bool_)) or not isinstance(radius,(int,float,np.integer,np.floating)) or not np.isfinite(radius) or radius<=0:
        raise MatchError("Planar radius must be a positive finite number in the declared plane unit.")
    return crossmatch_to_disk(left,right,directory,radius=radius,
        _planar=((left_columns,None),(right_columns,None)),_plane_unit=unit,**options)
