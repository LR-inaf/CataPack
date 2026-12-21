"""Explicit text adapters. FITS/Parquet/HDF5 can add adapters without changing matching."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import csv
import os
from pathlib import Path
import shutil
import tempfile
from typing import Mapping, Sequence
import warnings

import numpy as np
import pandas as pd

from .catalog import Catalog, SkyColumns, row_id_name
from .errors import CatalogError
from .resources import reading_rows
from .text_layout import inspect_text


HUGS_BANDS = ("F275W", "F336W", "F435W", "F606W", "F814W")
HUGS_COLUMNS = ("x", "y") + tuple(
    f"{band}_{field}" for band in HUGS_BANDS
    for field in ("mag", "rms", "qfit", "sharp", "n_found", "n_good")
) + ("membership_probability", "ra", "dec", "id", "iteration")


@dataclass
class CatalogSource:
    """Reusable file source. Construction inspects a bounded layout sample.

    CSV/TSV and explicit whitespace schemas support selected columns and batches.
    Rows count data records, not physical file lines; identity is stable across
    batch sizes. Header text and per-column missing-value rules are preserved.
    """

    path: str | Path
    id_column: str | None = None
    sky: SkyColumns | None = None
    format: str | None = None
    profile: str | None = None
    names: Sequence[str] | None = None
    null_values: Mapping[str, Sequence[float | str]] | None = None
    preserve_text: bool | None = None
    header: str | bool = "auto"
    delimiter: str | None = None
    comment: str | None = "#"
    header_line: int | None = None
    skip_lines: int | None = None
    skip_footer: int = 0

    def __post_init__(self):
        self.path = Path(self.path).resolve()
        if not self.path.is_file():
            raise CatalogError(f"Catalog does not exist: {self.path}")
        if self.profile not in (None, "hugs"):
            raise CatalogError(f"Unknown profile: {self.profile}")
        if self.profile == "hugs":
            if self.format not in (None, "whitespace") or self.names is not None:
                raise CatalogError("The hugs profile specifies its own whitespace schema.")
            self.format, self.names = "whitespace", HUGS_COLUMNS
            self.id_column = self.id_column or "id"
        self.layout = inspect_text(self.path, format=self.format, delimiter=self.delimiter,
                                   header=self.header, names=self.names, comment=self.comment,
                                   header_line=self.header_line, skip_lines=self.skip_lines,
                                   skip_footer=self.skip_footer)
        self.format, self.delimiter, self.header = (self.layout[k] for k in ("format", "delimiter", "header"))
        self._column_names = self.layout["columns"]
        rules = {}
        if self.profile == "hugs":
            rules = {f"{b}_mag": [-99.9999] for b in HUGS_BANDS}
            rules.update({f"{b}_rms": [99.9999] for b in HUGS_BANDS})
            rules["membership_probability"] = [-1.0]
        rules.update(dict(self.null_values or {}))
        self.null_values = rules
        self.source_id = "file:" + hashlib.sha256(str(self.path).encode()).hexdigest()
        stat = self.path.stat()
        self.metadata = {"path": str(self.path), "bytes": stat.st_size,
                         "mtime_ns": stat.st_mtime_ns, "format": self.format,
                         "profile": self.profile, "null_values": rules,
                         "epoch_propagated": False}
        self.metadata.update(original_header=self.layout["comments"], header=self.header,
                             delimiter=self.delimiter, column_name_mapping=self.layout["column_name_mapping"],
                             import_warnings=self.layout["warnings"], comment=self.layout["comment"],
                             header_line=self.layout["header_line"], names_mismatch=self.layout["names_mismatch"],
                             skip_lines=self.skip_lines,
                             skip_footer=self.skip_footer)
        if self.names is not None and self.profile is None:
            self.metadata["names"] = list(self.names)
        self.metadata["import_id_column"] = self.id_column
        self.generated_id = self.id_column is None
        self.preserve_text = self.generated_id if self.preserve_text is None else self.preserve_text
        self.metadata["preserve_text"] = self.preserve_text
        if self.generated_id:
            self.id_column = row_id_name(self._column_names)
            self.metadata.update(generated_id=True, generated_id_column=self.id_column)
        elif self.id_column not in self._column_names:
            raise CatalogError(f"Missing ID column: {self.id_column}")
        self.metadata["blank_fields_missing"] = True
        if self.profile == "hugs":
            self.metadata["coordinate_description"] = "Header: J2000, position epoch J2015.0, Gaia DR1 astrometry"
            self.metadata["quality_notes"] = "Exposure count 99: saturation. RMS zero retained; not a perfect uncertainty."

    def _kwargs(self, columns=None):
        selected = None if columns is None else list(columns)
        if selected is not None:
            required = set() if self.generated_id else {self.id_column}
            if self.sky:
                required.update((self.sky.ra, self.sky.dec))
            if not required.issubset(selected):
                raise CatalogError(f"Selected columns must include {sorted(required)}")
        if selected is not None:
            unknown = set(selected) - set(self._column_names) - ({self.id_column} if self.generated_id else set())
            if unknown:
                raise CatalogError(f"Unknown columns: {sorted(unknown)}")
            selected = [c for c in selected if c in self._column_names]
            if not selected:
                selected = self._column_names[:1]  # retain row count for a virtual-ID-only projection
        return {"sep": r"\s+" if self.format == "whitespace" else self.delimiter,
                "comment": self.layout["comment"] if self.format == "whitespace" else None,
                "nrows": self.layout["nrows"],
                "header": 0 if self.header else None, "names": self._column_names,
                "skiprows": self.layout["skiprows"],
                "dtype": "string" if self.preserve_text else {self.id_column: "string"}, "usecols": selected,
                "keep_default_na": False,
                "na_values": {name: ["", *_spellings(self.null_values.get(name, []))] for name in self._column_names},
                "index_col": False, "on_bad_lines": "error", "encoding": "utf-8-sig"}

    def inspect(self, *, scan=False):
        """Return schema; scan=True additionally counts records and duplicate IDs."""
        try:
            sample = pd.read_csv(self.path, **{**self._kwargs(), "nrows": 1})
        except (ValueError, pd.errors.ParserError) as exc:
            raise CatalogError(str(exc)) from exc
        output = {"columns": list(sample.columns) + ([self.id_column] if self.generated_id else []), "metadata": dict(self.metadata), "rows": None}
        if scan:
            seen = set()
            rows = repeats = 0
            for batch in self.iter_batches():
                for value in batch.table[self.id_column]:
                    repeats += value in seen
                    seen.add(value)
                rows += len(batch)
            output.update(rows=rows, duplicate_id_rows=int(repeats))
        return output

    def iter_batches(self, *, batch_size=None, columns=None):
        """Yield catalogs retaining their zero-based source data row numbers.

        ``batch_size`` rows per block; by default derived from the working memory
        (catapack.set_working_memory) and the number of columns read."""
        if batch_size is None:
            batch_size = reading_rows(len(columns) if columns is not None else len(self._column_names))
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise CatalogError("batch_size must be a positive integer.")
        offset = 0
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", pd.errors.ParserWarning)
                with pd.read_csv(self.path, chunksize=batch_size, **self._kwargs(columns)) as reader:
                    for table in reader:
                        if columns is not None:
                            table = table[[c for c in columns if c in self._column_names]]
                        table = _mask_numeric_nulls(table, self.null_values)
                        yield Catalog(table, None if self.generated_id else self.id_column, self.sky, self.source_id,
                                      np.arange(offset, offset + len(table)), self.metadata)
                        offset += len(table)
        except (ValueError, pd.errors.ParserError, pd.errors.ParserWarning) as exc:
            raise CatalogError(f"Cannot read {self.path.name}: {exc}") from exc

    def read(self, *, columns=None):
        """Load the selected columns into memory. Use iter_batches for streaming."""
        batches = list(self.iter_batches(columns=columns))
        if not batches:
            schema = self.inspect()["columns"] if columns is None else list(columns)
            return Catalog(pd.DataFrame({name: pd.Series(dtype="string" if name == self.id_column else float)
                                         for name in schema}), self.id_column, self.sky,
                           self.source_id, metadata=self.metadata)
        return Catalog(pd.concat([b.table for b in batches], ignore_index=True), self.id_column,
                       self.sky, self.source_id, np.concatenate([b.source_rows for b in batches]), self.metadata)


def open_catalog(path, **kwargs) -> CatalogSource:
    """Inspect a file and return a reusable text or binary source, without a full read.

    Parameters
    ----------
    path : str or pathlib.Path
        Existing CSV/TSV/text, FITS, Parquet or HDF5 table.
    **kwargs
        Source options: optional ``id_column``, explicit ``sky=SkyColumns(...)``,
        ``profile='hugs'`` for the supported HUGS schema, text ``header``,
        ``delimiter``, ``names`` and ``null_values``. FITS uses ``hdu`` (table
        name or zero-based index); external HDF5 uses ``dataset`` (internal path).

    Returns
    -------
    CatalogSource or BinaryCatalogSource
        Source exposing ``inspect``, ``iter_batches`` and ``read``. Binary sources
        implement this protocol but do not inherit the text source dataclass.

    Raises
    ------
    CatalogError
        If the file, schema or selected internal table is unsupported/ambiguous.
    """
    from .binary_io import BinaryCatalogSource, binary_format
    if binary_format(path, kwargs.get("format")) in ("fits", "parquet", "hdf5"):
        return BinaryCatalogSource(path, **kwargs)
    return CatalogSource(path, **kwargs)


def read_catalog(path, *, columns=None, **kwargs) -> Catalog:
    """Read a complete catalog into memory, optionally selecting columns.

    ``kwargs`` are forwarded to :func:`open_catalog`. Identity and declared sky
    columns are retained as required by the source. Returns a :class:`Catalog`;
    use ``open_catalog(...).iter_batches()`` when a full read would exceed RAM.
    No coordinate role or photometric calibration is inferred from column names.
    """
    return open_catalog(path, **kwargs).read(columns=columns)


def _spellings(values):
    """Text forms of missing-value markers: pandas matches na_values as text, and -1.0 must also catch "-1"."""
    out = []
    for value in values:
        out.append(str(value))
        if isinstance(value, (int, float, np.integer, np.floating)) and np.isfinite(value):
            out += [f"{value:g}", repr(float(value))] + ([str(int(value))] if float(value).is_integer() else [])
    return list(dict.fromkeys(out))


def _mask_numeric_nulls(table, rules):
    """Mask numeric markers by value, whatever their spelling in the file or the pandas version.

    Columns kept as text (exact digits) are compared by numeric value too, so that
    "99.9990" or "+99.999" is missing like 99.999, and stay text.
    """
    for column, values in (rules or {}).items():
        numbers = [float(v) for v in values if isinstance(v, (int, float, np.integer, np.floating))]
        if column not in table or not numbers:
            continue
        series = table[column]
        if pd.api.types.is_numeric_dtype(series.dtype):
            hit = series.isin(numbers).to_numpy(dtype=bool, na_value=False)
            if hit.any():
                table[column] = series.astype(float).mask(hit)
        elif pd.api.types.is_string_dtype(series.dtype):
            hit = pd.to_numeric(series, errors="coerce").isin(numbers).to_numpy(dtype=bool, na_value=False)
            if hit.any():
                table[column] = series.mask(hit)
    return table


def inspect_catalog(path, *, scan=False, **kwargs):
    """Return source schema/metadata, forwarding read options to open_catalog.

    ``scan=False`` uses bounded inspection where supported; ``scan=True`` may
    scan the source to determine complete row counts. This does not return a
    complete catalog table. Unsupported layouts raise :class:`CatalogError`.
    """
    return open_catalog(path, **kwargs).inspect(scan=scan)


def preview_catalog(path, *, limit=10, **kwargs):
    """Inspect schema and a bounded sample without loading the whole catalog."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise CatalogError("Preview limit must be a positive integer.")
    source = open_catalog(path, **kwargs)
    result = source.inspect()
    batches = source.iter_batches(batch_size=limit)
    try:
        batch = next(batches, None)
        result["preview"] = batch.table if batch is not None else pd.DataFrame(columns=result["columns"])
    finally:
        batches.close()
    return result


TEXT_EXPORTS = (".csv", ".tsv", ".txt")


def _text_cells(series):
    """Cells of one column for an aligned text table, as a string Series.

    Numbers keep full precision and missing numbers are written as nan. Text is
    quoted when it is empty or contains whitespace, quotes or '#'.
    """
    missing = series.isna().to_numpy()
    kind = series.dtype
    if pd.api.types.is_bool_dtype(kind) or pd.api.types.is_numeric_dtype(kind):
        return series.astype(object).astype(str).mask(missing, "nan").reset_index(drop=True)
    cells = series.astype(object).astype(str).mask(missing, "").reset_index(drop=True)
    quote = cells.str.contains(r'[\s"#]', regex=True) | (cells == "")
    return cells.mask(quote, '"'+cells.str.replace('"', '""', regex=False)+'"')


def _text_name(name):
    name = str(name)
    return '"'+name.replace('"', '""')+'"' if not name or any(c.isspace() or c in '"#' for c in name) else name


def write_text_table(table: pd.DataFrame, path):
    """Write a plain text table: space-aligned columns under a '#' header line.

    Readable by astropy (ascii.commented_header), TOPCAT (ASCII), numpy.loadtxt and
    pandas (sep=r"\\s+"). Missing numbers are nan; text with spaces is quoted.
    """
    names = [_text_name(c) for c in table.columns]
    columns = [_text_cells(table[c]) for c in table.columns]
    widths = [max(len(name), int(cells.str.len().max()) if len(cells) else 0) for name, cells in zip(names, columns)]
    last = len(names)-1
    header = "# "+" ".join(name if i == last else name.ljust(width) for i, (name, width) in enumerate(zip(names, widths)))
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(header.rstrip()+"\n")
        if len(table) and names:
            lines = pd.Series(["  "]*len(table))
            for i, (cells, width) in enumerate(zip(columns, widths)):
                lines = lines+(cells if i == last else cells.str.ljust(width)+" ")
            handle.write("\n".join(lines.str.rstrip())+"\n")


def read_text_table(path, **kwargs) -> pd.DataFrame:
    """Read a table written by write_text_table (header names from the '#' line)."""
    with open(path, encoding="utf-8") as handle:
        first = handle.readline()
    if not first.startswith("#"):
        raise CatalogError(f"{path} has no '#' header line.")
    names = next(csv.reader([first[1:].strip()], delimiter=" ", quotechar='"', skipinitialspace=True))
    return pd.read_csv(path, sep=r"\s+", skiprows=1, header=None, names=names, quotechar='"', **kwargs)


def write_catalog(catalog: Catalog, path, *, overwrite=False):
    """Export CSV/TSV/plain text plus a required metadata sidecar for scientific round trips.

    Use read_export to restore nulls, IDs, row identity, units and metadata.
    Both output paths are checked before writing. Existing files are protected.
    """
    path = Path(path)
    from .binary_io import binary_format, write_binary
    if binary_format(path) in ("fits", "parquet", "hdf5"):
        return write_binary(catalog, path, overwrite=overwrite)
    if path.suffix.lower() not in TEXT_EXPORTS:
        raise CatalogError("Export to .parquet, .fits, .h5, .csv, .tsv or .txt.")
    sidecar = Path(str(path) + ".catapack.json")
    if not overwrite and (path.exists() or sidecar.exists()):
        raise FileExistsError(f"Output already exists: {path} or its metadata sidecar")
    payload = {"schema_version": 1, "id_column": catalog.id_column,
               "source_id": catalog.source_id, "source_rows": catalog.source_rows.tolist(),
               "sky": asdict(catalog.sky) if catalog.sky else None, "metadata": catalog.metadata,
               "null_rows": {str(c): np.flatnonzero(catalog.table[c].isna()).tolist() for c in catalog.table},
               "dtypes": {str(c): str(t) for c, t in catalog.table.dtypes.items()}}
    # Serialize before opening either file, to catch unsupported metadata first.
    serialized = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)
    # Write complete temporary files first: an interruption never truncates an
    # existing export or leaves a table without its sidecar.
    staged = []
    try:
        for target in (path, sidecar):
            fd, name = tempfile.mkstemp(prefix=".catapack-", suffix=".tmp", dir=target.parent)
            os.close(fd)
            staged.append(Path(name))
        if path.suffix.lower() == ".txt":
            write_text_table(catalog.table, staged[0])
        else:
            catalog.table.to_csv(staged[0], index=False, sep="\t" if path.suffix.lower() == ".tsv" else ",")
        staged[1].write_text(serialized, encoding="utf-8")
        created = []
        try:
            for temporary, target in zip(staged, (path, sidecar)):
                if overwrite:
                    os.replace(temporary, target)
                else:
                    # Exclusive creation protects files appearing meanwhile.
                    with target.open("xb") as destination, temporary.open("rb") as source:
                        created.append(target)
                        shutil.copyfileobj(source, destination)
        except BaseException:
            for target in created:
                target.unlink(missing_ok=True)
            raise
    finally:
        for temporary in staged:
            temporary.unlink(missing_ok=True)


def read_export(path) -> Catalog:
    """Read a CSV/TSV/plain text table written with write_catalog, restoring its sidecar."""
    path = Path(path)
    from .binary_io import binary_format
    if binary_format(path) in ("fits", "parquet", "hdf5"):
        return read_catalog(path)
    payload = json.loads(Path(str(path) + ".catapack.json").read_text(encoding="utf-8"))
    if payload["schema_version"] != 1:
        raise CatalogError("Unsupported export schema version.")
    dtypes = payload["dtypes"]
    dtypes[payload["id_column"]] = "string"
    if path.suffix.lower() == ".txt":
        table = read_text_table(path, dtype=dtypes, keep_default_na=False,
                                na_values={name: ["nan"] for name, dtype in dtypes.items()
                                           if dtype not in ("object", "str", "string")})
    else:
        table = pd.read_csv(path, sep="\t" if path.suffix.lower() == ".tsv" else ",",
                            dtype=dtypes, keep_default_na=False,
                            na_values={name: [""] for name, dtype in dtypes.items()
                                       if dtype not in ("object", "str", "string")})
    for name, rows in payload["null_rows"].items():
        if rows:
            table.loc[rows, name] = pd.NA
    return Catalog(table, payload["id_column"], SkyColumns(**payload["sky"]) if payload["sky"] else None,
                   payload["source_id"], np.array(payload["source_rows"], dtype=np.int64), payload["metadata"])
