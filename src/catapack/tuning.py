"""Data-driven alignment settings: the two-pass Auto-align.

Pass 1 finds a robust affine registration with an escalating initialization
ladder and checks it against chance coincidences. From its pairs, the polynomial
degree is chosen by spatial (checkerboard) cross-validation with the
one-standard-error rule, the refinement tolerance is set from held-out
residuals, and the outlier-rejection method from the measured contamination.
Pass 2 refines the registration with those settings. Nothing here depends on a
data provider: only positions, optional sampling priorities and the declared
reference-plane unit are used.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .alignment import (MAX_DEGREE, AlignmentError, _pairs, _points, _powers, align, fit_transform)
from .errors import CancelledError
from .parameters import DEFAULTS

# (strategy, sampled stars, triangle trials): cheap first, larger samples only if needed.
LADDER = (("auto", 60, 1500), ("auto", 80, 3000), ("triangles", 120, 6000), ("local", 160, 6000))
DEFAULT_MAX_DEGREE = DEFAULTS["align.max_degree"]


@dataclass
class DegreeStudy:
    """Held-out accuracy of each polynomial degree on the same pairs.

    rows: one dict per examined degree with terms, pairs per term, training RMS,
    held-out RMS and its standard error across folds (reference-plane units),
    and how far the model departs from the affine one over the catalog extent
    (p99 and max), plus whether the degree had enough pairs to be eligible.
    """
    rows: list
    chosen: int
    reason: str
    unit: str
    heldout_residuals: np.ndarray = field(repr=False, default=None)

    def table(self):
        return pd.DataFrame(self.rows)


def spatial_folds(points, *, cells=4, folds=4, offset=0.):
    """Assign points to folds by a cells×cells grid laid out as a Latin square.

    Every fold has one cell in each grid row and column, and cells sharing a side
    fall in different folds, so every fold is spread over the whole field and
    held-out errors measure interpolation rather than edge extrapolation.
    offset (a fraction of a cell) shifts the grid, giving another fold layout.
    """
    xy = _points(points)
    low, span = xy.min(axis=0), np.maximum(np.ptp(xy, axis=0), np.finfo(float).tiny)
    cell = np.minimum(np.floor((xy-low)/span*cells+offset).astype(int), cells)
    return (cell[:, 0] + cell[:, 1]) % folds


def select_degree(moving, reference, *, max_degree=DEFAULT_MAX_DEGREE, min_pairs_per_term=10,
                  cells=4, folds=4, layouts=3, extent=None, unit="pixel"):
    """Choose the lowest degree that is not clearly worse than the best on stars left out of the fit.

    Every degree is fitted and tested on the same spatial folds, for ``layouts``
    shifted fold grids, so each star has a held-out error for every degree. A
    degree is acceptable when its held-out RMS exceeds the best one by no more than
    one standard error of the *paired* (star-by-star) difference, or by 0.5%; the
    lowest acceptable degree is chosen. Pairing removes the star-to-star scatter
    that dominates fold-level errors, so real differences between degrees are seen
    with a few hundred pairs.

    moving/reference are paired N×2 arrays. extent (default: moving) are the
    positions where the model will be applied; departures from the affine model
    there are reported because high-order terms can diverge outside the pairs.
    """
    moving, reference = _points(moving), _points(reference)
    if moving.shape != reference.shape or len(moving) < 6:
        raise AlignmentError("Degree selection needs at least six paired positions.")
    if isinstance(max_degree, bool) or not isinstance(max_degree, int) or not 1 <= max_degree <= MAX_DEGREE:
        raise AlignmentError(f"max_degree must be between 1 and {MAX_DEGREE}.")
    extent = moving if extent is None else _points(extent)
    if len(extent) > 20000:
        extent = extent[np.linspace(0, len(extent)-1, 20000).astype(int)]
    fold_sets = [spatial_folds(moving, cells=cells, folds=folds, offset=layout/max(layouts, 1))
                 for layout in range(max(int(layouts), 1))]
    affine = fit_transform(moving, reference, degree=1, clip=False).model
    affine_extent = affine.apply(extent)
    rows, heldout_sets, star_mse = [], {}, {}
    for degree in range(1, max_degree+1):
        terms = len(_powers(degree))
        training = len(moving)*(folds-1)/folds
        eligible = training >= min_pairs_per_term*terms
        row = {"degree": degree, "terms": terms, "pairs_per_term": round(len(moving)/terms, 1), "eligible": bool(eligible)}
        if eligible:
            fold_rms, residuals = [], np.full_like(reference, np.nan)
            squared = np.full((len(fold_sets), len(moving)), np.nan)
            try:
                for layout, fold in enumerate(fold_sets):
                    for k in range(folds):
                        train, test = fold != k, fold == k
                        if not test.any() or train.sum() < len(_powers(degree)):
                            continue
                        model = fit_transform(moving[train], reference[train], degree=degree, clip=False,
                                              record_domain=False).model
                        offset = model.apply(moving[test])-reference[test]
                        squared[layout, test] = np.sum(offset**2, axis=1)
                        if layout == 0:
                            residuals[test] = offset
                        fold_rms.append(np.sqrt(np.mean(squared[layout, test])))
                full = fit_transform(moving, reference, degree=degree, clip=False)
            except AlignmentError:
                row["eligible"] = False
                rows.append(row); continue
            departure = np.linalg.norm(full.model.apply(extent)-affine_extent, axis=1)
            star_mse[degree] = np.nanmean(squared, axis=0)
            row.update(train_rms=float(np.sqrt(np.mean(np.sum(full.residuals**2, axis=1)))),
                       heldout_rms=float(np.sqrt(np.nanmean(star_mse[degree]))),
                       heldout_se=float(np.std(fold_rms, ddof=1)/np.sqrt(len(fold_rms))) if len(fold_rms) > 1 else 0.,
                       departure_p99=float(np.quantile(departure, .99)), departure_max=float(departure.max()),
                       outside_domain=float(full.model.outside_domain(extent).mean()))
            heldout_sets[degree] = residuals
        rows.append(row)
    candidates = [r for r in rows if r["eligible"]]
    if not candidates:
        raise AlignmentError("Too few pairs for any polynomial degree.")
    best = min(candidates, key=lambda r: r["heldout_rms"])
    for r in candidates:
        delta = star_mse[r["degree"]]-star_mse[best["degree"]]
        delta = delta[np.isfinite(delta)]
        se = float(np.std(delta, ddof=1)/np.sqrt(len(delta))) if len(delta) > 1 else 0.
        # Standard error of the difference of RMS values (delta method on the mean squared errors).
        r["paired_delta"] = r["heldout_rms"]-best["heldout_rms"]
        r["paired_se"] = se/(2*best["heldout_rms"]) if best["heldout_rms"] > 0 else 0.
        r["acceptable"] = bool(r["paired_delta"] <= max(r["paired_se"], .005*best["heldout_rms"]))
    chosen = min((r for r in candidates if r["acceptable"]), key=lambda r: r["degree"])
    capped = [r["degree"] for r in rows if not r["eligible"]]
    if chosen is best:
        reason = f"degree {chosen['degree']}: lowest held-out RMS ({chosen['heldout_rms']:.4g} {unit})"
    else:
        reason = (f"degree {chosen['degree']}: held-out RMS {chosen['heldout_rms']:.4g} {unit}, within "
                  f"{chosen['paired_delta']:.2g} {unit} (paired standard error {chosen['paired_se']:.2g}) of the best "
                  f"({best['heldout_rms']:.4g} at degree {best['degree']})")
    worse = [r["degree"] for r in candidates if not r["acceptable"] and r["degree"] < chosen["degree"]]
    if worse:
        reason += f"; lower degrees are significantly worse ({', '.join(map(str, worse))})"
    if capped:
        reason += f"; degrees {min(capped)}–{max(capped)} skipped (fewer than {min_pairs_per_term} pairs per term)"
    return DegreeStudy(rows, chosen["degree"], reason, unit, heldout_sets[chosen["degree"]])


def chance_pairs(moving_xy, reference_xy, tolerance, *, cells=None):
    """Expected number of one-to-one pairs within tolerance produced by chance alone.

    The reference footprint is an occupancy grid over its bounding box (cells
    holding at least one source), so irregular or partial fields do not dilute the
    density as a plain bounding box would. The grid adapts to the catalog size
    (about five sources per cell, 2–32 cells per side): a grid too fine for a
    sparse catalog would leave most cells empty and overestimate the density.
    """
    reference_xy, moving_xy = _points(reference_xy), np.asarray(moving_xy, float)
    if cells is None:
        cells = int(np.clip(np.sqrt(len(reference_xy)/5), 2, 32))
    low, span = reference_xy.min(axis=0), np.maximum(np.ptp(reference_xy, axis=0), np.finfo(float).tiny)
    def cell_of(xy):
        return np.floor((xy-low)/span*cells).astype(int)
    occupied = np.zeros((cells, cells), bool)
    ref_cells = np.minimum(cell_of(reference_xy), cells-1)
    occupied[ref_cells[:, 0], ref_cells[:, 1]] = True
    area = occupied.sum()*np.prod(span/cells)
    finite = np.isfinite(moving_xy).all(axis=1)
    mov_cells = cell_of(moving_xy[finite])
    valid = ((mov_cells >= 0) & (mov_cells < cells)).all(axis=1)
    inside = occupied[mov_cells[valid, 0], mov_cells[valid, 1]].sum()
    density = len(reference_xy)/area
    return float(inside*min(1., density*np.pi*tolerance**2))


@dataclass
class DistortionMap:
    """Departure of paired positions from the best affine model, averaged in cells.

    vectors are binned means of affine(moving) − reference at cell centres in the
    reference plane (cells with at least min_count pairs); stderr is their
    standard error per axis. A coherent pattern well above stderr is a smooth
    distortion (or differential motion) that a higher degree can absorb.
    """
    centers: np.ndarray
    vectors: np.ndarray
    stderr: np.ndarray
    counts: np.ndarray
    affine_rms: float
    unit: str
    cells: int

    @property
    def significance(self):
        """Largest binned departure divided by its standard error."""
        if not len(self.vectors):
            return 0.
        se = np.maximum(np.linalg.norm(self.stderr, axis=1), np.finfo(float).tiny)
        return float(np.max(np.linalg.norm(self.vectors, axis=1)/se))

    def table(self):
        return pd.DataFrame({"x": self.centers[:, 0], "y": self.centers[:, 1], "dx": self.vectors[:, 0],
                             "dy": self.vectors[:, 1], "se_x": self.stderr[:, 0], "se_y": self.stderr[:, 1],
                             "pairs": self.counts})


def distortion_map(moving, reference, *, cells=None, min_count=5, unit="pixel"):
    """Fit an affine model to paired positions and bin its residuals across the field.

    moving/reference are paired N×2 arrays (model input and reference plane). The
    grid adapts to the number of pairs (about 20 per cell, 3–24 cells per side).
    """
    moving, reference = _points(moving), _points(reference)
    if moving.shape != reference.shape or len(moving) < 6:
        raise AlignmentError("A distortion map needs at least six paired positions.")
    residual = fit_transform(moving, reference, degree=1, clip=False).model.apply(moving)-reference
    if cells is None:
        cells = int(np.clip(np.sqrt(len(moving)/20), 3, 24))
    low, span = reference.min(axis=0), np.maximum(np.ptp(reference, axis=0), np.finfo(float).tiny)
    cell = np.minimum(((reference-low)/span*cells).astype(int), cells-1)
    key = cell[:, 0]*cells+cell[:, 1]
    centers, vectors, stderr, counts = [], [], [], []
    for k in np.unique(key):
        inside = key == k
        n = int(inside.sum())
        if n < min_count:
            continue
        centers.append(reference[inside].mean(axis=0))
        vectors.append(residual[inside].mean(axis=0))
        stderr.append(residual[inside].std(axis=0, ddof=1)/np.sqrt(n))
        counts.append(n)
    shape = lambda values: np.asarray(values, float).reshape(-1, 2)
    return DistortionMap(shape(centers), shape(vectors), shape(stderr), np.asarray(counts, int),
                         float(np.sqrt(np.mean(np.sum(residual**2, axis=1)))), unit, cells)


@dataclass
class AlignmentAdvice:
    """Settings chosen by Auto-align and the evidence behind them."""
    settings: dict
    sigma: tuple
    outlier_fraction: float
    attempts: list
    degree_study: DegreeStudy
    warnings: list

    def summary(self):
        return {"settings": dict(self.settings), "sigma": [float(v) for v in self.sigma],
                "outlier_fraction": float(self.outlier_fraction), "attempts": list(self.attempts),
                "degree": self.degree_study.chosen, "degree_reason": self.degree_study.reason,
                "degree_study": self.degree_study.rows, "warnings": list(self.warnings)}


def auto_align(moving, reference, *, tolerance, unit="pixel", moving_priority=None, reference_priority=None,
               max_degree=DEFAULT_MAX_DEGREE, min_pairs_per_term=10, min_matches=6, random_state=0,
               workers=1, cancel=None, extent=None, initial_pairs=None, reference_rounding=None,
               moving_rounding=None):
    """Two-pass alignment with data-driven settings; returns (AlignmentResult, AlignmentAdvice).

    tolerance is the initial search radius in reference-plane units (generous is
    fine: it only needs to contain the true pairs of the affine registration).
    initial_pairs (moving_index, reference_index), e.g. unique sky matches, replace
    the triangle ladder in pass 1; the chance test still applies.
    Coordinates stored on a coarse grid (e.g. float32 RA, 54 mas near 180°) make
    residuals jump by whole grid steps: the rounding scale of both catalogs in the
    reference plane (moving grid carried through the model; reference_rounding and
    moving_rounding as covariances xx, yy, xy if they were projected, else detected) bounds the
    residual scale and the clipping spread from below, so such pairs are kept.
    """
    moving, reference = _points(moving), _points(reference)
    if not np.isfinite(tolerance) or tolerance <= 0:
        raise AlignmentError("Auto-align needs a positive initial tolerance.")
    attempts, first = [], None
    ladder = (("supplied pairs", 0, 0),) if initial_pairs is not None else LADDER
    for strategy, stars, trials in ladder:
        if cancel and cancel():
            raise CancelledError("Auto-align cancelled.")
        record = {"strategy": strategy, "max_stars": stars, "max_trials": trials}
        try:
            if initial_pairs is not None:
                result = align(moving, reference, tolerance=tolerance, degree=1, initial_pairs=initial_pairs,
                               rejection="clip", min_matches=min_matches, unit=unit, cancel=cancel, workers=workers)
            else:
                result = align(moving, reference, tolerance=tolerance, degree=1, max_stars=stars, max_trials=trials,
                               strategy=strategy, rejection="clip", moving_priority=moving_priority,
                               reference_priority=reference_priority, min_matches=min_matches, unit=unit,
                               random_state=random_state, cancel=cancel, workers=workers)
        except AlignmentError as exc:
            attempts.append({**record, "success": False, "error": str(exc)}); continue
        # Test at the scale of the separations actually found, not the (generous) search radius:
        # true pairs concentrate well inside it, chance pairs fill it uniformly. In a dense field a
        # wide radius alone would expect as many chance pairs as there are stars.
        separation = result.pairs.distance.to_numpy(float)
        radius = float(min(tolerance, 5*np.median(separation)/1.1774)) if len(separation) else float(tolerance)
        found = int(np.sum(separation <= radius))
        chance = chance_pairs(result.model.apply(moving), reference, radius)
        significant = found >= max(min_matches, chance+5*np.sqrt(chance)+3)
        attempts.append({**record, "success": bool(significant), "pairs": found, "chance_pairs": round(chance, 2),
                         "test_radius": round(radius, 6)})
        if significant:
            first = result
            break
    if first is None:
        raise AlignmentError("Auto-align found no registration clearly above chance coincidences. "
                             "Check overlap, column roles and sampling priorities. Attempts: " +
                             "; ".join(f"{a['strategy']}/{a['max_stars']} stars: " +
                                       (a.get("error") or f"{a['pairs']} pairs vs {a['chance_pairs']} by chance")
                                       for a in attempts))
    record = attempts[-1]
    warnings = []
    from .probabilistic import coordinate_step, rounding_covariance
    rounding = (np.asarray(reference_rounding, float) if reference_rounding is not None else
                rounding_covariance(coordinate_step(reference[:, 0]), coordinate_step(reference[:, 1])))
    rounding = rounding+(np.asarray(moving_rounding, float) if moving_rounding is not None else
                         rounding_covariance(coordinate_step(moving[:, 0]), coordinate_step(moving[:, 1]),
                                             first.model.apply, moving))
    grid = np.sqrt(np.maximum(rounding[:2], 0.))  # per-axis rounding scale in the reference plane
    floor = float(np.hypot(*grid))
    if floor > 0:
        warnings.append(f"Coordinates are stored on a grid (rounding ≈ {grid[0]:.3g} / {grid[1]:.3g} {unit} in X/Y "
                        "in the reference plane); it bounds the residual scale from below.")
        try:
            first = align(moving, reference, tolerance=max(tolerance, 3*floor), degree=1, initial_model=first.model,
                          strategy="icp", rejection="clip", min_matches=min_matches, unit=unit, cancel=cancel,
                          workers=workers, clip_floor=floor)
            tolerance = max(tolerance, 3*floor)
        except AlignmentError:
            pass
    # A search radius that is too tight truncates the separations of true pairs (and may leave too few
    # pairs for the degree study): widen it while the extra pairs clearly exceed the extra chance pairs.
    needed = 4*min_pairs_per_term  # an affine degree study trains on 3/4 of the pairs, 3 terms each
    start = tolerance
    for _ in range(4):
        separation = first.pairs.distance.to_numpy(float)
        truncated = len(separation) and 5*np.median(separation)/1.1774 > .8*tolerance
        if not truncated and len(separation) >= needed:
            break
        wider = 2*tolerance
        try:
            trial = align(moving, reference, tolerance=wider, degree=1, initial_model=first.model, strategy="icp",
                          rejection="clip", min_matches=min_matches, unit=unit, cancel=cancel, workers=workers,
                          clip_floor=floor)
        except AlignmentError:
            break
        aligned = first.model.apply(moving)
        extra_chance = chance_pairs(aligned, reference, wider)-chance_pairs(aligned, reference, tolerance)
        gain = len(trial.pairs)-len(first.pairs)
        if gain <= extra_chance+3*np.sqrt(max(extra_chance, 0.))+3:
            break
        attempts.append({"strategy": "widen", "tolerance": float(wider), "success": True,
                         "pairs": int(len(trial.pairs)), "chance_pairs": round(float(extra_chance), 2)})
        first, tolerance = trial, float(wider)
    if tolerance > start:
        warnings.append(f"The initial tolerance {start:g} {unit} truncated the pair separations; it was widened "
                        f"to {tolerance:g} {unit}.")
    if len(first.pairs) < needed:
        raise AlignmentError(f"Auto-align found only {len(first.pairs)} pairs within {tolerance:g} {unit}; the degree "
                             f"study needs at least {needed}. Check the overlap between the catalogs, or increase the "
                             "initial tolerance.")
    settings = {"initial_tolerance": float(tolerance), "max_stars": record["max_stars"],
                "max_trials": record["max_trials"], "strategy": record["strategy"]}
    extent = moving if extent is None else extent

    def assess(result):
        """Degree study and held-out residual scale on a registration's pairs."""
        mi, ri = result.pairs.moving_index.to_numpy(), result.pairs.reference_index.to_numpy()
        study = select_degree(moving[mi], reference[ri], max_degree=max_degree,
                              min_pairs_per_term=min_pairs_per_term, extent=extent, unit=unit)
        held = study.heldout_residuals[np.isfinite(study.heldout_residuals).all(axis=1)]
        sigma = 1.4826*np.median(np.abs(held-np.median(held, axis=0)), axis=0)
        sigma = np.maximum(np.maximum(sigma, grid), 1e-6*float(np.max(np.ptp(reference[ri], axis=0))))
        return study, sigma, float(5*sigma.max())

    study, sigma, refined = assess(first)
    if refined >= .8*tolerance:
        warnings.append(f"Held-out residuals (σ ≈ {sigma.max():.3g} {unit}) are close to the initial tolerance "
                        f"{tolerance:g}; it may truncate true pairs. Consider a larger initial tolerance.")
        refined = float(tolerance)
    candidates = len(_pairs(first.model.apply(moving), reference, tolerance)[0])
    outliers = float(1-len(first.pairs)/candidates) if candidates else 0.
    rejection = "ransac" if outliers > .2 and study.chosen == 1 else "clip"
    if outliers > .2 and study.chosen > 1:
        warnings.append(f"{outliers:.0%} of the initial candidate pairs were rejected; robust clipping is used "
                        "because an affine RANSAC would also reject genuinely distorted stars.")
    options = dict(strategy="icp", rejection=rejection, ransac_threshold=float(tolerance), unit=unit,
                   min_matches=min_matches, random_state=random_state, cancel=cancel, workers=workers,
                   clip_floor=floor)
    final = align(moving, reference, tolerance=refined, degree=study.chosen, initial_model=first.model, **options)
    # Refined pairs usually reach further into distorted field edges: re-assess once.
    again, sigma_again, refined_again = assess(final)
    refined_again = min(refined_again, float(tolerance))
    if again.chosen != study.chosen or abs(refined_again-refined) > .25*refined:
        final = align(moving, reference, tolerance=refined_again, degree=again.chosen,
                      initial_model=final.model, **options)
        refined = refined_again
    study, sigma = again, sigma_again
    if study.chosen > 1:
        warnings.append("Degree > 1 also absorbs any smooth real signal between the catalogs, such as differential "
                        "proper motions when positions are compared at different epochs.")
    chosen = next(r for r in study.rows if r["degree"] == study.chosen)
    if chosen.get("outside_domain", 0) > .05 and chosen.get("departure_max", 0) > refined:
        warnings.append(f"{chosen['outside_domain']:.0%} of the catalog lies outside the fitted pairs, where the "
                        f"degree-{study.chosen} model departs from the affine one by up to "
                        f"{chosen['departure_max']:.3g} {unit}.")
    settings.update(tolerance=refined, degree=study.chosen, rejection=rejection)
    advice = AlignmentAdvice(settings, tuple(float(v) for v in sigma), outliers, attempts, study, warnings)
    final.diagnostics["auto_align"] = advice.summary()
    final.initialization = f"auto-align ({settings['strategy']}, {settings['max_stars']} stars)"
    return final, advice
