"""Binary adapters with embedded provenance and stable source-row identity.

External HDF5 must identify a structured dataset, a numeric 2D dataset (names
required), or a group of equal-length scalar columns. No pandas/pickle payloads
are evaluated. FITS selection is explicit when more than one table is present.
"""
from __future__ import annotations

from dataclasses import asdict
import gc
import hashlib
import json
import os
import shutil
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd
from astropy.io import fits
from astropy.table import Table, MaskedColumn

from .catalog import Catalog, SkyColumns, row_id_name
from .errors import CatalogError
from .resources import reading_rows

ROW = "__catapack_source_row__"
META = "catapack.metadata.v1"


def binary_format(path, format=None):
    if format is None and Path(path).name.lower().endswith((".fits.gz", ".fit.gz", ".fts.gz")):
        return "fits"
    return format or {".fits": "fits", ".fit": "fits", ".fts": "fits",
                      ".parquet": "parquet", ".h5": "hdf5", ".hd5": "hdf5", ".hdf5": "hdf5"}.get(Path(path).suffix.lower())


def _dependency(name):
    try:
        return __import__(name)
    except ImportError as exc:
        raise CatalogError(f"Install catapack[binary] to use {name}.") from exc


def _payload(catalog):
    return {"schema_version": 1, "id_column": catalog.id_column, "source_id": catalog.source_id,
            "sky": asdict(catalog.sky) if catalog.sky else None, "metadata": catalog.metadata,
            "dtypes": {str(c): str(t) for c, t in catalog.table.dtypes.items()}}


def _text(values):
    values = np.asarray(values)
    if values.dtype.kind == "S":
        return np.char.decode(values, "utf-8")
    if values.dtype.kind == "O":
        return np.array([x.decode("utf-8") if isinstance(x, bytes) else x for x in values], dtype=object)
    return values


def _table_to_pandas(table):
    """Astropy Table → DataFrame keeping masked integers/booleans exact (older Astropy goes through float)."""
    frame = table.to_pandas()
    for name in table.colnames:
        column = table[name]
        mask = getattr(column, "mask", None)
        if mask is None or column.dtype.kind not in "iub" or not np.any(mask) or getattr(column, "ndim", 1) != 1:
            continue
        data, mask = np.asarray(column.data), np.asarray(mask, dtype=bool)
        data = data.astype(data.dtype.newbyteorder("="))  # FITS is big-endian; pandas arrays need native order
        frame[name] = (pd.arrays.BooleanArray(data.astype(bool), mask) if column.dtype.kind == "b"
                       else pd.arrays.IntegerArray(data, mask))
    return frame


def _restore(table, payload):
    if payload:
        for col in table:
            dtype = payload.get("dtypes", {}).get(col)
            if dtype:
                try:
                    table[col] = table[col].astype(dtype)
                except (ValueError, TypeError) as exc:
                    raise CatalogError(f"Cannot restore dtype of column {col}: {dtype}") from exc
    return table


def write_binary(catalog, path, *, format=None, overwrite=False):
    """Write a complete temporary artifact before replacing the destination."""
    path = Path(path)
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    fd, temporary = tempfile.mkstemp(prefix=".catapack-", suffix=path.suffix, dir=path.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        _write_binary(catalog, temporary, format=binary_format(path, format), overwrite=True)
        if not overwrite:
            # Exclusive creation also works on filesystems without hard links.
            # On copy failure remove only the destination created by this call.
            destination = path.open("xb")
            try:
                with destination, temporary.open("rb") as source:
                    shutil.copyfileobj(source, destination)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        else:
            os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_binary(catalog, path, *, format=None, overwrite=False):
    path = Path(path)
    format = binary_format(path, format)
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    if ROW in catalog.table:
        raise CatalogError(f"Reserved column name: {ROW}")
    if any(not isinstance(c, str) for c in catalog.table.columns):
        raise CatalogError("Binary column names must be strings.")
    payload = _payload(catalog)
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    frame = catalog.table.copy()
    frame[ROW] = catalog.source_rows
    if format == "parquet":
        pa = _dependency("pyarrow")
        import pyarrow.parquet as pq
        table = pa.Table.from_pandas(frame, preserve_index=False)
        table = table.replace_schema_metadata({**(table.schema.metadata or {}), META.encode(): encoded.encode()})
        pq.write_table(table, path)
    elif format == "hdf5":
        h5py = _dependency("h5py")
        if any("/" in c or c in ("", ".", "..") for c in frame.columns):
            raise CatalogError("HDF5 column names cannot be empty, '.', '..', or contain '/'.")
        with h5py.File(path, "w" if overwrite else "x") as handle:
            group = handle.create_group("catalog", track_order=True)
            group.attrs[META] = encoded
            masks = handle.create_group("catapack_masks")
            for col in frame:
                series = frame[col]
                mask = series.isna().to_numpy()
                if pd.api.types.is_string_dtype(series.dtype) or series.dtype == object:
                    nonnull = series.dropna()
                    if not all(isinstance(v, str) for v in nonnull):
                        raise CatalogError(f"Mixed/non-scalar column is unsupported: {col}")
                    data = series.fillna("").to_numpy(dtype=object)
                    dtype = h5py.string_dtype("utf-8")
                elif pd.api.types.is_bool_dtype(series.dtype):
                    data, dtype = series.fillna(False).to_numpy(dtype=bool), None
                elif pd.api.types.is_integer_dtype(series.dtype):
                    data, dtype = series.fillna(0).to_numpy(dtype=series.dtype.numpy_dtype if hasattr(series.dtype, "numpy_dtype") else series.dtype), None
                elif pd.api.types.is_float_dtype(series.dtype):
                    data, dtype = series.to_numpy(dtype=float, na_value=np.nan), None
                else:
                    raise CatalogError(f"Unsupported scalar dtype: {col}: {series.dtype}")
                group.create_dataset(col, data=data, dtype=dtype, chunks=True)
                if mask.any():
                    masks.create_dataset(col, data=mask, chunks=True)
    elif format == "fits":
        # Astropy's serialization columns preserve masks for all scalar types.
        # Non-ASCII strings cannot be represented by standard FITS A columns.
        for col in frame:
            if pd.api.types.is_string_dtype(frame[col].dtype) or frame[col].dtype == object:
                try:
                    for value in frame[col].dropna():
                        str(value).encode("ascii")
                except UnicodeEncodeError as exc:
                    raise CatalogError("FITS text columns require ASCII; use Parquet/HDF5 for Unicode.") from exc
        table = Table.from_pandas(frame)
        for col in frame:
            series = frame[col]
            if isinstance(series.dtype, pd.api.extensions.ExtensionDtype) and (
                    pd.api.types.is_bool_dtype(series.dtype) or pd.api.types.is_integer_dtype(series.dtype)):
                # Nullable booleans/integers: explicit data + mask (older Astropy/pandas give object columns).
                values = series.fillna(False if pd.api.types.is_bool_dtype(series.dtype) else 0).to_numpy(
                    dtype=bool if pd.api.types.is_bool_dtype(series.dtype) else series.dtype.numpy_dtype)
                table.replace_column(col, MaskedColumn(values, name=col, mask=series.isna().to_numpy()))
        for col in frame:
            if pd.api.types.is_string_dtype(frame[col].dtype) or frame[col].dtype == object:
                series = frame[col]
                width = max(1, max((len(str(v)) for v in series.dropna()), default=1))
                values = series.fillna("").to_numpy(dtype=f"U{width}")
                table.replace_column(col, MaskedColumn(values, name=col, mask=series.isna().to_numpy()))
        for col, unit in catalog.metadata.get("units", {}).items():
            if col in table.colnames:
                table[col].unit = unit
        # Build via Astropy unified serialization to support mask columns.
        from io import BytesIO
        buffer = BytesIO()
        table.write(buffer, format="fits", serialize_method="data_mask")
        buffer.seek(0)
        with fits.open(buffer) as hdus:
            hdus[1].name = "CATALOG"
            hdus.append(fits.ImageHDU(np.frombuffer(encoded.encode("utf-8"), dtype=np.uint8), name="CATAPACK_META"))
            hdus.writeto(path, overwrite=overwrite)
    else:
        raise CatalogError(f"Unsupported binary format: {format}")


class BinaryCatalogSource:
    def __init__(self, path, *, id_column=None, sky=None, format=None, hdu=None,
                 dataset=None, names=None, null_values=None, profile=None):
        self.path = Path(path).resolve()
        if not self.path.is_file():
            raise CatalogError(f"Catalog does not exist: {self.path}")
        if profile:
            raise CatalogError("Text profiles cannot be applied to binary files.")
        self.format = binary_format(path, format)
        self.hdu, self.dataset, self.names = hdu, dataset, names
        self.null_values = dict(null_values or {})
        self.payload = None
        stat = self.path.stat()
        self.metadata = {"path": str(self.path), "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                         "format": self.format, "epoch_propagated": False}
        if names is not None:
            self.metadata["names"] = list(names)
        self.source_id = "file:" + hashlib.sha256((str(self.path)+str(hdu)+str(dataset)).encode()).hexdigest()
        self._inspect_storage()
        if self.payload and self.payload.get("schema_version") != 1:
            raise CatalogError("Unsupported embedded CataPack metadata version.")
        self.id_column = id_column or (self.payload or {}).get("id_column")
        self.sky = sky or (SkyColumns(**self.payload["sky"]) if self.payload and self.payload.get("sky") else None)
        self.metadata["import_id_column"] = self.id_column
        self.generated_id = self.id_column is None
        if self.generated_id:
            self.id_column = row_id_name(self.columns)
            self.metadata.update(generated_id=True, generated_id_column=self.id_column)
        if not self.generated_id and self.id_column not in self.columns:
            raise CatalogError("Declare a valid id_column for this binary catalog.")
        if self.payload:
            self.source_id = self.payload["source_id"]
            self.metadata = {**self.payload["metadata"], "loaded_from": str(self.path), "storage_format": self.format}
            if id_column is not None and id_column != self.payload.get("id_column"):
                self.metadata.pop("generated_id", None)
                self.metadata.pop("generated_id_column", None)

    def _inspect_storage(self):
        if self.format == "parquet":
            _dependency("pyarrow")
            import pyarrow.parquet as pq
            file = pq.ParquetFile(self.path)
            raw = (file.schema_arrow.metadata or {}).get(META.encode())
            self.payload = json.loads(raw) if raw else None
            self.columns, self.nrows = file.schema_arrow.names, file.metadata.num_rows
        elif self.format == "fits":
            with fits.open(self.path, memmap=True) as hdus:
                if self.hdu is None:
                    candidates = [i for i, h in enumerate(hdus) if isinstance(h, (fits.BinTableHDU, fits.TableHDU))]
                    if len(candidates) != 1:
                        raise CatalogError("Select hdu explicitly: FITS contains zero or multiple tables.")
                    self.hdu = candidates[0]
                h = hdus[self.hdu]
                if not isinstance(h, (fits.BinTableHDU, fits.TableHDU)):
                    raise CatalogError("Selected FITS HDU is not a table.")
                if "CATAPACK_META" in hdus and h.name == "CATALOG":
                    self.payload = json.loads(hdus["CATAPACK_META"].data.tobytes().decode("utf-8"))
                self.columns, self.nrows = list(h.columns.names), int(h.header["NAXIS2"])
                self.metadata.update(fits_hdu=str(self.hdu), fits_header=h.header.tostring(sep="\n"),
                                     units={c.name: c.unit for c in h.columns if c.unit})
                if self.payload:
                    self.columns = list(self.payload["dtypes"]) + [ROW]
            gc.collect()  # release the memory map (see iter_batches)
        elif self.format == "hdf5":
            h5py = _dependency("h5py")
            with h5py.File(self.path, "r") as handle:
                if self.dataset is None:
                    if "catalog" in handle and META in handle["catalog"].attrs:
                        self.dataset = "catalog"
                    else:
                        raise CatalogError("External HDF5 requires an explicit dataset or column-group path.")
                obj = handle[self.dataset]
                raw = obj.attrs.get(META)
                self.payload = json.loads(raw) if raw else None
                if isinstance(obj, h5py.Group):
                    self.columns = list(obj.keys())
                    lengths = {len(obj[c]) for c in self.columns if isinstance(obj[c], h5py.Dataset) and obj[c].ndim == 1}
                    if len(lengths) != 1 or any(not isinstance(obj[c], h5py.Dataset) or obj[c].ndim != 1 for c in self.columns):
                        raise CatalogError("HDF5 column groups must contain equal-length 1D datasets.")
                    self.nrows = lengths.pop()
                elif obj.dtype.names and obj.ndim == 1:
                    self.columns, self.nrows = list(obj.dtype.names), len(obj)
                elif obj.ndim == 2 and self.names is not None and len(self.names) == obj.shape[1]:
                    self.columns, self.nrows = list(self.names), obj.shape[0]
                else:
                    raise CatalogError("HDF5 requires a structured table or a 2D dataset with explicit names.")
                self.metadata["hdf5_dataset"] = self.dataset
        else:
            raise CatalogError(f"Unsupported binary format: {self.format}")
        if ROW in self.columns and not self.payload:
            raise CatalogError(f"External catalog uses reserved column name {ROW}; rename it explicitly.")
        self.columns = [c for c in self.columns if c != ROW]

    def inspect(self, *, scan=False):
        result = {"columns": self.columns + ([self.id_column] if self.generated_id else []), "rows": self.nrows, "metadata": self.metadata}
        if scan:
            seen, duplicates = set(), 0
            for batch in self.iter_batches(columns=[self.id_column] + ([self.sky.ra, self.sky.dec] if self.sky else [])):
                for value in batch.table[self.id_column]:
                    duplicates += value in seen
                    seen.add(value)
            result["duplicate_id_rows"] = duplicates
        return result

    def _selected(self, columns):
        available = self.columns + ([self.id_column] if self.generated_id else [])
        selected = available if columns is None else list(dict.fromkeys(columns))
        required = (set() if self.generated_id else {self.id_column}) | ({self.sky.ra, self.sky.dec} if self.sky else set())
        if not required.issubset(selected) or not set(selected).issubset(available):
            raise CatalogError("Selected columns must exist and include ID and declared coordinates.")
        return selected

    def _catalog(self, table, start, rows=None, physical=None):
        if self.generated_id:
            table = table.drop(columns=[c for c in table if c not in physical])
        table = _restore(table, self.payload)
        for col, nulls in self.null_values.items():
            if col in table:
                table[col] = table[col].mask(table[col].isin(nulls))
        return Catalog(table, None if self.generated_id else self.id_column, self.sky, self.source_id,
                       np.arange(start, start+len(table)) if rows is None else rows, self.metadata)

    def iter_batches(self, *, batch_size=None, columns=None):
        """Yield catalog blocks; by default the rows per block follow the working memory."""
        selected = self._selected(columns)
        if batch_size is None:
            batch_size = reading_rows(len(selected))
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise CatalogError("batch_size must be a positive integer.")
        physical = [c for c in selected if c in self.columns]
        selected = physical or self.columns[:1]
        storage = selected + ([ROW] if self.payload else [])
        if self.format == "parquet":
            import pyarrow.parquet as pq
            file, start = pq.ParquetFile(self.path), 0
            for batch in file.iter_batches(batch_size=batch_size, columns=storage):
                table = batch.to_pandas()
                rows = table.pop(ROW).to_numpy() if ROW in table else None
                yield self._catalog(table, start, rows, physical)
                start += len(table)
        elif self.format == "fits":
            # Batches are copied out of the memory map: a view of it would keep the file open (and, on
            # Windows, locked against overwriting or deleting) for as long as the catalog lives.
            # Astropy's HDU objects form reference cycles around the map, released only by a collection.
            try:
                with fits.open(self.path, memmap=True) as hdus:
                    # Standard FITS scalar columns are sliced before conversion.
                    # Our serialized masks require Astropy's mixin decoder.
                    if self.payload:
                        for start in range(0, self.nrows, batch_size):
                            # Keep the serialized mixin metadata but decode only a
                            # bounded row slice, not the entire exported catalog.
                            sliced = fits.BinTableHDU(data=hdus[self.hdu].data[start:start+batch_size],
                                                     header=hdus[self.hdu].header)
                            part = _table_to_pandas(Table.read(sliced)[storage]).copy(deep=True)
                            del sliced
                            yield self._catalog(part.drop(columns=ROW), start, part[ROW].to_numpy().copy(), physical)
                    else:
                        for start in range(0, self.nrows, batch_size):
                            records = hdus[self.hdu].data[start:start+batch_size]
                            tab = Table({c: records[c] for c in selected})
                            for col in selected:
                                sentinel = hdus[self.hdu].columns[col].null
                                if sentinel is not None:
                                    tab.replace_column(col, MaskedColumn(tab[col], mask=np.asarray(tab[col]) == sentinel))
                            if any(tab[c].ndim != 1 for c in selected):
                                raise CatalogError("Vector-valued FITS columns need an explicit scalar mapping.")
                            part = _table_to_pandas(tab).copy(deep=True)
                            del records, tab
                            yield self._catalog(part, start, physical=physical)
            finally:
                gc.collect()
        else:
            h5py = _dependency("h5py")
            with h5py.File(self.path, "r") as handle:
                obj = handle[self.dataset]
                for start in range(0, self.nrows, batch_size):
                    sl = slice(start, start+batch_size)
                    if isinstance(obj, h5py.Group):
                        data = {c: _text(obj[c][sl]) for c in storage}
                    elif obj.dtype.names:
                        data = {c: _text(obj.fields(c)[sl]) for c in selected}
                    else:
                        data = {c: obj[sl, self.columns.index(c)] for c in selected}
                    rows = data.pop(ROW, None)
                    tab = pd.DataFrame(data)
                    if self.payload and "catapack_masks" in handle:
                        for c in selected:
                            if c in handle["catapack_masks"]:
                                # Nullable dtypes prevent integer promotion and loss of exact IDs.
                                dtype = self.payload["dtypes"].get(c)
                                if dtype and dtype != "object":
                                    tab[c] = tab[c].astype(dtype)
                                tab.loc[handle["catapack_masks"][c][sl], c] = pd.NA
                    yield self._catalog(tab, start, rows, physical)

    def read(self, *, columns=None):
        batches = list(self.iter_batches(columns=columns))
        if not batches:
            cols = self._selected(columns)
            physical = [c for c in cols if c in self.columns]
            return self._catalog(pd.DataFrame({c: pd.Series(dtype="string" if c == self.id_column else float) for c in cols}), 0, physical=physical)
        return Catalog(pd.concat([b.table for b in batches], ignore_index=True), self.id_column, self.sky,
                       self.source_id, np.concatenate([b.source_rows for b in batches]), self.metadata)
