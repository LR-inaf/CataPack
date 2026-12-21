"""Masked photometric combination with symmetric clipping and explicit domains."""
from __future__ import annotations

from dataclasses import dataclass
import warnings

import numpy as np
import pandas as pd

from .errors import CataPackError
from .parameters import DEFAULTS


class PhotometryError(CataPackError, ValueError):
    """Invalid photometric inputs, uncertainty policy or averaging configuration."""
    pass


@dataclass
class PhotometryResult:
    """Combined table, N-by-M used-measurement mask and estimator configuration.

    Inspect count/validity/rejection diagnostics in ``table`` alongside the mean,
    error and scatter. No filter or zero-point calibration is inferred.
    """
    table: pd.DataFrame
    used_mask: np.ndarray
    config: dict


def combine_photometry(values, *, errors=None, space=DEFAULTS["combine.space"], sigma=DEFAULTS["combine.sigma"],
                       max_iter=5, min_count=DEFAULTS["combine.min_count"], invalid_errors="exclude", zero_point=0.):
    """Combine N objects × M measurements; NaN and masked entries are missing.

    space='magnitude' averages magnitudes directly; space='flux' converts them
    to relative flux, averages flux, then converts back using zero_point.
    Errors are magnitude uncertainties and must be positive and finite.
    Weighted error is sqrt(1/sum(weights)), propagated back for flux means;
    scatter describes observed dispersion, not the uncertainty of the mean.
    min_count is enforced AFTER clipping. No photometric zero-point or color
    calibration is inferred; callers must supply comparable measurements.
    """
    array = np.ma.asarray(values, dtype=float)
    data = np.array(array.filled(np.nan), copy=True)
    if data.ndim == 1:
        data = data[None, :]
    if data.ndim != 2 or data.shape[1] < 1:
        raise PhotometryError("values must be an objects-by-measurements array.")
    if space not in ("magnitude", "flux") or invalid_errors not in ("exclude", "error"):
        raise PhotometryError("Invalid combination space or invalid_errors policy.")
    if (isinstance(min_count, bool) or not isinstance(min_count, int) or min_count < 1 or
        not isinstance(max_iter, int) or max_iter < 0 or not np.isfinite(zero_point)):
        raise PhotometryError("Invalid minimum count, iteration count or zero point.")
    if sigma is not None and (not np.isfinite(sigma) or sigma <= 0):
        raise PhotometryError("sigma must be positive, or None to disable clipping.")
    valid = np.isfinite(data)
    initial_count = valid.sum(axis=1)
    uncertainty = None
    if errors is not None:
        uncertainty = np.ma.asarray(errors, dtype=float).filled(np.nan)
        if uncertainty.ndim == 1:
            uncertainty = uncertainty[None, :]
        if uncertainty.shape != data.shape:
            raise PhotometryError("errors must have the same shape as values.")
        usable = np.isfinite(uncertainty) & (uncertainty > 0)
        if invalid_errors == "error" and (valid & ~usable).any():
            raise PhotometryError("Valid measurements contain missing, zero or negative uncertainties.")
        valid &= usable
    excluded_error_count = initial_count-valid.sum(axis=1)
    if space == "flux":
        with np.errstate(over="ignore", under="ignore", invalid="ignore"):
            data = 10.**(-.4*(data-zero_point))
            if uncertainty is not None:
                uncertainty = np.log(10)/2.5 * data * uncertainty
        if ((~np.isfinite(data) | (data <= 0)) & valid).any():
            raise PhotometryError("Flux conversion over/underflows for these magnitudes/zero point.")
        if uncertainty is not None and ((~np.isfinite(uncertainty) | (uncertainty <= 0)) & valid).any():
            raise PhotometryError("Flux uncertainties are not representable.")
    weights = np.ones_like(data)
    if uncertainty is not None:
        # Row-normalized weights avoid overflow for very small uncertainties.
        safe = np.where(valid, uncertainty, np.inf)
        scale = safe.min(axis=1, keepdims=True)
        scale[~np.isfinite(scale)] = 1.
        weights = np.divide(scale, safe)**2
    else:
        scale = np.ones((len(data), 1))
    mask = valid.copy()
    for iteration in range(max_iter if sigma is not None else 0):
        sample = np.where(mask, data, np.nan)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            if iteration == 0:
                center = np.nanmedian(sample, axis=1)
            else:
                w = np.where(mask, weights, 0.)
                center = np.divide(np.sum(np.where(mask, data, 0.)*w, axis=1), w.sum(axis=1),
                                   out=np.full(len(data), np.nan), where=w.sum(axis=1)>0)
            if uncertainty is not None:
                threshold = sigma*uncertainty
            else:
                if iteration == 0:
                    spread = 1.4826*np.nanmedian(np.abs(sample-center[:, None]), axis=1)
                else:
                    spread = np.nanstd(sample, axis=1, ddof=1)
                floor = 32*np.finfo(float).eps*np.maximum(1., np.abs(center))
                threshold = sigma*np.maximum(np.nan_to_num(spread), floor)[:, None]
        new = mask & (np.abs(data-center[:, None]) <= threshold)
        if np.array_equal(new, mask):
            break
        mask = new
    w = np.where(mask, weights, 0.)
    count, sumw = mask.sum(axis=1), w.sum(axis=1)
    accepted = count >= min_count
    mean = np.divide(np.sum(np.where(mask, data, 0.)*w, axis=1), sumw,
                     out=np.full(len(data), np.nan), where=sumw>0)
    residual = np.where(mask, data-mean[:, None], 0.)
    denominator = sumw-np.divide((w*w).sum(axis=1), sumw, out=np.zeros(len(data)), where=sumw>0)
    scatter = np.sqrt(np.divide((w*residual**2).sum(axis=1), denominator,
                               out=np.full(len(data), np.nan), where=(denominator>0) & (count>1)))
    if uncertainty is None:
        error = np.divide(scatter, np.sqrt(count), out=np.full(len(data), np.nan), where=count>1)
        chi2 = np.full(len(data), np.nan)
    else:
        error = np.divide(scale[:, 0], np.sqrt(sumw), out=np.full(len(data), np.nan), where=sumw>0)
        standardized = np.divide(residual, uncertainty, out=np.zeros_like(data), where=mask)
        chi2 = np.divide((standardized**2).sum(axis=1), count-1,
                         out=np.full(len(data), np.nan), where=count>1)
    if space == "flux":
        factor = np.divide(2.5/np.log(10), mean, out=np.full(len(data), np.nan), where=mean>0)
        error, scatter = error*factor, scatter*factor
        with np.errstate(divide="ignore", invalid="ignore"):
            mean = zero_point-2.5*np.log10(mean)
    for column in (mean, scatter, error, chi2):
        column[~accepted] = np.nan
    output = pd.DataFrame({"value": mean, "error": error, "scatter": scatter, "chi2_reduced": chi2,
                           "n_input": initial_count, "n_used": count,
                           "n_rejected": valid.sum(axis=1)-count, "n_invalid_errors": excluded_error_count,
                           "valid": accepted})
    return PhotometryResult(output, mask, {"space": space, "sigma": sigma, "max_iter": max_iter,
                            "min_count": min_count, "weighted": errors is not None,
                            "zero_point": zero_point, "invalid_errors": invalid_errors})


def combine_matched_photometry(result, *, left_column, right_column, left_error=None, right_error=None, **kwargs):
    """Combine measurements of accepted pairs; caller declares comparable bands.

    Duplicate external IDs are safe because records are indexed by matched rows.
    For many-to-many matches each accepted pair remains a separate output row.
    """
    pairs = result.matches
    a = result.left.table.iloc[pairs.left_index.to_numpy()]
    b = result.right.table.iloc[pairs.right_index.to_numpy()]
    values = np.column_stack([a[left_column].to_numpy(dtype=float, na_value=np.nan),
                              b[right_column].to_numpy(dtype=float, na_value=np.nan)])
    if (left_error is None) != (right_error is None):
        raise PhotometryError("Supply both error columns or neither.")
    errors = None if left_error is None else np.column_stack([
        a[left_error].to_numpy(dtype=float, na_value=np.nan), b[right_error].to_numpy(dtype=float, na_value=np.nan)])
    output = combine_photometry(values, errors=errors, **kwargs)
    output.table = pd.concat([pairs[["left_row", "right_row", "left_id", "right_id"]], output.table], axis=1)
    output.config.update(left_column=left_column, right_column=right_column,
                         left_error=left_error, right_error=right_error)
    return output
