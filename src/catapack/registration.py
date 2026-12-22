"""Catalog registration shared by GUI, CLI and scientific Python clients."""
from dataclasses import dataclass, field

import numpy as np
from astropy import units as u

from .alignment import AlignmentError, align, reference_plane, transform
from .catalog import Catalog, SkyColumns
from .matching import crossmatch
from .parameters import DEFAULTS


@dataclass
class RegistrationResult:
    """Catalog-level registration with its fitted AlignmentResult and output catalog.

    ``catalog`` preserves original measurements and adds registered coordinates;
    moving/reference column tuples record the input geometry. ``summary()``
    delegates to the fitted-pair report, not an independent WCS validation.
    """
    alignment: object
    catalog: Catalog
    moving_columns: tuple
    reference_columns: tuple
    advice: object = field(default=None)

    def summary(self):
        """Return the AlignmentResult fitted-pair summary; this is not held-out WCS validation."""
        return self.alignment.summary()


def add_aligned_sky(catalog, plane, reference_sky, epoch=None):
    """Add ra_aligned/dec_aligned to a transformed catalog, from its TAN plane or from RA/Dec used as a plane."""
    if {"ra_aligned", "dec_aligned"} & set(catalog.table):
        raise AlignmentError("Aligned sky output columns already exist. Rename them or reload the original catalog.")
    xy = catalog.table[["x_aligned", "y_aligned"]].to_numpy(float, na_value=np.nan)
    if plane:
        sky = plane.unproject(xy)
        catalog.metadata["tangent_plane"] = {"ra_deg": plane.ra_deg, "dec_deg": plane.dec_deg}
    else:
        sky = np.column_stack(((xy[:, 0]*u.Unit(reference_sky.ra_unit)).to_value(u.deg) % 360,
                               (xy[:, 1]*u.Unit(reference_sky.dec_unit)).to_value(u.deg)))
        catalog.metadata["units"].update(x_aligned=reference_sky.ra_unit, y_aligned=reference_sky.dec_unit)
    catalog.table["ra_aligned"], catalog.table["dec_aligned"] = sky.T
    catalog.sky = SkyColumns("ra_aligned", "dec_aligned", "icrs", epoch=epoch)
    catalog.metadata["aligned_sky"] = True


def register_catalogs(moving, reference, *, moving_columns=("x", "y"),
                      reference_columns=("x", "y"), reference_sky=False,
                      sky_seed_radius=None, moving_priority=None, reference_priority=None,
                      auto_align=False, max_degree=DEFAULTS["align.max_degree"], **options):
    """Register moving into reference; sky roles must be explicitly declared.

    reference_sky=True projects reference into TAN arcsec. Sky seed matching is
    opt-in via an angular radius; no hidden use of moving sky coordinates occurs.
    auto_align=True runs the two-pass tuning.auto_align instead of align():
    options["tolerance"] is then the initial search radius, degree/rejection/
    sample settings are chosen from the data (up to max_degree), and the
    returned RegistrationResult carries the AlignmentAdvice in ``advice``.
    Moving RA/Dec registered into a TAN reference are projected on the same plane
    before the fit. Rows without a position are left out of the fit and keep their place.
    """
    moving_columns, reference_columns = tuple(moving_columns), tuple(reference_columns)
    plane = None
    reference_is_sky = reference.sky is not None and reference_columns == (reference.sky.ra, reference.sky.dec)
    if reference_sky:
        if reference.sky is None:
            raise AlignmentError("Declare reference SkyColumns before TAN registration.")
        rxy, plane = reference_plane(reference)
    else:
        rxy = reference.table[list(reference_columns)].to_numpy(float, na_value=np.nan)
    moving_xy = mxy = moving.table[list(moving_columns)].to_numpy(float, na_value=np.nan)
    on_plane = plane is not None and moving.sky is not None and moving_columns == (moving.sky.ra, moving.sky.dec)
    if on_plane:
        mxy = plane.project_visible(*moving.coordinates_deg())
    rows = [np.flatnonzero(np.isfinite(xy).all(axis=1)) for xy in (mxy, rxy)]
    for label, found in zip(("catalog to align", "reference"), rows):
        if not len(found):
            raise AlignmentError(f"No row of the {label} has a position.")
    whole = len(rows[0]) == len(mxy) and len(rows[1]) == len(rxy)
    if sky_seed_radius is not None:
        if moving.sky is None or reference.sky is None or moving_columns != (moving.sky.ra, moving.sky.dec):
            raise AlignmentError("Sky seeds require declared sky inputs on both sides.")
        for cat, columns in ((moving, moving_columns), (reference, reference_columns)):
            if on_plane or (cat is reference and plane):
                continue
            period = (360*u.deg).to_value(u.Unit(cat.sky.ra_unit))
            # Always test the declared RA column; reference X/Y may be detector pixels.
            if np.ptp(cat.table[cat.sky.ra].dropna().to_numpy(float)) > period/2:
                label = "reference" if cat is reference else "sky input"
                raise AlignmentError(f"The {label} crosses the RA wrap. Align on the tangent plane of the reference: "
                                     "align.tangent_plane = true, or TAN fit inputs in Fields & pairs.")
        seeds = crossmatch(reference, moving, radius=sky_seed_radius, policy="unique", invalid="exclude",
                           cancel=options.get("cancel")).matches
        if len(seeds) < 6:
            raise AlignmentError("Fewer than six unique sky seed pairs. Review the Matching radius, sky-column roles and epochs, or use native X/Y inputs for triangle initialization.")
        options["initial_pairs"] = seeds[["right_index", "left_index"]].to_numpy(dtype=np.int64)
        moving_priority = reference_priority = None
    if not whole:
        mxy, rxy = mxy[rows[0]], rxy[rows[1]]
        moving_priority, reference_priority = (None if values is None else np.asarray(values)[found] for values, found in
                                               zip((moving_priority, reference_priority), rows))
        if options.get("initial_pairs") is not None:
            pairs = np.asarray(options["initial_pairs"])
            if not all(np.isin(pairs[:, i], rows[i]).all() for i in (0, 1)):
                raise AlignmentError("Some of the initial pairs have no position.")
            options["initial_pairs"] = np.column_stack([np.searchsorted(rows[i], pairs[:, i]) for i in (0, 1)])
    options.setdefault("unit", "arcsec" if plane else (
        reference.sky.ra_unit if reference_is_sky and reference.sky.ra_unit == reference.sky.dec_unit else
        "native" if reference_is_sky else "pixel"))
    advice = None
    if auto_align:
        from .tuning import auto_align as run_auto
        reference_rounding = moving_rounding = None
        if plane:
            from .probabilistic import sky_rounding
            reference_rounding = sky_rounding(np.column_stack(reference.coordinates_deg()))
            if on_plane:
                moving_rounding = sky_rounding(np.column_stack(moving.coordinates_deg()))
        result, advice = run_auto(mxy, rxy, tolerance=options["tolerance"], unit=options["unit"],
                                  reference_rounding=reference_rounding, moving_rounding=moving_rounding,
                                  moving_priority=moving_priority, reference_priority=reference_priority,
                                  initial_pairs=options.get("initial_pairs"), max_degree=max_degree,
                                  min_matches=options.get("min_matches", 6), random_state=options.get("random_state", 0),
                                  workers=options.get("workers", 1), cancel=options.get("cancel"))
    else:
        result = align(mxy, rxy, moving_priority=moving_priority, reference_priority=reference_priority, **options)
    result.model.reference_plane = plane
    if on_plane:
        result.model.moving_plane = plane
        result.model.moving_units = str(moving.sky.ra_unit), str(moving.sky.dec_unit)
    if not whole:
        for i, column in enumerate(("moving_index", "reference_index")):
            result.pairs[column] = rows[i][result.pairs[column].to_numpy()]
    result.moving_xy = moving_xy
    if sky_seed_radius is not None and not auto_align:
        result.initialization = f"sky matches ({len(seeds):,} seeds, {sky_seed_radius.to_value(u.arcsec):g} arcsec)"
    catalog = transform(moving, result.model, columns=moving_columns)
    if plane or reference_is_sky:
        add_aligned_sky(catalog, plane, reference.sky, moving.sky.epoch if moving.sky else None)
    return RegistrationResult(result, catalog, moving_columns, reference_columns, advice)
