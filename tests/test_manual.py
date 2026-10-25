import numpy as np
import pandas as pd
import pytest

from catapack import Catalog, ControlPairs, AlignmentError, align_from_pairs, CancelledError


def test_manual_fit_three_controls_and_independent_predictions():
    moving = np.random.default_rng(34).uniform(-100, 100, (80, 2))
    reference = moving @ np.array([[1.1, .4], [-.4, 1.1]]).T+[300, -50]
    pairs = ControlPairs()
    for index in (0, 12, 30): pairs.add(index, index)
    result = align_from_pairs(moving, reference, pairs)
    assert len(result.pairs) == 3
    assert result.pairs.control_pair.all()
    np.testing.assert_allclose(result.model.apply(moving[40:]), reference[40:], atol=1e-10)


def test_manual_refinement_preserves_fixed_correspondences():
    moving = np.random.default_rng(13).uniform(-100, 100, (60, 2))
    reference = moving @ np.array([[.8, -.2], [.2, .8]]).T+[5, -9]
    permutation = np.random.default_rng(44).permutation(len(moving))
    inverse = np.argsort(permutation)
    controls = ControlPairs([(int(inverse[i]), i) for i in (0, 10, 20, 30)])
    result = align_from_pairs(moving, reference[permutation], controls, refine=True, tolerance=.1)
    assert result.converged and len(result.pairs) == 60
    assert result.pairs.control_pair.sum() == 4
    assert set(zip(result.pairs.reference_index, result.pairs.moving_index)) == set(zip(inverse, range(60)))


def test_control_pairs_roundtrip_uses_original_rows_not_repeated_ids(tmp_path):
    def catalog(source):
        return Catalog(pd.DataFrame({"id": ["duplicate", "duplicate", "third"], "x": [0, 1, 2]}),
                       "id", source_id=source, metadata={"mtime_ns": 13, "bytes": 50})
    a, b = catalog("ref"), catalog("mov")
    pairs = ControlPairs([(0, 2), (1, 0)])
    path = tmp_path/"anchors.json"
    pairs.save(path, a, b, views={"left": {"mode": "Colonne"}})
    loaded, views = ControlPairs.load(path, a.take([2, 1, 0]), b.take([1, 0, 2]))
    assert loaded.pairs == [(2, 2), (1, 1)]
    assert views["left"]["mode"] == "Colonne"
    a.metadata["mtime_ns"] = 99
    with pytest.raises(AlignmentError): ControlPairs.load(path, a, b)


def test_bad_pairs_and_degenerate_geometry():
    pairs = ControlPairs(); pairs.add(0, 1)
    with pytest.raises(AlignmentError): pairs.add(0, 2)
    with pytest.raises(AlignmentError): pairs.add(-1, 2)
    points = np.array([[0., 0], [1, 1], [2, 2]])
    with pytest.raises(AlignmentError): align_from_pairs(points, points, [(0, 0), (1, 1), (2, 2)])
    with pytest.raises(CancelledError): align_from_pairs(points, points, [(0, 0)], cancel=lambda: True)
