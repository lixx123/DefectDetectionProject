"""Interactive per-band contrast for an aligned RAW thumbnail and band mask."""
import numpy as np
from PySide6.QtCore import QTimer, Signal
from math import ceil, floor
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QDialog, QStackedWidget, QComboBox, QLabel, QHBoxLayout, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ui.image_viewer import ImageViewer
from ui.models.result_view_model import DisplayFrame


class BandContrastControls(QWidget):
    selection_started = Signal()

    def __init__(self, sample, band_ids, width, height, viewer, parent=None):
        super().__init__(parent)
        if sample.shape != band_ids.shape or sample.ndim != 2:
            raise ValueError('RAW 预览和工作条带掩膜尺寸不一致')
        self.sample, self.band_ids = sample, band_ids
        self.width_px, self.height_px = width, height
        self.controls = {}
        self._pick_band = None
        self._pick_buttons = {}
        self.viewer = viewer
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        layout.addLayout(line)
        self.selector = QComboBox()
        settings = QStackedWidget()
        line.addWidget(self.selector)
        line.addWidget(settings, 1)
        self.selector.currentIndexChanged.connect(settings.setCurrentIndex)

        for band in sorted(int(i) for i in np.unique(band_ids) if i):
            values = sample[band_ids == band]
            limits = np.percentile(values, [0.5, 99.5])
            lo = min(65534, int(np.floor(limits[0])))
            hi = max(lo + 1, int(np.ceil(limits[1])))
            minimum, maximum = QSpinBox(), QSpinBox()
            minimum.setRange(0, 65534)
            maximum.setRange(1, 65535)
            minimum.setValue(lo)
            maximum.setValue(hi)
            minimum.setMaximum(hi - 1)
            maximum.setMinimum(lo + 1)
            minimum.valueChanged.connect(lambda v, control=maximum: control.setMinimum(v + 1))
            maximum.valueChanged.connect(lambda v, control=minimum: control.setMaximum(v - 1))
            minimum.valueChanged.connect(self.refresh)
            maximum.valueChanged.connect(self.refresh)
            row = QWidget()
            fields = QHBoxLayout(row)
            fields.setContentsMargins(0, 0, 0, 0)
            minimum.setPrefix('低 ')
            maximum.setPrefix('高 ')
            fields.addWidget(minimum)
            fields.addWidget(maximum)
            reset = QPushButton('自动')
            reset.clicked.connect(lambda _, a=minimum, b=maximum, l=lo, h=hi: self.reset_window(a, b, l, h))
            fields.addWidget(reset)
            pick = QPushButton('框选 DN')
            pick.setCheckable(True)
            pick.setToolTip('在该条带内拖框，用框内像素设置显示范围')
            pick.toggled.connect(lambda enabled, b=band: self._pick(b, enabled))
            fields.addWidget(pick)
            self._pick_buttons[band] = pick
            settings.addWidget(row)
            self.selector.addItem(f'条带 {band}', band)
            self.controls[band] = (minimum, maximum)
        if not self.controls:
            raise ValueError('没有可显示的工作条带')
        self.hint = QLabel('')
        self.hint.hide()
        self.selector.currentIndexChanged.connect(lambda _: self.cancel_selection())
        layout.addWidget(self.hint)
        viewer.region_selected.connect(self._apply_region)

    def cancel_selection(self):
        if self._pick_band is not None:
            self._pick_buttons[self._pick_band].setChecked(False)
        self.hint.hide()

    def _pick(self, band, enabled):
        if enabled and self._pick_band is not None and self._pick_band != band:
            self._pick_buttons[self._pick_band].setChecked(False)
        self._pick_band = band if enabled else None
        if enabled:
            self.selection_started.emit()
        self.viewer.set_region_selection(enabled)
        self.hint.setVisible(enabled)
        if enabled:
            self.hint.setText(f'请在条带 {band} 内拖框；再点一次可取消')

    def _apply_region(self, rect):
        band = self._pick_band
        if band is None:
            return
        height, width = self.sample.shape
        x0 = max(0, floor(rect.left() * width / self.width_px))
        x1 = min(width, ceil(rect.right() * width / self.width_px))
        y0 = max(0, floor(rect.top() * height / self.height_px))
        y1 = min(height, ceil(rect.bottom() * height / self.height_px))
        if x0 >= x1 or y0 >= y1:
            self.hint.setText(f'请重新框选条带 {band} 内的区域')
            return
        area = np.s_[y0:y1, x0:x1]
        values = self.sample[area][self.band_ids[area] == band]
        if values.size < 4:
            self.hint.setText(f'框内条带 {band} 的有效像素过少，请重新框选')
            return
        low, high = np.percentile(values, [0.5, 99.5])
        lo = min(65534, floor(low))
        hi = max(lo + 1, ceil(high))
        self.reset_window(*self.controls[band], lo, hi)
        self.cancel_selection()

    def reset_window(self, minimum, maximum, low, high):
        minimum.blockSignals(True)
        maximum.blockSignals(True)
        minimum.setMaximum(65534)
        maximum.setMinimum(1)
        minimum.setValue(low)
        maximum.setValue(high)
        minimum.setMaximum(high - 1)
        maximum.setMinimum(low + 1)
        minimum.blockSignals(False)
        maximum.blockSignals(False)
        self.refresh()

    def refresh(self, _=None, *, fit=False):
        gray = np.zeros(self.sample.shape, dtype=np.uint8)
        for band, (minimum, maximum) in self.controls.items():
            pixels = self.band_ids == band
            low, high = minimum.value(), maximum.value()
            values = self.sample[pixels].astype(np.float32)
            gray[pixels] = np.clip((values - low) * (255 / (high - low)), 0, 255)
        image = QImage(gray.data, gray.shape[1], gray.shape[0], gray.strides[0],
                       QImage.Format.Format_Grayscale8).copy()
        self.viewer.set_frame(DisplayFrame(image, self.width_px, self.height_px), fit=fit)
        if hasattr(self, 'after_frame'):
            self.after_frame()


class BandContrastDialog(QDialog):
    def __init__(self, sample, band_ids, width, height, overlays, parent=None):
        super().__init__(parent)
        self.setWindowTitle('工作条带 DN 对比度')
        self.resize(1160, 850)
        layout = QVBoxLayout(self)
        self.viewer = ImageViewer()
        self.panel = BandContrastControls(sample, band_ids, width, height, self.viewer)
        layout.addWidget(self.panel)
        layout.addWidget(self.viewer, 1)
        self.panel.refresh(fit=True)
        self.viewer.set_overlays(overlays)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.viewer.fit)
