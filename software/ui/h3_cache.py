"""Manage only application-owned temporary H3 runs."""
import json
import os
from pathlib import Path
import re
import shutil
import time

from PySide6.QtCore import QLockFile

ROOT = Path(r'D:\H3Cache\h3_runs')
TTL = 7 * 86400


def _link(p):
    return p.is_symlink() or p.is_junction()


def _lock(run):
    lock = QLockFile(str(run.with_suffix('.lock')))
    lock.setStaleLockTime(0)
    return lock if lock.tryLock(0) else None


def reserve(run):
    lock = _lock(run)
    if lock is None:
        raise OSError(f'无法锁定缓存目录 {run.parent}')
    run.with_suffix('.cache').write_text(json.dumps({'h3': run.name}), 'utf8')
    return lock


def _eligible(run, cutoff):
    if not run.exists():
        return not _link(run)
    if not run.is_dir() or _link(run):
        return False
    allowed = {'input', 'analysis_cache', 'runs', 'access.json', 'manual_defects.csv', '疵病汇总.csv'}
    for p in run.iterdir():
        if _link(p):
            return False
        if p.name not in allowed:
            # A restored RAW is disposable only while the archived source still exists.
            if p.suffix.lower() != '.raw' or not p.is_file():
                return False
            ref = run.with_suffix('.origin')
            if not ref.is_file() or _link(ref):
                return False
            src = Path(ref.read_text('utf8'))
            if not src.is_absolute() or not src.is_file() or not (src.parent/'H3.json').is_file():
                return False
            import hashlib
            with src.open('rb') as a, p.open('rb') as b:
                if hashlib.file_digest(a,'sha256').digest() != hashlib.file_digest(b,'sha256').digest():
                    return False
    marks = run/'manual_defects.csv'
    if marks.exists() and len(marks.read_text('utf-8-sig').splitlines()) > 1:
        return False
    def fail(exc):
        raise exc
    for folder, dirs, files in os.walk(run, onerror=fail):
        for name in dirs + files:
            p = Path(folder)/name
            if _link(p) or p.stat().st_mtime > cutoff or name.lower() == 'h3.json':
                return False
            if p.suffix.lower() == '.raw' and p.parent != run:
                return False
    return run.stat().st_mtime <= cutoff


def cleanup(root, now=None):
    cutoff = (time.time() if now is None else now) - TTL
    if not root.is_absolute() or root.resolve() != root or _link(root):
        return
    for tag in root.glob('*.cache'):
        if not re.fullmatch('[a-f0-9]{32}', tag.stem):
            continue
        run = tag.with_suffix('')
        try:
            if _link(tag) or tag.stat().st_mtime > cutoff:
                continue
            if json.loads(tag.read_text('utf8')) != {'h3':run.name}:
                continue
            if any(_link(run.with_suffix(ext)) for ext in ('.lock','.log','.origin')):
                continue
            lock = _lock(run)
            if lock is None:
                continue
            try:
                if not _eligible(run, cutoff):
                    continue
                if run.exists():
                    shutil.rmtree(run)
                run.with_suffix('.log').unlink(missing_ok=True)
                run.with_suffix('.origin').unlink(missing_ok=True)
                tag.unlink()
            finally:
                lock.unlock()
        except (OSError, ValueError):
            continue


def prepare():
    ROOT.mkdir(parents=True, exist_ok=True)
    if ROOT.resolve() != ROOT or _link(ROOT):
        raise OSError(f'缓存目录不可使用链接：{ROOT}')
    cleanup(ROOT)
    return ROOT
