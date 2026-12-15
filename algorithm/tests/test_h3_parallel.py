"""Check stage-local optimizations against serial execution and QA formats."""
from pathlib import Path
import importlib
import sys

import cv2
import numpy as np
import pytest

from src.detection.two_level_roi import compute_fused
from src.detection.case03e2_bounded_rescue import rescue_bounded_H_extension

CHAIN = Path(__file__).resolve().parents[1]/'scripts/h3_b151/scripts_v3'


def test_blackhat_parallel_preserves_chunks_and_halo(tmp_path):
    raw = np.random.default_rng(16).integers(0, 4096, (640, 1088), dtype=np.uint16)
    expected, one = compute_fused(raw, tmp_path/'one.npy', workers=1)
    actual, many = compute_fused(raw, tmp_path/'many.npy', workers=4)
    assert one.pop('blackhat_seconds') >= 0 and many.pop('blackhat_seconds') >= 0
    assert one == many and one['blackhat_chunks'] > 1
    np.testing.assert_array_equal(expected, actual)


@pytest.mark.parametrize('end,accepted', [(46, True), (51, False)])
def test_rescue_with_shared_component_sizes(end, accepted):
    h = np.zeros((100, 120), bool)
    h[30:35, 40:44] = True
    h[32:38, 47:52] = True
    _, labels, stats, _ = cv2.connectedComponentsWithStats(h.astype('uint8'))
    response = np.zeros(h.shape, np.float32)
    response[28:36, 39:end] = 100.
    args = h, labels == 1, labels, response, 10.
    old, audit = rescue_bounded_H_extension(*args, owner_label=1)
    new, same = rescue_bounded_H_extension(
        *args, owner_label=1, component_sizes=stats[:, cv2.CC_STAT_AREA])
    assert (old is not None) == accepted and audit == same
    if not accepted:
        assert new is None and audit['status'] == 'reject_bounded_area_overgrowth'
        return
    np.testing.assert_array_equal(old, new)
    assert not np.any(new & (labels == 2))


def test_worker_limits(monkeypatch):
    monkeypatch.syspath_prepend(str(CHAIN))
    module = importlib.import_module('parallel_tiles')
    monkeypatch.setattr(module.os, 'cpu_count', lambda: 2)
    assert module.worker_count(4, 300, False) == 2
    assert module.worker_count(4, 300, True) == 1
    assert module.worker_count(4, 1, False) == 1
    with module.prepare_workers(1) as pool:
        assert pool is None
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert module.worker_count(4, 300, False) == 1


@pytest.mark.parametrize('mode', ['FAST', 'QA'])
def test_source_and_bridge_roundtrip(tmp_path, monkeypatch, mode):
    monkeypatch.syspath_prepend(str(CHAIN))
    monkeypatch.setenv('B151_RUN_OUTPUT', str(tmp_path))
    store = importlib.import_module('memory_store')
    store.reset(mode, tmp_path)
    data = dict(grouped_source_only_i32=np.arange(40, dtype=np.int32).reshape(5, 8).T,
                inferred_bridge_i32=np.eye(8, 5, dtype=np.int32),
                core_xyxy=np.array([5, 100, 10, 108]))
    store.put_mask('tile', **data)
    loaded = store.all_data('tile')
    for key, array in data.items():
        np.testing.assert_array_equal(loaded[key], array)
    assert not store.load('tile')[0].flags.writeable
    assert (tmp_path/'tile_masks/tile.npz').exists() == (mode == 'QA')
    store.reset('FAST', tmp_path)
