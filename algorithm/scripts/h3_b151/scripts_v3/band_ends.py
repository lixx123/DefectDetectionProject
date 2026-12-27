"""Fit visible physical band ends on the stitched frame, in pixel centres."""
import json
import numpy as np


def fit_end(raw, ids, band, reverse):
    a = raw[:, ::-1] if reverse else raw
    w = a.shape[1]
    # Sample within the band near each end, away from top/bottom ramps.
    ys = np.flatnonzero(ids[:, w-1-w//10 if reverse else w//10] == band)
    if len(ys) < 50:
        return None
    y = np.linspace(ys[len(ys)//4], ys[3*len(ys)//4], 21).astype(int)
    points = []
    for j in y:
        p = np.median(a[j-3:j+4, :w//8], axis=0)
        dark, bright = np.median(p[:32]), np.median(p[-128:])
        if bright-dark < max(60, 6*np.median(abs(p[:32]-dark))):
            continue
        hits = np.flatnonzero(np.convolve((p > (dark+bright)/2).astype(int),
                                         np.ones(11), 'valid') == 11)
        if hits.size and hits[0] > 24:
            points.append((j, w-1-hits[0] if reverse else hits[0]))
    if len(points) < 15:
        return None
    yy, xx = np.array(points).T
    slope, intercept = np.polyfit(yy, xx, 1)
    if abs(slope) > .05 or np.max(abs(xx-slope*yy-intercept)) > 3:
        return None
    return [float(slope), float(intercept)]


def filter_ends(raw, ids, rows, margin):
    bands = {int(b): [fit_end(raw, ids, b, rev) for rev in (False, True)]
             for b in np.unique(ids[:, raw.shape[1]//2]) if b}
    keep, removed = [], []
    for row in rows:
        x,y,X,Y = json.loads(row['bbox_xyxy_exclusive'])
        cx,cy = (x+X)//2,(y+Y)//2
        ends = bands.get(int(row['band_id']), [None,None])
        gaps = [(cx-(a*cy+b)) * sign for line,sign in zip(ends,(1,-1))
                if line is not None for a,b in [line]]
        if margin > 0 and gaps and min(gaps) <= margin:
            removed.append(dict(row, side_gap_px=round(min(gaps),3)))
        else:
            keep.append(row)
    return keep, dict(margin_px=margin, lines=bands, removed=removed)
