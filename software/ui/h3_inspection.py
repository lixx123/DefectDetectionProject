"""H3 LOCAL RAW detection through the bundled engine."""
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from uuid import uuid4

import numpy as np
from PySide6.QtCore import QProcess
from ui import h3_cache
from PySide6.QtWidgets import QMessageBox

from ui.models.result_view_model import Overlay, display_bbox
from ui.raw_image_provider import RawImageProvider
from ui.widgets.band_contrast_dialog import BandContrastControls


@dataclass
class H3Result:
    sample: np.ndarray
    band_ids: np.ndarray
    width: int
    height: int
    overlays: list
    defects: list
    review_count: int
    folder: Path
    records: list

    def values(self, row):
        return self.defects[row]

    def install_controls(self, viewer, parent):
        return BandContrastControls(self.sample, self.band_ids, self.width, self.height, viewer, parent)


def load_h3_result(raw_path, run):
    inputs = json.loads((run / 'input/inputs.json').read_text(encoding='utf-8'))['input']
    raw = RawImageProvider(raw_path)
    try:
        sample = raw.dn_thumbnail(limit=2820)
    finally:
        raw.clear()
    ids = np.load(run / 'input/detect.npy', mmap_mode='r', allow_pickle=False)[::4, ::4].copy()
    if ids.shape != sample.shape:
        raise ValueError('H3 RAW 预览与工作条带掩膜尺寸不同')
    folder = run / 'runs/FAST_V3' / inputs['sample_id'] / 'A1'
    table = folder / 'EDGE_PRIMARY_CANDIDATES.csv'
    edge = table.is_file()
    if not edge:
        table = folder / 'SIZE_NORMAL_CANDIDATES.csv'
    with table.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    overlays, defects = [], []
    for row in rows:
        bbox = tuple(json.loads(row['bbox'] if edge else row['bbox_xyxy_exclusive']))
        length = float(row['feret_px'] if edge else row['baseline_Feret_px'])
        area = int(row['area_px'] if edge else row['baseline_source_area_px2'])
        number = f'{len(overlays) + 1:03d}'
        overlays.append(Overlay(number, bbox, display_bbox(bbox, raw.width, raw.height), row['grade'], length))
        x0, y0, x1, y1 = bbox
        defects.append((number, 'UNKNOWN', row['grade'], (x0+x1)/2, (y0+y1)/2,
                        area, None, length, None, row['band_id'], 'WORK'))
    receipt = json.loads((folder / 'edge_spot_receipt.json').read_text(encoding='utf-8'))
    if len(defects) != receipt['primary_count']:
        raise ValueError('H3 候选表与回执数量不一致')
    from ui.h3_views import load_regions
    records = load_regions(folder, rows, receipt, raw.width, raw.height)
    return H3Result(sample, ids, raw.width, raw.height, overlays, defects, receipt['review_count'], folder, records)


def h3_executable():
    return Path(sys.executable).parent / 'h3_engine/h3_engine.exe'


def start_h3(window, path, *, on_busy, on_result):
    executable = h3_executable()
    if not executable.is_file():
        QMessageBox.warning(window, 'H3 局部检测', f'缺少随包 H3 引擎：{executable}')
        return
    try:
        run = h3_cache.prepare() / uuid4().hex
        lease = h3_cache.reserve(run)
    except OSError as exc:
        QMessageBox.warning(window, 'D 盘缓存不可用', str(exc))
        return
    log = run.with_suffix('.log')
    process = QProcess(window)
    process.setProgram(str(executable))
    process.setArguments(['--input', str(path), '--run-output', str(run), '--threshold-mode', 'local', '--associate-fragments'])
    process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
    process.setStandardOutputFile(str(log))

    def finish(code, status):
        on_busy(False)
        process.deleteLater()
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            QMessageBox.warning(window, 'H3 局部检测失败', f'日志：{log}')
            return
        try:
            result = load_h3_result(path, run)
            window.statusBar().showMessage(f'结果目录：{run}')
            on_result(result, run)
            window._cache_lease = lease
        except (OSError, ValueError, KeyError) as exc:
            QMessageBox.warning(window, 'H3 结果读取失败', str(exc))

    def process_error(error):
        if error == QProcess.ProcessError.FailedToStart:
            on_busy(False)
            QMessageBox.warning(window, 'H3 引擎无法启动', process.errorString())
            process.deleteLater()

    on_busy(True)
    window.statusBar().showMessage('正在运行')
    process.finished.connect(finish)
    process.errorOccurred.connect(process_error)
    process.start()
