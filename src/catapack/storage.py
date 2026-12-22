"""Selected-row access and combination for catalogs kept as Parquet blocks."""
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
import json
import re
import shutil
import sqlite3
import tempfile
import hashlib
import numpy as np
import pandas as pd
from .catalog import Catalog, SkyColumns
from .io import open_catalog, write_catalog
from .disk import batches, checkpoint, publish, identity_update
from .associations import AssociationSet, CombinationError
from .resources import MATCH_BYTES_PER_ROW, rows_per_block


class DiskCatalog:
    """Read a published Parquet cache directory with stable positional row access.

    Use ``create(source, new_directory)`` to stage a CatalogSource; ``get_rows``
    retrieves only requested positional rows and ``iter_batches`` scans blocks.
    Caches and their manifest must remain together. Creation protects existing
    directories and does not collect the source catalog into memory.
    """
    def __init__(self, directory):
        self.directory = Path(directory)
        self.manifest = json.loads((self.directory/"catalog.json").read_text(encoding="utf-8"))
        self.source_id = self.manifest["source_id"]
        self.id_column = self.manifest["id_column"]
        self.sky = SkyColumns(**self.manifest["sky"]) if self.manifest["sky"] else None
        self.metadata = self.manifest["metadata"]

    def __len__(self): return self.manifest["rows"]

    @classmethod
    def create(cls, source, directory, *, batch_size=None, cancel=None):
        """Cache a file source in a new directory and return DiskCatalog.

        Reads bounded batches (by default sized from the working memory), preserves source-row identity and supports a boolean cancellation callback. Existing destinations are protected."""
        directory = Path(directory)
        if directory.exists(): raise FileExistsError(directory)
        directory.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".catalog-", dir=directory.parent))
        parts, offset, schema = [], 0, None
        identity = hashlib.sha256()
        try:
            for number, batch in enumerate(batches(source, batch_size=batch_size)):
                checkpoint(cancel, stage)
                identity_update(identity,batch)
                file = f"part-{number:06d}.parquet"
                write_catalog(batch, stage/file)
                parts.append({"file": file, "start": offset, "stop": offset+len(batch)})
                offset += len(batch); schema = list(batch.table)
            manifest = {"schema_version": 1, "identity": identity.hexdigest(), "rows": offset, "parts": parts, "columns": schema or [],
                        "source_id": source.source_id, "id_column": source.id_column,
                        "sky": asdict(source.sky) if source.sky else None, "metadata": source.metadata}
            (stage/"catalog.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            publish(stage,directory)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True); raise
        return cls(directory)

    def iter_batches(self, *, batch_size=None, columns=None):
        """Yield Catalog blocks from the cache, optionally selecting columns; by default sized from the working memory."""
        for part in self.manifest["parts"]:
            yield from open_catalog(self.directory/part["file"]).iter_batches(batch_size=batch_size, columns=columns)

    def get_rows(self, positions, *, columns=None):
        """Return selected positional rows, optionally restricting columns, without collecting the whole cache.
        
        Requested row order is preserved. Positions must be unique and in range;
        duplicate or out-of-range positions raise CombinationError.
        """
        positions = np.asarray(positions)
        if positions.ndim != 1 or positions.dtype.kind not in "iu" or (positions < 0).any() or (positions >= len(self)).any():
            raise CombinationError("Requested row positions are out of bounds.")
        if len(np.unique(positions)) != len(positions):
            raise CombinationError("Selected row positions must be unique.")
        frames, rows, ordering = [], [], []
        for part in self.manifest["parts"]:
            selected = np.flatnonzero((positions >= part["start"]) & (positions < part["stop"]))
            if not len(selected): continue
            catalog = open_catalog(self.directory/part["file"]).read(columns=columns)
            local = positions[selected]-part["start"]
            frames.append(catalog.table.iloc[local]); rows.append(catalog.source_rows[local]); ordering.extend(selected)
        if frames:
            order = np.argsort(ordering)
            table = pd.concat(frames, ignore_index=True).iloc[order]
            source_rows = np.concatenate(rows)[order]
        else:
            names = list(dict.fromkeys([*(columns or self.manifest["columns"]), self.id_column,
                         *([self.sky.ra, self.sky.dec] if self.sky else [])]))
            table = pd.DataFrame({c: pd.Series(dtype="string") for c in names})
            source_rows = np.empty(0, np.int64)
        return Catalog(table, self.id_column, self.sky, self.source_id, source_rows, self.metadata)


class DiskAssociations:
    """N-catalog, one-to-one links with reference/common/outer objects on disk."""
    def __init__(self, directory, catalogs):
        self.directory, self.catalogs = Path(directory), dict(catalogs)
        #: Every column of each source, for stores that hold only some (see AssociationSet).
        self.columns = None
        self.manifest = json.loads((self.directory/"associations.json").read_text(encoding="utf-8"))
        if list(self.catalogs) != self.manifest["aliases"]:
            raise CombinationError("Association aliases do not match the saved catalogs.")
        self.join, self.reference = self.manifest["join"], self.manifest["reference"]
        for alias, catalog in self.catalogs.items():
            if (catalog.source_id != self.manifest["sources"][alias] or len(catalog) != self.manifest["lengths"][alias] or
                catalog.manifest["identity"] != self.manifest["identities"][alias]):
                raise CombinationError("Disk association source does not match.")

    def __len__(self): return self.manifest["objects"]

    @classmethod
    def from_matches(cls, catalogs, links, directory, *, reference=None, join="reference", cancel=None):
        """Build disk object associations from named caches and pair results in a new directory.
        
        Reference/common/outer joins define membership; links must resolve at most one row per input and object. Cancellation is checked during processing."""
        catalogs = dict(catalogs)
        reference = reference or next(iter(catalogs))
        if (join not in ("reference", "common", "outer") or reference not in catalogs or
            set(links) != set(catalogs)-{reference} or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", a) for a in catalogs)):
            raise CombinationError("Supply valid aliases and links for each secondary catalog.")
        directory = Path(directory)
        if directory.exists(): raise FileExistsError(directory)
        directory.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".association-", dir=directory.parent))
        db = sqlite3.connect(stage/"links.sqlite")
        try:
            db.execute("PRAGMA temp_store=FILE")
            for alias, result in links.items():
                summary = result.summary()
                if summary["left_source"] != catalogs[reference].source_id or summary["right_source"] != catalogs[alias].source_id:
                    raise CombinationError("Match orientation or source identity is inconsistent.")
                if (summary.get("left_identity") != catalogs[reference].manifest["identity"] or
                    summary.get("right_identity") != catalogs[alias].manifest["identity"]):
                    raise CombinationError("Source row ordering or IDs differ from the matched catalogs.")
                db.execute(f'CREATE TABLE "link_{alias}"(l INTEGER UNIQUE,r INTEGER UNIQUE)')
                for batch in result.iter_batches():
                    checkpoint(cancel, stage)
                    try:
                        db.executemany(f'INSERT INTO "link_{alias}" VALUES (?,?)',
                            ((int(l), int(r)) for l,r in zip(batch.left_index, batch.right_index)))
                    except sqlite3.IntegrityError as exc:
                        raise CombinationError("Many-to-many matches cannot define disk associations.") from exc
            db.execute("CREATE TABLE base(pos INTEGER PRIMARY KEY)")
            for start in range(0, len(catalogs[reference]), 50000):
                checkpoint(cancel, stage)
                db.executemany("INSERT INTO base VALUES (?)", ((i,) for i in range(start, min(start+50000, len(catalogs[reference])))))
            selects = [f'base.pos AS "{reference}"']+[f'COALESCE("link_{a}".r,-1) AS "{a}"' for a in links]
            joins = " ".join(f'LEFT JOIN "link_{a}" ON "link_{a}".l=base.pos' for a in links)
            query = "SELECT "+",".join(selects)+" FROM base "+joins
            if join == "common" and links: query += " WHERE "+" AND ".join(f'"link_{a}".r IS NOT NULL' for a in links)
            # Store columns in exactly the caller's alias order.
            db.execute("CREATE TABLE objects AS SELECT "+",".join(f'"{a}"' for a in catalogs)+" FROM ("+query+") ORDER BY "+f'"{reference}"')
            if join == "outer":
                for alias, cat in catalogs.items():
                    if alias == reference: continue
                    for start in range(0, len(cat), 50000):
                        checkpoint(cancel, stage)
                        matched = {r for (r,) in db.execute(f'SELECT r FROM "link_{alias}" WHERE r>=? AND r<?', (start,start+50000))}
                        rows = ([i if a == alias else -1 for a in catalogs] for i in range(start,min(start+50000,len(cat))) if i not in matched)
                        db.executemany("INSERT INTO objects VALUES ("+",".join("?" for a in catalogs)+")", rows)
            count = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
            db.commit(); db.close()
            manifest = {"objects": count, "aliases": list(catalogs), "reference": reference, "join": join,
                        "sources": {a:c.source_id for a,c in catalogs.items()}, "lengths": {a:len(c) for a,c in catalogs.items()},
                        "identities": {a:c.manifest["identity"] for a,c in catalogs.items()}}
            (stage/"associations.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
            publish(stage,directory)
        except BaseException:
            db.close(); shutil.rmtree(stage,ignore_errors=True); raise
        return cls(directory,catalogs)

    def combine(self, recipe, *, batch_size=None, working_memory_mb=None, cancel=None):
        """Evaluate existing CataComb recipes using only selected input rows.

        Objects per block: ``batch_size``, or derived from the working memory."""
        if batch_size is not None and (isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1):
            raise CombinationError("batch_size must be positive.")
        fetch = rows_per_block(MATCH_BYTES_PER_ROW, working_memory_mb=working_memory_mb, rows=batch_size)
        with closing(sqlite3.connect(self.directory/"links.sqlite")) as db:  # an open file cannot be moved on Windows
            cursor = db.execute("SELECT * FROM objects ORDER BY rowid")
            start = 0
            while rows := cursor.fetchmany(fetch):
                checkpoint(cancel)
                indices = np.asarray(rows, np.int64)
                cats, local = {}, {}
                for col, (alias, store) in enumerate(self.catalogs.items()):
                    positions = np.unique(indices[indices[:,col] >= 0,col])
                    cats[alias] = store.get_rows(positions)
                    local[alias] = np.where(indices[:,col] >= 0, np.searchsorted(positions, indices[:,col]), -1)
                associations = AssociationSet(cats,pd.DataFrame(local),self.reference,self.join,self.columns)
                for block in recipe.iter_batches(associations,batch_size=batch_size,working_memory_mb=working_memory_mb,cancel=cancel):
                    table=block.table.copy()
                    table[block.id_column]=pd.array(block.source_rows+start,dtype="string")
                    yield Catalog(table,block.id_column,block.sky,"disk-combination:"+str(self.directory.resolve()),
                                  block.source_rows+start,block.metadata)
                start += len(rows)
