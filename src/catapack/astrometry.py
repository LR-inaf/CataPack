"""Catalog WCS: solve it from matched stars, or refine an existing one when the data ask for it."""
from dataclasses import dataclass
from pathlib import Path
import json
import shutil
import tempfile
import warnings
import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import fit_wcs_from_points, wcs_to_celestial_frame
from scipy.spatial import Delaunay, QhullError, ConvexHull
from scipy.stats import f as f_distribution
from scipy.stats import kstest
from .alignment import AlignmentError, _design
from .catalog import Catalog, SkyColumns
from .matching import crossmatch
from .parameters import default
from .registration import register_catalogs


def _holdout(xy, fraction, seed):
    """Spatial strata, reproducible sampling across the field."""
    normalized = (xy-xy.min(axis=0))/np.maximum(np.ptp(xy, axis=0), 1e-20)
    cells = np.minimum((normalized*4).astype(int), 3)
    rng = np.random.default_rng(seed)
    groups = [rng.permutation(np.flatnonzero((cells == c).all(axis=1))).tolist()
              for c in np.unique(cells, axis=0)]
    rng.shuffle(groups)
    chosen = []
    while len(chosen) < int(np.ceil(len(xy)*fraction)):
        for group in groups:
            if group:
                chosen.append(group.pop())
            if len(chosen) >= int(np.ceil(len(xy)*fraction)):
                break
    mask = np.zeros(len(xy), bool)
    mask[chosen] = True
    return mask


def _fit(xy, sky, origin, sip_degree):
    scale=np.std(xy,axis=0)
    if (scale <= np.finfo(float).eps).any(): raise AlignmentError("Degenerate WCS pixel extent.")
    design=_design((xy-xy.mean(axis=0))/scale,sip_degree or 1)
    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise AlignmentError("Rank-deficient WCS calibration geometry.")
    # The fitter evaluates wcs_pix2world(..., 0), despite the 1-based wording
    # in its docstring. Normalize to its actual zero-based evaluation frame.
    return fit_wcs_from_points((xy[:, 0]-origin, xy[:, 1]-origin), sky,
                              projection="TAN", sip_degree=sip_degree)


def _separation(wcs, xy, sky, origin):
    ra, dec = wcs.all_pix2world(xy[:, 0], xy[:, 1], origin)
    return SkyCoord(ra*u.deg, dec*u.deg).separation(sky).to_value(u.arcsec)


@dataclass
class AstrometricSolution:
    """Standard Astropy WCS plus calibration pairs, validation and provenance.

    ``pixel_origin`` must match the original detector convention. ``coordinates``
    returns (RA/Dec degrees, validity mask, extrapolation mask); ``transform`` adds
    flagged sky columns while preserving row identity. ``write``/``load`` preserve
    the standalone WCS, pairs and report as a protected directory bundle.
    """
    wcs: WCS
    pairs: pd.DataFrame
    validation: dict
    provenance: dict
    calibration_xy: np.ndarray
    pixel_origin: int
    moving_columns: tuple = ("x", "y")

    def coordinates(self, xy):
        """Return (sky_degrees, valid, extrapolated) arrays for N-by-2 detector positions.
        
        Uses the recorded pixel_origin. Invalid predictions are NaN; extrapolated flags positions outside the calibration convex hull, not a quantified error bound."""
        xy = np.asarray(xy, float)
        if xy.ndim != 2 or xy.shape[1] != 2:
            raise AlignmentError("Pixel coordinates must have shape (N, 2).")
        result = np.full_like(xy, np.nan)
        finite = np.isfinite(xy).all(axis=1)
        if finite.any():
            result[finite] = np.column_stack(self.wcs.all_pix2world(xy[finite, 0], xy[finite, 1], self.pixel_origin))
        valid = finite & np.isfinite(result).all(axis=1) & (np.abs(result[:, 1]) <= 90)
        outside = np.ones(len(xy), bool)
        try:
            outside[finite] = Delaunay(self.calibration_xy).find_simplex(xy[finite]) < 0
        except QhullError:
            pass
        result[~valid] = np.nan
        return result, valid, outside

    def transform(self, catalog):
        """Return a new Catalog with ra_wcs, dec_wcs, wcs_valid and wcs_extrapolated.
        
        Original columns/row identities are preserved. Existing output names raise AlignmentError."""
        names = ("ra_wcs", "dec_wcs", "wcs_valid", "wcs_extrapolated")
        if set(names) & set(catalog.table):
            raise AlignmentError("WCS output columns already exist.")
        xy = catalog.table[list(self.moving_columns)].to_numpy(float, na_value=np.nan)
        sky, valid, outside = self.coordinates(xy)
        frame = catalog.table.copy()
        frame[names[0]], frame[names[1]], frame[names[2]], frame[names[3]] = *sky.T, valid, outside
        return Catalog(frame, catalog.id_column,
                       SkyColumns(names[0], names[1], "icrs", epoch=catalog.sky.epoch if catalog.sky else None),
                       catalog.source_id, catalog.source_rows,
                       {**catalog.metadata, "astrometry": self.provenance, "wcs_validation": self.validation})

    def iter_batches(self, source, *, batch_size=50_000):
        """Yield calibrated Catalog blocks from a file source, defaulting to 50,000 rows per block."""
        for batch in source.iter_batches(batch_size=batch_size):
            yield self.transform(batch)

    def write(self, directory):
        """Publish a new solution directory; never overwrite inputs or existing results."""
        directory = Path(directory)
        if directory.exists():
            raise FileExistsError(directory)
        directory.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".wcs-", dir=directory.parent))
        try:
            fits.PrimaryHDU(header=self.wcs.to_header(relax=True)).writeto(stage/"wcs.fits")
            self.pairs.to_csv(stage/"pairs.csv", index=False)
            report = {"schema_version": 1, "pixel_origin": self.pixel_origin,
                      "moving_columns": list(self.moving_columns), "validation": self.validation,
                      "provenance": self.provenance, "calibration_xy": self.calibration_xy.tolist()}
            (stage/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
            stage.rename(directory)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        return directory

    @classmethod
    def load(cls, directory):
        """Restore the WCS, paired identities, pixel convention and reports from a solution directory."""
        directory = Path(directory)
        raw = json.loads((directory/"report.json").read_text(encoding="utf-8"))
        if raw["schema_version"] != 1 or raw["pixel_origin"] not in (0, 1):
            raise AlignmentError("Unsupported astrometry report.")
        return cls(WCS(fits.getheader(directory/"wcs.fits")), pd.read_csv(directory/"pairs.csv", dtype={
                   "moving_id": "string", "reference_id": "string"}), raw["validation"], raw["provenance"],
                   np.asarray(raw["calibration_xy"], float), raw["pixel_origin"], tuple(raw["moving_columns"]))


def solve_wcs(moving, reference, *, pixel_origin, moving_columns=("x", "y"),
              sip_degree=None, initial_pairs=None, validation_threshold=None,
              random_state=0, refit_all=True, **registration_options):
    """Fit TAN[/SIP] to matched detector/reference positions, never moving sky.

    initial_pairs are (moving_index, reference_index). Automatic discovery reads
    only moving_columns from moving, irrespective of any existing sky mapping.
    Validation is conditional on discovered correspondences, not a blind-solve proof.
    """
    if isinstance(pixel_origin, (bool,np.bool_)) or not isinstance(pixel_origin,(int,np.integer)) or pixel_origin not in (0, 1):
        raise AlignmentError("Declare pixel_origin=0 or 1 explicitly.")
    if sip_degree is not None and (isinstance(sip_degree, bool) or not isinstance(sip_degree, int) or not 2 <= sip_degree <= 5):
        raise AlignmentError("SIP degree must be None or an integer from 2 to 5.")
    if reference.sky is None:
        raise AlignmentError("Reference must declare ICRS sky coordinates.")
    if validation_threshold is not None and (not np.isfinite(validation_threshold) or validation_threshold <= 0):
        raise AlignmentError("Validation threshold must be positive arcseconds.")
    if initial_pairs is None:
        options = dict(registration_options)
        options.setdefault("strategy", default("wcs.strategy"))
        options.setdefault("max_stars", default("wcs.max_stars"))
        registration = register_catalogs(moving, reference, moving_columns=moving_columns,
              reference_columns=(reference.sky.ra, reference.sky.dec), reference_sky=True, **options)
        pairs = registration.alignment.pairs[["moving_index", "reference_index"]].copy()
        discovery = registration.summary()
    else:
        raw = np.asarray(initial_pairs)
        if (raw.ndim != 2 or raw.shape[1] != 2 or raw.dtype.kind not in "iu" or len(raw) < 6 or
            (raw < 0).any() or (raw[:, 0] >= len(moving)).any() or (raw[:, 1] >= len(reference)).any() or
            len(np.unique(raw[:, 0])) != len(raw) or len(np.unique(raw[:, 1])) != len(raw)):
            raise AlignmentError("WCS pairs must be unique in-range integer moving/reference indices (at least six).")
        pairs = pd.DataFrame(raw, columns=["moving_index", "reference_index"])
        discovery = {"initialization": "supplied pairs"}
    mi, ri = pairs.moving_index.to_numpy(), pairs.reference_index.to_numpy()
    xy = moving.table[list(moving_columns)].iloc[mi].to_numpy(float)
    ra, dec = reference.coordinates_deg()
    sky = SkyCoord(ra[ri]*u.deg, dec[ri]*u.deg, frame="icrs")
    if not np.isfinite(xy).all() or not np.isfinite(np.column_stack((ra[ri], dec[ri]))).all():
        raise AlignmentError("WCS calibration coordinates must be finite.")
    required = max(6, 2*((sip_degree+1)*(sip_degree+2)//2) if sip_degree else 6)
    holdout = _holdout(xy, .2, random_state)
    available = holdout.sum() >= 3 and (~holdout).sum() >= required
    if not available:
        holdout[:] = False
    training = ~holdout
    if training.sum() < required:
        raise AlignmentError(f"Requested WCS model requires at least {required} calibration pairs.")
    # Rejection only sees training data, never the validation coordinates.
    for _ in range(5):
        wcs = _fit(xy[training], sky[training], pixel_origin, sip_degree)
        distances = _separation(wcs, xy[training], sky[training], pixel_origin)
        median = np.median(distances)
        mad = 1.4826*np.median(np.abs(distances-median))
        keep = distances <= median+4*max(mad, 1e-6)
        if keep.all() or keep.sum() < required:
            break
        training[np.flatnonzero(training)[~keep]] = False
    wcs = _fit(xy[training], sky[training], pixel_origin, sip_degree)
    # The same robust limit decides which held-out pairs may join a final refit.
    trained = _separation(wcs, xy[training], sky[training], pixel_origin)
    trained_median = np.median(trained)
    refit_limit = float(trained_median+4*max(1.4826*np.median(np.abs(trained-trained_median)), 1e-6))
    validation = {"available": bool(available), "holdout_fraction": .2, "random_state": random_state,
                  "training_pairs": int(training.sum()), "holdout_pairs": int(holdout.sum()),
                  "threshold_arcsec": validation_threshold, "accepted": None,
                  "note": "Conditional on matched pairs; no epoch propagation or independent absolute reference."}
    if available:
        d = _separation(wcs, xy[holdout], sky[holdout], pixel_origin)
        if not np.isfinite(d).all():
            raise AlignmentError("WCS produced non-finite holdout coordinates.")
        validation.update(rms_arcsec=float(np.sqrt(np.mean(d*d))), median_arcsec=float(np.median(d)),
                          p95_arcsec=float(np.quantile(d, .95)))
        if validation_threshold is not None:
            validation["accepted"] = bool(validation["p95_arcsec"] <= validation_threshold)
    pairs["validation_holdout"] = holdout
    pairs["training_inlier"] = training
    calibration = training.copy()
    if refit_all and available:
        # The validation report remains that of the model without holdout stars.
        # Held-out pairs beyond the training rejection limit (likely wrong
        # identifications) are never added to the final calibration.
        admitted = holdout.copy()
        admitted[holdout] = d <= refit_limit
        validation["holdout_refit_limit_arcsec"] = refit_limit
        validation["holdout_rejected_from_refit"] = int(holdout.sum()-admitted.sum())
        calibration |= admitted
        wcs = _fit(xy[calibration], sky[calibration], pixel_origin, sip_degree)
    pairs["final_calibration"] = calibration
    pairs["final_residual_arcsec"] = _separation(wcs, xy, sky, pixel_origin)
    for side, cat, indices in (("moving", moving, mi), ("reference", reference, ri)):
        pairs[side+"_row"] = cat.source_rows[indices]
        pairs[side+"_id"] = cat.table[cat.id_column].iloc[indices].to_numpy(str)
    hull = Delaunay(xy[training])
    validation["holdout_outside_training_hull"] = int((hull.find_simplex(xy[holdout]) < 0).sum())
    validation["training_hull_area_pixel2"] = float(ConvexHull(xy[training]).volume)
    validation["calibration_extent_pixel"] = np.ptp(xy,axis=0).tolist()
    provenance = {"moving_source": moving.source_id, "reference_source": reference.source_id,
                  "moving_epoch": moving.sky.epoch if moving.sky else None, "reference_epoch": reference.sky.epoch,
                  "epoch_propagated": False, "sip_degree": sip_degree, "pixel_origin": pixel_origin,
                  "refit_all": bool(refit_all and available), "discovery": discovery}
    return AstrometricSolution(wcs, pairs, validation, provenance, xy[calibration], pixel_origin, tuple(moving_columns))


#: A starting WCS is corrected when the F test gives its residuals less than this probability by chance.
SIGNIFICANCE = .01


#: Pairs look like chance ones when their separations have at least this probability of being random.
_CHANCE = .001


def chance_pairs(before, after, radius, *, terms):
    """True when pairs with one counterpart within radius look like chance coincidences.

    A random counterpart is anywhere in the search circle, so that (separation/radius)²
    is uniform, whatever the density. The separations of true pairs concentrate:
    at one value from the start (before), or near zero once the WCS is fitted
    (after, with terms coefficients per axis).
    """
    freedom = len(after)/max(len(after)-terms, 1)
    fitted = np.minimum((np.asarray(after)/radius)**2*freedom, 1.)
    return bool(kstest((np.asarray(before)/radius)**2, "uniform").pvalue > _CHANCE
                and kstest(fitted, "uniform", alternative="greater").pvalue > _CHANCE)


@dataclass
class WcsRefinement:
    """Outcome of refine_wcs: the positions to use, and why.

    status is "refined" (the correction is significant and lowers the residuals),
    "consistent" (the starting WCS agrees with the reference within the errors) or
    "kept" (a correction is needed, but the fitted model is worse than the start,
    for example a distorted start without wcs.sip_degree). ``sky`` holds RA/Dec in degrees
    of every row: the new solution's when refined, those of the starting WCS otherwise.
    ``solution`` is the fitted WCS in every case. before/after are RMS separations from
    the reference on the same stars, left out of the fit when there are enough.
    """
    solution: AstrometricSolution
    sky: np.ndarray
    status: str
    p_value: float
    #: Mean correction at the stars, and mean uncertainty of the fitted correction there (per axis).
    shift_arcsec: float
    uncertainty_arcsec: float
    before_arcsec: float
    after_arcsec: float
    pairs: int


def wcs_consistency(xy, residuals_arcsec, *, degree=1):
    """Do reference-minus-WCS residuals (east, north; arcsec) need a correction of this degree?

    F test between no correction and a polynomial one; the scatter is that of the
    residuals themselves, so no error estimates are needed. Returns p_value (small: the
    WCS disagrees with the reference), shift_arcsec (mean correction at the stars) and
    uncertainty_arcsec (its mean uncertainty at the stars, per axis).
    """
    xy, residuals = np.asarray(xy, float), np.asarray(residuals_arcsec, float)
    design = _design((xy-xy.mean(axis=0))/np.maximum(np.std(xy, axis=0), np.finfo(float).tiny), degree)
    n, terms = design.shape
    if n <= terms or np.linalg.matrix_rank(design) < terms:
        raise AlignmentError(f"Checking a WCS at degree {degree} needs more than {terms} well-spread pairs.")
    q, _ = np.linalg.qr(design)
    correction = q@(q.T@residuals)
    freedom = 2*(n-terms)
    variance = max(float(((residuals-correction)**2).sum())/freedom, np.finfo(float).tiny)
    p_value = float(f_distribution.sf(float((correction**2).sum())/(2*terms)/variance, 2*terms, freedom))
    return {"p_value": p_value, "shift_arcsec": float(np.linalg.norm(correction, axis=1).mean()),
            "uncertainty_arcsec": float(np.sqrt(variance)*np.sqrt((q**2).sum(axis=1)).mean())}


def _celestial(header):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            wcs = WCS(header)
        except Exception:  # noqa: BLE001 (astropy raises many types on headers without a usable WCS)
            return None
        return wcs if wcs.has_celestial and wcs.naxis == 2 else None


def _file_wcs(path, hdu=None):
    """First celestial WCS in the headers of a FITS file, SExtractor's LDAC_IMHEAD tables included."""
    try:
        with fits.open(path) as hdus:
            order = [*([hdus[hdu]] if hdu is not None else []), *hdus]
            for unit in order:
                header = unit.header
                if unit.name == "LDAC_IMHEAD":
                    cards = "".join(str(card).ljust(80) for card in np.ravel(unit.data[0][0]))
                    header = fits.Header.fromstring(cards)
                found = _celestial(header)
                if found is not None:
                    return found
    except (OSError, IndexError, KeyError):
        return None
    return None


def starting_wcs(catalog_path, initial=None, *, hdu=None):
    """The WCS that wcs.initial names: a WCS, "columns" (RA/Dec of the catalog), or None when there is none.

    initial is header (of the FITS catalog), columns, a FITS file, or None for the
    header when it holds a celestial WCS. AlignmentError when a WCS asked for is missing.
    """
    if initial == "columns":
        return "columns"
    path = catalog_path if initial in (None, "header") else initial
    found = None if path is None else _file_wcs(path, hdu if path is catalog_path else None)
    if found is None and initial is not None:
        raise AlignmentError(f"wcs.initial = {str(initial)!r}: there is no celestial WCS in the FITS headers of {path}.")
    return found


def _starting_positions(moving, initial, columns, pixel_origin):
    """ICRS degrees (N, 2) of every row from the starting WCS; NaN where it gives none."""
    if isinstance(initial, str):
        return np.column_stack(moving.coordinates_deg())
    xy = moving.table[list(columns)].to_numpy(float, na_value=np.nan)
    sky, finite = np.full(xy.shape, np.nan), np.isfinite(xy).all(axis=1)
    if finite.any():
        first, second = initial.all_pix2world(xy[finite, 0], xy[finite, 1], pixel_origin)
        if initial.wcs.lng > initial.wcs.lat:  # latitude is the first axis
            first, second = second, first
        found = SkyCoord(first*u.deg, second*u.deg, frame=wcs_to_celestial_frame(initial)).icrs
        sky[finite] = np.column_stack((found.ra.deg, found.dec.deg))
    return sky


def refine_wcs(moving, reference, *, initial, pixel_origin, radius, moving_columns=("x", "y"), sip_degree=None,
               validation_threshold=None, **options):
    """Correct the WCS of a catalog on a reference, only if the correction is significant.

    initial is a WCS, or "columns" for the RA/Dec declared by moving. Stars are paired
    one to one within radius (arcsec) of their starting positions; the new WCS is
    fitted to the pixel positions (moving_columns) and used when an F test
    rejects the starting one (SIGNIFICANCE) and its residuals are smaller.
    options go to crossmatch (workers, cancel, max_candidates).
    """
    start = _starting_positions(moving, initial, moving_columns, pixel_origin)
    pixels = moving.table[list(moving_columns)].to_numpy(float, na_value=np.nan)
    placed = np.where(np.isfinite(pixels).all(axis=1)[:, None], start, np.nan)
    positions = Catalog(pd.DataFrame({"ra": placed[:, 0], "dec": placed[:, 1]}), sky=SkyColumns("ra", "dec", "icrs"))
    matches = crossmatch(reference, positions, radius=radius*u.arcsec, policy="unique", invalid="exclude",
                         **options).matches
    required = max(12, 3*((sip_degree+1)*(sip_degree+2)//2) if sip_degree else 0)
    if len(matches) < required:
        raise AlignmentError(f"{len(matches)} stars have one counterpart within wcs.refine_radius_arcsec = {radius:g} "
                             f"of the starting WCS, and {required} are needed: change the radius, or check "
                             "wcs.pixel_origin and the starting WCS.")
    links = matches[["right_index", "left_index"]].to_numpy(np.int64)
    solution = solve_wcs(moving, reference, pixel_origin=pixel_origin, moving_columns=moving_columns,
                         sip_degree=sip_degree, initial_pairs=links, validation_threshold=validation_threshold)
    solution.provenance["discovery"] = {"initialization": "starting WCS", "radius_arcsec": float(radius)}
    first = SkyCoord(*(start[links[:, 0]].T*u.deg))
    true = SkyCoord(*(np.column_stack(reference.coordinates_deg())[links[:, 1]].T*u.deg))
    used = solution.pairs["final_calibration"].to_numpy(bool)
    offsets = np.column_stack([part.to_value(u.arcsec) for part in first[used].spherical_offsets_to(true[used])])
    test = wcs_consistency(pixels[links[used, 0]], offsets, degree=sip_degree or 1)
    distance = first.separation(true).to_value(u.arcsec)
    degree = sip_degree or 1
    if chance_pairs(distance, solution.pairs["final_residual_arcsec"], radius, terms=(degree+1)*(degree+2)//2):
        raise AlignmentError(f"The {len(links)} pairs within wcs.refine_radius_arcsec = {radius:g} look like stars that "
                             "are close by chance: check the starting WCS and wcs.pixel_origin, or change the radius "
                             "(larger than the error of the starting WCS, smaller than the distance between stars).")
    if solution.validation["available"]:
        held = solution.pairs["validation_holdout"].to_numpy(bool)
        before, after = distance[held], solution.validation["rms_arcsec"]
    else:
        before, after = distance, float(np.sqrt(np.mean(solution.pairs["final_residual_arcsec"]**2)))
    before = float(np.sqrt(np.mean(before**2)))
    status = "consistent" if test["p_value"] >= SIGNIFICANCE else "refined" if after < before else "kept"
    sky = solution.coordinates(pixels)[0] if status == "refined" else start
    return WcsRefinement(solution, sky, status, **test, before_arcsec=before, after_arcsec=after, pairs=len(links))
