import os
import time
from ui import h3_cache as c


def test_expiry_and_guards(tmp_path):
    root = tmp_path.resolve()
    runs = []
    for i in range(7):
        run = root/f'{i:032x}'
        run.mkdir()
        runs.append(run)
        if i != 5:
            c.reserve(run).unlock()
        (run/'input').mkdir()
        (run/'input'/'data.npy').write_bytes(b'array')
        run.with_suffix('.log').write_text('log')
    (runs[1]/'manual_defects.csv').write_text('id\nM001\n')
    (runs[2]/'H3.json').write_text('{}')
    (runs[3]/'human_review.json').write_text('{}')
    (runs[4]/'sample.raw').write_bytes(b'raw')
    lock = c._lock(runs[6])
    c.cleanup(root)
    assert all(p.exists() for p in runs)
    c.cleanup(root, time.time()+c.TTL+60)
    assert not runs[0].exists() and not runs[0].with_suffix('.log').exists()
    assert all(p.exists() for p in runs[1:])
    lock.unlock()


def test_history_copy(tmp_path):
    root = tmp_path.resolve()
    run = root/('b'*32)
    run.mkdir()
    c.reserve(run).unlock()
    (run/'frame.raw').write_bytes(b'frame')
    (root/'H3.json').write_text('{}')
    src = root/'source.raw'
    run.with_suffix('.origin').write_text(str(src), 'utf8')
    src.write_bytes(b'changed')
    c.cleanup(root, time.time()+c.TTL+60)
    assert run.exists()
    src.write_bytes(b'frame')
    c.cleanup(root, time.time()+c.TTL+60)
    assert not run.exists() and src.read_bytes()==b'frame'
