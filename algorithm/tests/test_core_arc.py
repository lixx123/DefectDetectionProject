import numpy as np
from src.detection.core_arc import arc_match, associate
from src.detection.size_review import Settings
from src.detection.case03i_size_grade import SizeGradeConfig


def shapes():
    y, x = np.mgrid[-30:31, -30:31]
    r = np.hypot(x, y)
    inner = (r <= 12) & (r >= 3)
    arc = (r >= 16) & (r <= 18) & (y >= 4)
    return [np.column_stack((x[m], y[m])) + 40 for m in (inner, arc)]


def test_curved_arc_not_adjacent_spot_or_line():
    core, arc = shapes()
    assert arc_match(core, arc)
    assert not arc_match(core, core + [26, 0])
    assert not arc_match(core, arc + [0, 16])
    assert not arc_match(core, arc[arc[:, 0] > 49])


def test_source_union_and_band_isolation(tmp_path):
    rows = []
    for i, pts in enumerate(shapes()):
        x, y = pts.min(0)
        X, Y = pts.max(0) + 1
        m = np.zeros((Y-y, X-x), bool)
        m[pts[:, 1]-y, pts[:, 0]-x] = True
        path = f'{i}.npz'
        np.savez(tmp_path/path, mask=m)
        rows.append(dict(id=str(i), bbox=list(map(int, (x, y, X, Y))),
                         mask_path=path, area_px=len(pts), band_id=i+1, status='ORIGINAL_NORMAL'))
    band = dict(top_line_slope_y_per_x=0, bottom_line_slope_y_per_x=0,
                core_x_min=0, core_x_max_exclusive=1000,
                top_line_y_at_x0=0, bottom_line_y_at_x0=200)
    args = tmp_path, rows, {1: band}, Settings(), SizeGradeConfig()
    assert associate(*args) == rows
    rows[1]['band_id'] = 1
    merged, = associate(*args)
    with np.load(tmp_path/merged['mask_path']) as z:
        yy, xx = np.nonzero(z['mask'])
        pts = np.column_stack((xx, yy)) + z['bbox'][:2]
    assert set(map(tuple, pts)) == set(map(tuple, np.concatenate(shapes())))
    assert merged['area_px'] == len(pts)
    assert merged['grade'] == 'LARGE'
    band['bottom_line_y_at_x0'] = 20
    assert associate(*args) == rows



def test_rotated_scaled_core_with_multiple_arcs_and_tangent():
    for radius in (6, 10, 15, 22):
        y, x = np.mgrid[-50:51, -50:51]
        d, angle = np.hypot(x, y), np.arctan2(y, x)
        core = np.column_stack((x[d <= radius], y[d <= radius]))
        for theta in np.arange(0, 360, 30):
            m = ((d >= radius*1.25) & (d <= radius*1.55)
                 & (np.cos(angle-np.deg2rad(theta)) > .1))
            arc = np.column_stack((x[m], y[m]))
            assert arc_match(core, arc)
        line = np.column_stack((np.arange(-2*radius, 2*radius+1),
                                np.full(4*radius+1, radius+3)))
        assert not arc_match(core, line)


def test_direction_and_intensity_controls():
    from src.detection.core_arc import line_match
    y, x = np.mgrid[20:25, 10:30]
    a = np.column_stack((x.ravel(), y.ravel()))
    b = a + [23, 0]
    for gain in (1, 3, 10):
        response = np.zeros((100, 100), float)
        response[20:25, 10:53] = 10 * gain
        response[20:25, 30:33] = 7 * gain
        assert line_match(a, b, response)
        assert line_match(a[:, ::-1], b[:, ::-1], response.T)
        assert not line_match(a, b + [0, 12], response)
        response[20:25, 30:33] = 0
        assert not line_match(a, b, response)
