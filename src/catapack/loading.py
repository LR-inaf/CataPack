"""Open the catalogs of a configuration: roles, sky columns, missing-value markers and size.

What is found here (missing-value markers) becomes part of the source, so the
catalog reads the same in memory, in blocks from disk and when a run is repeated.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .catalog import Catalog, SkyColumns
from .errors import CatalogError
from .gui_roles import (
    ColumnRoles,
    describe_placeholders,
    photometric_columns,
    repeated_sentinels,
    sentinel_counts,
)
from .io import open_catalog

_SPATIAL = {"sky": "Sky", "xy": "XY", "none": "None"}


def column_roles(entry):
    """ColumnRoles of a configured catalog (config.CatalogEntry)."""
    roles = entry.roles
    given = {name: roles[name] for name in ("x", "y", "unit", "magnitude", "error", "band", "priority",
                                            "priority_exclude") if roles.get(name)}
    given.update({f"pos_err_{name}": value for name, value in roles.get("pos_err", {}).items() if value})
    return ColumnRoles(_SPATIAL[roles.get("spatial", "none")], **given)


def sky_columns(entry):
    """SkyColumns of a configured catalog, or None without RA and Dec roles."""
    roles = entry.roles
    if not (roles.get("ra") and roles.get("dec")):
        return None
    return SkyColumns(roles["ra"], roles["dec"], "icrs", ra_unit=roles.get("ra_unit") or "deg",
                      dec_unit=roles.get("dec_unit") or "deg", epoch=roles.get("epoch") or None)


@dataclass
class Opened:
    """A configured catalog ready to be read, whole or in blocks (source.iter_batches)."""

    entry: object
    source: object
    #: Missing-value markers in force, declared and found: {column: [values]}.
    null_values: Mapping
    #: What was found, e.g. "mag: 99.999 treated as missing (30 rows)".
    notes: list

    def columns(self, columns=None):
        """These columns plus the ID and sky columns every read needs; None for all."""
        if columns is None:
            return None
        needed = [] if self.source.generated_id else [self.source.id_column]
        if self.source.sky is not None:
            needed += [self.source.sky.ra, self.source.sky.dec]
        return list(dict.fromkeys([*needed, *columns]))

    def read(self, columns=None) -> Catalog:
        return self.source.read(columns=self.columns(columns))


def open_entry(entry):
    """Open a configured catalog, check its roles and find its missing-value markers."""
    try:
        roles, sky = column_roles(entry), sky_columns(entry)
        source = _source(entry, entry.read, roles, sky)
        first = next(source.iter_batches(batch_size=100), None)
        if first is None or not len(first):
            raise CatalogError("the catalog has no rows")
        roles.validate(first)
        found = _find_markers(source, roles) if entry.find_null_values else {}
        rules = {column: list(values) for column, values in (entry.read.get("null_values") or {}).items()}
        for column, (markers, _) in found.items():
            rules[column] = list(dict.fromkeys([*rules.get(column, []), *markers]))
        if found:
            source = _source(entry, {**entry.read, "null_values": rules}, roles, sky)
        return Opened(entry, source, rules, describe_placeholders(found))
    except CatalogError as exc:
        raise CatalogError(f"{entry.name}: {exc}") from exc


def _source(entry, options, roles, sky):
    source = open_catalog(entry.path, sky=sky, **options)
    source.sky = sky  # a file written by CataPack remembers its own sky columns and roles
    source.metadata["gui_column_roles"] = asdict(roles)
    return source


def _find_markers(source, roles):
    """{column: (markers, rows)} by the rule of gui_roles.mask_placeholders, reading the file in blocks."""
    available = [c for c in source.inspect()["columns"] if c != source.id_column]
    wanted = [c for c in dict.fromkeys([*photometric_columns(available), roles.magnitude, roles.error]) if c]
    if not wanted:
        return {}
    needed = ([] if source.generated_id else [source.id_column]) + ([source.sky.ra, source.sky.dec]
                                                                     if source.sky else [])
    totals = {}
    for batch in source.iter_batches(columns=list(dict.fromkeys([*needed, *wanted]))):
        for column in wanted:
            series = batch.table[column]
            if pd.api.types.is_numeric_dtype(series.dtype) or pd.api.types.is_string_dtype(series.dtype):
                values = pd.to_numeric(series, errors="coerce").to_numpy(float, na_value=np.nan)
                rows, counts = sentinel_counts(values)
                previous = totals.get(column, (0, 0))
                totals[column] = (previous[0]+rows, previous[1]+counts)
    found = {}
    for column, (rows, counts) in totals.items():
        markers = repeated_sentinels(rows, counts)
        if markers:
            found[column] = (list(markers), int(sum(markers.values())))
    return found


def estimated_mb(opened, columns=None):
    """Approximate memory (MiB) of these columns once read; None for the whole catalog."""
    source = opened.source
    names = [c for c in source.inspect()["columns"] if c != source.id_column or not source.generated_id]
    rows = getattr(source, "nrows", None)
    if rows is not None:
        size = rows*len(names)*8
    else:
        # Numbers kept as text (exact digits) take about twice their size in the file.
        size = source.path.stat().st_size*(3 if source.preserve_text else 1)
    share = 1. if columns is None else len(set(opened.columns(columns)) & set(names))/max(1, len(names))
    return size*share/2**20


def expected_mb(entries):
    """Approximate memory (MiB) of these configured catalogs, before reading them; those that cannot be opened count 0."""
    total = 0.
    for entry in entries:
        try:
            total += estimated_mb(Opened(entry, _source(entry, entry.read, column_roles(entry), sky_columns(entry)), {}, []))
        except (CatalogError, OSError, ValueError):
            continue  # reading it says what is wrong
    return total


def use_disk(*opened, working_memory_mb):
    """True when these catalogs together do not fit the working memory: keep their data on disk, in blocks."""
    return sum(estimated_mb(o) for o in opened) > working_memory_mb
