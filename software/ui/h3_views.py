"""Views backed by one verified H3 run. Pixel units only."""
import csv
import json
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
    QSplitter, QPlainTextEdit, QComboBox, QPushButton, QMessageBox, QCheckBox, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView)

from ui.models.result_view_model import DisplayFrame, ViewMode


@dataclass
class Region:
    key: str
    box: tuple
    mask: np.ndarray
    row: dict


def region(folder, row, width, height):
    box = tuple(json.loads(row.get('bbox') or row['bbox_xyxy_exclusive']))
    x, y, right, bottom = box
    path = (folder / row['mask_path']).resolve()
    if not path.is_relative_to(folder.resolve()) or not (0 <= x < right <= width and 0 <= y < bottom <= height):
        raise ValueError('候选范围或掩膜路径无效')
    with np.load(path, allow_pickle=False) as z:
        mask = z['mask'].astype(bool)
        bounds = z['bbox' if 'bbox' in z else 'global_RAW_bbox_xyxy_exclusive']
        area = int(row.get('area_px') or row['baseline_source_area_px2'])
        if tuple(bounds) != box or mask.shape != (bottom-y, right-x) or mask.sum() != area:
            raise ValueError(f'掩膜坐标或面积与测量表不一致：{path.name}')
    return Region(row.get('id') or row['new_id'], box, mask, row)


def load_regions(folder, rows, receipt, width, height):
    reviews = []
    table = folder / 'EDGE_REVIEW_REMAINDERS.csv'
    if table.is_file():
        with table.open(encoding='utf-8-sig', newline='') as stream:
            reviews = list(csv.DictReader(stream))
    if len(reviews) != receipt['review_count']:
        raise ValueError('待复核数量与回执不一致')
    records = [region(folder, row, width, height) for row in rows + reviews]
    if len({r.key for r in records}) != len(records):
        raise ValueError('重复候选 ID')
    return records


def band_frame(result, mode):
    ids = result.band_ids
    rgb = np.zeros((*ids.shape, 3), dtype=np.uint8)
    labels = []
    colors = [(35, 119, 177), (16, 150, 122), (175, 105, 29), (134, 88, 178), (190, 71, 100)]
    if mode == ViewMode.ROI:
        rgb[ids != 0] = 255
    else:
        for i, band in enumerate(np.unique(ids[ids != 0])):
            active = ids == band
            rgb[active] = colors[i % len(colors)]
            ys = np.flatnonzero(active.any(axis=1))
            y = ys[len(ys)//2]
            xs = np.flatnonzero(active[y])
            labels.append((f'Band {band}', int(xs[len(xs)//3])*4, int(y)*4))
    image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888)
    return DisplayFrame(image.copy(), result.width, result.height, labels=tuple(labels))


def update_masks(window):
    viewer = window.viewer
    for item in viewer.mask_items:
        viewer.scene().removeItem(item)
    viewer.mask_items.clear()
    if not window.mask_action.isChecked() or window.view_selector.currentText() != ViewMode.FINAL:
        return
    result = window.table_model.view_model
    for overlay, record in zip(result.overlays, result.records):
        if overlay.defect_id not in viewer.overlays:
            continue
        x, y, w, h = record.box
        rgba = np.zeros((h-y, w-x, 4), dtype=np.uint8)
        rgba[record.mask] = (0, 255, 195, 215)
        image = QImage(rgba.data, w-x, h-y, rgba.strides[0], QImage.Format.Format_RGBA8888)
        item = viewer.scene().addPixmap(QPixmap.fromImage(image))
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        item.setPos(x, y)
        item.setZValue(-5)
        viewer.mask_items.append(item)


def text_page(text):
    page = QPlainTextEdit()
    page.setReadOnly(True)
    page.setPlainText(text)
    return page


class RegionPage(QWidget):
    def __init__(self, window, result, review=False):
        super().__init__()
        self.window = window
        self.review = review
        n = len(result.defects)
        self.records = result.records[n:] if review else result.records[:n]
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f'待复核残余  {len(self.records)}   ·   复核意见单独保存，不修改检测结果' if review
                                else f'主候选  {n}   ·   RAW 原始像素局部图'))
        split = QSplitter()
        layout.addWidget(split, 1)
        self.items = QListWidget()
        split.addWidget(self.items)
        right = QWidget()
        box = QVBoxLayout(right)
        split.addWidget(right)
        split.setSizes([260, 950])
        self.info = QLabel('本次没有待复核项' if review else '本次没有主候选')
        self.info.setWordWrap(True)
        box.addWidget(self.info)
        self.overlay = QCheckBox('显示精确掩膜（青绿）')
        self.overlay.setChecked(True)
        self.overlay.toggled.connect(self.render)
        box.addWidget(self.overlay)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(100, 100)
        self.preview.setSizePolicy(self.preview.sizePolicy().Policy.Ignored, self.preview.sizePolicy().Policy.Ignored)
        box.addWidget(self.preview, 1)
        if review and self.records:
            self.path = window._h3_run / 'human_review.json'
            self.decisions = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
            controls = QHBoxLayout()
            self.choice = QComboBox()
            self.choice.addItems(['未复核', '确认疵病', '排除', '待确认'])
            controls.addWidget(self.choice)
            save = QPushButton('保存本项复核意见')
            save.clicked.connect(self.save)
            controls.addWidget(save)
            self.status = QLabel()
            controls.addWidget(self.status, 1)
            box.addLayout(controls)
        for i, r in enumerate(self.records, 1):
            prefix = 'R' if review else ''
            self.items.addItem(f"{prefix}{i:03d}    条带 {r.row['band_id']}    {int(r.mask.sum())} px²")
        self.items.currentRowChanged.connect(self.select)
        self.items.setCurrentRow(0)

    def save(self):
        key = self.records[self.items.currentRow()].key
        values = {**self.decisions, key: self.choice.currentText()}
        data = json.dumps(values, ensure_ascii=False, indent=2).encode()
        file = QSaveFile(str(self.path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data) or not file.commit():
            QMessageBox.warning(self, '复核保存失败', file.errorString())
            return
        self.decisions = values
        self.status.setText('已保存到本次运行目录 · human_review.json')

    def select(self, i):
        if i < 0:
            return
        if i >= len(self.records):
            if self.isVisible():
                self.window._viewer_selected(self.items.item(i).text().split()[0])
            self.render()
            return
        r = self.records[i]
        if self.review:
            self.choice.setCurrentText(self.decisions.get(r.key, '未复核'))
            self.status.clear()
        elif self.isVisible():
            self.window._viewer_selected(f'{i+1:03d}')
        length = float(r.row.get('feret_px') or r.row['baseline_Feret_px'])
        self.info.setText(f"{r.key}    条带 {r.row['band_id']}    {r.row.get('grade','待复核')}    "
                          f"面积 {int(r.mask.sum())} px²    最大 Feret {length:.3f} px    边界 {r.box}（右下不含）")
        self.render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render()

    def render(self):
        i = self.items.currentRow()
        raw = self.window.raw
        if i < 0 or raw is None:
            return
        manual = i >= len(self.records)
        if manual:
            m = self.window.manual.marks[i-len(self.records)]
            x, y, right, bottom = m.x, m.y, m.right, m.bottom
            self.info.setText(f'{m.number}    人工补框    {m.grade}    边界 {(x,y,right,bottom)}（右下不含）')
        else:
            r = self.records[i]
            x, y, right, bottom = r.box
        left, top = max(0, x-32), max(0, y-32)
        image = raw.crop(left, top, min(raw.width, right+32), min(raw.height, bottom+32))
        image = image.convertToFormat(QImage.Format.Format_RGB888)
        if manual:
            from PySide6.QtGui import QPainter, QPen, QColor
            painter = QPainter(image)
            painter.setPen(QPen(QColor('#ff9138'), 2))
            painter.drawRect(x-left, y-top, right-x-1, bottom-y-1)
            painter.end()
        elif self.overlay.isChecked():
            pixels = np.frombuffer(image.bits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            pixels = pixels[:, :image.width()*3].reshape(image.height(), image.width(), 3)
            pixels[y-top:bottom-top, x-left:right-left][r.mask] = (0, 255, 195)
        self.preview.setPixmap(QPixmap.fromImage(image).scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio))


def pages(window, result, run):
    bands = sorted(window._h3_controls.controls)
    audit = [f'输入  {window.raw_path}', f'运行目录  {run}', f'工作条带  {bands}',
             f'已核对表格、回执和逐项掩膜   主候选 {len(result.defects)}   待复核 {result.review_count}']
    for name in ('execution_times.json', 'edge_spot_receipt.json', 'edge_partition_audit.json', 'candidate_stats.json'):
        path = result.folder / name
        if path.is_file():
            audit.extend(['', name, json.dumps(json.loads(path.read_text(encoding='utf-8')), ensure_ascii=False, indent=2)])
    summary = QWidget()
    layout = QVBoxLayout(summary)
    heading = QLabel()
    layout.addWidget(heading)
    table = QTableWidget(0, 9)
    table.setHorizontalHeaderLabels(['条带', '大', '中', '小', '未分级', '自动', '人工', '合计', '自动面积 px²'])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.verticalHeader().hide()
    table.setAlternatingRowColors(True)
    layout.addWidget(table, 1)
    layout.addWidget(QLabel('各等级包含自动检测与人工补框。人工框按中心归属条带，不估算面积和 Feret。明细自动保存至疵病汇总.csv。'))
    from ui.manual_marks import ManualMarks
    window.manual = ManualMarks(window, result, run, layout, table, heading)
    return [RegionPage(window, result), summary, text_page('\n'.join(audit)),
            RegionPage(window, result, True)]
