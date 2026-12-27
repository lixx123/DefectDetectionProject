"""Associate concentric halos with compact cores. Never add bridge pixels."""
import json
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from src.detection.case03i_size_grade import grade_size, max_feret_centers_px
from src.detection.size_review import classify


def core_geometry(points):
    span = np.ptp(points, axis=0) + 1
    if min(span) < 8 or min(span) < .75 * max(span):
        return None
    if len(points) < .55 * np.prod(span):
        return None
    center = (points.min(0) + points.max(0)) / 2
    return center, float(np.mean(span) / 2)


def arc_match(core, arc):
    """Reject side-by-side compact objects, short contact and eccentric arcs."""
    geometry = core_geometry(core)
    if geometry is None or core_geometry(arc) is not None:
        return None
    center, radius = geometry
    dx, dy = (arc - center).T
    distances = np.hypot(dx, dy)
    lo, mid, hi = np.percentile(distances, [5, 50, 95])
    if lo < .95 * radius or mid > 2.3 * radius or hi - lo > .50 * mid:
        return None
    angle = np.arctan2(dy, dx)
    occupied = np.count_nonzero(np.histogram(angle, 36, (-np.pi, np.pi))[0])
    # A straight tangent can subtend a wide angle but has no curvature.
    if occupied < 9 or axis_of(arc) is not None and np.linalg.eigvalsh(np.cov(arc.T))[0] < .01 * mid**2:
        return None
    gap = float(cKDTree(core).query(arc)[0].min())
    if gap > min(8., .55 * radius):
        return None
    return dict(kind="concentric", gap_px=gap, angular_bins=int(occupied), radius_px=radius,
                median_arc_radius_px=float(mid))


def axis_of(points):
    if len(points) < 8:
        return None
    values, vectors = np.linalg.eigh(np.cov(points.T))
    if values[1] < 4 * max(values[0], .25):
        return None
    return vectors[:, 1]


def line_match(a, b, response):
    """Only join end-to-end fragments with measured support in the gap."""
    u, v = axis_of(a), axis_of(b)
    if u is None or v is None or abs(u @ v) < .96:
        return None
    delta = b.mean(0) - a.mean(0)
    length = np.linalg.norm(delta)
    if length < 1 or min(abs(delta @ u), abs(delta @ v)) < .96 * length:
        return None
    direction = delta / length
    if (a @ direction).max() > (b @ direction).min() + 2:
        return None
    ds, idx = cKDTree(a).query(b)
    k = int(ds.argmin())
    gap = float(ds[k])
    if not 1.5 <= gap <= min(6, .25 * length):
        return None
    x, y = np.rint(np.linspace(a[idx[k]], b[k], int(np.ceil(gap))+1)[1:-1]).astype(int).T
    signal = min(float(np.median(response[p[:, 1], p[:, 0]])) for p in (a, b))
    if signal <= 0:
        return None
    ratio = float(response[y, x].min()) / signal
    if ratio < .55:
        return None
    return dict(kind='axial', gap_px=gap, valley_ratio=ratio, alignment=float(abs(u @ v)))


def associate(folder, rows, bands, settings, grade, response=None):
    folder = Path(folder)
    points = {}
    for i, row in enumerate(rows):
        x, y, X, Y = row['bbox']
        if row['status'] != 'ORIGINAL_NORMAL' or max(X-x, Y-y) > 128:
            continue
        with np.load(folder / row['mask_path'], allow_pickle=False) as z:
            mask = z['mask'].astype(bool)
        if mask.shape != (Y-y, X-x) or int(mask.sum()) != int(row['area_px']):
            raise ValueError(f"Invalid source mask {row['id']}")
        yy, xx = np.nonzero(mask)
        points[i] = np.column_stack((xx+x, yy+y))
    cores = {i: core_geometry(p) for i, p in points.items()}
    groups = {}
    for j, arc in points.items():
        if cores[j] is not None:
            continue
        proposals = []
        for i, geom in cores.items():
            if geom is None or rows[i]['band_id'] != rows[j]['band_id']:
                continue
            center, radius = geom
            x, y, X, Y = rows[j]['bbox']
            if max(x-center[0], y-center[1], center[0]-X, center[1]-Y) > 3*radius:
                continue
            score = arc_match(points[i], arc)
            if score:
                proposals.append((i, score))
        # No chaining through a secondary fragment or choosing between two cores.
        if len(proposals) == 1:
            i, score = proposals[0]
            groups.setdefault(i, []).append((j, score))

    # Axial matches must be reciprocal and unique. No transitive chains.
    if response is not None:
        busy = set(groups) | {j for links in groups.values() for j, _ in links}
        axes = [i for i in points if i not in busy and cores[i] is None
                and axis_of(points[i]) is not None]
        neighbors = {}
        for pos, i in enumerate(axes):
            x, y, X, Y = rows[i]['bbox']
            for j in axes[pos+1:]:
                l, t, r, b = rows[j]['bbox']
                if rows[i]['band_id'] != rows[j]['band_id'] or max(l-X, x-r, t-Y, y-b) > 6:
                    continue
                score = line_match(points[i], points[j], response)
                if score:
                    neighbors.setdefault(i, []).append((j, score))
                    neighbors.setdefault(j, []).append((i, score))
        for i, links in neighbors.items():
            j = links[0][0]
            if i < j and len(links) == len(neighbors[j]) == 1:
                groups[i] = links
    removed, merged, audit = set(), {}, []
    for i, links in groups.items():
        ids = [i] + [j for j, _ in links]
        union = np.unique(np.concatenate([points[j] for j in ids]), axis=0)
        x, y = map(int, union.min(0))
        X, Y = map(int, union.max(0)+1)
        length = float(max_feret_centers_px(union))
        area = len(union)
        source = rows[i]
        obj = dict(new_id=source['id'], band_id=source['band_id'],
                   source_bbox_width_px=X-x, source_bbox_height_px=Y-y,
                   baseline_Feret_px=length, baseline_source_area_px2=area)
        if classify([obj], bands, settings)[0]['review_status'] != 'NORMAL_CANDIDATE':
            continue
        mask = np.zeros((Y-y, X-x), bool)
        mask[union[:, 1]-y, union[:, 0]-x] = True
        bbox = [x, y, X, Y]
        oid = source['id'] + '_GROUP'
        path = folder / 'FRAGMENT_MASKS' / (oid + '.npz')
        path.parent.mkdir(exist_ok=True)
        np.savez_compressed(path, mask=mask, bbox=bbox)
        merged[min(ids)] = dict(source, id=oid, bbox=bbox, area_px=area,
                                feret_px=length, grade=grade_size(area, length, grade)[0],
                                mask_path=str(path.relative_to(folder)), status='FRAGMENT_UNION')
        removed.update(ids)
        audit.append(dict(id=oid, members=[rows[j]['id'] for j in ids],
                          evidence=[score for _, score in links], bbox=bbox, area_px=area,
                          feret_px=length, grade=merged[min(ids)]['grade']))
    result = [merged.get(i, r) for i, r in enumerate(rows) if i not in removed or i in merged]
    (folder/'fragment_association.json').write_text(json.dumps(
        dict(before=rows, groups=audit, after_count=len(result)), indent=2), encoding='utf8')
    return result
