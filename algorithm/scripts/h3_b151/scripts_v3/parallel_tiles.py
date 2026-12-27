"""Process-isolated H3 windows. J5 always receives the original plan order."""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp
import os
import sys
from contextlib import contextmanager


def worker_count(limit, tile_count, qa):
    if getattr(sys, 'frozen', False) and not getattr(sys, '_h3_spawn_ready', False):
        return 1
    if qa or tile_count < 128 or mp.current_process().daemon:
        return 1
    return max(1, min(limit, os.cpu_count() or 1))


def _warm():
    import detector  # Install per-process audit guard and load J4 dependencies.
    return os.getpid()


@contextmanager
def prepare_workers(limit):
    """Overlap Windows interpreter startup with independent RAW preprocessing."""
    count = worker_count(limit, 128, False)
    if count == 1:
        yield None
        return
    with ProcessPoolExecutor(max_workers=count, mp_context=mp.get_context('spawn')) as pool:
        ready = [pool.submit(_warm) for _ in range(count)]
        yield pool
        for future in ready:
            future.result()


def _batch(inp, strategy, mode, tiles, folder, threshold_mode):
    # detector 在子进程独立安装读写护栏。原图和三层残差只读映射，不跨进程复制。
    import detector as d
    import cv2
    import numpy as np

    cv2.setNumThreads(1)
    _, policies, grade, j1, j2 = d.init(inp, mode)
    d.store.reset('FAST', folder)
    d.J4.clear_band_map_cache()
    d.timings.clear()
    raw = np.memmap(inp['raw'], dtype='>u2', mode='r', shape=tuple(inp.get('shape', (9200, 11276))))
    response = np.load(inp['response'], mmap_mode='r')
    residuals = None
    if 'residual_gaussian22' in inp:
        residuals = tuple(np.load(inp[k], mmap_mode='r') for k in
                          ('residual_gaussian22', 'residual_closing61', 'dog'))
    spec = dict(bands=inp['specs'][strategy], fallback=[65536., 65536.],
                pixel_band_ids=inp['ids'])
    with d.timings.instrument():
        statuses = [
            d.J4.run_tile(tile, raw, response, policies, grade, j1, j2, 64, folder,
                          image_enabled=False, frame_label=inp['sample_id'],
                          threshold_mode=threshold_mode, perband_spec=spec,
                          residual_layers=residuals)
            for tile in tiles
        ]
    if d.timings.STATS['stack_leftover'] or d.guard.DENIED:
        raise RuntimeError(f'J4 worker audit failed: {d.guard.DENIED[:3]}, timers={d.timings.STATS}')
    return dict(statuses=statuses, masks=dict(d.store.MASKS), rows=dict(d.store.ROWS),
                counts=d.STATE.counts.copy(), params=d.STATE.params.copy(),
                events=d.store.EVENTS.copy(), timers=dict(d.timings.DATA),
                reads=dict(d.guard.READS), writes=dict(d.guard.WRITES),
                pid=os.getpid(), peak=d.memory()['process_lifetime_peak_rss_bytes'])


def run(inp, strategy, mode, plan, folder, threshold_mode, workers, pool):
    import guard
    import memory_store as store
    import timings
    from fast_state import STATE

    # 交错分配，避免同一条高密度谱带集中在一个进程。完成顺序不参与 J5。
    tasks = [pool.submit(_batch, inp, strategy, mode, plan[i::workers], folder,
                         threshold_mode) for i in range(workers)]
    batches = [task.result() for task in tasks]
    pool.shutdown(wait=True)

    ordered = [None] * len(plan)
    peaks = {}
    for i, batch in enumerate(batches):
        ordered[i::workers] = batch['statuses']
        STATE.counts.update(batch['counts'])
        STATE.params.update(batch['params'])
        store.EVENTS.update(batch['events'])
        for key, values in batch['timers'].items():
            for field, value in values.items():
                timings.DATA[key][field] += value
            timings.STATS['wrapped_calls'] += values['calls']
        for dst, src in ((guard.READS, batch['reads']), (guard.WRITES, batch['writes'])):
            for path, count in src.items():
                dst[path] = dst.get(path, 0) + count
        peaks[batch['pid']] = batch['peak']
    for k, tile in enumerate(plan):
        name = tile['tile_id']
        if ordered[k]['tile_id'] != name or name in store.MASKS:
            raise ValueError('J4 tile order or identity mismatch')
        batch = batches[k % workers]
        store.MASKS[name] = batch['masks'][name]
        if name in batch['rows']:
            store.ROWS[name] = batch['rows'][name]
    return ordered, list(peaks.values())
