"""Triangle initialization, robust polynomial plate fitting and TAN projection.

This modern implementation preserves the geometric idea of the legacy; it is
not a bit-for-bit port. Triangle descriptors assume an approximate similarity
between the fields; an affine/polynomial fit then refines corresponding points.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
import json
from pathlib import Path

import numpy as np
import pandas as pd
from astropy import units as u
from scipy.spatial import ConvexHull, Delaunay, QhullError, cKDTree
from threadpoolctl import threadpool_limits

from .catalog import Catalog
from .errors import CataPackError, CancelledError
from .parameters import DEFAULTS


class AlignmentError(CataPackError, ValueError):
    """Invalid geometry, insufficient consensus or unsupported alignment setting."""
    pass


MAX_DEGREE = 9  # total-degree polynomial plate models; WCS SIP stays limited separately


def _points(points):
    xy = np.asarray(points, dtype=float)
    if xy.ndim != 2 or xy.shape[1] != 2 or not np.isfinite(xy).all():
        raise AlignmentError("Coordinates must be a finite N-by-2 array in a declared common plane.")
    return xy


def _shaped(points):
    """An N-by-2 float array; rows with a missing or infinite value become NaN."""
    xy = np.array(points, dtype=float)
    if xy.ndim != 2 or xy.shape[1] != 2:
        raise AlignmentError("Points must be an N-by-2 array.")
    xy[~np.isfinite(xy).all(axis=1)] = np.nan
    return xy


def _powers(degree):
    return [(i-j, j) for i in range(degree+1) for j in range(i+1)]


def _design(points, degree):
    return np.column_stack([points[:, 0]**i * points[:, 1]**j for i, j in _powers(degree)])


def _design_gradient(points, degree):
    """Derivatives of the design matrix columns with respect to the normalized x and y."""
    zero = np.zeros(len(points))
    dx = np.column_stack([i*points[:, 0]**(i-1) * points[:, 1]**j if i else zero for i, j in _powers(degree)])
    dy = np.column_stack([j*points[:, 0]**i * points[:, 1]**(j-1) if j else zero for i, j in _powers(degree)])
    return dx, dy


def _nearest_on_polygon(points, vertices, chunk=2_000_000):
    """Closest point of a closed polygon's boundary to each of points (N×2)."""
    start = np.asarray(vertices, float)
    edge = np.roll(start, -1, axis=0)-start
    length = np.maximum(np.sum(edge**2, axis=1), np.finfo(float).tiny)
    nearest = np.empty_like(points)
    step = max(1, chunk//len(start))
    for low in range(0, len(points), step):
        p = points[low:low+step, None, :]
        t = np.clip(np.sum((p-start)*edge, axis=2)/length, 0., 1.)
        foot = start+t[..., None]*edge
        best = np.argmin(np.sum((p-foot)**2, axis=2), axis=1)
        nearest[low:low+step] = foot[np.arange(len(best)), best]
    return nearest


@dataclass
class PlateTransform:
    """Normalized total-degree polynomial mapping from moving to reference XY.

    ``center`` and ``scale`` normalize input axes; ``coefficients`` has one row
    per polynomial term and two output columns. Units label the reference plane,
    not an automatic input conversion. An optional TAN plane enables apply_sky.
    Save/load JSON to preserve normalization, coefficients and projection.

    Outside the valid domain (the region covered by the fitted pairs) the
    high-order terms of a model of degree > 1 are unconstrained and grow without
    bound. There (``extrapolation="linear"``) the model is the affine fit of the
    same pairs plus their departure from it, continued from the nearest domain
    boundary point along its tangent for a distance extent/(2·degree), the scale
    over which such a polynomial changes, and held constant beyond. Positions stay
    continuous at the boundary and grow only linearly far from it. Without a
    recorded affine fit the whole polynomial continues along its tangent.
    ``"polynomial"`` evaluates the polynomial everywhere.

    With a ``moving_plane`` the input is RA/Dec (in ``moving_units``), projected on that
    TAN plane before the polynomial: a polynomial of the angles themselves cannot
    follow the convergence of the meridians, nor cross RA 0.
    """
    degree: int
    center: np.ndarray
    scale: np.ndarray
    coefficients: np.ndarray
    unit: str = "pixel"
    reference_plane: TangentPlane | None = None
    domain: dict | None = None
    extrapolation: str = "linear"
    moving_plane: TangentPlane | None = None
    moving_units: tuple = ("deg", "deg")

    def fitted_input(self, points):
        """Moving positions in the plane of the polynomial; NaN for missing ones, or beyond the horizon of moving_plane."""
        xy = _shaped(points)
        if self.moving_plane is None:
            return xy
        degrees = [(xy[:, i]*u.Unit(unit)).to_value(u.deg) for i, unit in enumerate(self.moving_units)]
        return self.moving_plane.project_visible(*degrees)

    def _polynomial(self, xy):
        return _design((xy-self.center)/self.scale, self.degree) @ self.coefficients

    def jacobian(self, points):
        """N×2×2 derivatives of the polynomial: [n, k, l] = d(output k)/d(fitted_input l)."""
        return self._jacobian(self.fitted_input(points))

    def _jacobian(self, xy):
        dx, dy = _design_gradient((xy-self.center)/self.scale, self.degree)
        return np.stack([dx @ self.coefficients/self.scale[0], dy @ self.coefficients/self.scale[1]], axis=2)

    def apply(self, points):
        """Map N-by-2 moving coordinates into reference-plane units; missing positions give NaN.

        Positions outside the valid domain follow the linear continuation described
        in the class documentation (degree > 1 with a recorded domain only).
        """
        return self.apply_fitted(self.fitted_input(points))

    def apply_fitted(self, xy):
        """apply() for positions already in the plane of the polynomial (see fitted_input)."""
        result = self._polynomial(xy)
        if self.degree > 1 and self.domain is not None and self.extrapolation == "linear":
            outside = self._outside(xy)
            if outside.any():
                far = xy[outside]
                hull = self.domain.get("hull")
                if hull and len(hull) >= 3:
                    anchor = _nearest_on_polygon(far, hull)
                else:
                    x0, x1, y0, y1 = self.domain["bounds"]
                    anchor = np.column_stack([np.clip(far[:, 0], x0, x1), np.clip(far[:, 1], y0, y1)])
                step = far-anchor
                affine = self.domain.get("affine")
                if affine is not None:
                    affine = np.asarray(affine, float)
                    line = lambda xy: _design((xy-self.center)/self.scale, 1) @ affine
                    # Jacobian of the affine part: rows of its x and y coefficients, per normalized axis.
                    slope = np.stack([affine[1]/self.scale[0], affine[2]/self.scale[1]], axis=1)
                    x0, x1, y0, y1 = self.domain["bounds"]
                    reach = max(x1-x0, y1-y0)/(2*self.degree)
                    distance = np.linalg.norm(step, axis=1)
                    taper = np.minimum(1., reach/np.maximum(distance, np.finfo(float).tiny))
                    bend = np.einsum("nkl,nl->nk", self._jacobian(anchor)-slope, step*taper[:, None])
                    result[outside] = line(far)+self._polynomial(anchor)-line(anchor)+bend
                else:
                    result[outside] = self._polynomial(anchor)+np.einsum("nkl,nl->nk", self._jacobian(anchor), step)
        return result

    def apply_sky(self, points):
        """Return RA/Dec degrees when a TAN reference plane is attached."""
        if self.reference_plane is None or self.unit != "arcsec":
            raise AlignmentError("A TAN reference plane and arcsec output units are required.")
        return self.reference_plane.unproject(self.apply(points))

    def outside_domain(self, points):
        """Boolean mask of moving positions outside the region covered by the fitted pairs.

        The valid domain is the convex hull (or, for streamed fits, the bounding
        box) of the pairs used in the final fit. A polynomial is constrained only
        there: outside it, and increasingly with degree, predictions are
        extrapolations. Models without a recorded domain flag nothing.
        """
        return self._outside(self.fitted_input(points))

    def _outside(self, xy):
        outside = np.zeros(len(xy), dtype=bool)
        finite = np.isfinite(xy).all(axis=1)
        if self.domain is None or not finite.any():
            return outside
        hull = self.domain.get("hull")
        if hull:
            try:
                outside[finite] = Delaunay(np.asarray(hull, float)).find_simplex(xy[finite]) < 0
                return outside
            except QhullError:
                pass
        x0, x1, y0, y1 = self.domain["bounds"]
        inside = (xy[finite, 0] >= x0) & (xy[finite, 0] <= x1) & (xy[finite, 1] >= y0) & (xy[finite, 1] <= y1)
        outside[finite] = ~inside
        return outside

    def to_dict(self):
        """Serialize normalization, total-degree basis, coefficients, units, optional TAN center and valid domain.

        The schema stays version 1: older readers ignore ``valid_domain`` and reject
        only degrees above their own limit, with an explicit error. Models with a
        ``moving_plane`` are version 2, which older readers refuse.
        """
        data = {"schema_version": 1 if self.moving_plane is None else 2, "degree": self.degree, "center": self.center.tolist(),
                "scale": self.scale.tolist(), "coefficients": self.coefficients.tolist(), "unit": self.unit,
                "reference_plane": {"ra_deg": self.reference_plane.ra_deg, "dec_deg": self.reference_plane.dec_deg} if self.reference_plane else None,
                "basis": "total-degree monomials: 1,x,y,x^2,xy,y^2,..."}
        if self.moving_plane is not None:
            data["moving_plane"] = {"ra_deg": self.moving_plane.ra_deg, "dec_deg": self.moving_plane.dec_deg,
                                    "units": list(self.moving_units)}
        if self.domain is not None:
            data["valid_domain"] = {"bounds": [float(v) for v in self.domain["bounds"]],
                                    "hull": [[float(x), float(y)] for x, y in self.domain["hull"]] if self.domain.get("hull") else None}
            if self.domain.get("affine") is not None:
                data["valid_domain"]["affine"] = np.asarray(self.domain["affine"], float).tolist()
            data["extrapolation"] = self.extrapolation
        return data

    def save(self, path, *, overwrite=False):
        """Write model JSON to path; existing files are protected unless overwrite=True."""
        path = Path(path)
        with path.open("w" if overwrite else "x", encoding="utf-8") as stream:
            json.dump(self.to_dict(), stream, indent=2, allow_nan=False)

    @classmethod
    def load(cls, path):
        """Read and validate model JSON, returning PlateTransform; malformed arrays/schema raise AlignmentError."""
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if raw.get("schema_version") not in (1, 2) or (raw["schema_version"] == 2) != bool(raw.get("moving_plane")):
            raise AlignmentError("Unsupported transform schema version.")
        degree = raw["degree"]
        if isinstance(degree, bool) or not isinstance(degree, int) or not 1 <= degree <= MAX_DEGREE:
            raise AlignmentError(f"Invalid polynomial degree (supported: 1–{MAX_DEGREE}).")
        domain = raw.get("valid_domain")
        if domain is not None:
            bounds = np.asarray(domain.get("bounds"), float)
            hull, affine = domain.get("hull"), domain.get("affine")
            if (bounds.shape != (4,) or not np.isfinite(bounds).all() or
                    (hull is not None and (np.asarray(hull, float).ndim != 2 or np.asarray(hull, float).shape[1:] != (2,))) or
                    (affine is not None and (np.asarray(affine, float).shape != (3, 2) or not np.isfinite(affine).all()))):
                raise AlignmentError("Malformed valid domain.")
            domain = {"bounds": bounds.tolist(), "hull": hull}
            if affine is not None:
                domain["affine"] = np.asarray(affine, float).tolist()
        extrapolation = raw.get("extrapolation", "linear")
        if extrapolation not in ("linear", "polynomial"):
            raise AlignmentError("Unknown extrapolation; expected 'linear' or 'polynomial'.")
        model = cls(degree, np.array(raw["center"], float), np.array(raw["scale"], float),
                    np.array(raw["coefficients"], float), raw["unit"],
                    TangentPlane(**raw["reference_plane"]) if raw.get("reference_plane") else None, domain,
                    extrapolation)
        if raw.get("moving_plane"):
            plane = raw["moving_plane"]
            model.moving_plane, model.moving_units = TangentPlane(plane["ra_deg"], plane["dec_deg"]), tuple(plane["units"])
        if (model.center.shape != (2,) or model.scale.shape != (2,) or
            model.coefficients.shape != (len(_powers(degree)), 2) or
            not np.isfinite(np.r_[model.center, model.scale, model.coefficients.ravel()]).all() or
            (model.scale <= 0).any()):
            raise AlignmentError("Malformed transform arrays.")
        return model


@dataclass
class FitResult:
    """Fitted model, per-input inlier mask/residuals and numerical rank diagnostics."""
    model: PlateTransform
    inliers: np.ndarray
    residuals: np.ndarray
    rank: int
    condition_number: float

    def summary(self):
        """Return retained-pair counts, component RMS, numerical rank and conditioning diagnostics."""
        residuals = self.residuals[self.inliers]
        return {"degree": self.model.degree, "unit": self.model.unit, "inliers": int(self.inliers.sum()),
                "rejected": int((~self.inliers).sum()), "rank": self.rank,
                "condition_number": self.condition_number,
                "rms_x": float(np.sqrt(np.mean(residuals[:, 0]**2))),
                "rms_y": float(np.sqrt(np.mean(residuals[:, 1]**2)))}


def domain_of(points):
    """Valid-domain record (bounding box and convex hull) of fitted moving positions."""
    xy = np.asarray(points, float)
    bounds = [float(xy[:, 0].min()), float(xy[:, 0].max()), float(xy[:, 1].min()), float(xy[:, 1].max())]
    try:
        hull = xy[ConvexHull(xy).vertices].tolist()
    except (QhullError, ValueError):
        hull = None
    return {"bounds": bounds, "hull": hull}


#: Residual spreads below this fraction of the tolerance are rounding errors, not noise to clip.
ROUNDING_FRACTION = 1e-6


def clip_limit(median, mad, extent, sigma=3.0, clip_floor=0.):
    """Largest residual kept by the robust clipping, in memory and in blocks (extent: largest |reference| value)."""
    return median + sigma*max(mad, 64*np.finfo(float).eps*max(1., extent), float(clip_floor))


def fit_transform(moving, reference, *, degree=1, errors=None, sigma=3.0, max_iter=10, unit="pixel", clip=True,
                  record_domain=True, clip_floor=0.):
    """Fit known pairs with normalized independent polynomial terms (degree 1–9).

    errors is a positive N-vector of isotropic reference-plane uncertainties.
    Clipping is symmetric in radial residual around its median; rejection is
    irreversible. At least one residual degree of freedom is required except
    for the exactly determined affine three-point initialization. The model
    records the convex hull of the retained pairs as its valid domain
    (record_domain=False skips it for throw-away hypotheses). High degrees fit
    any smooth residual field, including real signals such as differential
    proper motions between epochs; validate them on held-out stars.
    clip_floor is a lower bound on the robust residual spread used for clipping,
    e.g. the scale of coordinates stored on a coarse grid, whose residuals take a
    few discrete values that a median absolute deviation does not represent.
    """
    moving, reference = _points(moving), _points(reference)
    if moving.shape != reference.shape:
        raise AlignmentError("Known pair arrays must have equal shape.")
    if isinstance(degree, bool) or not isinstance(degree, int) or not 1 <= degree <= MAX_DEGREE:
        raise AlignmentError(f"degree must be an integer from 1 to {MAX_DEGREE}.")
    if isinstance(max_iter, bool) or not isinstance(max_iter, int) or max_iter < 1 or not np.isfinite(sigma) or sigma <= 0:
        raise AlignmentError("Positive sigma and iteration count are required.")
    nterms = len(_powers(degree))
    if len(moving) < nterms:
        raise AlignmentError(f"Degree {degree} requires at least {nterms} independent pairs.")
    center, scale = np.mean(moving, axis=0), np.std(moving, axis=0)
    if (scale <= np.finfo(float).eps).any():
        raise AlignmentError("Degenerate coordinate extent.")
    design = _design((moving-center)/scale, degree)
    weights = np.ones(len(moving))
    if errors is not None:
        errors = np.asarray(errors, float)
        if errors.shape != (len(moving),) or not np.isfinite(errors).all() or (errors <= 0).any():
            raise AlignmentError("errors must be a positive finite N-vector.")
        weights = errors.min() / errors
    mask = np.ones(len(moving), dtype=bool)
    for iteration in range(max_iter+1):
        coeff, _, rank, singular = np.linalg.lstsq(design[mask]*weights[mask, None],
                                                  reference[mask]*weights[mask, None], rcond=None)
        if rank < nterms:
            raise AlignmentError("Rank-deficient plate model; use independent pairs or lower degree.")
        model = PlateTransform(degree, center, scale, coeff, unit)
        residuals = model.apply(moving)-reference
        distance = np.linalg.norm(residuals, axis=1)
        if not clip or iteration == max_iter or mask.sum() <= nterms:
            break
        median = np.median(distance[mask])
        mad = 1.4826*np.median(np.abs(distance[mask]-median))
        new = mask & (distance <= clip_limit(median, mad, np.max(np.abs(reference)), sigma, clip_floor))
        if np.array_equal(new, mask):
            break
        if new.sum() < nterms:
            raise AlignmentError("Clipping leaves insufficient independent pairs.")
        mask = new
    if record_domain:
        model.domain = domain_of(moving[mask])
        if degree > 1:
            # Affine fit of the same pairs (leading design columns 1, x, y): carries the model beyond the domain.
            model.domain["affine"] = np.linalg.lstsq(design[mask, :3]*weights[mask, None],
                                                     reference[mask]*weights[mask, None], rcond=None)[0].tolist()
    return FitResult(model, mask, residuals, int(rank), float(singular[0]/singular[-1]))


def _sample(points, count, priority=None):
    if priority is not None:
        priority = np.asarray(priority, float)
        if priority.shape != (len(points),):
            raise AlignmentError("Priority must have one value per input row; lower ranks first.")
        valid=np.flatnonzero(np.isfinite(priority))
        return valid[np.argsort(priority[valid],kind="stable")[:count]]
    if len(points) <= count:
        return np.arange(len(points))
    # Farthest-point sampling is invariant to a perfect similarity, unlike XY bins.
    selected = [int(np.argmax(np.linalg.norm(points-points.mean(axis=0), axis=1)))]
    distances = np.sum((points-points[selected[0]])**2, axis=1)
    for _ in range(count-1):
        index = int(np.argmax(distances))
        selected.append(index)
        distances = np.minimum(distances, np.sum((points-points[index])**2, axis=1))
    return np.array(selected)


def _triangles(points, local=False):
    if local:
        neighbors = cKDTree(points).query(points, k=min(7, len(points)))[1]
        tri = np.array(sorted({tuple(sorted(t)) for group in neighbors for t in combinations(group, 3)}), dtype=np.int64)
    else:
        tri = np.array(list(combinations(range(len(points)), 3)), dtype=np.int64)
    vertices = points[tri]
    # Side opposite each vertex gives a canonical vertex correspondence.
    sides = np.stack([np.linalg.norm(vertices[:, 1]-vertices[:, 2], axis=1),
                      np.linalg.norm(vertices[:, 0]-vertices[:, 2], axis=1),
                      np.linalg.norm(vertices[:, 0]-vertices[:, 1], axis=1)], axis=1)
    order = np.argsort(sides, axis=1)
    lengths = np.take_along_axis(sides, order, axis=1)
    vertices_ordered = np.take_along_axis(tri, order, axis=1)
    good = (lengths[:, 0] > 0) & (lengths[:, 0] > .05*lengths[:, 2])
    good &= (np.diff(lengths, axis=1).min(axis=1) > .005*lengths[:, 2])
    area = np.abs((vertices[:, 1, 0]-vertices[:, 0, 0])*(vertices[:, 2, 1]-vertices[:, 0, 1]) -
                  (vertices[:, 1, 1]-vertices[:, 0, 1])*(vertices[:, 2, 0]-vertices[:, 0, 0]))
    good &= area > .01*lengths[:, 2]**2
    return vertices_ordered[good], lengths[good, :2]/lengths[good, 2, None]


def _pairs(transformed, reference, tolerance, *, tree=None, workers=1):
    tree = cKDTree(reference) if tree is None else tree
    distance, target = tree.query(transformed, distance_upper_bound=tolerance, workers=workers)
    indices = np.flatnonzero(np.isfinite(distance))
    indices = indices[np.argsort(distance[indices], kind="stable")]
    seen, left, right = set(), [], []
    for i in indices:
        j = int(target[i])
        if j not in seen:
            left.append(i); right.append(j); seen.add(j)
    return np.array(left, dtype=np.int64), np.array(right, dtype=np.int64)


def ransac_affine(moving, reference, *, threshold, max_trials=1500, random_state=0,
                  min_matches=6, unit="pixel", cancel=None):
    """Robust affine estimation from candidate correspondences, never fixed controls."""
    moving, reference = _points(moving), _points(reference)
    if (isinstance(max_trials,bool) or not isinstance(max_trials,int) or
        len(moving) != len(reference) or len(moving) < max(3, min_matches) or
        not np.isfinite(threshold) or threshold <= 0 or max_trials < 1):
        raise AlignmentError("RANSAC needs enough paired points and positive threshold/trials.")
    rng = np.random.default_rng(random_state)
    best, score, limit, used = None, (-1, -np.inf), max_trials, 0
    for trial in range(max_trials):
        if trial >= limit:
            break
        used = trial+1
        if cancel and cancel():
            raise CancelledError("RANSAC cancelled.")
        sample = rng.choice(len(moving), 3, replace=False)
        try:
            model = fit_transform(moving[sample], reference[sample], clip=False, unit=unit, record_domain=False).model
        except AlignmentError:
            continue
        distances = np.linalg.norm(model.apply(moving)-reference, axis=1)
        mask = distances <= threshold
        count = int(mask.sum())
        candidate = (count, -float(np.median(distances[mask])) if count else -np.inf)
        if candidate > score:
            best, score = mask, candidate
            probability = (count/len(moving))**3
            if probability >= 1:
                limit = trial+1
            elif probability > 0:
                limit = min(limit, max(trial+1, int(np.ceil(np.log(.001)/np.log1p(-probability)))))
    if best is None or best.sum() < min_matches:
        raise AlignmentError("RANSAC found insufficient affine consensus.")
    model = fit_transform(moving[best], reference[best], clip=False, unit=unit, record_domain=False).model
    return model, best, used


@dataclass
class AlignmentResult:
    """Refined transform, moving/reference pair table and discovery diagnostics.

    ``pairs`` contains positional row indices and model-minus-reference residuals
    in model units. Convergence reports stable iterative assignments, not external
    astrometric validation. ``summary()`` summarizes fitted-pair statistics.
    ``moving_xy`` holds the model-input positions of every moving row (pairs index
    into it), so diagnostics such as ``tuning.distortion_map`` can refit the pairs.
    """
    fit: FitResult
    pairs: pd.DataFrame
    trials: int
    converged: bool
    initialization: str = "triangles"
    diagnostics: dict = field(default_factory=dict)
    moving_xy: np.ndarray | None = field(default=None, repr=False)

    @property
    def model(self):
        """Return the final PlateTransform from the fitted result."""
        return self.fit.model

    def summary(self):
        """Return fitted-pair statistics, trial/convergence information and initialization diagnostics."""
        return {**self.fit.summary(), "pairs": len(self.pairs), "trials": self.trials, "converged": self.converged,
                "initialization": self.initialization, "diagnostics": self.diagnostics}


@threadpool_limits.wrap(limits=1, user_api="blas")
def align(moving, reference, *, tolerance, degree=DEFAULTS["align.degree"], max_stars=DEFAULTS["align.max_stars"],
          max_trials=DEFAULTS["align.max_trials"],
          descriptor_tolerance=.015, moving_priority=None, reference_priority=None,
          min_matches=6, max_iter=10, unit="pixel", progress=None, cancel=None, initial_pairs=None,
          strategy="triangles", rejection="clip", random_state=0, initial_model=None, workers=1,
          initial_tolerance=None, ransac_threshold=None, clip_floor=0.):
    """Find moving→reference transformation using bounded triangle hypotheses.

    tolerance is in reference-plane units; both inputs are numeric planar arrays.
    Supports scale, rotation and reflection. Severe shear, limited overlap, or
    inconsistent samples can fail explicitly. Priority arrays can select bright
    stars; otherwise a deterministic spatial subsample is used. No photometric
    similarity is assumed. Full-catalog refinement uses nearest one-to-one pairs.
    initial_pairs optionally supplies unique (moving_index, reference_index)
    seeds for a robust affine initialization instead of triangle hypotheses.
    Seeds initialize the fit; they are not fixed manual controls. A converged
    correspondence iteration does not independently validate the astrometry.
    initial_tolerance (default: tolerance) is the consensus radius used while
    searching for the initial geometry; tolerance is used for the refinement, so
    a tight data-driven refinement tolerance does not starve the initialization.
    ransac_threshold (default: tolerance) is the affine RANSAC inlier radius used
    during refinement; keep it wider than tolerance for distorted (degree > 1)
    fields, whose true pairs deviate from any affine model.
    clip_floor is passed to fit_transform (lower bound of the clipping spread);
    it is never less than a millionth of the tolerance.
    """
    moving, reference = _points(moving), _points(reference)
    initial_tolerance = tolerance if initial_tolerance is None else initial_tolerance
    ransac_threshold = tolerance if ransac_threshold is None else ransac_threshold
    if not all(np.isfinite(v) and v > 0 for v in (initial_tolerance, ransac_threshold)):
        raise AlignmentError("Initial tolerance and RANSAC threshold must be positive.")
    if strategy not in ("triangles", "local", "auto", "icp") or rejection not in ("clip", "ransac"):
        raise AlignmentError("Unknown initialization strategy or rejection method.")
    if isinstance(workers, bool) or not isinstance(workers, int) or workers == 0 or workers < -1:
        raise AlignmentError("workers must be -1 or a positive integer.")
    if (any(isinstance(v, bool) or not isinstance(v, int) for v in (max_stars, max_trials, min_matches, max_iter)) or
        not np.isfinite(tolerance) or tolerance <= 0 or not 3 <= max_stars <= 200 or
        max_trials < 1 or not 3 <= min_matches <= max_stars or max_iter < 1 or
        not np.isfinite(descriptor_tolerance) or descriptor_tolerance <= 0):
        raise AlignmentError("Invalid tolerance, sample/trial limits or minimum matches.")
    clip_floor = max(clip_floor, ROUNDING_FRACTION*tolerance)
    if min(len(moving), len(reference)) < min_matches:
        raise AlignmentError("Insufficient input points for the requested minimum matches.")
    def checkpoint():
        if cancel and cancel():
            raise CancelledError("Alignment cancelled.")
    checkpoint()
    reference_tree = cKDTree(reference)
    diagnostics = {"strategy": strategy, "rejection": rejection, "random_state": random_state, "attempts": []}
    initialization = "triangles"
    if strategy == "icp":
        if not isinstance(initial_model, PlateTransform) or initial_pairs is not None:
            raise AlignmentError("ICP requires initial_model and no initial_pairs.")
        best, trials, initialization = initial_model, 0, "icp"
    elif initial_pairs is not None:
        seeds = np.asarray(initial_pairs)
        if (seeds.ndim != 2 or seeds.shape[1] != 2 or seeds.dtype.kind not in "iu" or
            len(seeds) < min_matches or (seeds < 0).any() or
            (seeds[:, 0] >= len(moving)).any() or (seeds[:, 1] >= len(reference)).any() or
            len(np.unique(seeds[:, 0])) != len(seeds) or len(np.unique(seeds[:, 1])) != len(seeds)):
            raise AlignmentError("initial_pairs must contain unique, in-range moving/reference row pairs (at least min_matches).")
        if rejection == "ransac":
            best, mask, trials = ransac_affine(moving[seeds[:, 0]], reference[seeds[:, 1]],
                    threshold=initial_tolerance, max_trials=max_trials, random_state=random_state,
                    min_matches=min_matches, unit=unit, cancel=cancel)
            diagnostics["seed_inliers"] = int(mask.sum())
        else:
            best = fit_transform(moving[seeds[:, 0]], reference[seeds[:, 1]], unit=unit, clip_floor=clip_floor).model
            trials = 0
        initialization = "supplied pairs"
    else:
        for method in (["local", "triangles"] if strategy == "auto" else [strategy]):
            try:
                best, trials = _initialize_triangles(moving, reference, tolerance=initial_tolerance, max_stars=max_stars,
                        max_trials=max_trials, descriptor_tolerance=descriptor_tolerance,
                        moving_priority=moving_priority, reference_priority=reference_priority,
                        min_matches=min_matches, unit=unit, progress=progress, checkpoint=checkpoint,
                        local=method == "local")
                if method == "local":
                    lm, lr = _pairs(best.apply(moving), reference, initial_tolerance, tree=reference_tree, workers=workers)
                    best, mask, used = ransac_affine(moving[lm], reference[lr], threshold=initial_tolerance,
                        max_trials=max_trials, random_state=random_state, min_matches=min_matches, unit=unit, cancel=cancel)
                    diagnostics["local_consensus"] = int(mask.sum())
                diagnostics["attempts"].append({"method": method, "success": True, "trials": trials})
                initialization = method
                break
            except AlignmentError as exc:
                diagnostics["attempts"].append({"method": method, "success": False, "error": str(exc)})
                if method != "local" or strategy != "auto":
                    raise
    previous, converged = None, False
    fitted = None
    for _ in range(max_iter):
        checkpoint()
        li, ri = _pairs(best.apply(moving), reference, tolerance, tree=reference_tree, workers=workers)
        if len(li) < max(min_matches, len(_powers(degree))):
            raise AlignmentError("Too few correspondences to refine the requested model.")
        if rejection == "ransac":
            _, keep, _ = ransac_affine(moving[li], reference[ri], threshold=ransac_threshold,
                  max_trials=max_trials, random_state=random_state, min_matches=min_matches, unit=unit, cancel=cancel)
            li, ri = li[keep], ri[keep]
        fitted = fit_transform(moving[li], reference[ri], degree=degree, unit=unit, clip_floor=clip_floor)
        li, ri = li[fitted.inliers], ri[fitted.inliers]
        fitted = fit_transform(moving[li], reference[ri], degree=degree, unit=unit, clip=False)
        best = fitted.model
        key = sorted(zip(li.tolist(), ri.tolist()))
        if key == previous:
            converged = True
            break
        previous = key
    checkpoint()
    residuals = best.apply(moving[li])-reference[ri]
    pairs = pd.DataFrame({"moving_index": li, "reference_index": ri,
                          "residual_x": residuals[:, 0], "residual_y": residuals[:, 1],
                          "distance": np.linalg.norm(residuals, axis=1)})
    if progress:
        progress(trials, trials)
    return AlignmentResult(fitted, pairs, trials, converged, initialization, diagnostics, moving)


def _initialize_triangles(moving, reference, *, tolerance, max_stars, max_trials,
                          descriptor_tolerance, moving_priority, reference_priority,
                          min_matches, unit, progress, checkpoint, local=False):
    ms, rs = _sample(moving, max_stars, moving_priority), _sample(reference, max_stars, reference_priority)
    if min(len(ms),len(rs)) < min_matches:
        raise AlignmentError(f"Insufficient finite priority stars for initialization: comparison {len(ms)}, reference {len(rs)}; need {min_matches} on each side. Review priority columns and excluded values.")
    mt, md = _triangles(moving[ms], local); rt, rd = _triangles(reference[rs], local)
    if not len(mt) or not len(rt):
        raise AlignmentError("No well-conditioned scalene triangles in the selected stars.")
    distance, neighbor = cKDTree(rd).query(md, k=min(3, len(rd)))
    distance, neighbor = distance.reshape(len(mt), -1), neighbor.reshape(len(mt), -1)
    choices = np.argsort(distance.ravel(), kind="stable")
    best, best_score, trials = None, (-1, -np.inf), 0
    sampled_tree = cKDTree(reference[rs])
    for flat in choices:
        if trials >= max_trials:
            break
        a, k = np.unravel_index(flat, distance.shape)
        if distance[a, k] > descriptor_tolerance:
            break
        checkpoint()
        b = neighbor[a, k]
        try:
            initial = fit_transform(moving[ms[mt[a]]], reference[rs[rt[b]]], max_iter=1, unit=unit, record_domain=False).model
        except AlignmentError:
            continue
        trials += 1
        transformed = initial.apply(moving[ms])
        d, j = sampled_tree.query(transformed, distance_upper_bound=tolerance)
        ok = np.isfinite(d)
        count = len(np.unique(j[ok]))
        score = (count, -float(np.median(d[ok])) if ok.any() else -np.inf)
        if score > best_score:
            best, best_score = initial, score
        if progress and trials % 25 == 0:
            progress(trials, max_trials)
        if count >= max(min_matches, int(.9*min(len(ms), len(rs)))):
            break
    if best is None or best_score[0] < min_matches:
        details=[]
        if moving_priority is None and reference_priority is None:
            details.append("No sampling priority was given: the spatial sample favours field edges, which rarely overlap "
                           "when the catalogs differ in size or depth. Rank both catalogs by magnitude.")
        for label,priority,selected in (("comparison",moving_priority,ms),("reference",reference_priority,rs)):
            if priority is not None:
                values=np.asarray(priority,float)[selected]
                common,counts=np.unique(values,return_counts=True)
                if len(common)==1:
                    details.append(f"All {len(values)} sampled {label} priorities equal {values[0]:g}; check whether this is a missing-value sentinel.")
                elif counts.max()>=max(3,.3*len(values)):
                    details.append(f"{counts.max()} of {len(values)} sampled {label} priorities equal {common[counts.argmax()]:g}; "
                                   "exclude this missing-value marker from the sampling priority.")
            elif reference_priority is not None or moving_priority is not None:
                details.append(f"The {label} catalog has no sampling priority; rank it by magnitude as well.")
        raise AlignmentError("No reliable triangle alignment. Review overlap and the sampling priorities on both catalogs; spatial or brightness samples may contain too few common stars. "+" ".join(details))
    return best, trials


def transform(catalog: Catalog, model: PlateTransform, *, columns=("x", "y"),
              output_columns=("x_aligned", "y_aligned")):
    """Return a new catalog with two model-transformed planar coordinate columns.

    Original columns, source rows and declared sky roles are retained. Rows without
    a position get missing values; output names must be distinct and absent.
    This function does not generate RA/Dec: use register_catalogs for catalog-level
    celestial output, or model.apply_sky for an attached TAN plane.
    """
    if len(output_columns) != 2 or len(set(output_columns)) != 2:
        raise AlignmentError("Supply two distinct output column names.")
    if set(output_columns) & set(catalog.table.columns):
        raise AlignmentError("Output columns already exist; choose new names.")
    frame = catalog.table.copy()
    result = model.apply(frame[list(columns)].to_numpy(float, na_value=np.nan))
    frame[output_columns[0]], frame[output_columns[1]] = result[:, 0], result[:, 1]
    metadata = {**catalog.metadata, "plate_transform": model.to_dict()}
    metadata["units"] = {**metadata.get("units", {}), output_columns[0]: model.unit, output_columns[1]: model.unit}
    return Catalog(frame, catalog.id_column, catalog.sky, catalog.source_id, catalog.source_rows, metadata)


@dataclass(frozen=True)
class TangentPlane:
    """Gnomonic plane centered on ICRS degrees, with XY measured in arcseconds.

    ``project`` accepts celestial degree arrays in the visible hemisphere;
    ``unproject`` accepts N-by-2 plane coordinates and returns RA/Dec degrees
    (missing values stay missing). The RA origin is normalized modulo 360.
    """
    ra_deg: float
    dec_deg: float

    def __post_init__(self):
        if not np.isfinite([self.ra_deg, self.dec_deg]).all() or not -90 <= self.dec_deg <= 90:
            raise AlignmentError("Invalid tangent point.")
        angle = float(self.ra_deg) % 360
        object.__setattr__(self, "ra_deg", 0. if angle >= 360 else angle)

    def project(self, ra_deg, dec_deg):
        """Project RA/Dec degree arrays to an N-by-2 TAN arcsecond array; reject coordinates beyond the visible hemisphere."""
        if (np.abs(np.asarray(dec_deg)) > 90).any():
            raise AlignmentError("Declination is outside [-90, 90] degrees.")
        ra, dec, r0, d0 = map(np.deg2rad, (np.asarray(ra_deg), np.asarray(dec_deg), self.ra_deg, self.dec_deg))
        dr = ra-r0
        denominator = np.sin(d0)*np.sin(dec)+np.cos(d0)*np.cos(dec)*np.cos(dr)
        if not np.isfinite(denominator).all() or (denominator <= 0).any():
            raise AlignmentError("TAN projection requires finite coordinates within the visible hemisphere.")
        x = np.cos(dec)*np.sin(dr)/denominator
        y = (np.cos(d0)*np.sin(dec)-np.sin(d0)*np.cos(dec)*np.cos(dr))/denominator
        return np.column_stack([x, y])*(180/np.pi)*3600

    def project_visible(self, ra_deg, dec_deg):
        """project(), with NaN for missing positions and for those beyond the visible hemisphere."""
        ra, dec = np.asarray(ra_deg, float), np.asarray(dec_deg, float)
        valid = np.isfinite(ra) & np.isfinite(dec) & (np.abs(dec) <= 90)
        r, d, r0, d0 = map(np.deg2rad, (ra[valid], dec[valid], self.ra_deg, self.dec_deg))
        valid[valid] = np.sin(d0)*np.sin(d)+np.cos(d0)*np.cos(d)*np.cos(r-r0) > 1e-6
        xy = np.full((len(ra), 2), np.nan)
        xy[valid] = self.project(ra[valid], dec[valid])
        return xy

    def unproject(self, points):
        """Invert N-by-2 TAN arcsecond coordinates to RA/Dec degrees, normalizing RA into [0,360)."""
        xy = _shaped(points)/3600*np.pi/180
        x, y = xy.T
        r0, d0 = np.deg2rad([self.ra_deg, self.dec_deg])
        denom = np.cos(d0)-y*np.sin(d0)
        ra = r0+np.arctan2(x, denom)
        dec = np.arctan2(np.sin(d0)+y*np.cos(d0), np.hypot(denom, x))
        return np.column_stack([np.rad2deg(ra) % 360, np.rad2deg(dec)])


def reference_plane(catalog):
    """project_sky for a catalog in which some positions are missing: (xy with NaN there, TangentPlane)."""
    ra, dec = catalog.coordinates_deg()
    valid = np.isfinite(ra) & np.isfinite(dec)
    if not valid.any():
        raise AlignmentError("No row of the reference has a sky position.")
    xy = np.full((len(ra), 2), np.nan)
    xy[valid], plane = project_sky(catalog if valid.all() else catalog.take(np.flatnonzero(valid)))
    return xy, plane


def project_sky(catalog, *, center=None):
    """Return ``(xy_arcsec, TangentPlane)`` for explicitly declared sky positions.

    ``center`` is an optional (RA, Dec) pair in degrees. Otherwise use the circular
    mean RA and median Dec. Empty, non-finite or unprojectable catalogs raise
    AlignmentError; units are converted by the catalog's SkyColumns declaration.
    """
    ra, dec = catalog.coordinates_deg()
    if not len(ra) or not np.isfinite(ra).all() or not np.isfinite(dec).all() or (np.abs(dec)>90).any():
        raise AlignmentError("Projection requires nonempty finite valid sky coordinates.")
    if center is None:
        angle = np.deg2rad(ra)
        center = (float(np.rad2deg(np.arctan2(np.sin(angle).mean(), np.cos(angle).mean())) % 360), float(np.median(dec)))
    plane = TangentPlane(*center)
    return plane.project(ra, dec), plane
