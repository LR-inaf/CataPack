"""Spherical candidate search with explicit ambiguity and assignment policies."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Callable, Literal

import numpy as np
import pandas as pd
from astropy import units as u
from scipy.spatial import cKDTree

from .catalog import Catalog
from .errors import CancelledError, CandidateLimitError, MatchError
from .parameters import ParameterError
from .resources import MATCH_BYTES_PER_ROW, resolve_working_memory, rows_per_block


def _vectors(ra, dec):
    ra, dec = np.deg2rad(ra), np.deg2rad(dec)
    return np.column_stack((np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)))


def _take_rows(table, positions):
    """Rows at positions, in order; -1 gives an empty row.

    Integers and booleans become nullable when a row is empty, so large IDs
    (such as Gaia source_id) are not rounded through float.
    """
    positions = np.asarray(positions, dtype=np.int64)
    table = table.reset_index(drop=True)
    if not (positions < 0).any():
        return table.iloc[positions].reset_index(drop=True)
    nullable = {}
    for name, dtype in table.dtypes.items():
        if dtype.kind == "b":
            nullable[name] = "boolean"
        elif dtype.kind in "iu":
            nullable[name] = ("UInt" if dtype.kind == "u" else "Int") + str(dtype.itemsize * 8)
    return table.astype(nullable).reindex(positions).reset_index(drop=True)


def _check_cancel(cancel):
    if cancel is not None and cancel():
        raise CancelledError("Crossmatch cancelled by the caller.")


@dataclass
class MatchResult:
    """Candidates, accepted matches and unmatched records, all in memory.

    index columns are positions in the passed tables; row columns are original
    zero-based source data rows, stable after Catalog.take(). IDs may repeat.
    With policy="probabilistic" the left catalog is the reference, candidates carry
    probability (after comparison-side competition), probability_reference
    (P(k|i)), log_lr, sigma_used and normalized_distance, and ``model`` holds the
    fitted ProbabilisticMatch (diagnostics, null test).
    """

    left: Catalog
    right: Catalog
    candidates: pd.DataFrame
    unmatched_left: pd.DataFrame
    unmatched_right: pd.DataFrame
    config: dict
    left_xy: np.ndarray | None = None
    right_xy: np.ndarray | None = None
    model: object | None = None  # ProbabilisticMatch for policy="probabilistic"

    @property
    def distance_column(self):
        """Return distance for planar results or separation_arcsec for original-sky results."""
        return "distance" if self.config.get("metric")=="planar" else "separation_arcsec"

    @property
    def distance_unit(self):
        """Return the declared distance unit; original-sky matching defaults to arcsec."""
        return self.config.get("distance_unit","arcsec")

    @property
    def matches(self):
        """Return the accepted subset of the candidate table; rejected candidates remain available separately."""
        return self.candidates.loc[self.candidates["accepted"]].reset_index(drop=True).copy()

    def summary(self):
        """Return input/accepted/ambiguous/unmatched counts and search configuration."""
        matches = self.matches
        sep = matches[self.distance_column].to_numpy()
        return {"left_rows": len(self.left), "right_rows": len(self.right),
                "candidate_pairs": len(self.candidates), "accepted_pairs": len(matches),
                "ambiguous_candidate_pairs": int(self.candidates["ambiguous"].sum()),
                "matched_left_rows": int(matches["left_index"].nunique()),
                "matched_right_rows": int(matches["right_index"].nunique()),
                "unmatched_left_rows": len(self.unmatched_left),
                "unmatched_right_rows": len(self.unmatched_right),
                ("median_distance" if self.distance_column=="distance" else "median_separation_arcsec"): float(np.median(sep)) if len(sep) else None,
                ("p95_distance" if self.distance_column=="distance" else "p95_separation_arcsec"): float(np.quantile(sep, .95)) if len(sep) else None,
                "config": dict(self.config)}

    def joined(self, *, left_columns=None, right_columns=None):
        """Accepted pairs plus selected original columns, prefixed by side.

        A positional join deliberately avoids duplicate astronomical IDs.
        """
        pairs = self.matches
        lt = self.left.table if left_columns is None else self.left.table[list(left_columns)]
        rt = self.right.table if right_columns is None else self.right.table[list(right_columns)]
        lt = lt.iloc[pairs["left_index"].to_numpy()].reset_index(drop=True).add_prefix("left.")
        rt = rt.iloc[pairs["right_index"].to_numpy()].reset_index(drop=True).add_prefix("right.")
        return pd.concat([pairs, lt, rt], axis=1)

    def matched_catalog(self, *, suffix="_b", left_columns=None, right_columns=None, rows="common"):
        """Accepted pairs as one catalog: reference columns unchanged, comparison columns with suffix.

        rows chooses which objects are kept, with the same names as Combination:
        common (default) keeps one row per accepted pair; reference keeps every
        reference row, with empty comparison columns where no pair was accepted;
        outer also appends each unpaired comparison row as a row of its own.
        common rows are identified by pair_id; reference and outer rows by row_id,
        with a match_status column (matched, reference_only, comparison_only).
        The distance (and probability for the probabilistic policy) is empty for
        unpaired rows. Generated local row identifiers are left out. Returns a Catalog.
        """
        from .catalog import Catalog
        if rows not in ("common", "reference", "outer"):
            raise MatchError("rows must be common, reference or outer.")
        pairs = self.matches
        if rows == "common":
            id_column, status = "pair_id", None
            left_pos, right_pos = pairs["left_index"].to_numpy(), pairs["right_index"].to_numpy()
            pair_pos = np.arange(len(pairs))
        else:
            from .associations import AssociationSet, CombinationError
            try:
                indices = AssociationSet.from_links({"a": self.left, "b": self.right}, {"b": self}, reference="a",
                                                    join=rows).indices
            except CombinationError as exc:
                raise MatchError("Reference and outer rows need one-to-one pairs; the 'all' policy can link a star "
                                 "to several others. Use unique, greedy or probabilistic, or export common rows.") from exc
            left_pos, right_pos = indices["a"].to_numpy(), indices["b"].to_numpy()
            # One extra -1 at the end, so position -1 (no reference row) maps to no pair.
            pair_of_left = np.full(len(self.left) + 1, -1, dtype=np.int64)
            pair_of_left[pairs["left_index"].to_numpy()] = np.arange(len(pairs))
            pair_pos = pair_of_left[left_pos]
            id_column = "row_id"
            status = np.where(pair_pos >= 0, "matched", np.where(left_pos >= 0, "reference_only", "comparison_only"))
        def columns(catalog, chosen):
            generated = catalog.metadata.get("generated_id_column") if catalog.metadata.get("generated_id") else None
            names = list(catalog.table) if chosen is None else list(chosen)
            return [c for c in names if c != generated and not str(c).startswith("_catapack")]
        lc, rc = columns(self.left, left_columns), columns(self.right, right_columns)
        left = _take_rows(self.left.table[lc], left_pos)
        right = _take_rows(self.right.table[rc], right_pos)
        renamed, used = {}, set(lc) | {id_column} | ({"match_status"} if status is not None else set())
        for column in rc:
            name, number = f"{column}{suffix}", 2
            while name in used:
                name = f"{column}{suffix}_{number}"; number += 1
            renamed[column] = name; used.add(name)
        right = right.rename(columns=renamed)
        extra = [c for c in (self.distance_column, "probability") if c in pairs]
        head = pd.DataFrame({id_column: np.arange(len(left_pos)).astype(str)})
        if status is not None:
            head["match_status"] = status
        frame = pd.concat([head, left, right, _take_rows(pairs[extra], pair_pos)], axis=1)
        units = dict(self.left.metadata.get("units", {}))
        units.update({renamed[c]: unit for c, unit in self.right.metadata.get("units", {}).items() if c in renamed})
        if self.distance_column in frame:
            units[self.distance_column] = self.distance_unit
        metadata = {"units": units, "matching": dict(self.config), "left_source": self.left.source_id,
                    "right_source": self.right.source_id, "comparison_suffix": suffix, "rows": rows}
        sky = self.left.sky if self.left.sky is not None and {self.left.sky.ra, self.left.sky.dec} <= set(lc) else None
        return Catalog.from_dataframe(frame, id_column=id_column, sky=sky, metadata=metadata)

    def write(self, directory, *, overwrite=False, format="csv"):
        """Explicitly write results and provenance. Existing outputs are protected.

        format is csv (comma-separated) or txt (space-aligned plain text, '#' header).
        """
        if format not in ("csv", "txt"):
            raise ValueError("format must be csv or txt.")
        directory = Path(directory)
        files = {f"{name}.{format}": table for name, table in (
            ("candidates", self.candidates), ("matches", self.matches),
            ("unmatched_left", self.unmatched_left), ("unmatched_right", self.unmatched_right))}
        targets = [directory / name for name in (*files, "manifest.json")]
        if not overwrite and any(path.exists() for path in targets):
            raise FileExistsError(f"Result output already exists in {directory}")
        from . import __version__
        manifest = {"schema_version": 1, "catapack_version": __version__, "summary": self.summary(),
                    "left_source": self.left.source_id, "right_source": self.right.source_id,
                    "left_metadata": self.left.metadata, "right_metadata": self.right.metadata,
                    "left_sky": asdict(self.left.sky) if self.left.sky else None, "right_sky": asdict(self.right.sky) if self.right.sky else None,
                    "row_numbering": "zero-based source data records; header lines excluded", "format": format}
        serialized = json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False)
        directory.mkdir(parents=True, exist_ok=True)
        from .io import write_text_table
        for name, table in files.items():
            if format == "txt":
                write_text_table(table, directory / name)
            else:
                table.to_csv(directory / name, index=False)
        (directory / "manifest.json").write_text(serialized, encoding="utf-8")
        return directory


def _blocks(batch_size, working_memory_mb):
    """(rows per query block, working memory in MiB) for an in-memory match."""
    try:
        memory = resolve_working_memory(working_memory_mb)
        if batch_size is None or isinstance(batch_size, int) and not isinstance(batch_size, bool):
            batch_size = rows_per_block(MATCH_BYTES_PER_ROW, working_memory_mb=memory, rows=batch_size)
    except ParameterError as exc:
        raise MatchError(str(exc)) from None
    return batch_size, memory


def crossmatch(
    left: Catalog,
    right: Catalog,
    *,
    radius: u.Quantity,
    policy: Literal["unique", "greedy", "all", "probabilistic"] = "unique",
    batch_size: int | None = None,
    max_candidates: int = 1_000_000,
    invalid: Literal["error", "exclude"] = "error",
    progress: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
    workers: int = 1,
    alpha: float = .01,
    probabilistic: dict | None = None,
    working_memory_mb: float | None = None,
) -> MatchResult:
    """Search great-circle neighbors without an all-by-all distance matrix.

    ``unique`` accepts only isolated one-to-one candidates on both sides.
    ``greedy`` processes increasing separation with source-row tie breaks,
    accepting each row at most once. It is not a global optimum.
    ``all`` accepts all candidates and may return many-to-many relations.
    ``probabilistic`` fits the counterpart model (catapack.probabilistic) with
    ``radius`` as the initial search radius and accepts one-to-one pairs at an
    expected false-match fraction ``alpha`` (left = reference). ``probabilistic``
    passes options such as sigma, comparison_mag, reference_cov/comparison_cov
    (arcsec², east/north) or tails to the model.

    Both catalogs must declare ICRS coordinates. No frame conversion, proper
    motion propagation, photometric cut or astrometric fitting is performed.
    Candidate pairs stay in memory; a pre-allocation budget guards dense searches.
    Batching bounds queries, not the whole catalog or spatial index: ``batch_size``
    rows per query block, by default derived from ``working_memory_mb`` (default:
    catapack.set_working_memory or the automatic value).
    """
    batch_size, working_memory_mb = _blocks(batch_size, working_memory_mb)
    if not isinstance(radius, u.Quantity) or not radius.isscalar:
        raise MatchError("radius must be a scalar angular Quantity, e.g. 0.3 * u.arcsec.")
    try:
        rad = float(radius.to_value(u.rad))
    except u.UnitConversionError as exc:
        raise MatchError("radius must have angular units.") from exc
    if not np.isfinite(rad) or not 0 < rad <= np.pi:
        raise MatchError("radius must be finite, positive and at most 180 degrees.")
    if policy not in ("unique", "greedy", "all", "probabilistic") or invalid not in ("error", "exclude"):
        raise MatchError("Unknown assignment policy or invalid-coordinate policy.")
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in (batch_size, max_candidates)):
        raise MatchError("batch_size and max_candidates must be positive integers.")
    _check_cancel(cancel)
    if isinstance(workers, bool) or not isinstance(workers, int) or workers == 0 or workers < -1:
        raise MatchError("workers must be -1 or a positive integer.")
    if policy == "probabilistic":
        sky = []
        for catalog in (left, right):
            ra, dec = catalog.coordinates_deg()
            ok = np.isfinite(ra) & np.isfinite(dec) & (dec >= -90) & (dec <= 90)
            if invalid == "error" and not ok.all():
                raise MatchError(f"Invalid coordinates in {catalog.source_id}: {int((~ok).sum())} rows.")
            sky.append(np.where(ok[:, None], np.column_stack([np.mod(ra, 360.), dec]), np.nan))
        from .probabilistic import counterparts_sky, sky_rounding
        options = dict(probabilistic or {})
        # Coordinates stored on a grid (e.g. single precision) are detected from the values themselves.
        options.setdefault("rounding", sky_rounding(sky[0])+sky_rounding(sky[1]))
        model = counterparts_sky(sky[0], sky[1], radius_arcsec=float(radius.to_value(u.arcsec)), cancel=cancel,
                                 workers=workers, max_candidates=max_candidates, **options)
        config = {"radius_arcsec": float(model.radius), "requested_radius_arcsec": float(radius.to_value(u.arcsec)),
                  "policy": policy, "invalid": invalid, "frame": "icrs", "epoch_propagated": False,
                  "epoch_note": "Positions compared as supplied; no proper motion or epoch correction.",
                  "left_epoch": left.sky.epoch, "right_epoch": right.sky.epoch}
        return _probabilistic_result(left, right, model, alpha, config, planar=False)
    coordinates, valid = [], []
    for catalog in (left, right):
        ra, dec = catalog.coordinates_deg()
        # RA is periodic: accept e.g. [-180, 180) conventions and exactly 360 deg.
        ra = np.mod(ra, 360.)
        ok = np.isfinite(ra) & np.isfinite(dec) & (dec >= -90) & (dec <= 90)
        if invalid == "error" and not ok.all():
            raise MatchError(f"Invalid coordinates in {catalog.source_id}: {int((~ok).sum())} rows.")
        valid.append(ok)
        coordinates.append(_vectors(ra[ok], dec[ok]))
    lmap, rmap = (np.flatnonzero(ok) for ok in valid)
    lv, rv = coordinates
    tree = cKDTree(rv) if len(rv) else None
    left_parts, right_parts, separations = [], [], []
    total = 0
    chord = 2 * np.sin(rad / 2) + 8 * np.finfo(float).eps
    if progress:
        progress(0, len(lv))
    for start in range(0, len(lv), batch_size):
        _check_cancel(cancel)
        stop = min(start + batch_size, len(lv))
        if tree is not None:
            counts = tree.query_ball_point(lv[start:stop], chord, return_length=True, workers=workers)
            prospective = int(counts.sum())
            if total + prospective > max_candidates:
                raise CandidateLimitError(
                    f"Candidate budget ({max_candidates}) exceeded. Reduce radius, filter catalogs "
                    "or explicitly increase max_candidates; no full pair matrix was allocated.")
            total += prospective
            if prospective:
                groups = tree.query_ball_point(lv[start:stop], chord, return_sorted=True, workers=workers)
                li = np.repeat(np.arange(start, stop), counts)
                ri = np.concatenate([np.asarray(group, dtype=np.int64) for group in groups if len(group)])
                a, b = lv[li], rv[ri]
                sep = np.arctan2(np.linalg.norm(np.cross(a, b), axis=1), np.einsum("ij,ij->i", a, b))
                within = sep <= rad + 8 * np.finfo(float).eps
                left_parts.append(lmap[li[within]])
                right_parts.append(rmap[ri[within]])
                separations.append(sep[within])
        if progress:
            progress(stop, len(lv))
    _check_cancel(cancel)
    li = np.concatenate(left_parts) if left_parts else np.empty(0, dtype=np.int64)
    ri = np.concatenate(right_parts) if right_parts else np.empty(0, dtype=np.int64)
    sep = np.concatenate(separations) if separations else np.empty(0)
    order = np.lexsort((right.source_rows[ri], left.source_rows[li], sep))
    li, ri, sep = li[order], ri[order], sep[order]
    lc, rc = np.bincount(li, minlength=len(left)), np.bincount(ri, minlength=len(right))
    ambiguous = (lc[li] > 1) | (rc[ri] > 1)
    accepted = np.ones(len(li), dtype=bool)
    if policy == "unique":
        accepted = ~ambiguous
    elif policy == "greedy":
        used_l, used_r = np.zeros(len(left), dtype=bool), np.zeros(len(right), dtype=bool)
        for pos, (i, j) in enumerate(zip(li, ri)):
            if pos % 10_000 == 0:
                _check_cancel(cancel)
            accepted[pos] = not (used_l[i] or used_r[j])
            if accepted[pos]:
                used_l[i] = used_r[j] = True
    candidates = pd.DataFrame({
        "left_index": li, "right_index": ri,
        "left_row": left.source_rows[li], "right_row": right.source_rows[ri],
        "left_id": left.table[left.id_column].iloc[li].to_numpy(dtype=str),
        "right_id": right.table[right.id_column].iloc[ri].to_numpy(dtype=str),
        "separation_arcsec": np.rad2deg(sep) * 3600,
        "left_candidate_count": lc[li], "right_candidate_count": rc[ri],
        "ambiguous": ambiguous, "accepted": accepted,
        "reason": np.where(accepted, "accepted", "ambiguous" if policy == "unique" else "assignment_conflict"),
    })

    def unmatched(catalog, indices, good, counts):
        matched = np.zeros(len(catalog), dtype=bool)
        matched[indices] = True
        positions = np.flatnonzero(~matched)
        reason = np.where(~good[positions], "invalid_coordinates",
                          np.where(counts[positions] == 0, "no_candidate",
                                   "ambiguous" if policy == "unique" else "assignment_conflict"))
        return pd.DataFrame({"index": positions, "source_row": catalog.source_rows[positions],
                             "id": catalog.table[catalog.id_column].iloc[positions].to_numpy(dtype=str),
                             "candidate_count": counts[positions], "reason": reason})

    config = {"radius_arcsec": float(radius.to_value(u.arcsec)), "policy": policy,
              "invalid": invalid, "batch_size": batch_size, "working_memory_mb": working_memory_mb,
              "max_candidates": max_candidates, "frame": "icrs", "epoch_propagated": False,
              "epoch_note": "Positions compared as supplied; no proper motion or epoch correction.",
              "left_epoch": left.sky.epoch, "right_epoch": right.sky.epoch}
    return MatchResult(left, right, candidates, unmatched(left, li[accepted], valid[0], lc),
                       unmatched(right, ri[accepted], valid[1], rc), config)


def crossmatch_planar(left,right,*,radius,left_xy=None,right_xy=None,left_columns=("x","y"),
                      right_columns=("x","y"),unit="pixel",policy="unique",batch_size=None,
                      max_candidates=1_000_000,invalid="error",workers=1,progress=None,cancel=None,context=None,
                      alpha=.01,probabilistic=None,working_memory_mb=None):
    """Match positions already expressed in ONE declared common plane.

    radius is numeric in unit. Optional arrays allow registered coordinates while
    results remain bound to original catalogs/row identities. No fit or sky inference.
    Full candidate counts/assignments are global across batches, as in crossmatch.
    policy="probabilistic" accepts pairs at an expected false-match fraction alpha
    (left = reference; see crossmatch); covariances are in unit². Block sizes as in crossmatch.
    """
    batch_size, working_memory_mb = _blocks(batch_size, working_memory_mb)
    if isinstance(radius,(bool,np.bool_)) or not isinstance(radius,(int,float,np.integer,np.floating)) or not np.isfinite(radius) or radius<=0:
        raise MatchError("Planar radius must be a positive finite number in the declared plane unit.")
    if policy not in ("unique","greedy","all","probabilistic") or invalid not in ("error","exclude") or not isinstance(unit,str) or not unit.strip():
        raise MatchError("Declare a plane unit and valid assignment/coordinate policies.")
    if (any(type(v) is not int or v<1 for v in (batch_size,max_candidates)) or type(workers) is not int or workers==0 or workers < -1):
        raise MatchError("Invalid batch size, candidate limit or workers.")
    _check_cancel(cancel)
    coordinates=[];valid=[]
    for cat,xy,columns in ((left,left_xy,left_columns),(right,right_xy,right_columns)):
        points=np.array(cat.table[list(columns)].to_numpy(float,na_value=np.nan) if xy is None else xy,dtype=float,copy=True)
        if points.shape!=(len(cat),2):raise MatchError("Planar coordinates must be an N-by-2 array aligned with each catalog.")
        ok=np.isfinite(points).all(axis=1)
        if invalid=="error" and not ok.all():raise MatchError("Non-finite planar coordinates; use invalid='exclude' to retain flagged unmatched rows.")
        points.flags.writeable=False
        coordinates.append(points);valid.append(ok)
    _check_cancel(cancel)
    if policy=="probabilistic":
        from .probabilistic import coordinate_step,counterparts_planar,rounding_covariance
        options=dict(probabilistic or {})
        if left_xy is None and right_xy is None:
            # Native columns: their grid (if any) is detected directly; registered arrays need the caller's value.
            options.setdefault("rounding",sum(rounding_covariance(*(coordinate_step(p[:,k]) for k in (0,1)))
                                              for p in coordinates))
        model=counterparts_planar(coordinates[0],coordinates[1],radius=float(radius),unit=unit,cancel=cancel,
                                  workers=workers,max_candidates=max_candidates,**options)
        config={"metric":"planar","distance_unit":unit,"radius":float(model.radius),"requested_radius":float(radius),
                "policy":policy,"invalid":invalid,"epoch_propagated":False,"context":dict(context or {}),
                "left_columns":list(left_columns),"right_columns":list(right_columns)}
        return _probabilistic_result(left,right,model,alpha,config,planar=True,coordinates=coordinates)
    lv,rv=[points[good] for points,good in zip(coordinates,valid)]
    lm,rm=[np.flatnonzero(good) for good in valid]
    tree=cKDTree(rv) if len(rv) else None
    lp=[];rp=[];ds=[];total=0
    if progress:progress(0,len(lv))
    for start in range(0,len(lv),batch_size):
        _check_cancel(cancel);stop=min(start+batch_size,len(lv))
        if tree is not None:
            counts=tree.query_ball_point(lv[start:stop],radius,return_length=True,workers=workers)
            prospective=int(counts.sum())
            if total+prospective>max_candidates:raise CandidateLimitError("Planar candidate budget exceeded; reduce the radius or increase max_candidates.")
            total+=prospective
            if prospective:
                groups=tree.query_ball_point(lv[start:stop],radius,return_sorted=True,workers=workers)
                a=np.repeat(np.arange(start,stop),counts)
                b=np.concatenate([np.asarray(g,dtype=np.int64) for g in groups if len(g)])
                distance=np.linalg.norm(lv[a]-rv[b],axis=1)
                keep=distance<=radius
                lp.append(lm[a[keep]]);rp.append(rm[b[keep]]);ds.append(distance[keep])
        if progress:progress(stop,len(lv))
    _check_cancel(cancel)
    li=np.concatenate(lp) if lp else np.empty(0,np.int64)
    ri=np.concatenate(rp) if rp else np.empty(0,np.int64)
    distance=np.concatenate(ds) if ds else np.empty(0,float)
    order=np.lexsort((right.source_rows[ri],left.source_rows[li],distance))
    li,ri,distance=li[order],ri[order],distance[order]
    lc,rc=np.bincount(li,minlength=len(left)),np.bincount(ri,minlength=len(right))
    ambiguous=(lc[li]>1)|(rc[ri]>1);accepted=np.ones(len(li),bool)
    if policy=="unique":accepted=~ambiguous
    elif policy=="greedy":
        used_l,used_r=np.zeros(len(left),bool),np.zeros(len(right),bool)
        for i,(a,b) in enumerate(zip(li,ri)):
            if i%10000==0:_check_cancel(cancel)
            accepted[i]=not(used_l[a] or used_r[b])
            if accepted[i]:used_l[a]=used_r[b]=True
    delta=coordinates[1][ri]-coordinates[0][li]
    candidates=pd.DataFrame({"left_index":li,"right_index":ri,"left_row":left.source_rows[li],"right_row":right.source_rows[ri],
        "left_id":left.table[left.id_column].iloc[li].to_numpy(str),"right_id":right.table[right.id_column].iloc[ri].to_numpy(str),
        "distance":distance,"residual_x":delta[:,0],"residual_y":delta[:,1],
        "left_x":coordinates[0][li,0],"left_y":coordinates[0][li,1],
        "right_x":coordinates[1][ri,0],"right_y":coordinates[1][ri,1],
        "left_candidate_count":lc[li],"right_candidate_count":rc[ri],"ambiguous":ambiguous,"accepted":accepted,
        "reason":np.where(accepted,"accepted","ambiguous" if policy=="unique" else "assignment_conflict")})
    def unmatched(cat,found,good,counts):
        mask=np.zeros(len(cat),bool);mask[found]=True;pos=np.flatnonzero(~mask)
        reason=np.where(~good[pos],"invalid_coordinates",np.where(counts[pos]==0,"no_candidate","ambiguous" if policy=="unique" else "assignment_conflict"))
        return pd.DataFrame({"index":pos,"source_row":cat.source_rows[pos],"id":cat.table[cat.id_column].iloc[pos].to_numpy(str),"candidate_count":counts[pos],"reason":reason})
    config={"metric":"planar","distance_unit":unit,"radius":float(radius),"policy":policy,"invalid":invalid,
            "batch_size":batch_size,"working_memory_mb":working_memory_mb,"max_candidates":max_candidates,"epoch_propagated":False,
            "context":dict(context or {}),"left_columns":list(left_columns),"right_columns":list(right_columns)}
    return MatchResult(left,right,candidates,unmatched(left,li[accepted],valid[0],lc),unmatched(right,ri[accepted],valid[1],rc),
                       config,*coordinates)


def _probabilistic_result(left, right, model, alpha, config, *, planar, coordinates=None):
    """MatchResult from a fitted ProbabilisticMatch, accepted at the false-match fraction alpha."""
    mask, threshold, expected = model.accept(alpha)
    c = model.candidates
    li, ri = c.reference_index.to_numpy(), c.comparison_index.to_numpy()
    distance = c.distance.to_numpy()
    order = np.lexsort((right.source_rows[ri], left.source_rows[li], distance))
    c, mask, li, ri, distance = c.iloc[order].reset_index(drop=True), mask[order], li[order], ri[order], distance[order]
    lc, rc = np.bincount(li, minlength=len(left)), np.bincount(ri, minlength=len(right))
    columns = {"left_index": li, "right_index": ri, "left_row": left.source_rows[li], "right_row": right.source_rows[ri],
               "left_id": left.table[left.id_column].iloc[li].to_numpy(dtype=str),
               "right_id": right.table[right.id_column].iloc[ri].to_numpy(dtype=str)}
    if planar:
        columns.update({"distance": distance, "residual_x": c.dx.to_numpy(), "residual_y": c.dy.to_numpy(),
                        "left_x": coordinates[0][li, 0], "left_y": coordinates[0][li, 1],
                        "right_x": coordinates[1][ri, 0], "right_y": coordinates[1][ri, 1]})
    else:
        columns.update({"separation_arcsec": distance, "offset_east_arcsec": c.dx.to_numpy(),
                        "offset_north_arcsec": c.dy.to_numpy()})
    columns.update({"probability": c.probability_two_sided.to_numpy(), "probability_reference": c.probability.to_numpy(),
                    "log_lr": c.log_lr.to_numpy(), "sigma_used": c.sigma_used.to_numpy(),
                    "normalized_distance": c.normalized_distance.to_numpy(),
                    "left_candidate_count": lc[li], "right_candidate_count": rc[ri],
                    "ambiguous": (lc[li] > 1) | (rc[ri] > 1), "accepted": mask,
                    "reason": np.where(mask, "accepted", np.where(c.assigned.to_numpy(), "below_probability",
                                                                  "assignment_conflict"))})
    candidates = pd.DataFrame(columns)

    def unmatched(catalog, found, counts, side):
        matched = np.zeros(len(catalog), bool); matched[found] = True
        positions = np.flatnonzero(~matched)
        geometry = model._geometry
        valid = geometry.ref_ok if side == "left" else geometry.cmp_ok
        finite = valid if side == "left" else getattr(geometry, "cmp_finite", valid)
        reason = np.where(~finite[positions], "invalid_coordinates",
                          np.where(~valid[positions], "outside_field",
                                   np.where(counts[positions] == 0, "no_candidate", "below_probability")))
        return pd.DataFrame({"index": positions, "source_row": catalog.source_rows[positions],
                             "id": catalog.table[catalog.id_column].iloc[positions].to_numpy(dtype=str),
                             "candidate_count": counts[positions], "reason": reason})
    config = {**config, "alpha": float(alpha), "expected_false_matches": float(expected),
              "probability_threshold": float(threshold), "direction": "left is the reference",
              "probabilistic": model.summary()}
    return MatchResult(left, right, candidates, unmatched(left, li[mask], lc, "left"),
                       unmatched(right, ri[mask], rc, "right"), config,
                       *(coordinates if planar else (None, None)), model=model)
