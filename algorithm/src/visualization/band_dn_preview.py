"""Independent RAW DN display windows for the H3 work bands."""
import numpy as np


def band_dn_preview(raw, band_ids, *, stride=4, windows=None):
    """Return an aligned grayscale preview and the DN limits used per band."""
    if raw.ndim != 2 or raw.shape != band_ids.shape or stride < 1:
        raise ValueError('Expected aligned two-dimensional RAW and work-band IDs')
    sample = raw[::stride, ::stride].astype(np.float32)
    ids = band_ids[::stride, ::stride]
    gray = np.zeros(sample.shape, dtype=np.uint8)
    limits = {}
    requested = {} if windows is None else windows
    for band in sorted(int(i) for i in np.unique(ids) if i):
        inside = ids == band
        values = sample[inside]
        if band in requested:
            low, high = map(float, requested[band])
            if not np.isfinite([low, high]).all() or not 0 <= low < high <= 65535:
                raise ValueError(f'Invalid display window for band {band}')
        else:
            low, high = map(float, np.percentile(values, [0.5, 99.5]))
            high = max(high, low + 1)
        gray[inside] = np.clip((values - low) * (255 / (high - low)), 0, 255)
        limits[band] = [low, high]
    return gray, limits
