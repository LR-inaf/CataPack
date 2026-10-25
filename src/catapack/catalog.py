"""Catalogs retain exact external IDs and stable, zero-based source rows."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping
from uuid import uuid4

import numpy as np
import pandas as pd
from astropy import units as u

from .errors import CatalogError

_UNCHANGED = object()


def row_id_name(columns):
    name = "_catapack_row_id"
    while name in columns:
        name += "_"
    return name


@dataclass(frozen=True)
class SkyColumns:
    """Explicit interpretation of sky columns. No epoch propagation is implied.

    Only ICRS is supported in this first release. Setting frame='icrs' is the
    caller's declaration, not an inference from column labels such as RA2000.
    Epoch is an informational string (e.g. 'J2015.0'), not an equinox.
    """

    ra: str
    dec: str
    frame: str
    ra_unit: str = "deg"
    dec_unit: str = "deg"
    epoch: str | None = None

    def __post_init__(self):
        if self.frame.lower() != "icrs":
            raise CatalogError("This release requires coordinates explicitly declared as ICRS.")
        try:
            for unit in (self.ra_unit, self.dec_unit):
                if not u.Unit(unit).is_equivalent(u.deg):
                    raise ValueError("non-angular unit")
        except (ValueError, TypeError) as exc:
            raise CatalogError("RA and Dec units must be angular units.") from exc


@dataclass
class Catalog:
    """In-memory table with source identity, metadata and optional sky mapping.

    Use take() for subsetting so source rows survive filters/reordering.
    Matching reads the table but never changes it. External IDs may repeat.
    """

    table: pd.DataFrame
    id_column: str | None = None
    sky: SkyColumns | None = None
    source_id: str = field(default_factory=lambda: f"memory:{uuid4()}")
    source_rows: np.ndarray | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.table = self.table.copy().reset_index(drop=True)
        if not self.table.columns.is_unique:
            raise CatalogError("Column names must be unique.")
        rows = np.arange(len(self.table), dtype=np.int64) if self.source_rows is None else np.asarray(self.source_rows)
        if rows.ndim != 1 or len(rows) != len(self.table) or rows.dtype.kind not in "iu":
            raise CatalogError("source_rows must be a one-dimensional integer array matching the table.")
        if (rows < 0).any() or len(np.unique(rows)) != len(rows):
            raise CatalogError("Source row numbers must be nonnegative and unique within a catalog.")
        self.metadata = dict(self.metadata)
        if self.id_column is None:
            self.id_column = self.metadata.get("generated_id_column") or row_id_name(self.table.columns)
            if self.id_column in self.table:
                raise CatalogError("Generated row ID would overwrite an input column.")
            self.table[self.id_column] = pd.array(rows, dtype="string")
            self.metadata.update(generated_id=True, generated_id_column=self.id_column)
        elif (self.metadata.get("generated_id_column") and
              self.metadata["generated_id_column"] != self.id_column):
            self.metadata.pop("generated_id", None)
            self.metadata.pop("generated_id_column", None)
        if self.id_column not in self.table:
            raise CatalogError(f"Missing ID column: {self.id_column}")
        ids = self.table[self.id_column]
        if len(ids) and (pd.api.types.is_float_dtype(ids) or
                         (ids.dtype == object and ids.map(lambda x: isinstance(x, (float, np.floating))).any())):
            raise CatalogError("Floating-point IDs may already be rounded; supply strings or integers.")
        if ids.isna().any() or ids.astype("string").str.strip().eq("").any():
            raise CatalogError("IDs cannot be missing; duplicate IDs are allowed.")
        self.table[self.id_column] = ids.astype("string")
        if self.sky:
            missing = {self.sky.ra, self.sky.dec} - set(self.table.columns)
            if missing:
                raise CatalogError(f"Missing coordinate columns: {sorted(missing)}")
        self.source_rows = rows.astype(np.int64, copy=True)
        self.source_rows.flags.writeable = False
        self.metadata = dict(self.metadata)

    def __len__(self):
        return len(self.table)

    @classmethod
    def from_dataframe(cls, table, *, id_column=None, sky=None, metadata=None):
        """Construct a catalog from a script or notebook DataFrame."""
        return cls(table, id_column, sky, metadata=dict(metadata or {}))

    def with_columns(self, *, id_column=_UNCHANGED, sky=_UNCHANGED):
        """Assign scientific column roles after import, preserving row identity.

        id_column=None selects a local zero-based row identifier. SkyColumns
        declares coordinates explicitly; sky=None removes that declaration.
        """
        table, metadata = self.table, dict(self.metadata)
        selected = self.id_column if id_column is _UNCHANGED else id_column
        if id_column is not _UNCHANGED and selected != self.id_column:
            if metadata.get("generated_id"):
                table = table.drop(columns=self.id_column)
            metadata.pop("generated_id", None)
            metadata.pop("generated_id_column", None)
        return Catalog(table, selected, self.sky if sky is _UNCHANGED else sky,
                       self.source_id, self.source_rows, metadata)

    def take(self, indices) -> Catalog:
        """Subset/reorder by positional index while preserving original rows."""
        positions = np.arange(len(self))[indices]
        positions = np.atleast_1d(positions)
        return Catalog(self.table.iloc[positions], self.id_column, self.sky,
                       self.source_id, self.source_rows[positions], self.metadata)

    def coordinates_deg(self) -> tuple[np.ndarray, np.ndarray]:
        """Return (RA, Dec) numeric arrays converted to degrees using explicit SkyColumns.
        
        Raises CatalogError when no sky role is declared or values cannot be converted; no epoch propagation is performed."""
        if self.sky is None:
            raise CatalogError("Supply SkyColumns explicitly before matching.")
        try:
            ra = self.table[self.sky.ra].to_numpy(dtype=float, na_value=np.nan)
            dec = self.table[self.sky.dec].to_numpy(dtype=float, na_value=np.nan)
            return ((ra * u.Unit(self.sky.ra_unit)).to_value(u.deg),
                    (dec * u.Unit(self.sky.dec_unit)).to_value(u.deg))
        except (ValueError, TypeError) as exc:
            raise CatalogError("Coordinates must be numeric; use explicit angular units.") from exc

    def summary(self) -> Mapping[str, Any]:
        """Return row/column counts, duplicate-ID count, source identity and a metadata copy."""
        return {"rows": len(self), "columns": list(self.table.columns),
                "duplicate_id_rows": int(self.table[self.id_column].duplicated().sum()),
                "source_id": self.source_id, "metadata": dict(self.metadata)}
