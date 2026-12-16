import numpy as np
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from ui.h3_inspection import H3Result
from ui.main_window import MainWindow
from ui.manual_marks import Mark, read_marks, save_marks


def test_manual_csv(tmp_path):
    path = tmp_path / 'manual_defects.csv'
    mark = Mark('M001', 1, '未分级', 1, 2, 10, 12)
    save_marks(path, [mark])
    assert read_marks(path, 10, 12) == [mark]
    with pytest.raises(ValueError):
        read_marks(path, 9, 12)
    save_marks(path, [])
    assert read_marks(path, 10, 12) == []


def test_exact_mask_overlap():
    mark = Mark('M001', 1, '中', 1, 2, 10, 12)
    assert not mark.overlaps((10, 2, 11, 3))
    mask = np.eye(3, dtype=bool)
    assert not mark.overlaps((9, 0, 12, 3), mask)
    assert mark.overlaps((9, 2, 12, 5), mask)


def test_manual_ui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.raw_path = tmp_path / 'sample.raw'
    ids = np.ones((80, 100), dtype=np.uint8)
    (tmp_path / 'input').mkdir()
    np.save(tmp_path / 'input/detect.npy', ids)
    result = H3Result(np.arange(500, dtype=np.uint16).reshape(20, 25),
                      ids[::4, ::4], 100, 80, [], [], 0, tmp_path, [])
    monkeypatch.setattr(QInputDialog, 'getItem', lambda *a: ('大', True))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.No)
    window._show_h3_result(result, tmp_path)
    pick = window._h3_controls._pick_buttons[1]
    window.manual_action.trigger()
    pick.click()
    assert not window.manual_action.isChecked()
    for x in (-1, -1, 1):
        window.manual_action.trigger()
        assert not pick.isChecked()
        window.viewer.region_selected.emit(QRectF(x, 2, 10, 15))
    assert window.manual.marks == [Mark('M001', 1, '大', 0, 2, 9, 17)]
    assert window.manual.table.item(0, window.manual.col+1).text() == '1'
    assert window.manual.table.item(0, 1).text() == '1'
    assert window.table_model.rowCount() == window.proxy.rowCount() == 1
    assert window.manual.list.item(0, 1).text() == '人工'
    assert 'M001,人工,大,1' in window.manual.export.read_text('utf-8-sig')
    assert not result.defects
    window._show_h3_result(result, tmp_path)
    assert len(window.manual.marks) == 1
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.Yes)
    window.manual.list.selectRow(0)
    window.manual.remove.click()
    assert not read_marks(window.manual.path, 100, 80)
    assert window.manual.table.item(1, window.manual.col+1).text() == '0'
    app.processEvents()
    window.close()
