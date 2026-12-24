import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView, QMessageBox

import pdftools.app as app_module
from pdftools.app import MainWindow, MarqueeLabel


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _make_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    doc.new_page(width=200, height=200)
    doc.save(path)
    doc.close()
    return path


def _bright_pixels(image) -> int:
    count = 0
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            color = image.pixelColor(x, y)
            if color.red() > 170 and color.green() > 170 and color.blue() > 170:
                count += 1
    return count


def test_hotfix_result_column_wraps_width_and_scrolls_long_text(
    qapp, tmp_path, monkeypatch
):
    source = _make_pdf(tmp_path / "source.pdf")
    window = MainWindow()
    window.resize(1000, 700)
    window.show()
    qapp.processEvents()
    window.add_documents([source])
    window.open_hotfix_for_selected()
    qapp.processEvents()

    header = window.repair_table.horizontalHeader()
    assert header.sectionResizeMode(4) == QHeaderView.Stretch

    long_path = (
        r"C:\very_long_production_folder_name_for_documents\another_long_subfolder"
        r"\КStar GSL0750 19211MWh_фикс_восстановленный_очень_длинное_имя.pdf"
    )
    result = type(
        "Result",
        (),
        {
            "src": source,
            "ok": True,
            "method": "pymupdf",
            "pages": 2,
            "out_path": long_path,
            "log": ["ok"],
        },
    )()
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    window._apply_repair_result(result)
    qapp.processEvents()
    QTest.qWait(80)

    label = window.repair_table.cellWidget(0, 4)
    assert isinstance(label, MarqueeLabel)
    assert label.text() == long_path
    assert window.repair_table.item(0, 4).text() == ""
    assert window.repair_table.item(0, 4).data(Qt.UserRole) == long_path
    assert window.repair_table.item(0, 4).toolTip() == long_path
    column_width = window.repair_table.columnWidth(4)
    assert column_width > 120
    assert label.width() >= column_width - 4
    assert label._text_width() > label._available_width()
    assert label._timer.isActive()

    first = label.grab().toImage()
    assert _bright_pixels(first) > 0
    QTest.qWait(180)
    assert label._offset > 0
    second = label.grab().toImage()
    assert first != second

    # Short text stays static but remains visible in the same column.
    short = type(
        "Result",
        (),
        {
            "src": source,
            "ok": True,
            "method": "pymupdf",
            "pages": 1,
            "out_path": "ok",
            "log": ["ok"],
        },
    )()
    window._apply_repair_result(short)
    qapp.processEvents()
    QTest.qWait(80)
    short_label = window.repair_table.cellWidget(1, 4)
    assert isinstance(short_label, MarqueeLabel)
    assert short_label.text() == "ok"
    assert not short_label._timer.isActive()
    assert short_label._offset == 0
    assert _bright_pixels(short_label.grab().toImage()) > 0

    window.close()
