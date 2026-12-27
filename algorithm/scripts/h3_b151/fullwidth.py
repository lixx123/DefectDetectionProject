"""Rigid alignment of two 11276 x 9200 exposures in the _r pixel frame."""
import csv
import json
from PIL import Image, ImageDraw
import cv2
import numpy as np


def markers(a):
    # Order TL TR BL BR. Limit searches to the two black margins.
    points = []
    for y in (1650, 6700):
        binary = (a[y:y+1200] > 3000).astype('uint8')
        boxes = cv2.connectedComponentsWithStats(binary)[2][1:]
        row = []
        for x, b, w, h, area in boxes:
            if not (145 < w < 230 and 110 < h < 230 and area > 16000):
                continue
            i, j = x+w//2, y+b+h//2
            patch = a[j-42:j+43, i-42:i+43].astype(float)
            weights = np.maximum(3500-patch, 0)
            if not 60 < np.count_nonzero(weights) < 1800:
                continue
            yy, xx = np.indices(patch.shape)
            row.append([i-42+np.average(xx, weights=weights),
                        j-42+np.average(yy, weights=weights)])
        if len(row) != 2:
            raise ValueError(f'Expected two fiducials in rows {y}:{y+1200}, got {len(row)}')
        points.extend(sorted(row))
    return np.array(points)


def register(l, r):
    def angle(p):
        v = p[1::2]-p[::2]
        return np.arctan2(v[:,1], v[:,0]).mean()
    theta = angle(r)-angle(l)
    c, s = np.cos(theta), np.sin(theta)
    rot = np.array([[c,-s],[s,c]])
    shift = r[1::2]-l[::2]@rot.T
    if abs(theta) > .02 or np.linalg.norm(shift[0]-shift[1]) > 3:
        raise ValueError(f'Inconsistent rotation or common markers: {shift}')
    return np.column_stack((rot, shift.mean(0)))



def read_frame(path):
    if path.stat().st_size != 9200 * 11276 * 2:
        raise ValueError(f'Expected 11276 x 9200 RAW: {path}')
    image = np.fromfile(path, '>u2').reshape(9200, 11276).astype('uint16')
    if image.max() > 4095:
        raise ValueError(f'Not 12-bit big-endian RAW: {path}')
    return image


def stitch(left_path, right_path, output, offset):
    """Both paths use acquisition labels. The _r exposure covers the left end."""
    if left_path.samefile(right_path):
        raise ValueError('Two distinct exposures required')
    left, right = read_frame(left_path), read_frame(right_path)
    a, b = markers(left), markers(right)
    matrix = register(a, b)
    inverse = cv2.invertAffineTransform(matrix)
    # Crop the far right to the common valid width. Preserve the reference height.
    width = int(min((11275-inverse[0, 2]-inverse[0, 1]*y)/inverse[0, 0]
                    for y in (0, 9199))) + 1
    cut = round(b[1::2, 0].mean()) + offset
    if not (0 < cut < 11276 < width < 22552 and
            all(0 <= inverse[0] @ [cut, y, 1] < 11276 for y in (0, 9199))):
        raise ValueError('Invalid overlap. Check acquisition order and seam offset.')
    result = np.empty((9200, width), np.uint16)
    result[:, :cut] = right[:, :cut]
    local = matrix.copy()
    local[0, 2] -= cut
    cv2.warpAffine(left, local, (width-cut, 9200), dst=result[:, cut:],
                   flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
    output.mkdir(parents=True, exist_ok=False)
    raw = output / 'fullwidth.raw'
    result.astype('>u2').tofile(raw)
    meta = dict(source_l=str(left_path), source_r=str(right_path),
                l=a.tolist(), r=b.tolist(), matrix=matrix.tolist(),
                width=width, height=9200, cut=cut, offset=offset,
                interpolation='nearest', origin='r', dtype='>u2')
    (output / 'registration.json').write_text(json.dumps(meta, indent=2), encoding='utf8')
    return raw, width


def draw_primary(raw, width, folder):
    """Use final fragment IDs, leaving exact masks and review tables untouched."""
    data = np.memmap(raw, mode='r', dtype='>u2', shape=(9200, width))
    image = Image.fromarray((data >> 4).astype('uint8')).convert('RGB')
    draw = ImageDraw.Draw(image)
    with (folder / 'EDGE_PRIMARY_CANDIDATES.csv').open(encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream):
            x, y, end, bottom = json.loads(row['bbox'])
            color = '#fb2348' if row['grade'] == 'LARGE' else '#ffad00'
            draw.rectangle((x-5, y-5, end+4, bottom+4), outline=color, width=4)
            draw.text((min(width-160, x), max(0, y-24)), row['id'],
                      fill=color, stroke_width=1, stroke_fill='black')
    image.save(folder / 'FULLWIDTH_PRIMARY.png', compress_level=1)
