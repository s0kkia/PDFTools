import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PySide6.QtWidgets import QApplication, QDialog

import pdftools.app as app_module
from pdftools.app import MainWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _make_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    page.insert_text((20, 40), "test")
    doc.save(path)
    doc.close()
    return path


def test_documents_queue_add_select_hotfix_stamp_and_clear(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    window.resize(1000, 700)
    qapp.processEvents()

    a = _make_pdf(tmp_path / "a.pdf")
    b = _make_pdf(tmp_path / "b.pdf")
    c = _make_pdf(tmp_path / "c.pdf")
    folder = tmp_path / "folder"
    folder.mkdir()
    d = _make_pdf(folder / "d.pdf")
    nested = folder / "nested"
    nested.mkdir()
    nested_pdf = _make_pdf(nested / "nested.pdf")
    (folder / "note.txt").write_text("x")

    assert window.add_documents([a, b]) == 2
    assert len(window.documents) == 2
    assert window.doc_list.rowCount() == 2
    assert window.selected_pdf == a.resolve()
    assert window.doc_count_label.text() == "Документов: 2"

    # Re-adding a document must not create duplicates.
    assert window.add_documents([a]) == 0
    assert len(window.documents) == 2

    # Add a folder through the same code path the button uses.
    monkeypatch.setattr(
        app_module.QFileDialog, "getExistingDirectory",
        staticmethod(lambda *args, **kwargs: str(folder)),
    )
    window.choose_main_folder()
    assert len(window.documents) == 3
    assert window._find_document_by_path(d) is not None
    assert window._find_document_by_path(nested_pdf) is None
    assert window.selected_pdf == d.resolve()
    assert window.doc_list.currentRow() == 2

    # Selecting a document by row updates the active PDF.
    window.doc_list.selectRow(1)
    qapp.processEvents()
    assert window.selected_pdf == b.resolve()

    # The main-page selection must be shown on the HotFix page (path label + picker).
    window.open_hotfix_for_selected()
    qapp.processEvents()
    assert window.stack.currentWidget() is window.pages["HotFix · Восстановление"]
    assert window.repair_source_label.text() == str(b.resolve())
    assert window.repair_doc_combo.count() == 3
    assert window.repair_doc_combo.currentText() == "b.pdf"
    assert window.repair_doc_combo.currentData() == window._active_doc_id

    # The picker on the HotFix page also switches the active document.
    window.repair_doc_combo.setCurrentIndex(0)
    qapp.processEvents()
    assert window.selected_pdf == a.resolve()
    assert window.doc_list.currentRow() == 0
    window.repair_doc_combo.setCurrentIndex(1)
    qapp.processEvents()
    assert window.selected_pdf == b.resolve()
    assert window.repair_source_label.text() == str(b.resolve())

    # Even if selected_pdf was lost, opening HotFix restores it from the list.
    window.selected_pdf = None
    window.show_page("HotFix · Восстановление")
    qapp.processEvents()
    assert window.selected_pdf == b.resolve()
    assert window.repair_source_label.text() == str(b.resolve())

    # HotFix save works like print: no Save As dialog, copy is saved next to
    # the source, main page returns automatically and the checkmark is set.
    fixed = tmp_path / "b_fixed_tmp.pdf"
    fixed.write_bytes(b"%PDF-1.4 fixed")
    out = tmp_path / "b_фикс.pdf"
    window.fixed_pdf = fixed
    window.save_fixed_btn.setEnabled(True)
    window.save_fixed_as_btn.setEnabled(True)
    info_calls = []
    monkeypatch.setattr(
        app_module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: info_calls.append(args)),
    )
    window.save_fixed_pdf()

    assert info_calls == []
    assert out.exists() and out.read_bytes() == fixed.read_bytes()
    b_entry = window._find_document_by_path(b)
    assert b_entry is not None
    assert b_entry["hotfix"] is True
    assert b_entry["stamp"] is False
    row = window._row_for_doc_id(b_entry["id"])
    assert window.doc_list.item(row, 1).text() == "✓"
    assert window.doc_list.item(row, 2).text() == ""
    assert window.selected_pdf == out.resolve()
    assert window.stack.currentWidget() is window.pages["Главная"]
    assert not window.save_fixed_btn.isEnabled()
    assert not window.save_fixed_as_btn.isEnabled()

    # Stamp save (accepted): second checkmark and return to the main page.
    stamp_out = tmp_path / "b_ВПР.pdf"

    class AcceptedStampDialog:
        def __init__(self, parent, pdf_path):
            self.saved_path = stamp_out

        def exec(self):
            return QDialog.Accepted

    monkeypatch.setattr(app_module, "StampEditorDialog", AcceptedStampDialog)
    window.open_stamp_editor()
    assert b_entry["stamp"] is True
    assert window.doc_list.item(row, 2).text() == "✓"
    assert window.stack.currentWidget() is window.pages["Главная"]

    # Stamp cancel: no checkmark, still returns to the main page.
    window.doc_list.selectRow(0)
    qapp.processEvents()
    assert window.selected_pdf == a.resolve()
    # Switching the active document discards the previous pending repair result.
    assert window.fixed_pdf is None
    assert not window.save_fixed_btn.isEnabled()
    assert window.repair_table.rowCount() == 0

    class CancelledStampDialog:
        def __init__(self, parent, pdf_path):
            self.saved_path = None

        def exec(self):
            return QDialog.Rejected

    monkeypatch.setattr(app_module, "StampEditorDialog", CancelledStampDialog)
    window.open_stamp_editor()
    a_entry = window._find_document_by_path(a)
    assert a_entry is not None
    assert a_entry["stamp"] is False
    a_row = window._row_for_doc_id(a_entry["id"])
    assert window.doc_list.item(a_row, 2).text() == ""
    assert window.stack.currentWidget() is window.pages["Главная"]

    # Clear list empties the table and selection.
    window.clear_main_documents()
    assert window.documents == []
    assert window.doc_list.rowCount() == 0
    assert window.selected_pdf is None
    assert window.doc_count_label.text() == "Документов: 0"

    window.close()


def test_hotfix_unique_names_and_save_as(qapp, tmp_path, monkeypatch):
    from pdftools.app import _fixed_path, _next_fixed_path, _strip_fixed_suffix, _vpr_path

    assert _strip_fixed_suffix("doc") == "doc"
    assert _strip_fixed_suffix("doc_фикс") == "doc"
    assert _strip_fixed_suffix("doc_фикс_2") == "doc"
    assert _strip_fixed_suffix("doc_фикс_extra") == "doc_фикс_extra"
    assert _vpr_path(tmp_path / "doc_фикс_2.pdf") == tmp_path / "doc_ВПР.pdf"

    window = MainWindow()
    window.resize(1000, 700)
    qapp.processEvents()
    source = _make_pdf(tmp_path / "doc.pdf")
    window.add_documents([source])
    qapp.processEvents()

    existing = tmp_path / "doc_фикс.pdf"
    existing.write_bytes(b"%PDF-1.4 old")
    assert _fixed_path(source).name == "doc_фикс.pdf"
    assert _next_fixed_path(source) == tmp_path / "doc_фикс_2.pdf"

    fixed = tmp_path / "tmp_fixed.pdf"
    fixed.write_bytes(b"%PDF-1.4 auto")
    window.fixed_pdf = fixed
    window.save_fixed_btn.setEnabled(True)
    window.save_fixed_as_btn.setEnabled(True)
    window.save_fixed_pdf()
    qapp.processEvents()

    auto_out = tmp_path / "doc_фикс_2.pdf"
    assert auto_out.exists() and auto_out.read_bytes() == fixed.read_bytes()
    entry = window._find_document_by_path(source)
    assert entry is not None and entry["hotfix"] is True
    assert entry["path"] == str(auto_out.resolve())
    assert window.stack.currentWidget() is window.pages["Главная"]

    custom = tmp_path / "custom"
    monkeypatch.setattr(
        app_module.QFileDialog, "getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(custom), "PDF (*.pdf)")),
    )
    fixed2 = tmp_path / "tmp_fixed2.pdf"
    fixed2.write_bytes(b"%PDF-1.4 custom")
    window.fixed_pdf = fixed2
    window.save_fixed_btn.setEnabled(True)
    window.save_fixed_as_btn.setEnabled(True)
    window.save_fixed_as()
    qapp.processEvents()

    custom_pdf = tmp_path / "custom.pdf"
    assert custom_pdf.exists() and custom_pdf.read_bytes() == fixed2.read_bytes()
    assert entry["path"] == str(custom_pdf.resolve())
    assert entry["hotfix"] is True
    assert window.stack.currentWidget() is window.pages["Главная"]
    assert not window.save_fixed_btn.isEnabled()
    assert not window.save_fixed_as_btn.isEnabled()

    window.close()


def test_hotfix_completion_focuses_save_button(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    source = _make_pdf(tmp_path / "focus.pdf")
    window.add_documents([source])
    window.show_page("HotFix · Восстановление")
    qapp.processEvents()

    fixed = tmp_path / "focus_fixed.pdf"
    fixed.write_bytes(b"%PDF-1.4 fixed")
    monkeypatch.setattr(app_module, "repair_file", lambda path: type(
        "Result", (), {"src": path, "ok": True, "method": "test", "pages": 1,
                        "out_path": fixed, "log": []}
    )())
    monkeypatch.setattr(
        app_module.QMessageBox, "information",
        staticmethod(lambda *args, **kwargs: None),
    )

    window.run_repair()
    qapp.processEvents()

    assert window.save_fixed_btn.objectName() == "Primary"
    assert window.start_hotfix_btn.objectName() == ""
    assert window.save_fixed_btn.styleSheet().startswith("background-color: #356fe5")
    assert window.start_hotfix_btn.styleSheet() == ""
    assert window.focusWidget() is window.save_fixed_btn

    # Opening HotFix again starts a new operation: the Start button is blue,
    # the save button is disabled and no longer highlighted.
    window.show_page("HotFix · Восстановление")
    qapp.processEvents()
    assert window.start_hotfix_btn.objectName() == "Primary"
    assert window.save_fixed_btn.objectName() == ""
    assert window.start_hotfix_btn.styleSheet().startswith("background-color: #356fe5")
    assert window.save_fixed_btn.styleSheet() == ""
    assert not window.save_fixed_btn.isEnabled()
    assert window.focusWidget() is window.start_hotfix_btn
    window.close()
