"""Portable H3 result snapshots, separate from the legacy repository."""
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
from PySide6.QtCore import Qt, QSettings
from ui import h3_cache
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QFont
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton,
                               QFileDialog, QListWidget, QLabel, QMessageBox)

from ui.h3_inspection import load_h3_result
from ui.manual_marks import HEADERS, write_csv, save_marks, read_marks
from ui.raw_image_provider import RawImageProvider
from ui.widgets.filter_metadata_dialog import FilterMetadataDialog


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def render(path, raw, run, result, marks, windows):
    width, height = result.width, result.height
    dn = np.memmap(raw, dtype='>u2', mode='r', shape=(height, width))
    ids = np.load(run / 'input/detect.npy', mmap_mode='r', allow_pickle=False)
    if ids.shape != dn.shape:
        raise ValueError('原图与条带尺寸不一致')
    image = QImage(width, height, QImage.Format.Format_RGB888)
    pixels = np.frombuffer(image.bits(), np.uint8).reshape(height, image.bytesPerLine())
    for y in range(0, height, 256):
        block = dn[y:y+256].astype(np.float32)
        bands = ids[y:y+256]
        gray = np.clip(block * (255/4095), 0, 255).astype(np.uint8)
        for band, (lo, hi) in windows.items():
            mask = bands == band
            gray[mask] = np.clip((block[mask]-lo)*(255/(hi-lo)), 0, 255)
        pixels[y:y+256, :width*3].reshape(-1, width, 3)[:] = gray[:, :, None]
    painter = QPainter(image)
    try:
        font = QFont('Arial')
        font.setPixelSize(26)
        font.setBold(True)
        painter.setFont(font)

        def draw(box, text, color, manual=False):
            x, y, r, b = map(round, box)
            painter.setPen(QPen(QColor(color), 3, Qt.DashLine if manual else Qt.SolidLine))
            painter.drawRect(x, y, max(1, r-x-1), max(1, b-y-1))
            tx = min(x, width-painter.fontMetrics().horizontalAdvance(text)-5)
            ty = y-6 if y > 40 else min(height-6, b+30)
            painter.setPen(QColor('black'))
            painter.drawText(tx+1, ty+1, text)
            painter.setPen(QColor(color))
            painter.drawText(tx, ty, text)

        for o in result.overlays:
            draw(o.display_bbox, f'{o.defect_id}  {o.length_px:.1f}px',
                 {'LARGE':'#ff538b', 'MEDIUM':'#ffe334'}.get(o.grade, '#55aaff'))
        for m in marks:
            draw((m.x,m.y,m.right,m.bottom), m.number, '#ff9138', True)
    finally:
        painter.end()
    if not image.save(str(path), 'PNG', 85):
        raise OSError('标注图写入失败，请检查磁盘空间')


def snapshot(w):
    manual = w.manual
    table = manual.table
    stats = [[table.horizontalHeaderItem(j).text() for j in range(table.columnCount())]]
    stats.extend([table.item(i,j).text() for j in range(table.columnCount())]
                 for i in range(table.rowCount()))
    windows = {b: (lo.value(), hi.value()) for b,(lo,hi) in w._h3_controls.controls.items()}
    return (w.raw_path, w._h3_run, manual.result, list(manual.marks),
            list(manual.records), stats, windows)


def archive(parent, filter_id, notes, data):
    raw, run, result, marks, records, stats, windows = data
    now = datetime.now()
    label = re.sub(r'[^\w.-]', '_', filter_id)[:30]
    name = f'H3_{label}_{now:%Y%m%d_%H%M%S}_{uuid4().hex[:6]}'
    target = Path(parent) / name
    with TemporaryDirectory(dir=parent, prefix='.h3-') as tmp:
        stage = Path(tmp) / 'result'
        inputs = stage / 'input'
        inputs.mkdir(parents=True)
        info = json.loads((run/'input/inputs.json').read_text('utf8'))['input']
        shutil.copyfile(raw, stage/'source.raw')
        if digest(stage/'source.raw') != info['raw_sha256']:
            raise ValueError('RAW 已更换或损坏，与检测时的指纹不符')
        shutil.copyfile(run/'input/detect.npy', inputs/'detect.npy')
        if digest(inputs/'detect.npy') != info['ids_sha256']:
            raise ValueError('条带数据校验失败')
        info['sample_id'] = 'H3'
        (inputs/'inputs.json').write_text(json.dumps({'input':info}, ensure_ascii=False),'utf8')
        folder = stage/'runs/FAST_V3/H3/A1'
        shutil.copytree(result.folder, folder, ignore=shutil.ignore_patterns('*.png','*.html'))
        save_marks(stage/'manual_defects.csv', marks)
        if (run/'human_review.json').is_file():
            shutil.copyfile(run/'human_review.json', stage/'human_review.json')
        write_csv(stage/'疵病汇总.csv', HEADERS, records)
        write_csv(stage/'分级统计.csv', stats[0], stats[1:])
        render(stage/'完整标注.png', stage/'source.raw', stage, result, marks, windows)
        meta = dict(schema='H3-1', filter_id=filter_id, notes=notes,
                    saved_at=now.isoformat(timespec='seconds'), original=Path(info['raw']).name,
                    auto=len(result.defects), manual=len(marks), total=len(records),
                    review=result.review_count, windows=windows)
        meta['sha256'] = {p.relative_to(stage).as_posix():digest(p)
                          for p in stage.rglob('*') if p.is_file()}
        (stage/'H3.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2),'utf8')
        stage.rename(target)
    return target/'H3.json', meta


def restore(path, root):
    source = path.parent.resolve()
    meta = json.loads(path.read_text('utf8'))
    if meta['schema'] != 'H3-1':
        raise ValueError('不支持的 H3 结果格式')
    root.mkdir(parents=True, exist_ok=True)
    run = root / uuid4().hex
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)/'work'
        stage.mkdir()
        for name, expected in meta['sha256'].items():
            src = (source/name).resolve()
            dst = (stage/name).resolve()
            if not src.is_relative_to(source) or not dst.is_relative_to(stage.resolve()):
                raise ValueError('非法归档路径')
            if name in ('完整标注.png','疵病汇总.csv','分级统计.csv'):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            if digest(dst) != expected:
                raise ValueError(f'文件校验失败：{name}')
        if json.loads((stage/'input/inputs.json').read_text('utf8'))['input']['sample_id'] != 'H3':
            raise ValueError('样本目录无效')
        marks = read_marks(stage/'manual_defects.csv', 11276, 9200)
        result = load_h3_result(stage/'source.raw', stage)
        if (len(marks), len(result.defects), result.review_count) != (meta['manual'],meta['auto'],meta['review']):
            raise ValueError('正式记录计数不一致')
        original = Path(meta['original']).name
        if original != meta['original'] or not original.lower().endswith('.raw') or ':' in original:
            raise ValueError('原图名称无效')
        if original.lower() != 'source.raw':
            (stage/'source.raw').rename(stage/original)
        stage.rename(run)
    result.folder = run/'runs/FAST_V3/H3/A1'
    return run, result, meta


def settings():
    return QSettings('H3', 'FilterInspection')


def remember(path):
    s = settings()
    recent = s.value('archives', [], type=list)
    s.setValue('archives', [str(path)] + [v for v in recent if v != str(path)][:99])
    s.setValue('directory', str(path.parent.parent))


def choose_save(w):
    dialog = FilterMetadataDialog(w)
    dialog.filter_id.setText(w.archive_info.get('filter_id',''))
    dialog.notes.setText(w.archive_info.get('notes',''))
    if not dialog.exec():
        return
    parent = QFileDialog.getExistingDirectory(w, '选择保存位置（自动建立独立结果文件夹）',
                                               settings().value('directory', str(Path.home())))
    if parent:
        data = snapshot(w)
        fid, notes = dialog.filter_id.text().strip(), dialog.notes.text()
        w.controller.submit('h3_saved', lambda: archive(parent, fid, notes, data), operation_name='save')


def history(w):
    dialog = QDialog(w)
    dialog.setWindowTitle('历史结果')
    dialog.resize(800, 440)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel('最近保存的 H3 正式结果  ·  双击继续编辑，原版本保留'))
    items = QListWidget()
    layout.addWidget(items)
    paths = []
    for entry in settings().value('archives', [], type=list):
        path = Path(entry)
        try:
            m = json.loads(path.read_text('utf8'))
            items.addItem(f"{m['saved_at']}    {m['filter_id']}    {m['original']}    合计 {m['total']}")
            items.item(items.count()-1).setToolTip(str(path))
            paths.append(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    row = QHBoxLayout()
    layout.addLayout(row)
    legacy, browse, open_button = [QPushButton(t) for t in ('旧版历史记录','浏览 H3.json…','打开结果')]
    for button in (legacy,browse,open_button):
        row.addWidget(button)
    open_button.setEnabled(bool(paths))
    items.setCurrentRow(0)
    open_button.clicked.connect(dialog.accept)
    items.itemDoubleClicked.connect(lambda *_:dialog.accept())
    legacy.clicked.connect(lambda: dialog.done(2))
    browse.clicked.connect(lambda: dialog.done(3))
    choice = dialog.exec()
    if choice == 2:
        w.controller.history()
        return
    if choice == 3:
        file, _ = QFileDialog.getOpenFileName(w, '打开正式结果', settings().value('directory',''), 'H3 (H3.json)')
        if not file:
            return
        path = Path(file)
    elif choice == 1 and items.currentRow() >= 0:
        path = paths[items.currentRow()]
    else:
        return
    def open_copy():
        value = restore(path, h3_cache.prepare())
        run = value[0]
        run.with_suffix('.origin').write_text(str(path.parent/'source.raw'), 'utf8')
        return value
    w.controller.submit('h3_loaded', open_copy, operation_name='load_history')


def install(w, value):
    run, result, meta = value
    lease = h3_cache.reserve(run)
    provider = RawImageProvider(run/meta['original'])
    w.clear_result()
    w.raw, w.raw_path = provider, provider.path
    w._show_h3_result(result, run)
    w._cache_lease = lease
    w.archive_info = meta
    w.file_info.setText(f"{meta['filter_id']} · {meta['original']}\n{meta['notes']}")
    controls = w._h3_controls
    for b,(lo,hi) in controls.controls.items():
        low, high = meta['windows'][str(b)]
        controls.reset_window(lo, hi, low, high)
