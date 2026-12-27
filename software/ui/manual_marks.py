"""Manual H3 annotations are separate from measured objects and masks."""
import csv
import io
from dataclasses import dataclass, astuple, replace
from math import ceil, floor

import numpy as np
from PySide6.QtCore import Qt, QSaveFile, QIODevice
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QInputDialog, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem)

from ui.models.result_view_model import ViewMode

NAMES = {'LARGE': '大', 'MEDIUM': '中', 'SMALL': '小', 'UNKNOWN': '未分级'}
HEADERS = ['编号', '来源', '等级', '条带', '中心 X', '中心 Y', '面积 px²', 'Feret px',
           '左 X', '上 Y', '右 X（不含）', '下 Y（不含）']
GRADES = ('未分级', '大', '中', '小')
FIELDS = ('id', 'band_id', 'manual_grade', 'x0', 'y0', 'x1_exclusive', 'y1_exclusive')


@dataclass(frozen=True)
class Mark:
    number: str
    band: int
    grade: str
    x: int
    y: int
    right: int
    bottom: int

    def overlaps(self, box, mask=None):
        x, y, r, b = box
        left, top = max(self.x, x), max(self.y, y)
        end, base = min(self.right, r), min(self.bottom, b)
        if left >= end or top >= base:
            return False
        return mask is None or mask[top-y:base-y, left-x:end-x].any()


def read_marks(path, width, height):
    if not path.exists():
        return []
    marks = []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.reader(stream)
        if next(rows, None) != list(FIELDS):
            raise ValueError('人工记录表头无效')
        for number, band, grade, *coords in rows:
            x, y, r, b = map(int, coords)
            if not (number.startswith('M') and number[1:].isdecimal()
                    and grade in GRADES and 0 <= x < r <= width and 0 <= y < b <= height
                    and all(m.number != number for m in marks)):
                raise ValueError('人工记录编号、等级或坐标无效')
            marks.append(Mark(number, int(band), grade, x, y, r, b))
    return marks


def save_marks(path, marks):
    write_csv(path, FIELDS, (astuple(m) for m in marks))


def write_csv(path, fields, rows):
    data = io.StringIO(newline='')
    writer = csv.writer(data)
    writer.writerow(fields)
    writer.writerows(rows)
    payload = data.getvalue().encode('utf-8-sig')
    file = QSaveFile(str(path))
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(file.errorString())
    if file.write(payload) != len(payload) or not file.commit():
        raise OSError(file.errorString())


class ManualMarks:
    def __init__(self, window, result, run, layout, table, heading):
        self.window, self.result = window, result
        self.table, self.heading = table, heading
        self.path = run / 'manual_defects.csv'
        self.ids_path = run / 'input/detect.npy'
        self.items = []
        self.bands = sorted(window._h3_controls.controls)
        self.col = 6
        self.export = run / '疵病汇总.csv'
        self.heading.setStyleSheet('font-size:17px;font-weight:600;padding:6px;color:#184268')
        self.status = QLabel()
        layout.addWidget(self.status)
        self.list = QTableWidget(0, 8)
        self.list.setHorizontalHeaderLabels(HEADERS[:8])
        self.list.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setAlternatingRowColors(True)
        self.list.verticalHeader().hide()
        self.list.cellDoubleClicked.connect(self.locate)
        layout.addWidget(self.list, 2)
        self.remove = QPushButton('删除选中补框')
        self.remove.clicked.connect(self.delete)
        self.list.itemSelectionChanged.connect(
            lambda: self.remove.setEnabled(not self.window.controller.busy and self.list.currentRow() >= len(self.result.defects) and bool(self.list.selectedItems())))
        layout.addWidget(self.remove, 0, Qt.AlignmentFlag.AlignRight)
        self.valid = True
        try:
            self.marks = read_marks(self.path, result.width, result.height)
        except (OSError, ValueError, csv.Error) as exc:
            self.valid = False
            self.marks = []
            QMessageBox.warning(window, '无法读取人工补框', f'{exc}\n已禁止覆盖 {self.path}')
        self.refresh()

    def add(self, rect):
        w = self.window
        w.manual_action.setChecked(False)
        x, y = max(0, floor(rect.left())), max(0, floor(rect.top()))
        r, b = min(self.result.width, ceil(rect.right())), min(self.result.height, ceil(rect.bottom()))
        if x >= r or y >= b or not self.valid:
            return
        try:
            ids = np.load(self.ids_path, mmap_mode='r', allow_pickle=False)
            band = int(ids[(y+b)//2, (x+r)//2])
        except (OSError, ValueError, IndexError) as exc:
            QMessageBox.warning(w, '无法读取条带', str(exc))
            return
        number = max((int(m.number[1:]) for m in self.marks), default=0)+1
        mark = Mark(f'M{number:03d}', band, GRADES[0], x, y, r, b)
        warnings = []
        for m in self.marks:
            box = (m.x, m.y, m.right, m.bottom)
            if box == (x, y, r, b):
                w.statusBar().showMessage(f'与 {m.number} 完全重复，未添加', 5000)
                return
            if mark.overlaps(box):
                warnings.append(m.number)
        for i, record in enumerate(self.result.records):
            if mark.overlaps(record.box, record.mask):
                warnings.append(f'{i+1:03d}' if i < len(self.result.defects) else '待复核 '+record.key)
        if warnings and QMessageBox.question(
                w, '核对重叠区域', '框内与已有对象重叠（'+ '、'.join(warnings[:5]) +
                '）。确认是另一处独立疵病？', QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) != QMessageBox.Yes:
            return
        where = f'条带 {band}' if band in self.bands else '工作区外'
        grade, ok = QInputDialog.getItem(w, '手动补框',
            f'{mark.number}  ·  {where}  ·  框宽高 {r-x} × {b-y} px\n人工等级（不按框面积推算）', GRADES, 0, False)
        if ok:
            self.commit([*self.marks, Mark(mark.number, band, grade, x, y, r, b)])

    def delete(self):
        i = self.list.currentRow() - len(self.result.defects)
        if i >= 0 and QMessageBox.question(self.window, '删除补框',
                f'删除 {self.marks[i].number} 并更新统计？', QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) == QMessageBox.Yes:
            self.commit(self.marks[:i] + self.marks[i+1:])

    def commit(self, marks):
        try:
            save_marks(self.path, marks)
        except OSError as exc:
            QMessageBox.warning(self.window, '保存失败，统计未更改', str(exc))
            return
        self.marks = marks
        self.refresh()
        self.window._manual_details()


    def locate(self, row, column):
        w = self.window
        w.tabs.setCurrentIndex(0)
        w.view_selector.setCurrentText(ViewMode.FINAL)
        w.box_action.setChecked(True)
        w.clear_filters()
        w._viewer_selected(self.list.item(row, 0).text())

    def refresh(self):
        w = self.window
        total = len(self.result.defects)
        rows = [(d[0], '自动', *d[2:]) for d in self.result.defects]
        boxes = [r.box for r in self.result.records[:total]]
        grades = {v: k for k, v in NAMES.items()}
        for m in self.marks:
            band = str(m.band) if m.band in self.bands else '区外'
            rows.append((m.number, '人工', grades[m.grade], (m.x+m.right)/2, (m.y+m.bottom)/2,
                         None, None, None, None, band, 'WORK' if band != '区外' else '区外'))
            boxes.append((m.x, m.y, m.right, m.bottom))
        # A separate display model keeps the engine records, masks and review offsets intact.
        w.selection.set(None)
        w.table_model.set_result(replace(self.result, defects=rows))
        self.list.setRowCount(len(rows))
        records = self.records = []
        for i, (d, box) in enumerate(zip(rows, boxes)):
            record = (d[0], d[1], NAMES.get(d[2], '未分级'), d[9], d[3], d[4], d[5], d[7], *box)
            records.append(record)
            for j, v in enumerate(record[:8]):
                text = '—' if v is None else f'{v:.2f}' if isinstance(v, float) else str(v)
                cell = QTableWidgetItem(text)
                if i >= total:
                    cell.setBackground(QColor('#fff1df'))
                self.list.setItem(i, j, cell)
        title = (f'疵病合计 {len(rows)}   ·   自动 {total}   ·   人工 {len(self.marks)}'
                 if self.valid else f'自动 {total}   ·   人工记录不可用')
        title += f'   ·   待复核 {self.result.review_count}（另计）'
        self.heading.setText(title)
        w.summary.setText(title)
        bands = [str(b) for b in self.bands]
        if any(r[3] == '区外' for r in records):
            bands.append('区外')
        self.table.setRowCount(len(bands)+1)
        self.table.setMaximumHeight(self.table.horizontalHeader().sizeHint().height()
                                    + self.table.verticalHeader().length() + 6)
        info = []
        for i, band in enumerate([*bands, '全部']):
            group = [d for d in records if band == '全部' or d[3] == band]
            n = sum(d[1] == '人工' for d in group)
            counts = [sum(d[2] == grade for d in group) for grade in NAMES.values()]
            values = [band, *counts, len(group)-n, n, len(group), sum(d[6] or 0 for d in group)]
            if band != '全部':
                info.append(f'条带 {band} · {len(group)} 个疵病')
            for j, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                if band == '全部' or j == 7:
                    cell.setBackground(QColor('#ddecfb'))
                self.table.setItem(i, j, cell)
        w.bands.setText('\n'.join(info))
        self.status.setText('全部疵病明细    ·    双击定位    ·    浅橙色为人工补框')
        self.status.setToolTip(str(self.export))
        if self.valid:
            try:
                write_csv(self.export, HEADERS, records)
                w.statusBar().showMessage(f'疵病汇总已保存到 {self.export}', 8000)
            except OSError as exc:
                QMessageBox.warning(w, '汇总表未更新', f'请关闭占用文件的程序后重试。{self.export}\n{exc}')
        self.list.clearSelection()
        self.remove.setEnabled(False)
        for item in self.items:
            w.viewer.scene().removeItem(item)
        self.items.clear()
        pen = QPen(QColor('#ff9138'), 2, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        for i, m in enumerate(self.marks):
            box = w.viewer.scene().addRect(m.x, m.y, m.right-m.x, m.bottom-m.y, pen)
            label = w.viewer.scene().addSimpleText(m.number)
            label.setBrush(pen.color())
            label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setPos(m.x, m.bottom)
            for item in (box, label):
                item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                item.setZValue(30)
            self.items.append(box)
            self.items.append(label)
        w._populate_filters()
        self.visibility()

    def visibility(self):
        w = self.window
        visible = set(w._visible_ids())
        for m, box, label in zip(self.marks, self.items[::2], self.items[1::2]):
            final = w.view_selector.currentText() == ViewMode.FINAL and m.number in visible
            box.setVisible(final and w.box_action.isChecked())
            label.setVisible(final and w.id_action.isChecked())
