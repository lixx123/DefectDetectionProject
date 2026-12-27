"""Result parity for H3 tile reuse, seam tie-breaking and residual row planning."""
import importlib
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial import cKDTree

from scripts.h3_b151.prepare_raw import compute_residual_layers, residual_ranges
from src.detection.case03j5_seam_match import _mask_near_seam, neighboring_pairs


def reference_pairs(a, b, ra, rb, orientation, sa, sb, gap):
    margin = int(np.ceil(gap)) + 2
    pa, la = _mask_near_seam(a, ra, orientation, sa, margin)
    pb, lb = _mask_near_seam(b, rb, orientation, sb, margin)
    nearest = {}
    for j, neighbors in enumerate(cKDTree(pa).query_ball_point(pb, gap)):
        for i in neighbors:
            key = int(la[i]), int(lb[j])
            d = float(np.linalg.norm(pa[i] - pb[j]))
            if min(key) > 0 and (key not in nearest or d < nearest[key][0]):
                nearest[key] = d, tuple(map(int, pa[i])), tuple(map(int, pb[j]))
    return [dict(a_local=x, b_local=y, gap_px=d, p0=p, p1=q)
            for (x, y), (d, p, q) in sorted(nearest.items())]


@pytest.mark.parametrize('kind,sa,sb,dx,dy', [
    ('vertical', 'left', 'right', 32, 0),
    ('horizontal', 'top', 'bottom', 0, 32),
    ('diagonal', 'bottom-right', 'top-left', 32, 32),
    ('diagonal', 'bottom-left', 'top-right', -32, 32),
])
def test_seam_identity(kind, sa, sb, dx, dy):
    rng = np.random.default_rng(15)
    ra = (384, 256, 416, 288)
    rb = (384+dx, 256+dy, 416+dx, 288+dy)
    for gap in (1.415, 5.0, 18.0):
        a, b = rng.integers(0, 5, (2, 32, 32), dtype=np.int32)
        args = (a, b, ra, rb, kind, sa, sb, gap)
        assert neighboring_pairs(*args) == reference_pairs(*args)
        assert not neighboring_pairs(np.zeros_like(a), *args[1:])


def test_dense_seam_ties_across_chunks():
    a = np.ones((128, 32), np.int32)
    args = (a, a, (0, 0, 32, 128), (32, 0, 64, 128), 'vertical', 'left', 'right', 18.)
    assert neighboring_pairs(*args) == [
        dict(a_local=1, b_local=1, gap_px=1., p0=(31, 0), p1=(32, 0))]


def test_j4_halo_rows_exact(tmp_path):
    # Deliberately split one interval at a strip boundary and leave one gap.
    plan = [dict(core_xyxy=[0, y, 192, y+256]) for y in (256, 0, 1024)]
    intervals = list(residual_ranges(plan, 1280, 400, 64))
    assert intervals == [(0, 400), (400, 576), (960, 1200), (1200, 1280)]
    raw = np.random.default_rng(7).integers(0, 4096, (1280, 192), dtype=np.uint16)
    def layers(key, tiles):
        paths = [tmp_path/f'{key}_{i}.npy' for i in range(3)]
        compute_residual_layers(raw, *paths, step=400, plan=tiles)
        return [np.load(p) for p in paths]
    for old, new in zip(layers('full', None), layers('sparse', plan)):
        for y, end in intervals:
            np.testing.assert_array_equal(new[y:end], old[y:end])


def test_tile_cache_isolation(tmp_path, monkeypatch):
    chain = Path(__file__).resolve().parents[1]/'scripts/h3_b151/scripts_v3'
    monkeypatch.syspath_prepend(str(chain))
    monkeypatch.setenv('B151_RUN_OUTPUT', str(tmp_path))
    store = importlib.import_module('memory_store')
    def put(n):
        mask = np.full((8, 8), n, np.int32)
        store.put_mask('a', grouped_source_only_i32=mask,
                       inferred_bridge_i32=mask, core_xyxy=[0, 0, 8, 8])
    store.reset('FAST', tmp_path)
    put(1)
    first = store.load('a')[0]
    assert first is store.load('a')[0] and not first.flags.writeable
    put(2)
    assert (store.load('a')[0] == 2).all()
    store.reset('FAST', tmp_path)
    with pytest.raises(KeyError):
        store.load('a')
