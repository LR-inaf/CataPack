"""Probabilistic, provider-agnostic counterpart model.

Design: docs/decisions/probabilistic-matching.md. For a *reference* source i and
a candidate *comparison* source k at offset d, the same-object offset follows a
bivariate Student-t (Gaussian when ν = ∞) with scale matrix Σ = s²(Σ_ref + Σ_cmp)
+ τ²I, truncated to the search radius; chance neighbours follow a Poisson process with the local
cross-density ρ_i. With LR = f/ρ and the prior π (fraction of reference sources
that have a counterpart), the Sutherland & Saunders / NWAY posterior is

    P(k | i) = π LR_ik / [(1 − π) + π Σ_l LR_il].

π, τ (per comparison-magnitude bin when no positional errors are declared) and,
with declared errors, their scale s are fitted by EM on the candidates
themselves. Nothing depends on a data provider: positions are required;
declared positional covariances (any form, see ``position_covariance``) and
comparison magnitudes are optional.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import ndimage
from scipy.optimize import minimize
from scipy.spatial import cKDTree
from scipy.special import gammaln

from .errors import CancelledError, CandidateLimitError, MatchError

TINY = np.finfo(float).tiny
GOLDEN = np.pi*(3-np.sqrt(5))
SEARCH_SIGMAS = 6.  # minimum search radius in units of the largest core scale
MAX_SEARCH_SIGMAS = 15.  # heavy tails: at most this many core scales
NU_GRID = (30., 10., 6., 4., 3., 2.5, 2., 1.5)  # Student-t degrees of freedom tried
MIN_TAIL_FIT = 300  # likely counterparts needed before the tail shape is fitted


def _check(cancel):
    if cancel is not None and cancel():
        raise CancelledError("Probabilistic matching cancelled.")


# ---------------------------------------------------------------- uncertainties

def position_covariance(form, *values, unit_factor=1., ra="cos_dec", dec_deg=None, percent=None):
    """Convert declared positional uncertainties to per-row covariances (xx, yy, xy).

    Forms and their values:

    - ``"axis"``: σx, σy and optionally ρ (per-axis standard deviations, correlation);
    - ``"circular"``: σ on both axes;
    - ``"radial_rms"``: σ_r, the radial RMS (σ = σ_r/√2);
    - ``"confidence"``: r, the radius containing ``percent`` % of a 2-D Gaussian;
    - ``"ellipse"``: a, b, PA (1σ semi-axes; position angle in degrees from +y,
      north, towards +x, east).

    unit_factor converts the values to the matching-plane unit. For sky offsets
    (x = east, y = north) ``ra`` declares the first value of "axis": "cos_dec"
    (σ(α cos δ)), "angle" (σ(α), multiplied by cos δ) or "time_seconds" (σ(α) in
    seconds of time: ×15 cos δ); the latter two need dec_deg. Non-finite or
    non-positive rows become NaN (the empirical model is used for them).
    """
    arrays = [np.asarray(v, float) for v in values]
    counts = {"axis": (2, 3), "circular": (1,), "radial_rms": (1,), "confidence": (1,), "ellipse": (3,)}
    if form not in counts or len(arrays) not in counts[form]:
        raise MatchError(f"Unknown error form {form!r} or wrong number of columns.")
    if form == "axis":
        sx, sy = arrays[0]*unit_factor, arrays[1]*unit_factor
        if ra != "cos_dec":
            if dec_deg is None or ra not in ("angle", "time_seconds"):
                raise MatchError("RA errors in angle or time need the declination and a known convention.")
            sx = sx*np.cos(np.deg2rad(np.asarray(dec_deg, float)))*(15. if ra == "time_seconds" else 1.)
        rho = np.clip(arrays[2], -.999, .999) if len(arrays) == 3 else np.zeros_like(sx)
        cov = np.column_stack([sx**2, sy**2, rho*sx*sy])
        bad = ~(np.isfinite(cov).all(axis=1) & (sx > 0) & (sy > 0))
    elif form == "ellipse":
        a, b, pa = arrays[0]*unit_factor, arrays[1]*unit_factor, np.deg2rad(arrays[2])
        # Major axis direction (sin PA, cos PA) in (x = east, y = north).
        u = np.column_stack([np.sin(pa), np.cos(pa)])
        cov = np.column_stack([a**2*u[:, 0]**2+b**2*u[:, 1]**2, a**2*u[:, 1]**2+b**2*u[:, 0]**2,
                               (a**2-b**2)*u[:, 0]*u[:, 1]])
        bad = ~(np.isfinite(cov).all(axis=1) & (a > 0) & (b > 0))
    else:
        sigma = arrays[0]*unit_factor
        if form == "radial_rms":
            sigma = sigma/np.sqrt(2)
        elif form == "confidence":
            if percent is None or not 0 < percent < 100:
                raise MatchError("A confidence radius needs its percentage (0–100).")
            sigma = sigma/np.sqrt(-2*np.log(1-percent/100))
        cov = np.column_stack([sigma**2, sigma**2, np.zeros_like(sigma)])
        bad = ~(np.isfinite(sigma) & (sigma > 0))
    cov[bad] = np.nan
    return cov


def coordinate_step(values):
    """Resolution of a coordinate column stored on a grid (e.g. single precision), else 0.

    Returns the grid step when the values take far fewer distinct values than rows and
    their spacings are (near-)integer multiples of one step, as for float32 RA/Dec
    (55 mas in RA near 180 degrees) or coordinates written with few decimals.
    """
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if len(v) < 50:
        return 0.
    unique = np.unique(v)
    if len(unique) > .9*len(v):
        return 0.  # effectively continuous: rounding is negligible next to the measurement scatter
    steps = np.diff(unique)
    steps = steps[steps > 0]
    smallest = np.quantile(steps, .01)
    base = float(np.mean(steps[steps <= 1.5*smallest]))  # printing may round the step itself
    ratio = steps/base
    return base if np.mean(np.abs(ratio-np.round(ratio)) < .2) > .9 else 0.


def rounding_covariance(step_x, step_y, mapping=None, xy=None):
    """Covariance (xx, yy, xy) of rounding to a grid of steps (step_x, step_y): step²/12 per axis.

    mapping/xy optionally carry it through a smooth transform (Jacobian at the centroid of xy).
    """
    cov = np.array([[step_x**2/12, 0., 0.]])
    if mapping is not None and xy is not None and (step_x or step_y):
        finite = np.asarray(xy, float)[np.isfinite(xy).all(axis=1)]
        centre = np.median(finite, axis=0)[None, :]
        cov = propagate_covariance(np.array([[step_x**2/12, step_y**2/12, 0.]]), mapping, centre,
                                   step=1e-4*max(float(np.max(np.ptp(finite, axis=0))), 1e-12))
        return cov[0]
    return np.array([step_x**2/12, step_y**2/12, 0.])


def sky_rounding(radec):
    """Rounding covariance (arcsec², east/north) of an RA/Dec degree array stored on a grid."""
    radec = np.asarray(radec, float)
    dec = np.nanmedian(radec[:, 1])
    return rounding_covariance(coordinate_step(radec[:, 0])*np.cos(np.deg2rad(dec))*3600,
                               coordinate_step(radec[:, 1])*3600)


def propagate_covariance(cov, mapping, xy, *, step=None):
    """Covariances through a smooth plane mapping: J Σ Jᵀ with a numerical Jacobian at xy.

    cov: N×3 (xx, yy, xy) in the input plane; mapping: callable N×2 → N×2.
    Rows with NaN stay NaN.
    """
    cov, xy = np.asarray(cov, float), np.asarray(xy, float)
    if step is None:
        finite = xy[np.isfinite(xy).all(axis=1)]
        extent = float(np.max(np.ptp(finite, axis=0))) if len(finite) else 0.
        size = float(np.max(np.abs(finite))) if len(finite) else 1.
        step = 1e-4*extent if extent > 0 else 1e-6*max(size, 1.)
    jac = np.empty((len(xy), 2, 2))
    for k in range(2):
        offset = np.zeros(2); offset[k] = step
        jac[:, :, k] = (mapping(xy+offset)-mapping(xy-offset))/(2*step)
    sigma = np.stack([np.column_stack([cov[:, 0], cov[:, 2]]), np.column_stack([cov[:, 2], cov[:, 1]])], axis=1)
    out = jac@sigma@np.transpose(jac, (0, 2, 1))
    return np.column_stack([out[:, 0, 0], out[:, 1, 1], out[:, 0, 1]])


# ---------------------------------------------------------------- geometry

class Footprint:
    """Occupancy grid of a catalog in a plane; enclosed holes are filled.

    The grid holds about ``per_cell`` sources per cell on average, so sparse
    outskirts are not mistaken for holes, while field edges and partial overlaps
    are followed.
    """

    def __init__(self, xy, *, per_cell=20):
        xy = np.asarray(xy, float)
        xy = xy[np.isfinite(xy).all(axis=1)]
        if len(xy) < 2:
            raise MatchError("A footprint needs at least two finite positions.")
        self.cells = int(np.clip(np.sqrt(len(xy)/per_cell), 2, 512))
        self.low = xy.min(axis=0)
        self.span = np.maximum(np.ptp(xy, axis=0), np.max(np.ptp(xy, axis=0))*1e-6+TINY)
        occupied = np.zeros((self.cells, self.cells), bool)
        cell = self._cell(xy)
        occupied[cell[:, 0], cell[:, 1]] = True
        self.occupied = ndimage.binary_fill_holes(occupied)
        self.area = float(self.occupied.sum()*np.prod(self.span/self.cells))

    def _cell(self, xy):
        return np.clip(np.floor((xy-self.low)/self.span*self.cells).astype(int), 0, self.cells-1)

    def inside(self, xy):
        xy = np.asarray(xy, float)
        flat = xy.reshape(-1, 2)
        within = np.isfinite(flat).all(axis=1) & ((flat >= self.low) & (flat <= self.low+self.span)).all(axis=1)
        cell = self._cell(np.where(np.isfinite(flat), flat, 0.))
        result = within & self.occupied[cell[:, 0], cell[:, 1]]
        return result.reshape(xy.shape[:-1])

    def fraction_in_disks(self, centers, radii, *, samples=64, batch=20000):
        """Fraction of each disk (center, radius) that lies inside the footprint."""
        j = np.arange(samples)+.5
        unit = np.column_stack([np.sqrt(j/samples)*np.cos(j*GOLDEN), np.sqrt(j/samples)*np.sin(j*GOLDEN)])
        out = np.empty(len(centers))
        for start in range(0, len(centers), batch):
            c, r = centers[start:start+batch], radii[start:start+batch]
            out[start:start+batch] = self.inside(c[:, None, :]+r[:, None, None]*unit[None]).mean(axis=1)
        return out


class PlanarGeometry:
    """Reference and comparison positions already in one declared plane."""

    def __init__(self, reference_xy, comparison_xy, unit):
        self.reference, self.comparison = (np.asarray(v, float) for v in (reference_xy, comparison_xy))
        if self.reference.ndim != 2 or self.reference.shape[1] != 2 or self.comparison.ndim != 2 or self.comparison.shape[1] != 2:
            raise MatchError("Planar positions must be N×2 arrays.")
        self.unit = unit
        self.ref_ok = np.isfinite(self.reference).all(axis=1)
        self.cmp_ok = np.isfinite(self.comparison).all(axis=1)
        self.ref_plane, self.cmp_plane = self.reference, self.comparison
        self._tree = None

    def tree(self):
        if self._tree is None:
            self._tree = cKDTree(self.comparison[self.cmp_ok])
        return self._tree

    def candidates(self, radius, *, max_candidates, workers=1, shift=(0., 0.)):
        """Candidate (reference, comparison) pairs within radius and their offsets comparison − reference."""
        rmap, cmap = np.flatnonzero(self.ref_ok), np.flatnonzero(self.cmp_ok)
        if not len(rmap) or not len(cmap):
            return np.empty(0, int), np.empty(0, int), np.empty((0, 2))
        query = self.reference[rmap]-np.asarray(shift)
        counts = self.tree().query_ball_point(query, radius, return_length=True, workers=workers)
        if counts.sum() > max_candidates:
            raise CandidateLimitError(f"More than {max_candidates:,} candidate pairs within {radius:.4g} {self.unit}; "
                                      "reduce the search radius or raise the candidate budget.")
        groups = self.tree().query_ball_point(query, radius, workers=workers)
        li = np.repeat(np.arange(len(rmap)), counts)
        ki = np.concatenate([np.asarray(g, int) for g in groups if len(g)]) if counts.sum() else np.empty(0, int)
        li, ki = rmap[li], cmap[ki]
        return li, ki, self.comparison[ki]+np.asarray(shift)-self.reference[li]


class SkyGeometry(PlanarGeometry):
    """ICRS degrees; offsets in each reference source's tangent plane, in arcsec.

    Densities and the footprint use one gnomonic plane centred on the reference
    catalog, which is adequate for fields up to tens of degrees.
    """

    def __init__(self, reference_radec, comparison_radec):
        from .alignment import TangentPlane
        ref, cmp = (np.asarray(v, float) for v in (reference_radec, comparison_radec))
        ok = np.isfinite(ref).all(axis=1)
        if not ok.any():
            raise MatchError("No finite reference coordinates.")
        vectors = self._vectors(ref[ok])
        center = vectors.mean(axis=0)
        ra0 = np.rad2deg(np.arctan2(center[1], center[0])) % 360
        dec0 = np.rad2deg(np.arcsin(np.clip(center[2]/np.linalg.norm(center), -1, 1)))
        plane = TangentPlane(float(ra0), float(dec0))
        largest = np.rad2deg(np.arccos(np.clip(vectors@(center/np.linalg.norm(center)), -1, 1))).max()
        if largest > 45:
            raise MatchError("The reference catalog spans more than 45° from its centre: match it in smaller fields.")
        self.radec = (ref, cmp)
        super().__init__(np.full_like(ref, np.nan), np.full_like(cmp, np.nan), "arcsec")
        self.ref_ok, self.cmp_ok = ok, np.isfinite(cmp).all(axis=1)
        front = np.zeros(len(cmp), bool)
        front[self.cmp_ok] = self._vectors(cmp[self.cmp_ok])@(center/np.linalg.norm(center)) > np.cos(np.deg2rad(80))
        self.cmp_finite = self.cmp_ok.copy()
        self.cmp_ok &= front
        self.ref_plane = np.full_like(ref, np.nan); self.cmp_plane = np.full_like(cmp, np.nan)
        self.ref_plane[ok] = plane.project(*ref[ok].T)
        self.cmp_plane[self.cmp_ok] = plane.project(*cmp[self.cmp_ok].T)
        self.ref_vec = np.full((len(ref), 3), np.nan); self.cmp_vec = np.full((len(cmp), 3), np.nan)
        self.ref_vec[ok] = vectors; self.cmp_vec[self.cmp_ok] = self._vectors(cmp[self.cmp_ok])

    @staticmethod
    def _vectors(radec):
        ra, dec = np.deg2rad(radec[:, 0]), np.deg2rad(radec[:, 1])
        return np.column_stack([np.cos(dec)*np.cos(ra), np.cos(dec)*np.sin(ra), np.sin(dec)])

    def tree(self):
        if self._tree is None:
            self._tree = cKDTree(self.cmp_vec[self.cmp_ok])
        return self._tree

    def local_offsets(self, li, ki, comparison_vectors=None):
        """Gnomonic offsets (east, north) of comparison k around reference i, in arcsec."""
        a = self.ref_vec[li]
        b = self.cmp_vec[ki] if comparison_vectors is None else comparison_vectors
        ra, dec = np.deg2rad(self.radec[0][li, 0]), np.deg2rad(self.radec[0][li, 1])
        east = np.column_stack([-np.sin(ra), np.cos(ra), np.zeros_like(ra)])
        north = np.column_stack([-np.sin(dec)*np.cos(ra), -np.sin(dec)*np.sin(ra), np.cos(dec)])
        depth = np.einsum("ij,ij->i", a, b)
        return np.column_stack([np.einsum("ij,ij->i", b, east), np.einsum("ij,ij->i", b, north)])/depth[:, None]*206264.80624709636

    def candidates(self, radius, *, max_candidates, workers=1, shift=(0., 0.)):
        rmap, cmap = np.flatnonzero(self.ref_ok), np.flatnonzero(self.cmp_ok)
        if not len(rmap) or not len(cmap):
            return np.empty(0, int), np.empty(0, int), np.empty((0, 2))
        query = self.ref_vec[rmap]
        if any(shift):
            # Null tests: move the reference positions instead (equivalent, and cheap).
            dx, dy = np.asarray(shift)/206264.80624709636
            ra, dec = np.deg2rad(self.radec[0][rmap, 0]), np.deg2rad(self.radec[0][rmap, 1])
            east = np.column_stack([-np.sin(ra), np.cos(ra), np.zeros_like(ra)])
            north = np.column_stack([-np.sin(dec)*np.cos(ra), -np.sin(dec)*np.sin(ra), np.cos(dec)])
            query = query-dx*east-dy*north
            query /= np.linalg.norm(query, axis=1)[:, None]
        chord = 2*np.sin(np.deg2rad(radius/3600)/2)
        counts = self.tree().query_ball_point(query, chord, return_length=True, workers=workers)
        if counts.sum() > max_candidates:
            raise CandidateLimitError(f"More than {max_candidates:,} candidate pairs within {radius:.4g} arcsec; "
                                      "reduce the search radius or raise the candidate budget.")
        groups = self.tree().query_ball_point(query, chord, workers=workers)
        li = np.repeat(np.arange(len(rmap)), counts)
        ki = np.concatenate([np.asarray(g, int) for g in groups if len(g)]) if counts.sum() else np.empty(0, int)
        offsets = self.local_offsets(rmap[li], cmap[ki])
        if any(shift):
            offsets = offsets+np.asarray(shift)
        return rmap[li], cmap[ki], offsets


def cross_density(geometry, *, k=30, footprint=None, floor=.1):
    """Local comparison density around every reference source (per unit area of the plane).

    k-nearest-neighbour estimate (k−1.5)/(area), where the area of the disk
    reaching the k-th comparison neighbour is reduced to the part inside the
    comparison footprint, so field edges and partial overlaps do not dilute it.
    The −1.5 approximately removes the counterpart itself. Densities are floored
    at ``floor`` × the global value.
    """
    ref, cmp = geometry.ref_plane, geometry.cmp_plane
    good_cmp = cmp[np.isfinite(cmp).all(axis=1)]
    footprint = footprint or Footprint(good_cmp)
    k = int(min(k, len(good_cmp)))
    if k < 3:
        raise MatchError("The comparison catalog needs at least three valid positions.")
    density = np.full(len(ref), np.nan)
    ok = np.isfinite(ref).all(axis=1)
    radius = cKDTree(good_cmp).query(ref[ok], k=[k])[0][:, 0]
    fraction = np.maximum(footprint.fraction_in_disks(ref[ok], radius), .05)
    density[ok] = (k-1.5)/(np.pi*np.maximum(radius, TINY)**2*fraction)
    overall = len(good_cmp)/max(footprint.area, TINY)
    return np.maximum(density, floor*overall), footprint, overall


# ---------------------------------------------------------------- model

def _group_logsumexp(values, groups, size):
    """log Σ exp(values) per group index (−inf where a group is empty)."""
    out = np.full(size, -np.inf)
    if not len(values):
        return out
    peak = np.full(size, -np.inf)
    np.maximum.at(peak, groups, values)
    total = np.zeros(size)
    np.add.at(total, groups, np.exp(values-peak[groups]))
    filled = total > 0
    out[filled] = peak[filled]+np.log(total[filled])
    return out


@dataclass
class _Candidates:
    li: np.ndarray
    ki: np.ndarray
    d: np.ndarray
    declared: np.ndarray | None  # summed declared covariance (xx, yy, xy) or None
    has_declared: np.ndarray    # bool per candidate
    bin: np.ndarray             # comparison-magnitude bin per candidate
    log_density: np.ndarray     # log ρ of each candidate's reference source


@dataclass
class CounterpartModel:
    """Fitted parameters of the counterpart mixture (all lengths in the plane unit)."""
    prior: float
    tau: np.ndarray            # empirical σ per magnitude bin (rows without declared errors)
    bin_edges: np.ndarray      # comparison-magnitude bin edges (len(tau)+1; ±inf at the ends)
    scale: float = 1.          # s: multiplier of declared errors
    systematic: float = 0.     # τ added to declared errors
    radius: float = np.nan
    nu: float = np.inf         # Student-t degrees of freedom (∞: Gaussian)
    tau_floor: float = 0.      # lower bound of τ (coordinate resolution; avoids a collapse on copies)
    rounding: np.ndarray = field(default_factory=lambda: np.zeros(3))  # fixed (xx, yy, xy) from coordinate grids
    # Shape of the empirical scatter: a 2×2 matrix (xx, yy, xy) with unit determinant, so that
    # τ²·shape is an ellipse of the same area as the circle τ²I. Fitted only when anisotropic=True.
    shape: np.ndarray = field(default_factory=lambda: np.array([1., 1., 0.]))
    anisotropic: bool = False

    def copy(self, **changes):
        values = dict(prior=self.prior, tau=self.tau.copy(), bin_edges=self.bin_edges, scale=self.scale,
                      systematic=self.systematic, radius=self.radius, nu=self.nu, tau_floor=self.tau_floor,
                      rounding=self.rounding, shape=self.shape.copy(), anisotropic=self.anisotropic)
        values.update(changes)
        return CounterpartModel(**values)

    def radial_cdf(self, u):
        """Fraction of same-object offsets within normalized distance u (Mahalanobis radius)."""
        u2 = np.asarray(u, float)**2
        if np.isinf(self.nu):
            return -np.expm1(-u2/2)
        return 1-(1+u2/self.nu)**(-self.nu/2)

    def tail_radius(self, fraction=.99):
        """Normalized distance containing ``fraction`` of the same-object offsets."""
        if np.isinf(self.nu):
            return float(np.sqrt(-2*np.log(1-fraction)))
        return float(np.sqrt(self.nu*((1-fraction)**(-2/self.nu)-1)))

    def covariance(self, c):
        q, s = self.rounding, self.shape
        empirical = self.tau[c.bin]**2
        # Rows with declared errors use an isotropic systematic term; the others the (shaped) empirical scatter.
        xx = np.where(c.has_declared, self.systematic**2, empirical*s[0])
        yy = np.where(c.has_declared, self.systematic**2, empirical*s[1])
        xy = np.where(c.has_declared, 0., empirical*s[2])
        if c.declared is not None:
            declared = np.where(c.has_declared[:, None], np.nan_to_num(c.declared), 0.)
            s2 = self.scale**2
            xx, yy, xy = s2*declared[:, 0]+xx, s2*declared[:, 1]+yy, s2*declared[:, 2]+xy
        # Coordinate rounding bounds the scatter of each axis from below. It is not added: the
        # rounding of two catalogs on one grid is not independent of offsets much smaller than
        # the step (they then differ by 0 or one step), and the fitted scatter already contains it.
        return np.column_stack([np.maximum(xx, q[0]), np.maximum(yy, q[1]), xy])

    def log_f(self, c, radius):
        """Log density of the truncated same-object offset distribution."""
        cov = self.covariance(c)
        a, b, xy = cov.T
        det = np.maximum(a*b-xy**2, TINY)
        dx, dy = c.d.T
        mahalanobis = (b*dx**2-2*xy*dx*dy+a*dy**2)/det
        largest = (a+b)/2+np.sqrt(((a-b)/2)**2+xy**2)
        inside = np.maximum(self.radial_cdf(radius/np.sqrt(largest)), TINY)
        if np.isinf(self.nu):
            core = -np.log(2*np.pi)-.5*mahalanobis
        else:
            nu = self.nu
            core = gammaln((nu+2)/2)-gammaln(nu/2)-np.log(nu*np.pi)-(nu+2)/2*np.log1p(mahalanobis/nu)
        return core-.5*np.log(det)-np.log(inside), mahalanobis, cov


def _posterior(model, c, radius, n_reference):
    log_f, mahalanobis, cov = model.log_f(c, radius)
    log_lr = log_f-c.log_density
    pi = model.prior
    pooled = _group_logsumexp(log_lr, c.li, n_reference)
    log_norm = np.logaddexp(np.log1p(-pi), np.log(pi)+pooled)  # per reference source
    probability = np.exp(np.log(pi)+log_lr-log_norm[c.li])
    return probability, log_lr, log_norm, mahalanobis, cov


def _truncation_factor(x):
    """E[d²|d<R]/(2τ²) for an isotropic 2-D Gaussian truncated at R, x = R²/2τ²."""
    x = np.asarray(x, float)
    with np.errstate(over="ignore", invalid="ignore"):
        tail = np.where(x > 50, 0., x*np.exp(-x)/np.maximum(-np.expm1(-x), TINY))
    return np.maximum(1-tail, 1e-3)


def _fit(c, n_reference, in_footprint, radius, model, *, calibrate=True, max_iter=200, tol=1e-7, cancel=None):
    """EM for π, τ (per bin) and, with declared errors, (s, τ_sys)."""
    n_footprint = max(int(in_footprint.sum()), 1)
    weight_ok = in_footprint[c.li]
    previous = -np.inf
    for iteration in range(1, max_iter+1):
        _check(cancel)
        probability, _, log_norm, mahalanobis, _ = _posterior(model, c, radius, n_reference)
        loglik = float(log_norm[in_footprint].sum())
        model.prior = float(np.clip(probability[weight_ok].sum()/n_footprint, 1e-4, 1-1e-4))
        if calibrate:
            plain = ~c.has_declared
            # Student-t as a scale mixture of Gaussians: E-step weights (ν+2)/(ν+m).
            latent = 1. if np.isinf(model.nu) else (model.nu+2)/(model.nu+mahalanobis)
            weight = probability*latent
            moments = np.column_stack([c.d[:, 0]**2, c.d[:, 1]**2, c.d[:, 0]*c.d[:, 1]])
            if model.anisotropic and probability[plain].sum() > 30:
                # Shape: pooled second moments minus the known rounding, scaled to unit determinant.
                pooled = (weight[plain, None]*moments[plain]).sum(axis=0)/probability[plain].sum()
                matrix = np.array([[pooled[0], pooled[2]], [pooled[2], pooled[1]]])
                values, vectors = np.linalg.eigh(matrix)
                values = np.maximum(values, max(model.tau_floor**2, 1e-6*max(values.max(), TINY)))
                matrix = (vectors*values)@vectors.T/np.sqrt(np.prod(values))
                model.shape = np.array([matrix[0, 0], matrix[1, 1], matrix[0, 1]])
            s = model.shape
            inverse = np.array([s[1], s[0], -s[2]])/max(s[0]*s[1]-s[2]**2, TINY)  # det(shape) = 1
            # E[dᵀ S⁻¹ d]/2 = τ² for each bin (rounding is a floor in covariance(), not subtracted here).
            quadratic = moments@np.array([inverse[0], inverse[1], 2*inverse[2]])
            for b in range(len(model.tau)):
                sel = plain & (c.bin == b)
                w = probability[sel].sum()
                if w > 5:
                    raw = float((weight*quadratic)[sel].sum()/(2*w))
                    if np.isinf(model.nu):
                        raw /= _truncation_factor(radius**2/(2*max(model.tau[b]**2, TINY)))
                    model.tau[b] = max(np.sqrt(raw), model.tau_floor)
            if c.has_declared.any():
                sel = c.has_declared
                sub = _Candidates(c.li[sel], c.ki[sel], c.d[sel], c.declared[sel], sel[sel], c.bin[sel], c.log_density[sel])
                w = probability[sel]
                if w.sum() > 5:
                    def objective(theta):
                        trial = model.copy(scale=float(np.exp(theta[0])), systematic=float(np.exp(theta[1])))
                        return -float(w@trial.log_f(sub, radius)[0])
                    start = np.log([model.scale, max(model.systematic, 1e-6*radius)])
                    best = minimize(objective, start, method="L-BFGS-B",
                                    bounds=[(np.log(.1), np.log(10.)), (np.log(1e-6*radius), np.log(radius))])
                    model.scale, model.systematic = (float(v) for v in np.exp(best.x))
        if abs(loglik-previous) <= tol*max(1., abs(loglik)):
            return iteration, loglik
        previous = loglik
    return max_iter, previous


@dataclass
class ProbabilisticMatch:
    """Fitted counterpart model, candidate posteriors and diagnostics.

    ``candidates`` columns: reference_index, comparison_index, dx, dy (comparison
    − reference, plane unit), distance, sigma_used (equivalent per-axis σ),
    normalized_distance (Mahalanobis), log_lr, probability (one-sided posterior
    P(k|i)), probability_two_sided (after competition on the comparison side),
    assigned (one-to-one by descending two-sided probability).
    """
    candidates: pd.DataFrame
    model: CounterpartModel
    unit: str
    radius: float
    density: np.ndarray = field(repr=False)
    in_footprint: np.ndarray = field(repr=False)
    overall_density: float
    calibrated: bool
    iterations: int
    loglik: float
    warnings: list
    _geometry: object = field(repr=False, default=None)
    _context: dict = field(repr=False, default_factory=dict)

    # -- acceptance -------------------------------------------------------------
    def accept(self, alpha=.01):
        """Accept the largest set of assigned pairs whose expected false fraction is ≤ alpha.

        Returns a boolean mask over ``candidates``, the posterior threshold and the
        expected number of false matches Σ(1 − P) among the accepted pairs.
        """
        if not 0 < alpha < 1:
            raise MatchError("alpha (the expected false-match fraction) must be between 0 and 1.")
        return _accept(self.candidates, alpha)

    def acceptance_curve(self, alphas=(.001, .003, .01, .03, .1)):
        """Accepted pairs and expected false matches for several alpha values."""
        rows = []
        for alpha in alphas:
            mask, threshold, false = self.accept(alpha)
            rows.append({"alpha": alpha, "accepted": int(mask.sum()), "expected_false": false, "threshold": threshold})
        return pd.DataFrame(rows)

    # -- diagnostics ------------------------------------------------------------
    @property
    def sigma(self):
        """Core scale of the same-object offsets per axis (σ for a Gaussian; median over likely pairs)."""
        likely = self.candidates.probability > .5
        values = self.candidates.sigma_used[likely] if likely.any() else self.candidates.sigma_used
        return float(np.median(values)) if len(values) else float(np.max(self.model.tau))

    @property
    def expected_counterparts(self):
        return float(self.candidates.probability[self.in_footprint[self.candidates.reference_index]].sum())

    def histogram(self, bins=40):
        """Observed normalized distances with the fitted same-object and chance components."""
        c = self.candidates
        upper = min(self.radius/max(self.sigma, TINY), MAX_SEARCH_SIGMAS)
        edges = np.linspace(0, upper, bins+1)
        observed = np.histogram(c.normalized_distance, edges)[0]
        # Same-object: the fitted radial distribution of normalized distances, weighted by the posteriors.
        cdf = self.model.radial_cdf(edges)
        true = c.probability.sum()*np.diff(cdf)/self.model.radial_cdf(self.radius/max(self.sigma, TINY))
        # Chance: Poisson with density ρ_i over the σ-scaled annulus of each reference source.
        sigma_ref = np.full(len(self.density), self.sigma)
        has = c.groupby("reference_index").sigma_used.median()
        sigma_ref[has.index.to_numpy()] = has.to_numpy()
        valid = np.isfinite(self.density) & self.in_footprint
        per_unit = float(np.sum(self.density[valid]*np.pi*sigma_ref[valid]**2))
        chance = per_unit*np.diff(edges**2)
        return pd.DataFrame({"low": edges[:-1], "high": edges[1:], "observed": observed,
                             "expected_true": true, "expected_chance": chance})

    def null_test(self, alpha=.01, *, shifts=8):
        """Accept pairs after shifting the comparison catalog by several search radii.

        No true counterpart survives the shift, so every assigned pair at or above the
        real acceptance's probability threshold is a chance acceptance under the
        fitted model. The mean count, rescaled to the
        reference sources that are free to be matched by chance, is reported next
        to the model's own expectation Σ(1 − P).
        """
        geometry = self._geometry
        if geometry is None:
            raise MatchError("This result has no geometry for a null test.")
        mask, threshold, expected = self.accept(alpha)
        counts = []
        distance = 3*self.radius
        for j in range(shifts):
            angle = 2*np.pi*(j+.5)/shifts
            shift = distance*np.array([np.cos(angle), np.sin(angle)])
            frame, _ = _evaluate(geometry, self.model, self.radius, self.density, self._context, shift=shift)
            # The same rule as the real acceptance: assigned pairs at or above its probability threshold.
            accepted = (frame.assigned & (frame.probability_two_sided >= threshold)).to_numpy() if mask.any() else []
            counts.append(int(np.sum(accepted)))
        n_free = max(float(self.in_footprint.sum())-float(mask.sum()), 0.)
        rescale = n_free/max(float(self.in_footprint.sum()), 1.)
        return {"alpha": alpha, "shift": distance, "shifts": shifts, "accepted_per_shift": counts,
                "null_accepted": float(np.mean(counts))*rescale, "model_expected_false": expected,
                "accepted": int(mask.sum()), "threshold": threshold}

    def _shape_matrix(self):
        s = self.model.shape
        return np.array([[s[0], s[2]], [s[2], s[1]]])

    def summary(self):
        tau = [float(v) for v in self.model.tau]
        return {"unit": self.unit, "radius": self.radius, "prior": self.model.prior, "sigma": self.sigma,
                "tail_nu": None if np.isinf(self.model.nu) else self.model.nu,
                "rounding_sigma": [float(np.sqrt(v)) for v in self.model.rounding[:2]],
                "scatter_axis_ratio": float(np.sqrt(np.max(np.linalg.eigvalsh(self._shape_matrix()))/
                                                    np.min(np.linalg.eigvalsh(self._shape_matrix())))),
                "tau_by_magnitude": tau, "magnitude_edges": [float(v) for v in self.model.bin_edges[1:-1]],
                "error_scale": self.model.scale, "error_systematic": self.model.systematic,
                "expected_counterparts": self.expected_counterparts,
                "reference_in_footprint": int(self.in_footprint.sum()), "candidates": len(self.candidates),
                "overall_density": self.overall_density, "calibrated": self.calibrated,
                "iterations": self.iterations, "warnings": list(self.warnings)}


def _accept(frame, alpha):
    assigned = frame.assigned.to_numpy()
    p = frame.probability_two_sided.to_numpy()
    order = np.flatnonzero(assigned)
    order = order[np.argsort(-p[order], kind="stable")]
    false = np.cumsum(1-p[order])
    ok = false <= alpha*np.arange(1, len(order)+1)
    n = int(np.flatnonzero(ok)[-1]+1) if ok.any() else 0
    mask = np.zeros(len(frame), bool)
    mask[order[:n]] = True
    threshold = float(p[order[n-1]]) if n else 1.
    return mask, threshold, float(false[n-1]) if n else 0.


def _two_sided(li, ki, probability, none, n_comparison, *, max_iter=100):
    """Scale posteriors so no comparison source is claimed more than once in expectation.

    Rows (reference sources, with their no-counterpart term) sum to one; columns
    (comparison sources) sum to at most one. Mass removed from a crowded column
    is redistributed over the rest of each row (its no-counterpart term and its
    other candidates), as in Sinkhorn scaling.
    """
    p, none = probability.copy(), none.copy()
    for _ in range(max_iter):
        column = np.bincount(ki, weights=p, minlength=n_comparison)
        over = column > 1+1e-9
        if not over[ki].any():
            break
        p = np.where(over[ki], p/column[ki], p)
        row = np.bincount(li, weights=p, minlength=len(none))+none
        p, none = p/row[li], none/row
    else:
        # Not converged: enforce the column bound (rows then sum to less than one).
        column = np.bincount(ki, weights=p, minlength=n_comparison)
        p = p/np.maximum(column[ki], 1.)
    return p


def _assign(li, ki, p):
    """Greedy one-to-one assignment by descending probability (ties: indices)."""
    order = np.lexsort((ki, li, -p))
    used_l, used_k = set(), set()
    assigned = np.zeros(len(p), bool)
    for pos in order:
        if p[pos] <= 0:
            break
        a, b = int(li[pos]), int(ki[pos])
        if a not in used_l and b not in used_k:
            assigned[pos] = True; used_l.add(a); used_k.add(b)
    return assigned


def _evaluate(geometry, model, radius, density, context, *, shift=(0., 0.)):
    li, ki, d = geometry.candidates(radius, max_candidates=context["max_candidates"], workers=context["workers"],
                                    shift=shift)
    c = _make_candidates(li, ki, d, density, context, model.bin_edges)
    n_ref = len(density)
    probability, log_lr, log_norm, mahalanobis, cov = _posterior(model, c, radius, n_ref)
    none = np.exp(np.log1p(-model.prior)-log_norm)
    two = _two_sided(li, ki, probability, none, context["n_comparison"])
    frame = pd.DataFrame({"reference_index": li, "comparison_index": ki, "dx": d[:, 0], "dy": d[:, 1],
                          "distance": np.hypot(d[:, 0], d[:, 1]),
                          "sigma_used": np.sqrt(np.sqrt(np.maximum(cov[:, 0]*cov[:, 1]-cov[:, 2]**2, 0))),
                          "normalized_distance": np.sqrt(mahalanobis), "log_lr": log_lr,
                          "probability": probability, "probability_two_sided": two})
    frame["assigned"] = _assign(li, ki, two)
    return frame, c


def _make_candidates(li, ki, d, density, context, edges):
    ref_cov, cmp_cov, mag = context["reference_cov"], context["comparison_cov"], context["comparison_mag"]
    declared = None
    has = np.zeros(len(li), bool)
    if ref_cov is not None or cmp_cov is not None:
        parts = [cov[idx] for cov, idx in ((ref_cov, li), (cmp_cov, ki)) if cov is not None]
        valid = np.all([np.isfinite(p).all(axis=1) for p in parts], axis=0)
        declared = np.sum([np.nan_to_num(p) for p in parts], axis=0)
        has = valid
    if mag is None or len(edges) <= 2:
        bins = np.zeros(len(li), int)
    else:
        m = mag[ki]
        bins = np.clip(np.searchsorted(edges, m, side="right")-1, 0, len(edges)-2)
        bins = np.where(np.isfinite(m), bins, context.get("default_bin", 0))
    return _Candidates(li, ki, d, declared, has, bins, np.log(density[li]))


def fit_counterparts(geometry, *, radius, sigma=None, reference_cov=None, comparison_cov=None,
                     comparison_mag=None, magnitude_bins="auto", tails="auto", k=30, max_candidates=5_000_000,
                     workers=1, cancel=None, min_counterparts=30, rounding=None):
    """Fit the counterpart model on a geometry and return a ProbabilisticMatch.

    radius: initial search radius (plane unit), generous; the final search radius
    is 6 σ of the fitted core (not larger than ``radius`` unless the fit needs it,
    then the search is repeated once with the larger radius).
    sigma: optional starting σ (e.g. from the alignment); without enough likely
    counterparts (< min_counterparts) it is used as given and nothing is calibrated.
    reference_cov / comparison_cov: optional N×3 covariances (xx, yy, xy) in the
    plane unit (see position_covariance); rows of NaN use the empirical σ.
    comparison_mag: optional comparison magnitudes (or any brightness measure);
    without declared errors σ is then fitted per quantile bin.
    tails: "auto" fits Student-t tails (ν from a grid, by likelihood) when there are
    at least 300 likely counterparts and the gain is clear; "gaussian" never does.
    The search radius then grows to contain 99% of the fitted tail (6–15 core scales).
    rounding: optional fixed covariance (xx, yy, xy) of coordinate rounding, summed over both
    catalogs in the plane unit (see coordinate_step, sky_rounding). Coordinates stored on a grid,
    e.g. single-precision RA, make true pairs differ by whole grid steps; without it such pairs
    look like outliers.
    """
    if not np.isfinite(radius) or radius <= 0:
        raise MatchError("The initial search radius must be positive.")
    density, footprint, overall = cross_density(geometry, k=k)
    in_footprint = np.zeros(len(density), bool)
    ok = np.isfinite(geometry.ref_plane).all(axis=1)
    in_footprint[ok] = footprint.inside(geometry.ref_plane[ok])
    n_cmp = len(geometry.cmp_plane)
    for name, cov, n in (("reference", reference_cov, len(density)), ("comparison", comparison_cov, n_cmp)):
        if cov is not None and np.shape(cov) != (n, 3):
            raise MatchError(f"{name} covariances must be an N×3 array (xx, yy, xy) aligned with the catalog.")
    mag = None if comparison_mag is None else np.asarray(comparison_mag, float)
    if mag is not None and mag.shape != (n_cmp,):
        raise MatchError("Comparison magnitudes must be aligned with the comparison catalog.")
    context = {"reference_cov": None if reference_cov is None else np.asarray(reference_cov, float),
               "comparison_cov": None if comparison_cov is None else np.asarray(comparison_cov, float),
               "comparison_mag": mag, "max_candidates": max_candidates, "workers": workers, "n_comparison": n_cmp}
    warnings = []
    rounding = np.zeros(3) if rounding is None else np.asarray(rounding, float).reshape(3)
    if not np.isfinite(rounding).all() or rounding[0] < 0 or rounding[1] < 0:
        raise MatchError("rounding must be a finite covariance (xx, yy, xy).")
    if rounding[:2].max() > 0:
        warnings.append(f"Coordinates are stored on a grid (steps up to {np.sqrt(6*rounding[:2].max()):.3g} "
                        f"{geometry.unit} between the two catalogs): pairs one step apart are kept plausible.")
    li, ki, d = geometry.candidates(radius, max_candidates=max_candidates, workers=workers)
    if sigma is None or not np.isfinite(sigma) or sigma <= 0:
        nearest = pd.Series(np.hypot(*d.T)).groupby(li).min().to_numpy() if len(li) else np.array([radius/4])
        sigma = float(np.clip(np.median(nearest)/1.1774, radius/50, radius/3))
    edges = np.array([-np.inf, np.inf])
    # τ cannot fall below the coordinate resolution (quantized positions differ by multiples of it;
    # two independent roundings add 2/12 of its square per axis) nor collapse on identical copies.
    nonzero = np.abs(d[d != 0])
    resolution = float(nonzero.min()) if len(nonzero) else 0.
    quantized = (resolution > 1e-3*radius and len(nonzero) >= 20 and
                 np.allclose(nonzero/resolution, np.round(nonzero/resolution), atol=1e-6))
    floor = max(1e-4*radius, resolution/np.sqrt(6) if quantized else 0.)
    if len(d) and np.mean(np.all(d == 0, axis=1)) > .1:
        warnings.append(f"{np.mean(np.all(d == 0, axis=1)):.0%} of the candidates have identical positions "
                        "(copies or quantized coordinates); σ is not allowed below "
                        f"{floor:.3g} {geometry.unit}.")
    sigma = max(float(sigma), floor)
    model = CounterpartModel(.5, np.array([float(sigma)]), edges, 1., float(sigma)*.1, radius, tau_floor=floor, rounding=rounding)
    c = _make_candidates(li, ki, d, density, context, edges)
    iterations, loglik = _fit(c, len(density), in_footprint, radius, model, calibrate=True, cancel=cancel)
    expected = float(_posterior(model, c, radius, len(density))[0][in_footprint[c.li]].sum())
    calibrated = expected >= min_counterparts
    if not calibrated:
        model = CounterpartModel(.5, np.array([float(sigma)]), edges, 1., float(sigma)*.1, radius, tau_floor=floor, rounding=rounding)
        iterations, loglik = _fit(c, len(density), in_footprint, radius, model, calibrate=False, cancel=cancel)
        warnings.append(f"Only about {expected:.0f} likely counterparts: σ was not calibrated from the data "
                        f"(σ = {sigma:.4g} {geometry.unit} used as given).")
    # Final search radius: 6 σ of the widest core (rounding included).
    core = float(np.sqrt(max(np.max(model.tau)**2, rounding[:2].max()))) if not c.has_declared.any() else float(np.quantile(
        np.sqrt(np.sqrt(np.maximum(np.prod(model.covariance(c)[:, :2], axis=1)-model.covariance(c)[:, 2]**2, 0))), .99))
    if c.has_declared.any() and (~c.has_declared).any():
        core = max(core, float(np.sqrt(max(np.max(model.tau)**2, rounding[:2].max()))))
    final_radius = SEARCH_SIGMAS*core
    if final_radius > radius*1.001:
        warnings.append(f"The initial search radius {radius:.4g} {geometry.unit} is below 6σ "
                        f"({final_radius:.4g}); the search was repeated with the larger radius.")
    model.radius = final_radius
    c_bins = edges
    if calibrated and mag is not None and not c.has_declared.all():
        # Magnitude-dependent σ: quantile bins of the likely counterparts' magnitudes.
        li, ki, d = geometry.candidates(final_radius, max_candidates=max_candidates, workers=workers)
        c = _make_candidates(li, ki, d, density, context, edges)
        p = _posterior(model, c, final_radius, len(density))[0]
        m = mag[ki]
        likely = (p > .5) & np.isfinite(m) & ~c.has_declared
        n_bins = int(np.clip(likely.sum()//300, 1, 6)) if magnitude_bins == "auto" else int(magnitude_bins)
        if n_bins > 1 and likely.sum() < 30*n_bins:
            warnings.append(f"Too few likely counterparts without declared errors for {n_bins} magnitude bins; "
                            "one σ is used.")
            n_bins = 1
        if n_bins > 1:
            inner = np.unique(np.quantile(m[likely], np.linspace(0, 1, n_bins+1)[1:-1]))
            c_bins = np.r_[-np.inf, inner, np.inf]
            context["default_bin"] = int(np.searchsorted(c_bins, np.median(m[likely]), side="right")-1)
            model = CounterpartModel(model.prior, np.full(len(c_bins)-1, float(np.max(model.tau))), c_bins,
                                     model.scale, model.systematic, final_radius, tau_floor=floor, rounding=rounding)
    li, ki, d = geometry.candidates(final_radius, max_candidates=max_candidates, workers=workers)
    c = _make_candidates(li, ki, d, density, context, c_bins)
    iterations, loglik = _fit(c, len(density), in_footprint, final_radius, model, calibrate=calibrated, cancel=cancel)
    expected = float(_posterior(model, c, final_radius, len(density))[0][in_footprint[c.li]].sum())
    if calibrated and expected >= MIN_TAIL_FIT and (~c.has_declared).sum() >= MIN_TAIL_FIT:
        # Elliptical scatter (e.g. elongated PSFs, axis-dependent rounding): kept only for a clear gain.
        trial = model.copy(anisotropic=True)
        _, trial_loglik = _fit(c, len(density), in_footprint, final_radius, trial, calibrate=True, cancel=cancel)
        if trial_loglik > loglik+2:
            model, loglik = trial, trial_loglik
    if calibrated and tails == "auto" and expected >= MIN_TAIL_FIT:
        # Heavier tails than Gaussian (blends, proper motions, centroid outliers): choose ν by likelihood,
        # with the same candidates; keep the Gaussian unless the gain is clear (Δ log L > 2).
        best, best_loglik, gaussian_loglik = model, loglik, loglik
        trial = model
        for nu in NU_GRID:
            trial = trial.copy(nu=nu)
            _, trial_loglik = _fit(c, len(density), in_footprint, final_radius, trial, calibrate=True, cancel=cancel)
            if trial_loglik > best_loglik:
                best, best_loglik = trial.copy(), trial_loglik
        if best_loglik > gaussian_loglik+2:
            model, loglik = best, best_loglik
            scales = np.sqrt(np.sqrt(np.maximum(np.prod(model.covariance(c)[:, :2], axis=1)-model.covariance(c)[:, 2]**2, 0)))
            tail_radius = float(np.clip(model.tail_radius(.99), SEARCH_SIGMAS, MAX_SEARCH_SIGMAS)*np.quantile(scales, .99))
            if tail_radius > final_radius:
                final_radius = tail_radius
                li, ki, d = geometry.candidates(final_radius, max_candidates=max_candidates, workers=workers)
                c = _make_candidates(li, ki, d, density, context, c_bins)
                iterations, loglik = _fit(c, len(density), in_footprint, final_radius, model, cancel=cancel)
            model.radius = final_radius
    elif tails not in ("auto", "gaussian"):
        raise MatchError("tails must be 'auto' or 'gaussian'.")
    frame, _ = _evaluate(geometry, model, final_radius, density, context)
    if calibrated and model.prior > .98:
        warnings.append("Almost every reference source has a counterpart: the prior is at its bound.")
    if (~in_footprint & ok).mean() > .5:
        warnings.append("Most reference sources lie outside the comparison footprint.")
    return ProbabilisticMatch(frame, model, geometry.unit, final_radius, density, in_footprint, overall, calibrated,
                              iterations, loglik, warnings, geometry, context)


def counterparts_planar(reference_xy, comparison_xy, *, radius, unit="pixel", **options):
    """Fit the counterpart model on positions in one declared plane (see fit_counterparts)."""
    return fit_counterparts(PlanarGeometry(reference_xy, comparison_xy, unit), radius=radius, **options)


def counterparts_sky(reference_radec, comparison_radec, *, radius_arcsec, **options):
    """Fit the counterpart model on ICRS degrees; offsets and σ are in arcsec (east, north)."""
    return fit_counterparts(SkyGeometry(reference_radec, comparison_radec), radius=radius_arcsec, **options)
