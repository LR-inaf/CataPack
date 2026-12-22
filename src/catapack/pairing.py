"""Align and match one comparison with the reference, from their column roles.

The desktop interface, the multi-catalog Project and the command line all go
through these functions, so a pair gives the same result in every one of them.
Catalogs carry their roles in ``metadata["gui_column_roles"]`` (ColumnRoles).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from astropy import units as u

from .alignment import AlignmentError, TangentPlane, reference_plane, transform
from .gui_roles import ColumnRoles
from .manual import ControlPairs, align_from_pairs
from .matching import crossmatch, crossmatch_planar
from .parameters import DEFAULTS
from .registration import add_aligned_sky, register_catalogs

_PAIR_COLUMNS = ("reference_row", "comparison_row", "reference_id", "comparison_id",
                 "reference_x", "reference_y", "comparison_x", "comparison_y")


def spatial_columns(catalog):
    """Spatial fit columns and sampling-priority column declared by a catalog's roles."""
    roles = ColumnRoles.from_catalog(catalog)
    if roles.spatial == "Sky" and catalog.sky is not None:
        columns = (catalog.sky.ra, catalog.sky.dec)
    else:
        columns = (roles.x, roles.y)
    return columns, roles.sampling, roles


def _is_sky(catalog, columns):
    return catalog.sky is not None and tuple(columns) == (catalog.sky.ra, catalog.sky.dec)


def plane_unit(reference, columns, use_tan):
    """Unit of the plane in which these reference columns are aligned."""
    if use_tan:
        return "arcsec"
    if _is_sky(reference, columns):
        return reference.sky.ra_unit if reference.sky.ra_unit == reference.sky.dec_unit else "native"
    return ColumnRoles.from_catalog(reference).unit


@dataclass(frozen=True)
class AlignmentSettings:
    """Reference side and options shared by every comparison aligned to it.

    options are keyword arguments of alignment.align (tolerance, degree, unit ...).
    seed_radius (arcsec) finds the starting pairs when both catalogs have sky
    positions. reference_priority names the ranking column of the reference
    (default: its roles; "" for none).
    """
    reference_columns: tuple
    use_tan: bool
    options: dict = field(default_factory=dict)
    seed_radius: float | None = None
    auto: bool = False
    max_degree: int = DEFAULTS["align.max_degree"]
    reference_priority: str | None = None


@dataclass
class PairAlignment:
    """Fit, registered comparison catalog and reference positions in the fitted plane."""
    result: object
    catalog: object
    reference_xy: object


def align_pair(moving, reference, settings, *, columns=None, priority=None):
    """Register one comparison into the reference; columns and priority default to its roles.

    With settings.auto the two-pass Auto-align runs: the initial (or fit) tolerance is
    the initial radius and the chosen settings are in result.diagnostics["auto_align"].
    """
    role_columns, role_priority, roles = spatial_columns(moving)
    columns = tuple(columns or role_columns)
    priority = role_priority if priority is None else priority
    if not all(columns):
        raise ValueError("no spatial reference assigned in Column roles")
    reference_columns, use_tan = tuple(settings.reference_columns), settings.use_tan
    sky_seeded = _is_sky(moving, columns) and (use_tan or _is_sky(reference, reference_columns))
    if sky_seeded and settings.seed_radius is None:
        raise ValueError("Check the Matching radius used for sky seeds.")
    options = settings.options
    if settings.auto:
        # Auto-align starts from a generous radius: the explicit initial tolerance, else the plane
        # tolerance, but never below the radius that found the sky seeds (both in arcsec on TAN).
        initial = options.get("initial_tolerance", options["tolerance"])
        if sky_seeded and use_tan and "initial_tolerance" not in options:
            initial = max(initial, settings.seed_radius)
        options = dict(options, tolerance=initial)
    reference_roles = ColumnRoles.from_catalog(reference)
    reference_priority = (reference_roles.sampling if settings.reference_priority is None
                          else settings.reference_priority)
    registered = register_catalogs(
        moving, reference, moving_columns=columns, reference_columns=reference_columns, reference_sky=use_tan,
        sky_seed_radius=settings.seed_radius*u.arcsec if sky_seeded else None,
        moving_priority=None if sky_seeded else roles.priority_values(moving, priority),
        reference_priority=None if sky_seeded else reference_roles.priority_values(reference, reference_priority),
        **options, auto_align=settings.auto, max_degree=settings.max_degree)
    result, catalog = registered.alignment, registered.catalog
    reference_xy = (reference_plane(reference)[0] if use_tan
                    else reference.table[list(reference_columns)].to_numpy(float, na_value=np.nan))
    if result.model.degree > 1:
        # Rows outside the fitted pairs' hull: polynomial terms are extrapolated there.
        points = moving.table[list(columns)].to_numpy(float, na_value=np.nan)
        catalog.metadata["alignment_extrapolated_rows"] = int(result.model.outside_domain(points).sum())
    catalog.metadata["alignment_initialization"] = result.initialization
    return PairAlignment(result, catalog, reference_xy)


def align_controls(moving, reference, controls, *, use_tan, degree=1, refine=False, tolerance=None, cancel=None):
    """Register one comparison from control pairs chosen by hand, in the positions of its roles.

    RA/Dec are always fitted on a tangent plane: that of the reference, or their own when
    the reference has X/Y. controls are ControlPairs of row indices. With refine, the other stars within
    tolerance are added to the fit; the control pairs are always kept.
    """
    columns, _, roles = spatial_columns(moving)
    reference_columns, _, _ = spatial_columns(reference)
    if not all(columns) or not all(reference_columns):
        raise ValueError("no spatial reference assigned in Column roles")
    unit, plane = plane_unit(reference, reference_columns, use_tan), None
    if use_tan:
        reference_xy, plane = reference_plane(reference)
    else:
        reference_xy = reference.table[list(reference_columns)].to_numpy(float, na_value=np.nan)
    moving_xy = fitted = moving.table[list(columns)].to_numpy(float, na_value=np.nan)
    moving_plane = None
    if _is_sky(moving, columns):
        moving_plane = plane if plane is not None else reference_plane(moving)[1]
        fitted = moving_plane.project_visible(*moving.coordinates_deg())
    rows = [np.flatnonzero(np.isfinite(xy).all(axis=1)) for xy in (reference_xy, fitted)]
    places = [{row: i for i, row in enumerate(found.tolist())} for found in rows]
    try:
        chosen = [(places[0][a], places[1][b]) for a, b in controls.pairs]
    except KeyError as exc:
        raise AlignmentError("A selected control pair has invalid coordinates.") from exc
    result = align_from_pairs(fitted[rows[1]], reference_xy[rows[0]], chosen, degree=degree, refine=refine,
                              tolerance=tolerance, unit=unit, cancel=cancel)
    for column, found in zip(("reference_index", "moving_index"), rows):
        result.pairs[column] = found[result.pairs[column].to_numpy()]
    result.moving_xy = moving_xy
    result.model.reference_plane = plane
    if moving_plane is not None:
        result.model.moving_plane = moving_plane
        result.model.moving_units = str(moving.sky.ra_unit), str(moving.sky.dec_unit)
    catalog = transform(moving, result.model, columns=columns)
    if plane is not None or _is_sky(reference, reference_columns):
        add_aligned_sky(catalog, plane, reference.sky, moving.sky.epoch if moving.sky else None)

    def view(names, unit, tangent):
        return {"mode": "TAN" if tangent else "Columns", "columns": None if tangent else list(names),
                "unit": "arcsec" if tangent else unit,
                "plane": {"ra_deg": tangent.ra_deg, "dec_deg": tangent.dec_deg} if tangent else None}
    catalog.metadata["manual_alignment"] = {
        "views": {"left": view(reference_columns, unit, plane), "right": view(columns, roles.unit, moving_plane)},
        "degree": degree, "refine": refine, "tolerance": tolerance, "control_pairs": controls.to_dict(reference, moving)}
    catalog.metadata["alignment_initialization"] = result.initialization
    return PairAlignment(result, catalog, reference_xy)


def _positions(catalog):
    return catalog.table[list(spatial_columns(catalog)[0])].to_numpy(float, na_value=np.nan)


def write_pairs(path, pairs, reference, catalogs):
    """Write the control pairs of several comparisons, {alias: ControlPairs}, in one CSV file.

    Each star is named by its row in the file, ID and position, so that the file is
    still valid when the folder is moved, and a changed catalog is noticed.
    """
    reference_xy, frames = _positions(reference), []
    for alias, controls in pairs.items():
        moving = catalogs[alias]
        a, b = np.asarray(controls.pairs, dtype=np.int64).reshape(-1, 2).T
        moving_xy = _positions(moving)
        values = (reference.source_rows[a], moving.source_rows[b],
                  reference.table[reference.id_column].iloc[a].astype(str).to_numpy(),
                  moving.table[moving.id_column].iloc[b].astype(str).to_numpy(), *reference_xy[a].T, *moving_xy[b].T)
        frames.append(pd.DataFrame({"catalog": alias, **dict(zip(_PAIR_COLUMNS, values))}))
    pd.concat(frames).to_csv(path, index=False, lineterminator="\n")


def saved_pairs(path, alias):
    """Rows of one comparison in a file of control pairs, as a table; AlignmentError when there are none."""
    try:
        table = pd.read_csv(path, dtype={"catalog": str, "reference_id": str, "comparison_id": str},
                            keep_default_na=False, na_values={c: [""] for c in _PAIR_COLUMNS[4:]})
    except (ValueError, UnicodeDecodeError) as exc:
        raise AlignmentError(f"{path} is not a file of control pairs: {exc}") from exc
    if missing := {"catalog", *_PAIR_COLUMNS}-set(table):
        raise AlignmentError(f"{path} is not a file of control pairs: no column {', '.join(sorted(missing))}.")
    found = table[table["catalog"] == alias]
    if not len(found):
        raise AlignmentError(f"{path} has no control pairs of {alias!r}.")
    return found


def read_pairs(path, alias, reference, moving):
    """ControlPairs of one comparison, after checking the row, ID and position of every star."""
    table, indices = saved_pairs(path, alias), []
    for side, catalog, name in (("reference", reference, "the reference"), ("comparison", moving, alias)):
        places, xy = {int(row): i for i, row in enumerate(catalog.source_rows)}, _positions(catalog)
        ids, found = catalog.table[catalog.id_column], []
        for row, identifier, x, y in table[[f"{side}_{c}" for c in ("row", "id", "x", "y")]].itertuples(index=False):
            i = places.get(int(row))
            problem = ("is missing" if i is None else "has another ID" if str(ids.iloc[i]) != identifier else
                       None if np.allclose(xy[i], (x, y), rtol=1e-12, atol=1e-9, equal_nan=True) else
                       "has another position")
            if problem:
                raise AlignmentError(f"The control pairs of {alias} do not fit its files: in {name}, row {row} {problem}. "
                                     "Choose the pairs again.")
            found.append(i)
        indices.append(found)
    controls = ControlPairs()
    for a, b in zip(*indices):
        controls.add(a, b)
    return controls


def match_pair(reference, moving, *, coordinates, radius, unit, policy, alpha=None, aligned=None,
               left_columns=None, right_columns=None, probabilistic=None, **options):
    """Match one comparison to the reference (left) in the chosen coordinates.

    coordinates is sky (RA/Dec of both, radius in arcsec), aligned (the plane of
    ``aligned``) or native (x/y columns already in one plane). With the
    probabilistic policy the model inputs (``probabilistic``) default to those of the roles.
    """
    if policy == "probabilistic":
        options.update(alpha=DEFAULTS["match.false_matches"]/100 if alpha is None else alpha,
                       probabilistic=probabilistic if probabilistic is not None else probabilistic_options(
                           moving, reference=reference, coordinates=coordinates, aligned=aligned))
    if coordinates == "sky":
        if reference.sky is None or moving.sky is None:
            raise ValueError("needs RA/Dec on both catalogs, or an alignment")
        return crossmatch(reference, moving, radius=radius*u.arcsec, policy=policy, invalid="exclude", **options)
    if coordinates == "aligned":
        if aligned is None or aligned.catalog is None or aligned.reference_xy is None:
            raise ValueError("not aligned yet")
        return crossmatch_planar(
            reference, moving, radius=radius, unit=unit, policy=policy, invalid="exclude",
            left_xy=aligned.reference_xy,
            right_xy=aligned.catalog.table[["x_aligned", "y_aligned"]].to_numpy(float, na_value=np.nan),
            left_columns=left_columns or spatial_columns(reference)[0],
            right_columns=right_columns or spatial_columns(moving)[0],
            context={"frame": "aligned", "model": aligned.result.model.to_dict(),
                     "manual_alignment": aligned.catalog.metadata.get("manual_alignment")}, **options)
    if coordinates != "native":
        raise ValueError(f"Unknown matching coordinates: {coordinates}")
    a, b = ColumnRoles.from_catalog(reference), ColumnRoles.from_catalog(moving)
    if not a.x or not a.y or not b.x or not b.y:
        raise ValueError("native X/Y not assigned")
    if a.unit != b.unit:
        raise ValueError("native-plane units differ; register first")
    return crossmatch_planar(reference, moving, radius=radius, unit=a.unit, policy=policy, invalid="exclude",
                             left_columns=(a.x, a.y), right_columns=(b.x, b.y), context={"frame": "native"},
                             **options)


def probabilistic_options(comparison, *, reference=None, coordinates="sky", aligned=None):
    """Model inputs from the roles: magnitudes, declared positional errors and, once aligned, a starting σ."""
    alignment = aligned.result if aligned is not None and coordinates == "aligned" else None
    options = {}
    if reference is not None:
        options.update(declared_position_errors(reference, comparison, coordinates=coordinates, aligned=aligned))
        if alignment is not None:
            options["rounding"] = aligned_rounding(reference, alignment)
    roles = ColumnRoles.from_catalog(comparison)
    if roles.magnitude and roles.magnitude in comparison.table:
        magnitude = pd.to_numeric(comparison.table[roles.magnitude], errors="coerce").to_numpy(float)
        if np.isfinite(magnitude).sum() >= 50:
            options["comparison_mag"] = magnitude
    if alignment is not None and len(alignment.pairs) >= 6:
        residual = alignment.pairs[["residual_x", "residual_y"]].to_numpy(float)
        sigma = 1.4826*np.median(np.abs(residual-np.median(residual, axis=0)), axis=0)
        if np.isfinite(sigma).all() and sigma.max() > 0:
            options["sigma"] = float(sigma.max())
    return options


def aligned_rounding(reference, alignment):
    """Rounding covariance of coordinates stored on a grid (e.g. float32), in the aligned plane.

    Sky and native-plane matching detect it themselves; registered arrays cannot, so the
    reference grid (TAN arcsec or native units) and the comparison grid carried through
    the alignment model are added here."""
    from .probabilistic import coordinate_step, rounding_covariance, sky_rounding
    model = alignment.model
    if model.reference_plane is not None and reference.sky is not None:
        total = sky_rounding(np.column_stack(reference.coordinates_deg()))
    else:
        roles = ColumnRoles.from_catalog(reference)
        columns = [c for c in (roles.x, roles.y) if c and c in reference.table]
        total = (rounding_covariance(*(coordinate_step(reference.table[c].to_numpy(float, na_value=np.nan))
                                       for c in columns))
                 if len(columns) == 2 else np.zeros(3))
    if alignment.moving_xy is not None:
        xy = alignment.moving_xy
        if model.moving_plane is not None:  # the steps of RA/Dec, in arcsec on the plane
            degrees = np.column_stack([(xy[:, i]*u.Unit(unit)).to_value(u.deg) for i, unit in enumerate(model.moving_units)])
            return total+sky_rounding(degrees)
        total = total+rounding_covariance(coordinate_step(xy[:, 0]), coordinate_step(xy[:, 1]), model.apply, xy)
    return total


def declared_position_errors(reference, comparison, *, coordinates, aligned=None):
    """reference_cov / comparison_cov in the matching plane from the positional-uncertainty roles."""
    from .probabilistic import propagate_covariance
    ref_roles, cmp_roles = ColumnRoles.from_catalog(reference), ColumnRoles.from_catalog(comparison)
    if not ref_roles.pos_err_form and not cmp_roles.pos_err_form:
        return {}

    def declination(catalog):
        return catalog.coordinates_deg()[1] if catalog.sky is not None else None
    if coordinates == "sky":
        return {"reference_cov": ref_roles.position_errors(reference, "arcsec", dec_deg=declination(reference)),
                "comparison_cov": cmp_roles.position_errors(comparison, "arcsec", dec_deg=declination(comparison))}
    if coordinates == "native":
        return {"reference_cov": ref_roles.position_errors(reference, ref_roles.unit),
                "comparison_cov": cmp_roles.position_errors(comparison, ref_roles.unit)}
    if aligned is None or aligned.result is None:
        raise ValueError("Run automatic or manual alignment first.")
    alignment, transformed = aligned.result, aligned.catalog
    model = alignment.model
    if model.reference_plane is None and model.unit != ref_roles.unit:
        raise ValueError("Positional uncertainties need a TAN or native X/Y reference plane, not raw RA/Dec degrees.")
    result = {"reference_cov": ref_roles.position_errors(reference, model.unit, dec_deg=declination(reference))}
    if cmp_roles.pos_err_form:
        view = ((transformed.metadata.get("manual_alignment") or {}).get("views", {}).get("right")
                if transformed is not None else None)
        if cmp_roles.spatial == "Sky" and comparison.sky is not None:
            # Errors are east/north on the sky: go through sky → model input → reference plane,
            # where the model input is a TAN view (manual) or the raw RA/Dec columns in their units.
            ra, dec = comparison.coordinates_deg()
            cov = cmp_roles.position_errors(comparison, "arcsec", dec_deg=dec)
            if model.moving_plane is not None:
                xy = comparison.table[[comparison.sky.ra, comparison.sky.dec]].to_numpy(float, na_value=np.nan)
                result["comparison_cov"] = propagate_covariance(cov, model.apply_fitted, model.fitted_input(xy))
                return result
            scale = np.column_stack([1/(3600*np.cos(np.deg2rad(dec))), np.full(len(dec), 1/3600)])
            cov = np.column_stack([cov[:, 0]*scale[:, 0]**2, cov[:, 1]*scale[:, 1]**2,
                                   cov[:, 2]*scale[:, 0]*scale[:, 1]])
            if view and view.get("mode") == "TAN" and view.get("plane"):
                plane = TangentPlane(view["plane"]["ra_deg"], view["plane"]["dec_deg"])

                def to_input(p):
                    return plane.project(p[:, 0], p[:, 1])
            else:
                to_ra = (1*u.deg).to_value(u.Unit(comparison.sky.ra_unit))
                to_dec = (1*u.deg).to_value(u.Unit(comparison.sky.dec_unit))

                def to_input(p):
                    return np.column_stack([p[:, 0]*to_ra, p[:, 1]*to_dec])
            result["comparison_cov"] = propagate_covariance(cov, lambda p: model.apply(to_input(p)),
                                                            np.column_stack([ra, dec]))
        else:
            xy = alignment.moving_xy
            if xy is None:
                columns, _, _ = spatial_columns(comparison)
                xy = comparison.table[list(columns)].to_numpy(float, na_value=np.nan)
            cov = cmp_roles.position_errors(comparison, cmp_roles.unit)
            result["comparison_cov"] = propagate_covariance(cov, model.apply, xy)
    return result
