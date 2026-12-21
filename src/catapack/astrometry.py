"""Fitted catalog WCS with independent holdout diagnostics and provenance."""
from dataclasses import dataclass
from pathlib import Path
import json
import shutil
import tempfile
import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import fit_wcs_from_points
from scipy.spatial import Delaunay, QhullError, ConvexHull
from .alignment import AlignmentError, _design
from .catalog import Catalog, SkyColumns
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
