"""Explicit one-to-one links to a reference catalog; never infer transitive identity."""
from __future__ import annotations

from dataclasses import dataclass
import re

import numpy as np
import pandas as pd

from .catalog import Catalog
from .errors import CataPackError


class CombinationError(CataPackError, ValueError):
    """Invalid associations, expression, recipe or incompatible source identity."""
    pass


@dataclass
class AssociationSet:
    """Each object has at most one row per catalog; -1 denotes absence.

    indices are positions in the supplied Catalogs, not astronomical IDs.
    Outer joins keep unmatched secondary rows as separate objects, even when
    they might be related to another secondary catalog. No graph merging.
    columns, for catalogs read only in part, lists every column of each source in its
    order: expressions depend on it (C4, the uncertainty right after a measurement).
    """
    catalogs: dict[str, Catalog]
    indices: pd.DataFrame
    reference: str
    join: str = "reference"
    columns: dict | None = None

    def __post_init__(self):
        self.catalogs = dict(self.catalogs)
        if not self.catalogs or self.reference not in self.catalogs:
            raise CombinationError("A reference catalog is required.")
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", a) for a in self.catalogs):
            raise CombinationError("Catalog aliases must be letters, digits and underscores, starting with a letter.")
        if self.join not in ("reference", "common", "outer"):
            raise CombinationError("join must be reference, common or outer.")
        if list(self.indices.columns) != list(self.catalogs):
            raise CombinationError("Association columns must follow catalog alias order.")
        self.indices = self.indices.copy().reset_index(drop=True)
        for alias, cat in self.catalogs.items():
            s = self.indices[alias]
            if s.dtype.kind not in "iu" or ((s < -1) | (s >= len(cat))).any():
                raise CombinationError(f"Invalid row positions for {alias}.")
            found = s[s >= 0]
            if found.duplicated().any():
                raise CombinationError(f"Ambiguous associations: a row of {alias} belongs to multiple objects.")
            self.indices[alias] = s.astype(np.int64)
        if len(self.indices) and self.indices.eq(-1).all(axis=1).any():
            raise CombinationError("An object cannot be absent from every catalog.")

    def __len__(self):
        return len(self.indices)

    @classmethod
    def from_links(cls, catalogs, links, *, reference=None, join="reference"):
        """links[alias] is an Nx2 array of reference/secondary positions.

        MatchResult and AlignmentResult are also accepted; their original
        catalog orientation is reference=left, secondary=right/moving.
        Many-to-many links raise rather than silently selecting a candidate.
        """
        catalogs = dict(catalogs)
        if not catalogs:
            raise CombinationError("Supply at least one catalog.")
        reference = reference or next(iter(catalogs))
        if reference not in catalogs or set(links) != set(catalogs)-{reference}:
            raise CombinationError("Supply links for every secondary catalog, and none for the reference.")
        base = {a: np.full(len(catalogs[reference]), -1, dtype=np.int64) for a in catalogs}
        base[reference] = np.arange(len(catalogs[reference]), dtype=np.int64)
        extras = []
        for alias, supplied in links.items():
            if hasattr(supplied, "matches"):
                if supplied.left is not catalogs[reference] or supplied.right is not catalogs[alias]:
                    raise CombinationError(f"MatchResult is bound to different catalogs for {alias}.")
                pair = supplied.matches[["left_index", "right_index"]].to_numpy()
            elif hasattr(supplied, "pairs"):
                pair = supplied.pairs[["reference_index", "moving_index"]].to_numpy()
            else:
                pair = np.asarray(supplied)
            if pair.size == 0:
                pair = np.empty((0, 2), dtype=np.int64)
            if pair.ndim != 2 or pair.shape[1] != 2 or pair.dtype.kind not in "iu":
                raise CombinationError(f"{alias}: links must be integer reference/secondary row pairs.")
            r, s = pair.T
            if ((r < 0) | (r >= len(catalogs[reference]))).any() or ((s < 0) | (s >= len(catalogs[alias]))).any():
                raise CombinationError(f"{alias}: link position outside catalog.")
            if len(np.unique(r)) != len(r) or len(np.unique(s)) != len(s):
                raise CombinationError(f"{alias}: ambiguous links; resolve to one-to-one before combining.")
            base[alias][r] = s
            if join == "outer":
                missing = np.setdiff1d(np.arange(len(catalogs[alias])), s, assume_unique=True)
                if len(missing):
                    tail = pd.DataFrame(-1, index=np.arange(len(missing)), columns=list(catalogs), dtype=np.int64)
                    tail[alias] = missing
                    extras.append(tail)
        frame = pd.DataFrame(base)
        if join == "common":
            frame = frame.loc[frame.ge(0).all(axis=1)]
        if extras:
            frame = pd.concat([frame, *extras], ignore_index=True)
        return cls(catalogs, frame, reference, join)

    @classmethod
    def from_ids(cls, catalogs, *, reference=None, join="reference"):
        """Explicit ID join; duplicate IDs are rejected in every input."""
        catalogs = dict(catalogs)
        if not catalogs:
            raise CombinationError("Supply at least one catalog.")
        reference = reference or next(iter(catalogs))
        for alias, cat in catalogs.items():
            if cat.metadata.get("generated_id"):
                raise CombinationError(f"{alias}: local row indices cannot identify stars across catalogs; select an external ID or use row links.")
            if cat.table[cat.id_column].duplicated().any():
                raise CombinationError(f"{alias}: ID joins require unique IDs; use explicit row links instead.")
        if reference not in catalogs:
            raise CombinationError("Unknown reference catalog.")
        ids = pd.Index(catalogs[reference].table[catalogs[reference].id_column])
        if join == "outer":
            for cat in catalogs.values():
                other = pd.Index(cat.table[cat.id_column])
                ids = ids.append(other[~other.isin(ids)])
        frame = pd.DataFrame({a: pd.Index(c.table[c.id_column]).get_indexer(ids) for a, c in catalogs.items()})
        if join == "common":
            frame = frame.loc[frame.ge(0).all(axis=1)]
        return cls(catalogs, frame, reference, join)

    def provenance(self, start=0, stop=None):
        """Return object-to-input identity provenance for the selected start:stop object range."""
        index = self.indices.iloc[start:stop]
        output = pd.DataFrame({"object_id": index.index.astype(str)})
        for alias, cat in self.catalogs.items():
            positions = index[alias].to_numpy()
            present = positions >= 0
            rows = pd.array([pd.NA]*len(index), dtype="Int64")
            ids = pd.array([pd.NA]*len(index), dtype="string")
            rows[present] = cat.source_rows[positions[present]]
            ids[present] = cat.table[cat.id_column].iloc[positions[present]].to_numpy()
            output[f"{alias}.__row"] = rows
            output[f"{alias}.__id"] = ids
        return output
