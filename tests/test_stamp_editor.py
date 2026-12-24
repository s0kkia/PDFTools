import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PIL import Image
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

import pdftools.app as app_module
from pdftools.app import StampEditorDialog


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _make_pdf(path: Path, width: float, height: float) -> Path:
    doc = pymupdf.open()
    doc.new_page(width=width, height=height)
    doc.save(path)
    doc.close()
    return path


def _make_stamp(path: Path, width: int = 200, height: int = 100) -> Path:
    Image.new("RGBA", (width, height), (255, 0, 0, 200)).save(path)
    return path


def _open_dialog(pdf: Path) -> StampEditorDialog:
    dialog = StampEditorDialog(None, pdf)
    dialog.resize(1450, 900)
    dialog.show()
    QTest.qWait(120)
    return dialog


def _close_dialog(dialog: StampEditorDialog) -> None:
    dialog.placements.clear()
    dialog.saved_path = dialog.pdf_path
    dialog.close()


def _visible_scene(dialog: StampEditorDialog):
    return dialog.view.mapToScene(dialog.view.viewport().rect()).boundingRect()


def _center_error_px(dialog: StampEditorDialog) -> tuple[float, float]:
    scene_rect = dialog.scene.sceneRect()
    mapped = dialog.view.mapFromScene(scene_rect.center())
    viewport_center = dialog.view.viewport().rect().center()
    return mapped.x() - viewport_center.x(), mapped.y() - viewport_center.y()


@pytest.mark.parametrize(
    ("width", "height", "anchor_at_150"),
    [(595, 842, False), (842, 1191, False), (1191, 1684, True)],
)
def test_stamp_dialog_fits_and_centers_a2_and_smaller(
    qapp, tmp_path, width, height, anchor_at_150
):
    pdf = _make_pdf(tmp_path / f"page_{width}x{height}.pdf", width, height)
    dialog = _open_dialog(pdf)
    try:
        scene_rect = dialog.scene.sceneRect()
        visible = _visible_scene(dialog)
        viewport = dialog.view.viewport().rect()

        # A2 and smaller sheets are still fully visible and centered at 100%.
        assert scene_rect.width() > 0 and scene_rect.height() > 0
        assert visible.contains(scene_rect)
        expected_scale = min(
            viewport.width() / scene_rect.width(),
            viewport.height() / scene_rect.height(),
        )
        actual_scale = dialog.view.transform().m11()
        assert actual_scale == pytest.approx(expected_scale, rel=0.02)
        dx, dy = _center_error_px(dialog)
        assert abs(dx) <= 2.5 and abs(dy) <= 2.5

        # A2 keeps the previous lower-right anchor at 150%; sheets larger
        # than A2 are covered by the A2-scale test below.
        dialog.zoom_combo.setCurrentText("150%")
        QTest.qWait(120)
        scene_rect = dialog.scene.sceneRect()
        visible = _visible_scene(dialog)
        if anchor_at_150:
            assert visible.bottom() == pytest.approx(scene_rect.bottom(), abs=3.0)
        else:
            dx, dy = _center_error_px(dialog)
            assert abs(dx) <= 8.0 and abs(dy) <= 8.0
    finally:
        _close_dialog(dialog)


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (420 / 25.4 * 72 * 2, 594 / 25.4 * 72 * 2),  # A1 portrait
        (3000, 2000),  # oversized landscape
    ],
)
def test_stamp_dialog_larger_than_a2_uses_a2_scale_at_lower_right(
    qapp, tmp_path, width, height
):
    pdf = _make_pdf(tmp_path / f"large_{int(width)}x{int(height)}.pdf", width, height)
    dialog = _open_dialog(pdf)
    try:
        a2_short = StampEditorDialog._A2_SHORT_SIDE
        a2_long = StampEditorDialog._A2_LONG_SIDE
        ref_width, ref_height = (a2_long, a2_short) if width >= height else (a2_short, a2_long)
        max_viewport = dialog.view.maximumViewportSize()
        a2_px_per_point = min(
            max_viewport.width() / ref_width,
            max_viewport.height() / ref_height,
        )

        def assert_a2_scale(expected_zoom):
            scene_rect = dialog.scene.sceneRect()
            visible = _visible_scene(dialog)
            effective_px_per_point = (
                dialog.view.transform().m11() * dialog.render_scale
            )
            assert effective_px_per_point == pytest.approx(
                a2_px_per_point * expected_zoom, rel=0.02
            )
            # The lower-right corner of the oversized sheet stays in view.
            assert visible.bottom() == pytest.approx(scene_rect.bottom(), abs=3.0)
            if width >= height:
                assert visible.right() == pytest.approx(scene_rect.right(), abs=3.0)
                assert visible.left() > scene_rect.left() + 10.0
                assert visible.top() > scene_rect.top() + 10.0
            corner = dialog.view.mapFromScene(scene_rect.bottomRight())
            viewport_rect = dialog.view.viewport().rect()
            assert -2 <= corner.x() <= viewport_rect.width() + 2
            assert -2 <= corner.y() <= viewport_rect.height() + 2

        # At 100% a larger-than-A2 sheet is shown at the same on-screen scale
        # as an A2 sheet, focused on its lower-right area.
        assert dialog._page_is_larger_than_a2 is True
        assert_a2_scale(1.0)
        scene_rect = dialog.scene.sceneRect()
        visible = _visible_scene(dialog)
        assert visible.width() < scene_rect.width() + 1e-6
        if width < height:
            assert visible.height() < scene_rect.height() - 10.0

        # Zooming scales relative to the A2 baseline and keeps the anchor.
        dialog.zoom_combo.setCurrentText("150%")
        QTest.qWait(120)
        assert_a2_scale(1.5)
    finally:
        _close_dialog(dialog)


def test_stamp_is_clamped_to_page_bounds_in_editor_and_saved_pdf(
    qapp, tmp_path, monkeypatch
):
    page_size = 300.0
    pdf = _make_pdf(tmp_path / "sheet.pdf", page_size, page_size)
    stamp = _make_stamp(tmp_path / "stamp.png")
    dialog = _open_dialog(pdf)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    try:
        dialog.current_stamp_path = stamp
        dialog.place_stamp()
        QTest.qWait(40)

        scene_rect = dialog.scene.sceneRect()
        # The preview follows the cursor but never leaves the sheet.
        for point in [
            QPointF(-500, -500),
            QPointF(5000, 5000),
            QPointF(0, 0),
            QPointF(scene_rect.width(), scene_rect.height()),
            QPointF(scene_rect.width() / 2, scene_rect.height() / 2),
        ]:
            dialog.move_ghost(point)
            ghost_rect = dialog.ghost_item.sceneBoundingRect()
            assert scene_rect.adjusted(-1e-6, -1e-6, 1e-6, 1e-6).contains(ghost_rect)

        # Clicking outside the sheet does not place a stamp.
        dialog.commit_stamp_at(QPointF(-40, -40))
        assert dialog.placements == {}
        assert "границах" in dialog.status_label.text()

        # Clicking near the lower-right corner shifts the stamp fully inside.
        edge_point = QPointF(scene_rect.right() - 1, scene_rect.bottom() - 1)
        dialog.move_ghost(edge_point)
        dialog.commit_stamp_at(edge_point)
        assert dialog.page_index == 0
        placement = dialog.placements[0][0]
        height = placement["width"] * 0.5
        assert placement["x"] >= 0 and placement["y"] >= 0
        assert placement["x"] + placement["width"] <= page_size + 1e-6
        assert placement["y"] + height <= page_size + 1e-6

        # Even a stale/out-of-bounds placement is clamped when saving.
        dialog.placements = {
            0: [
                {
                    "path": str(stamp),
                    "x": -120.0,
                    "y": 900.0,
                    "width": 1200.0,
                }
            ]
        }
        output = tmp_path / "saved.pdf"
        dialog._save_to(output)

        doc = pymupdf.open(output)
        try:
            page = doc[0]
            images = page.get_images(full=True)
            assert images
            rects = page.get_image_rects(images[0][0])
            assert rects
            for rect in rects:
                assert rect.x0 >= -1e-4 and rect.y0 >= -1e-4
                assert rect.x1 <= page_size + 1e-4
                assert rect.y1 <= page_size + 1e-4
        finally:
            doc.close()
    finally:
        _close_dialog(dialog)


def test_packaged_commit_rejects_outside_and_clamps_saved_stamp(tmp_path):
    import json
    import subprocess
    import sys

    root = Path(__file__).resolve().parent.parent
    child = r'''
import json, os, sys, tempfile
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
root = Path(os.environ["PDFTOOLS_ROOT"])
sys.path.insert(0, str(root))
import pymupdf
from PIL import Image
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
app = QApplication([])
app.setStyle("Fusion")
import pdftools.patch  # noqa: F401  (same path as the packaged app)
from pdftools.app import StampEditorDialog

tmp = Path(tempfile.mkdtemp(prefix="pdftools-stamp-pkg-"))
pdf = tmp / "sheet.pdf"
doc = pymupdf.open()
doc.new_page(width=300, height=300)
doc.save(pdf)
doc.close()
stamp = tmp / "stamp.png"
Image.new("RGBA", (200, 100), (255, 0, 0, 200)).save(stamp)

dialog = StampEditorDialog(None, pdf)
dialog.resize(1200, 800)
dialog.show()
QTest.qWait(100)
dialog.current_stamp_path = stamp
dialog.place_stamp()
QTest.qWait(40)
scene_rect = dialog.scene.sceneRect()
dialog.commit_stamp_at(QPointF(-50, -50))
outside_count = sum(len(v) for v in dialog.placements.values())
point = QPointF(scene_rect.right() - 1, scene_rect.bottom() - 1)
dialog.move_ghost(point)
QMessageBox.information = staticmethod(lambda *a, **k: None)
dialog.commit_stamp_at(point)
placement = dialog.placements[0][0]
out = tmp / "out.pdf"
dialog._save_to(out)
doc = pymupdf.open(out)
page = doc[0]
images = page.get_images(full=True)
rects = [tuple(r) for r in page.get_image_rects(images[0][0])]
doc.close()
placement_ok = (
    placement["x"] >= 0 and placement["y"] >= 0
    and placement["x"] + placement["width"] <= 300 + 1e-6
    and placement["y"] + placement["width"] * 0.5 <= 300 + 1e-6
)
dialog.placements.clear()
dialog.saved_path = dialog.pdf_path
dialog.close()
print("RESULT=" + json.dumps({
    "outside_count": outside_count,
    "placement_ok": placement_ok,
    "rects": rects,
}))
'''
    env = os.environ.copy()
    env["PDFTOOLS_ROOT"] = str(root)
    env["QT_QPA_PLATFORM"] = "offscreen"
    result = subprocess.run(
        [sys.executable, "-c", child],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    line = next(l for l in result.stdout.splitlines() if l.startswith("RESULT="))
    payload = json.loads(line[len("RESULT="):])
    assert payload["outside_count"] == 0
    assert payload["placement_ok"] is True
    assert payload["rects"]
    x0, y0, x1, y1 = payload["rects"][0]
    assert x0 >= -1e-4 and y0 >= -1e-4
    assert x1 <= 300.0 + 1e-4 and y1 <= 300.0 + 1e-4
