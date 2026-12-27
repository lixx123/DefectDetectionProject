"""Reconstruct the B151 statistical and detection domains from an input RAW."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parent
REPO=ROOT.parents[1]
sys.path.insert(0,str(REPO))
from src.detection.case03k8a_band_locator import BandLocatorConfig, locate_transmission_bands, rasterize_region_masks
from src.detection.two_level_roi import compute_fused

RESIDUAL_HALO_PX=96


def residual_ranges(plan, height, step, halo):
    """Union of complete J4 read windows; keep the original strip boundaries."""
    if step <= 0 or halo < 0:
        raise ValueError("Invalid strip geometry")
    if plan is None:
        spans = [(0, height)]
    else:
        spans = sorted((max(0, y-halo), min(height, b+halo))
                       for _, y, _, b in (tile['core_xyxy'] for tile in plan))
    merged = []
    for top, bottom in spans:
        if merged and top <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(bottom, merged[-1][1]))
        else:
            merged.append((top, bottom))
    for top, bottom in merged:
        while top < bottom:
            end = min(bottom, (top//step+1)*step)
            yield top, end
            top = end


def compute_residual_layers(raw, g22_path, c61_path, dog_path, step=2048, *, plan=None):
    """Compute full-width residuals for every scheduled core + halo row.

    Computed in horizontal strips with a halo so core pixels equal the guarded
    per-window ``filter_context`` results (Gaussian22 support ~66px; 96px halo
    leaves margin). Layers are float32 memmaps on disk, so the per-tile hot path
    only crops instead of recomputing the large-kernel filters.
    """
    import time
    from src.detection.local_boundary_refinement import compute_local_residual
    H,W=raw.shape
    g22=np.lib.format.open_memmap(g22_path,mode='w+',dtype=np.float32,shape=(H,W))
    c61=np.lib.format.open_memmap(c61_path,mode='w+',dtype=np.float32,shape=(H,W))
    dog=np.lib.format.open_memmap(dog_path,mode='w+',dtype=np.float32,shape=(H,W))
    t0=time.perf_counter()
    # 仅跳过没有任何 J4 读取的行。保留整行宽度、真实边界和 96 px 滤波邻域。
    ranges = list(residual_ranges(plan, H, step, 64))
    for y, y1 in ranges:
        a=max(0,y-RESIDUAL_HALO_PX);b=min(H,y1+RESIDUAL_HALO_PX)
        tile=np.asarray(raw[a:b,:],dtype=np.uint16)
        rg=compute_local_residual(tile,'gaussian22')
        rc=compute_local_residual(tile,'closing61')
        f=tile.astype(np.float32)
        d=cv2.GaussianBlur(f,(0,0),8.)-cv2.GaussianBlur(f,(0,0),2.)
        sl=slice(y-a,y1-a)
        g22[y:y1,:]=rg[sl,:];c61[y:y1,:]=rc[sl,:];dog[y:y1,:]=d[sl,:]
    g22.flush();c61.flush();dog.flush()
    return {'seconds':time.perf_counter()-t0,'halo_px':RESIDUAL_HALO_PX,
            'strip_step_px':step,'computed_row_intervals':ranges,'gaussian22_bytes':g22_path.stat().st_size,
            'closing61_bytes':c61_path.stat().st_size,'dog_bytes':dog_path.stat().st_size}

def _env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _boundary_margin_px():
    raw = os.environ.get("B151_BOUNDARY_MARGIN_PX", "").strip()
    if not raw:
        return None
    value = int(raw)
    if value < 4:
        raise ValueError("B151_BOUNDARY_MARGIN_PX must be >= 4")
    return value


H3_HIGH_QUANTILES = (.999, .995, .990, .985, .980, .975)


def prepare(path, out, *, high_quantile=.999, width=11276):
    if high_quantile not in H3_HIGH_QUANTILES:
        raise ValueError(f"Unsupported H3 high quantile: {high_quantile}")
    if not 11276 <= width <= 22552:
        raise ValueError('Invalid frame width')
    shape=(9200,width)
    if path.stat().st_size != 2*np.prod(shape):
        raise ValueError('Invalid RAW byte count')
    raw=np.memmap(path,mode='r',dtype='>u2',shape=shape)
    if raw.max()>4095:raise ValueError('RAW violates 12-bit input contract')
    margin=_boundary_margin_px()
    cfg=BandLocatorConfig() if margin is None else BandLocatorConfig(edge_ramp_exclusion_px=margin)
    geometry=locate_transmission_bands(raw,cfg)
    if not geometry['bands']:raise ValueError('No work bands')
    untrusted = [b['band_id'] for b in geometry['bands']
                 if 'EDGE_FIT_FALLBACK_ROW_PROFILE' in b.get('validation_flags', [])]
    if untrusted and not _env_flag('B151_ALLOW_EDGE_FALLBACK'):
        raise RuntimeError(
            'EDGE_FIT_FALLBACK_ROW_PROFILE on band(s) %s: the edge fit fell back to a '
            'horizontal row profile, so the work-band inner core does not follow the real '
            'sloped band edge and would produce elongated edge artifacts. Refusing to emit '
            'automatic candidates; set B151_ALLOW_EDGE_FALLBACK=1 to run in manual-review '
            'mode anyway.' % untrusted)
    region,ids=rasterize_region_masks(shape,geometry['bands'],geometry['exterior'],cfg)
    stats=np.zeros(shape,np.uint8)
    for b in geometry['bands']:
        x=np.arange(b['core_x_min'],b['core_x_max_exclusive'])
        top=b['top_line_y_at_x0']+b['top_line_slope_y_per_x']*x
        bottom=b['bottom_line_y_at_x0']+b['bottom_line_slope_y_per_x']*x
        y0=max(0,int(np.floor(top.min())));y1=min(shape[0],int(np.ceil(bottom.max()))+1)
        y=np.arange(y0,y1)[:,None]
        sl=stats[y0:y1,x[0]:x[-1]+1]
        mask=(y>=top)&(y<=bottom)
        if (sl[mask]!=0).any():raise ValueError('Overlapping statistics bands')
        sl[mask]=b['band_id']
    detect=np.where((region==2)&(ids==stats),ids,0)
    out.mkdir(parents=True,exist_ok=False)
    bh,timing=compute_fused(raw,out/'fused.npy',workers=min(4,os.cpu_count() or 1))
    specs={'A1':[]};rects=[];counts=[]
    for b in geometry['bands']:
        bid=b['band_id'];q=stats==bid;d=detect==bid
        low,high=np.quantile(bh[q],[.95,high_quantile],method='linear')
        if not 0<=low<high<65535:raise ValueError(f'Invalid H3 thresholds in band {bid}')
        specs['A1'].append(dict(band_id=bid,low_dn=float(low),high_dn=float(high)))
        y=np.flatnonzero(d.any(axis=1))
        x=np.flatnonzero(d.any(axis=0))
        if not x.size:raise ValueError(f'Empty EVAL band {bid}')
        rects.append([max(0,int(x.min())-105),max(0,int(y.min())-105),min(shape[1],int(x.max())+106),min(shape[0],int(y.max())+106)])
        counts.append(dict(band=bid,stats_pixels=int(q.sum()),detect_pixels=int(d.sum())))
    plan=[]
    for iy,y in enumerate(range(0,shape[0],256)):
        for ix,x in enumerate(range(0,shape[1],256)):
            r=min(shape[1],x+256);b=min(shape[0],y+256)
            if any(x<q[2] and q[0]<r and y<q[3] and q[1]<b for q in rects):
                plan.append(dict(tile_id=f'T{iy:03d}_{ix:03d}',ix=ix,iy=iy,core_xyxy=[x,y,r,b]))
    res_timing=compute_residual_layers(raw,out/'residual_gaussian22.npy',
                                       out/'residual_closing61.npy',out/'dog.npy',plan=plan)
    timing={**timing,'residual_layers':res_timing}
    np.save(out/'detect.npy',detect)
    np.save(out/'stats.npy',stats)
    def sha(p):
        with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
    inp=dict(shape=shape,sample_id=path.stem,raw=str(path),raw_sha256=sha(path),
             response=str(out/'fused.npy'),response_sha256=sha(out/'fused.npy'),
             ids=str(out/'detect.npy'),ids_sha256=sha(out/'detect.npy'),
             residual_gaussian22=str(out/'residual_gaussian22.npy'),
             residual_gaussian22_sha256=sha(out/'residual_gaussian22.npy'),
             residual_closing61=str(out/'residual_closing61.npy'),
             residual_closing61_sha256=sha(out/'residual_closing61.npy'),
             dog=str(out/'dog.npy'),dog_sha256=sha(out/'dog.npy'),
             specs=specs,size_review_bands=geometry['bands'])
    (out/'inputs.json').write_text(json.dumps(dict(input=inp,plan=plan,counts=counts,timing=timing),ensure_ascii=False,indent=2),encoding='utf-8')
    return inp,plan

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    prepare(a.input.resolve(strict=True),a.output.resolve())
