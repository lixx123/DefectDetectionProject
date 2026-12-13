"""Exercise the exact packaged GUI action with a known 048-L RAW."""
import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow


def run(raw_path, output):
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setApplicationName('H3-048L-Packaged-QA')
    window = MainWindow()
    window.show()

    def pixels(dialog):
        image = dialog.viewer.base_item.pixmap().toImage().convertToFormat(QImage.Format.Format_Grayscale8)
        return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()].copy()

    show_result = window._show_h3_result

    def verify(result, result_path):
        show_result(result, result_path)
        app.processEvents()
        controls = window._h3_controls
        assert window.tabs.currentIndex() == 0
        assert len(window.viewer.overlays) == window.proxy.rowCount() == 92
        assert set(controls.controls) == {1, 2, 3, 4}
        before = pixels(window)
        minimum, maximum = controls.controls[2]
        lo, hi = minimum.value(), maximum.value()
        maximum.setValue((lo + hi) // 2)
        changed = before != pixels(window)
        assert changed.any() and np.all(controls.band_ids[changed] == 2)
        controls.reset_window(minimum, maximum, lo, hi)
        assert np.array_equal(before, pixels(window))
        rows, _ = np.where(controls.band_ids == 2)
        mid = int(np.median(rows))
        columns = np.flatnonzero(controls.band_ids[mid] == 2)
        left, right = np.quantile(columns, [0.35, 0.55])
        window.viewer.fit()
        app.processEvents()
        a = window.viewer.mapFromScene(left * 4, (mid - 9) * 4)
        b = window.viewer.mapFromScene(right * 4, (mid + 9) * 4)
        controls._pick_buttons[2].click()
        QTest.mousePress(window.viewer.viewport(), Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(window.viewer.viewport(), b)
        QTest.mouseRelease(window.viewer.viewport(), Qt.MouseButton.LeftButton, pos=b)
        assert not controls._pick_buttons[2].isChecked()
        selected = before != pixels(window)
        assert selected.any() and np.all(controls.band_ids[selected] == 2)
        assert len(window.viewer.overlays) == 92
        controls.reset_window(minimum, maximum, lo, hi)
        assert np.array_equal(before, pixels(window))
        window._viewer_selected('001')
        assert window.table.currentIndex().isValid()
        window.viewer.fit()
        assert window.grab().save(str(out / 'H3_048_L_GUI.png'))
        (out / 'receipt.json').write_text(json.dumps({
            'status': 'PASS', 'surface': 'main_detection_page', 'work_bands': 4, 'overlays': 92, 'table_rows': 92,
            'band_2_changed_pixels': int(changed.sum()), 'region_changed_pixels': int(selected.sum()), 'engine_output': str(result_path),
        }, ensure_ascii=False, indent=2), encoding='utf-8')
        window.close()
        app.exit(0)

    window._show_h3_result = verify

    def detect_when_ready():
        if window.controller.busy or window.raw_path is None:
            QTimer.singleShot(100, detect_when_ready)
            return
        assert not hasattr(window, 'h3_action')
        assert window.start_action.isEnabled()
        window.start_action.trigger()

    def start():
        if window.controller.busy:
            QTimer.singleShot(200, start)
            return
        window.open_raw(raw_path)
        QTimer.singleShot(100, detect_when_ready)

    QTimer.singleShot(0, start)
    QTimer.singleShot(300_000, lambda: app.exit(2))
    return app.exec()
