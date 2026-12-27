"""Exercise packaged GUI with the reference 048-L or 181 RAW."""
import json
from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.models.result_view_model import ViewMode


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
        if '181号' in str(raw_path):
            try:
                verify_181(window, result, result_path, out)
                window.close()
                app.exit(0)
            except Exception:
                import traceback
                (out / 'failure.txt').write_text(traceback.format_exc(), encoding='utf8')
                app.exit(1)
            return
        assert len(window.viewer.overlays) == window.proxy.rowCount() == 75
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
        controls.selector.setCurrentIndex(1)
        controls._pick_buttons[2].click()
        QTest.mousePress(window.viewer.viewport(), Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(window.viewer.viewport(), b)
        QTest.mouseRelease(window.viewer.viewport(), Qt.MouseButton.LeftButton, pos=b)
        assert not controls._pick_buttons[2].isChecked()
        selected = before != pixels(window)
        assert selected.any() and np.all(controls.band_ids[selected] == 2)
        assert len(window.viewer.overlays) == 75
        controls.reset_window(minimum, maximum, lo, hi)
        assert np.array_equal(before, pixels(window))
        window._viewer_selected('001')
        assert window.table.currentIndex().isValid()
        window.viewer.fit()
        assert window.grab().save(str(out / 'H3_048_L_GUI.png'))
        (out / 'receipt.json').write_text(json.dumps({
            'status': 'PASS', 'surface': 'main_detection_page', 'work_bands': 4, 'overlays': 75, 'table_rows': 75,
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


def verify_181(w,r,run,out):
    app=QApplication.instance()
    def shot(name):
        for _ in range(3):
            app.processEvents()
        assert w.grab().save(str(out/(name+'.png')))
    shot('main')
    assert len(r.defects)==102 and r.review_count==4
    assert len(w.viewer.mask_items)==102
    w.mask_action.trigger()
    assert not w.viewer.mask_items
    w.mask_action.trigger()
    controls=w._h3_controls
    controls.selector.setCurrentIndex(1)
    hi=controls.controls[2][1]
    old=hi.value()
    hi.setValue(old-10)
    assert len(w.viewer.mask_items)==102
    hi.setValue(old)
    for mode in ViewMode:
        w.view_selector.setCurrentText(mode)
        shot(mode.name)
        assert len(w.viewer.mask_items)==(102 if mode==ViewMode.FINAL else 0)
        if mode in (ViewMode.BAND,ViewMode.ROI):
            image=w.viewer.base_item.pixmap().toImage()
            import numpy as np
            y,x=np.argwhere(r.band_ids==1)[0]
            assert image.pixelColor(int(x),int(y)).name()==('#ffffff' if mode==ViewMode.ROI else '#2377b1')
    w.view_selector.setCurrentText(ViewMode.FINAL)
    w.filter_band.setCurrentIndex(1)
    assert len(w.viewer.mask_items)==w.proxy.rowCount()<102
    w.clear_filters()
    w._viewer_selected('003')
    assert w.tabs.widget(1).items.currentRow()==2
    for i in range(1,5):
        w.tabs.setCurrentIndex(i)
        shot('page'+str(i))
    from PySide6.QtWidgets import QTableWidget
    stats=w.tabs.widget(2).findChild(QTableWidget)
    assert stats.item(stats.rowCount()-1,stats.columnCount()-2).text()=='102'
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    from PySide6.QtCore import QRectF
    import csv
    previous, question = QInputDialog.getItem, QMessageBox.question
    try:
        QInputDialog.getItem = lambda *args: ('中', True)
        QMessageBox.question = lambda *args: QMessageBox.Yes
        w.manual_action.trigger()
        w.viewer.region_selected.emit(QRectF(5563, 4069, 171, 192))
        assert w.proxy.rowCount() == 103 and len(w.viewer.mask_items) == 102
        assert stats.item(4, 2).text() == '34' and stats.item(4, 7).text() == '103'
        w._viewer_selected('M001')
        assert w.tabs.widget(1).items.currentRow() == 102
        shot('combined_main')
        w.tabs.setCurrentIndex(1)
        shot('manual_detail')
        w.tabs.setCurrentIndex(2)
        w.manual.list.selectRow(102)
        w.manual.list.scrollToBottom()
        shot('combined_stats')
        data = w.manual.export.read_bytes()
        (out/'combined.csv').write_bytes(data)
        assert len(list(csv.reader(data.decode('utf-8-sig').splitlines()))) == 104
        from ui.h3_archive import archive, restore, snapshot
        assert w.save_action.isEnabled()
        entry, meta = archive(out, 'QA181', '补框保存测试', snapshot(w))
        assert meta['total'] == 103
        restored, loaded, restored_meta = restore(entry, out/'reload')
        assert loaded.defects == r.defects and restored_meta['manual'] == 1
        import cv2
        image = cv2.imdecode(np.fromfile(entry.parent/'完整标注.png', np.uint8), cv2.IMREAD_COLOR)
        assert image.shape == (9200, 11276, 3)
        w.manual.remove.click()
        assert w.proxy.rowCount() == 102 and stats.item(4, 2).text() == '33'
    finally:
        QInputDialog.getItem, QMessageBox.question = previous, question
    assert 'primary_count' in w.tabs.widget(3).toPlainText()
    page=w.tabs.widget(4)
    assert page.items.count()==4
    page.path=out/'review_test.json'
    page.choice.setCurrentIndex(1)
    page.save()
    assert json.loads(page.path.read_text('utf8'))[page.records[0].key]=='确认疵病'
    w.tabs.setCurrentIndex(0)
    size=w.viewer.height()
    w.focus_action.trigger()
    shot('large')
    assert w.viewer.height()>size
    (out/'qa.json').write_text(json.dumps(dict(run=str(run),primary=102,review=4,area=sum(d[5] for d in r.defects),height=size,large=w.viewer.height()),ensure_ascii=False),encoding='utf8')
    w.clear_result()
    assert w.tabs.widget(1)==w.detail_page
