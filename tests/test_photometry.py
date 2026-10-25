import numpy as np
import pytest

from catapack import combine_photometry, PhotometryError


def test_weighted_mean_and_uncertainty():
    result = combine_photometry([[10., 12.]], errors=[[1., 2.]], sigma=None)
    assert result.table.value.iloc[0] == pytest.approx(10.4)
    assert result.table.error.iloc[0] == pytest.approx(np.sqrt(1/1.25))
    assert result.table.n_used.iloc[0] == 2


def test_symmetric_clipping_and_minimum_after_clipping():
    result = combine_photometry([[0, 0, 0, 0, 10], [0, 0, 0, 0, -10]], sigma=3)
    np.testing.assert_allclose(result.table.value, [0, 0])
    assert result.table.n_used.tolist() == [4, 4]
    invalid = combine_photometry([[0, 0, 0, 0, 10]], sigma=3, min_count=5)
    assert not invalid.table.valid.iloc[0] and np.isnan(invalid.table.value.iloc[0])


def test_missing_errors_zero_and_negative_are_not_infinite_weights():
    result = combine_photometry([[0, 10, 20, 30]], errors=[[np.nan, 1, 0, -1]], sigma=None)
    assert result.table.value.iloc[0] == 10
    assert result.table.n_invalid_errors.iloc[0] == 3
    with pytest.raises(PhotometryError):
        combine_photometry([[0]], errors=[[0]], invalid_errors="error")


def test_flux_average_and_masked_values():
    result = combine_photometry([[10, 12]], space="flux", sigma=None)
    expected = -2.5*np.log10((10**(-4)+10**(-4.8))/2)
    assert result.table.value.iloc[0] == pytest.approx(expected)
    assert result.table.value.iloc[0] != pytest.approx(11.)
    masked = combine_photometry(np.ma.array([[1, 9]], mask=[[False, True]]), sigma=None)
    assert masked.table.n_used.iloc[0] == 1 and masked.table.value.iloc[0] == 1


def test_no_valid_data_empty_rows_and_errors_shape():
    result = combine_photometry([[np.nan, np.nan]], sigma=None)
    assert not result.table.valid.iloc[0] and np.isnan(result.table.value.iloc[0])
    assert len(combine_photometry(np.empty((0, 2)), sigma=None).table) == 0
    with pytest.raises(PhotometryError):
        combine_photometry([[1, 2]], errors=[[1]])
