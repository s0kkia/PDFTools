from __future__ import annotations
import sys
import shutil
import os
import random
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QSize, QPointF, QRectF, QTimer
from PySide6.QtGui import QPixmap, QImage, QIcon, QPainter, QColor, QFont, QTransform
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFileDialog, QStackedWidget, QTableWidget, QTableWidgetItem,
    QHeaderView, QPlainTextEdit, QProgressBar, QMessageBox, QLineEdit, QComboBox,
    QFormLayout, QGroupBox, QInputDialog, QDialog, QDialogButtonBox,
    QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QGraphicsItem, QListWidget, QListWidgetItem,
    QSizePolicy, QSplitter, QToolButton, QAbstractItemView
)
from pdftools import __version__
from pdftools.core.repair import repair_file
from pdftools.core.operations import (merge_pdfs, split_pdf, set_metadata,
    add_image_stamp, add_text_watermark, compare_pdfs, extract_images, extract_tables)
from pdftools.core.history import HistoryStore
from pdftools.services import updater
from pdftools.services.data_paths import data_dir
from pdftools.ui.theme import DARK_QSS

_ROTATION_ROLE = int(Qt.UserRole) + 1


def resource_path(relative_path: str) -> str:
    """Resolve bundled resources in development and PyInstaller builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return str(base / relative_path)


def _strip_fixed_suffix(stem: str) -> str:
    marker = "_фикс"
    index = stem.rfind(marker)
    if index != -1:
        tail = stem[index + len(marker):]
        if tail == "" or (tail.startswith("_") and tail[1:].isdigit()):
            return stem[:index]
    return stem


def _fixed_path(path: Path, number: int | None = None) -> Path:
    """Build a _фикс output name."""
    stem = _strip_fixed_suffix(path.stem)
    suffix = "_фикс" if number is None else f"_фикс_{number}"
    return path.with_name(f"{stem}{suffix}.pdf")


def _next_fixed_path(path: Path) -> Path:
    target = _fixed_path(path)
    if target.exists():
        number = 2
        while _fixed_path(path, number).exists():
            number += 1
        target = _fixed_path(path, number)
    return target


def _vpr_path(path: Path, number: int | None = None) -> Path:
    """Build a _ВПР output name, dropping an intermediate _фикс suffix."""
    stem = _strip_fixed_suffix(path.stem)
    suffix = "_ВПР" if number is None else f"_ВПР_{number}"
    return path.with_name(f"{stem}{suffix}.pdf")


def _remove_fixed_copy(final_path: Path, source_path: Path | None = None) -> None:
    """Remove the intermediate _фикс copy once a _ВПР file is saved."""
    if "_ВПР" not in final_path.stem:
        return
    try:
        final_resolved = final_path.resolve()
    except OSError:
        final_resolved = final_path
    base = _strip_fixed_suffix(final_path.stem.split("_ВПР", 1)[0])
    candidates: list[Path] = []
    if source_path is not None:
        if _strip_fixed_suffix(source_path.stem) != source_path.stem:
            candidates.append(source_path)
    else:
        candidates.append(final_path.with_name(f"{base}_фикс.pdf"))
    for candidate in candidates:
        try:
            if candidate.resolve() == final_resolved:
                continue
            candidate.unlink(missing_ok=True)
        except OSError:
            pass


class Job(QThread):
    progress = Signal(int, int)
    log = Signal(str)
    finished_one = Signal(object)

    def __init__(self, task, *args, **kwargs):
        super().__init__()
        self.task, self.args, self.kwargs = task, args, kwargs

    def run(self):
        try:
            result = self.task(*self.args, **self.kwargs)
            self.finished_one.emit(result)
        except Exception as exc:
            self.finished_one.emit(exc)


class UpdateDownloadJob(QThread):
    progress = Signal(int, int)
    finished_one = Signal(object)

    def __init__(self, release):
        super().__init__()
        self.release = release

    def run(self):
        try:
            result = updater.download_and_verify(self.release,
                lambda received, total: self.progress.emit(received, total))
            self.finished_one.emit(result)
        except Exception as exc:
            self.finished_one.emit(exc)


class UpdateDialog(QDialog):
    def __init__(self, parent=None, automatic=False, release=None):
        super().__init__(parent)
        self.automatic = automatic
        self.setWindowTitle("УПС! ОБНОВА" if automatic else "Обновление PDFTools")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        self.status = QLabel("Проверка доступной версии…")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.detail = QLabel("Подключение к GitHub Releases")
        self.detail.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.detail)
        self.action_btn = QPushButton("ОК" if automatic else "Скачать и установить")
        self.action_btn.setEnabled(False)
        self.action_btn.clicked.connect(self.download_update)
        layout.addWidget(self.action_btn)
        self.close_btn = QPushButton("Закрыть")
        self.close_btn.clicked.connect(self.reject)
        layout.addWidget(self.close_btn)
        if automatic:
            self.close_btn.hide()
        self.release = None
        self.download_job = None
        if release is not None:
            self.on_release(release)
        else:
            self.worker = Job(updater.latest_release)
            self.worker.finished_one.connect(self.on_release)
            self.worker.start()

    def on_release(self, result):
        if isinstance(result, Exception):
            self.status.setText("Не удалось проверить обновление")
            self.detail.setText(str(result))
            return
        self.release = result
        latest = result.get("tag_name", "").lstrip("v")
        current = __version__.lstrip("v")
        self.status.setText(f"Установленная версия: {__version__} · Последняя версия: {result.get('tag_name', 'неизвестно')}")
        if not updater.is_newer(latest, current):
            self.detail.setText("У вас установлена последняя версия PDFTools.")
            self.action_btn.setVisible(False)
            self.progress.setValue(100)
            return
        assets = {a.get("name"): a for a in result.get("assets", [])}
        if updater.PACKAGE_NAME not in assets or updater.CHECKSUM_NAME not in assets:
            self.detail.setText("Релиз найден, но в нём отсутствует архив программы или файл контрольной суммы.")
            return
        self.detail.setText("Доступна новая версия PDFTools. Нажмите ОК — загрузка, проверка и установка пройдут автоматически. Настройки, история и библиотека штампов сохраняются.")
        self.action_btn.setEnabled(True)

    def download_update(self):
        if not self.release:
            return
        self.action_btn.setEnabled(False)
        self.close_btn.setEnabled(False)
        self.status.setText("Загрузка обновления…")
        self.detail.setText("Загрузка архива и проверка SHA256.")
        self.progress.setRange(0, 100)
        self.download_job = UpdateDownloadJob(self.release)
        self.download_job.progress.connect(self.on_download_progress)
        self.download_job.finished_one.connect(self.on_download_finished)
        self.download_job.start()

    def on_download_progress(self, received, total):
        if total > 0:
            self.progress.setValue(int(received * 100 / total))
            self.detail.setText(f"Загружено {received / 1024 / 1024:.1f} из {total / 1024 / 1024:.1f} МБ")
        else:
            self.progress.setRange(0, 0)
            self.detail.setText(f"Загружено {received / 1024 / 1024:.1f} МБ")

    def on_download_finished(self, result):
        if isinstance(result, Exception):
            self.status.setText("Не удалось загрузить обновление")
            self.detail.setText(str(result))
            self.action_btn.setEnabled(True)
            self.close_btn.show()
            self.close_btn.setEnabled(True)
            return
        self.progress.setValue(100)
        archive_path = result / updater.PACKAGE_NAME
        self.status.setText("Обновление скачано и проверено")
        self.detail.setText(f"Архив сохранён: {archive_path}")
        if not self.automatic:
            answer = QMessageBox.question(self, "Установка обновления",
                f"Архив загружен и SHA256 совпадает.\n\nФайл: {archive_path}\n\nПродолжить?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer != QMessageBox.Yes:
                updater.cleanup_download(result)
                self.status.setText("Установка отменена. Временные файлы удалены.")
                self.detail.setText("Архив и распакованные файлы удалены.")
                self.close_btn.setEnabled(True)
                return
        try:
            log_path = updater.launch_update(result, Path(sys.executable).resolve().parent, os.getpid())
            self.status.setText("Подготовка установки…")
            self.detail.setText(f"Программа закроется. Журнал установки: {log_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка обновления", str(exc))
            self.close_btn.show()
            self.close_btn.setEnabled(True)
            return
        self.accept()
        QApplication.quit()


class MarqueeLabel(QLabel):
    """Single-line cell label that scrolls its text when it does not fit."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._offset = 0
        self._gap = 48
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._advance)
        self.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setStyleSheet("background: transparent; border: none; padding: 0px; color: #e8eaf0;")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def _available_width(self):
        return max(0, self.width() - 8)

    def _text_width(self):
        return self.fontMetrics().horizontalAdvance(self.text())

    def _sync_animation(self):
        if self._text_width() > self._available_width():
            if self.isVisible() and not self._timer.isActive():
                self._offset = 0
                self._timer.start()
        else:
            self._timer.stop()
            self._offset = 0
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_animation()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_animation()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self):
        if not self.isVisible():
            self._timer.stop()
            return
        text_width = self._text_width()
        if text_width <= self._available_width():
            self._timer.stop()
            self._offset = 0
            self.update()
            return
        self._offset += 1
        if self._offset >= text_width + self._gap:
            self._offset = 0
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing)
        painter.setPen(QColor("#e8eaf0"))
        metrics = self.fontMetrics()
        y = (self.height() + metrics.ascent() - metrics.descent()) // 2
        text = self.text()
        text_width = metrics.horizontalAdvance(text)
        if text_width <= self._available_width():
            painter.drawText(4, y, text)
            return
        x = 4 - self._offset
        painter.drawText(x, y, text)
        painter.drawText(x + text_width + self._gap, y, text)


class StampGraphicsView(QGraphicsView):
    mouse_scene_moved = Signal(QPointF)
    mouse_scene_clicked = Signal(QPointF)
    wheel_zoom = Signal(int)
    resized = Signal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

    def mouseMoveEvent(self, event):
        self.mouse_scene_moved.emit(self.mapToScene(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.mouse_scene_clicked.emit(self.mapToScene(event.position().toPoint()))
            event.accept()
            return
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.wheel_zoom.emit(1 if delta > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)


class StampEditorDialog(QDialog):
    """Interactive PDF stamp placement editor with movable stamp and stamp library."""
    _A2_SHORT_SIDE = 420.0 / 25.4 * 72.0
    _A2_LONG_SIDE = 594.0 / 25.4 * 72.0
    _A2_AREA = _A2_SHORT_SIDE * _A2_LONG_SIDE

    def __init__(self, parent, pdf_path: Path):
        super().__init__(parent)
        self.setWindowTitle("PDFTools — Простановка штампа")
        self.resize(1450, 900)
        self.pdf_path = Path(pdf_path)
        self.saved_path = None
        self.doc = None
        self.page_index = 0
        self.render_scale = 1.35
        self.current_stamp_path = None
        self.stamp_item = None
        self.ghost_item = None
        self.placements = {}  # page index -> {path, x, y, width}
        self.last_cursor_pos = QPointF(80, 80)
        self.placement_active = False
        self.undo_state = None
        self._page_is_large_nonstandard = False
        self._page_is_larger_than_a2 = False
        self.stamp_dir = data_dir("stamps")
        self.stamp_dir.mkdir(parents=True, exist_ok=True)
        self._build_ui()
        self._load_document()
        self._load_stamps()

    def _build_ui(self):
        root = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.prev_btn = QPushButton("◀")
        self.prev_btn.clicked.connect(lambda: self.change_page(-1))
        toolbar.addWidget(self.prev_btn)
        toolbar.addWidget(QLabel("Страница:"))
        self.page_combo = QComboBox()
        self.page_combo.currentIndexChanged.connect(self.goto_page)
        self.page_combo.setMinimumWidth(85)
        toolbar.addWidget(self.page_combo)
        self.page_count_label = QLabel("из ?")
        toolbar.addWidget(self.page_count_label)
        self.next_btn = QPushButton("▶")
        self.next_btn.clicked.connect(lambda: self.change_page(1))
        toolbar.addWidget(self.next_btn)
        toolbar.addSpacing(12)
        toolbar.addWidget(QLabel("Масштаб:"))
        self.zoom_combo = QComboBox()
        self.zoom_combo.addItems(["50%", "75%", "100%", "125%", "150%", "200%"])
        self.zoom_combo.setCurrentText("100%")
        self.zoom_combo.currentTextChanged.connect(self.render_page)
        toolbar.addWidget(self.zoom_combo)
        toolbar.addSpacing(12)
        toolbar.addWidget(QLabel("Штамп:"))
        self.stamp_scale_combo = QComboBox()
        self.stamp_scale_combo.addItems([f"{v}%" for v in range(0, 101, 10)])
        self.stamp_scale_combo.setCurrentText("70%")
        self.stamp_scale_combo.currentTextChanged.connect(self.update_stamp_scale)
        toolbar.addWidget(self.stamp_scale_combo)
        self.save_btn = QPushButton("Сохранить")
        self.save_btn.clicked.connect(self.save_overwrite)
        toolbar.addWidget(self.save_btn)
        self.save_copy_btn = QPushButton("Сохранить копию с _ВПР")
        self.save_copy_btn.setObjectName("Primary")
        self.save_copy_btn.clicked.connect(self.save_copy)
        toolbar.addWidget(self.save_copy_btn)
        self.undo_btn = QPushButton("Отменить")
        self.undo_btn.clicked.connect(self.undo_stamp)
        toolbar.addWidget(self.undo_btn)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self.reject)
        toolbar.addWidget(close_btn)
        root.addLayout(toolbar)

        splitter = QSplitter(Qt.Horizontal)
        self.scene = QGraphicsScene(self)
        self.view = StampGraphicsView(self.scene)
        self.view.mouse_scene_moved.connect(self.move_ghost)
        self.view.mouse_scene_clicked.connect(self.commit_stamp_at)
        self.view.wheel_zoom.connect(self.zoom_with_wheel)
        self.view.resized.connect(self._schedule_fit_page)
        self.view.setMouseTracking(True)
        self.view.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.view.setDragMode(QGraphicsView.NoDrag)
        self.view.setBackgroundBrush(Qt.darkGray)
        self.view.setAlignment(Qt.AlignCenter)
        splitter.addWidget(self.view)

        side = QWidget()
        side.setMinimumWidth(210)
        side.setMaximumWidth(300)
        side_layout = QVBoxLayout(side)
        side_layout.addWidget(QLabel("БИБЛИОТЕКА ШТАМПОВ"))
        self.stamp_list = QListWidget()
        self.stamp_list.setViewMode(QListWidget.IconMode)
        self.stamp_list.setIconSize(QSize(110, 90))
        self.stamp_list.setGridSize(QSize(145, 125))
        self.stamp_list.setResizeMode(QListWidget.Adjust)
        self.stamp_list.setMovement(QListWidget.Static)
        self.stamp_list.itemClicked.connect(self.select_stamp_item)
        side_layout.addWidget(self.stamp_list, 1)
        add_btn = QPushButton("＋ Добавить штампы")
        add_btn.clicked.connect(self.add_stamps)
        side_layout.addWidget(add_btn)
        remove_btn = QPushButton("Удалить из библиотеки")
        remove_btn.clicked.connect(self.remove_stamp)
        side_layout.addWidget(remove_btn)
        splitter.addWidget(side)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([1100, 250])
        root.addWidget(splitter, 1)
        self.status_label = QLabel("Выберите штамп справа. Он будет следовать за курсором; щёлкните для размещения на странице.")
        root.addWidget(self.status_label)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_fit_page()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_fit_page()

    def _schedule_fit_page(self):
        if self.doc is not None:
            QTimer.singleShot(0, self._fit_page_to_view)

    @staticmethod
    def _is_large_nonstandard_page(page):
        width = float(page.rect.width)
        height = float(page.rect.height)
        short_side, long_side = sorted((width, height))
        # A3 is the largest common office format. Anything larger or very
        # elongated is treated as a large non-standard sheet.
        return long_side > 1191.0 * 1.05 or short_side > 842.0 * 1.05 or (
            short_side > 0 and long_side / short_side > 2.4
        )

    @classmethod
    def _is_larger_than_a2_page(cls, page):
        width = float(page.rect.width)
        height = float(page.rect.height)
        # Ignore sub-1% rounding of exact A2 pages; anything visibly larger
        # (A1, A0, oversized drawings) gets the A2-scale lower-right view.
        return width * height > cls._A2_AREA * 1.01

    @classmethod
    def _a2_reference_size(cls, width, height):
        if width >= height:
            return cls._A2_LONG_SIDE, cls._A2_SHORT_SIDE
        return cls._A2_SHORT_SIDE, cls._A2_LONG_SIDE

    def _fit_page_to_view(self):
        if not self.doc:
            return
        scene_rect = self.scene.sceneRect()
        if scene_rect.isEmpty() or not self.view.viewport().isVisible():
            return
        zoom = float(self.zoom_combo.currentText().replace("%", "")) / 100.0
        self.view.resetTransform()
        if self._page_is_larger_than_a2:
            # Show larger-than-A2 sheets at the same on-screen scale as a
            # fitted A2 sheet (taking page orientation into account), focused
            # on the lower-right corner where stamps/signatures are placed.
            ref_width, ref_height = self._a2_reference_size(
                scene_rect.width(), scene_rect.height()
            )
            viewport = self.view.maximumViewportSize()
            # Page pixmaps are rendered at 1.25 * zoom scene units per point,
            # so a constant view scale makes the zoom selector scale from the
            # A2 baseline without shrinking huge sheets to fit the window.
            base_scale = min(
                viewport.width() / (ref_width * 1.25),
                viewport.height() / (ref_height * 1.25),
            )
            if base_scale > 0:
                self.view.scale(base_scale, base_scale)
            self.view.centerOn(scene_rect.bottomRight())
            self.view.viewport().update()
            return

        self.view.setAlignment(Qt.AlignCenter)
        self.view.fitInView(scene_rect, Qt.KeepAspectRatio)
        if abs(zoom - 1.0) > 1e-6:
            self.view.scale(zoom, zoom)
        # Standard sheets stay centered. For large non-standard sheets up to
        # A2 that no longer fit at 125%+, anchor the view to the lower-right
        # corner of the sheet, where stamps/signatures are normally placed.
        if zoom > 1.0 and self._page_is_large_nonstandard:
            self.view.centerOn(scene_rect.bottomRight())
        else:
            self.view.centerOn(scene_rect.center())
        self.view.viewport().update()

    def _load_document(self):
        try:
            import pymupdf
            self.doc = pymupdf.open(self.pdf_path)
            if self.doc.page_count < 1:
                raise ValueError("PDF не содержит страниц")
            self.page_combo.blockSignals(True)
            self.page_combo.clear()
            self.page_combo.addItems([str(i + 1) for i in range(self.doc.page_count)])
            self.page_combo.blockSignals(False)
            self.page_count_label.setText(f"из {self.doc.page_count}")
            self.render_page()
        except Exception as exc:
            QMessageBox.critical(self, "Не удалось открыть PDF", str(exc))
            self.reject()

    def render_page(self, *_):
        if not self.doc:
            return
        try:
            self.scene.clear()
            self.stamp_item = None
            self.ghost_item = None
            zoom = float(self.zoom_combo.currentText().replace("%", "")) / 100
            self.render_scale = 1.25 * zoom
            page = self.doc.load_page(self.page_index)
            self._page_is_large_nonstandard = self._is_large_nonstandard_page(page)
            self._page_is_larger_than_a2 = self._is_larger_than_a2_page(page)
            pix = page.get_pixmap(matrix=__import__("pymupdf").Matrix(self.render_scale, self.render_scale), alpha=False)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            page_item = self.scene.addPixmap(QPixmap.fromImage(image))
            page_item.setZValue(0)
            self.scene.setSceneRect(page_item.boundingRect())
            page_rect = self.scene.sceneRect()

            # Restore already placed stamps on this page, clamped to the sheet.
            for placement in self.placements.get(self.page_index, []):
                stamp_pix = QPixmap(str(placement["path"]))
                if stamp_pix.isNull():
                    continue
                item = QGraphicsPixmapItem(stamp_pix)
                item.setZValue(5)
                item.setAcceptedMouseButtons(Qt.NoButton)
                rect = self._placement_scene_rect(stamp_pix, placement, page_rect)
                item.setScale(rect.width() / max(1, stamp_pix.width()))
                item.setPos(rect.topLeft())
                self.scene.addItem(item)

            self._fit_page_to_view()
            self.prev_btn.setEnabled(self.page_index > 0)
            self.next_btn.setEnabled(self.page_index < self.doc.page_count - 1)
            self.page_combo.blockSignals(True)
            self.page_combo.setCurrentIndex(self.page_index)
            self.page_combo.blockSignals(False)

            if self.placement_active and self.current_stamp_path:
                self._create_ghost()
                self.status_label.setText(
                    f"Страница {self.page_index + 1}/{self.doc.page_count}: щёлкните мышью, чтобы поставить штамп."
                )
            else:
                self.status_label.setText(f"Страница {self.page_index + 1}/{self.doc.page_count}. Выберите штамп справа.")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка отображения страницы", str(exc))

    def zoom_with_wheel(self, direction):
        values = [int(self.zoom_combo.itemText(i).replace("%", "")) for i in range(self.zoom_combo.count())]
        current = int(self.zoom_combo.currentText().replace("%", ""))
        idx = values.index(current) if current in values else 2
        next_idx = max(0, min(len(values)-1, idx + direction))
        if next_idx != idx:
            self.zoom_combo.setCurrentIndex(next_idx)

    def _placement_scene_rect(self, stamp_pix, placement, page_rect):
        """Return a stamp rectangle in scene coordinates clamped to the page."""
        width = max(1.0, float(placement["width"])) * self.render_scale
        height = width * stamp_pix.height() / max(1, stamp_pix.width())
        factor = min(
            1.0,
            page_rect.width() / max(width, 1e-6),
            page_rect.height() / max(height, 1e-6),
        )
        width *= factor
        height *= factor
        x = float(placement["x"]) * self.render_scale
        y = float(placement["y"]) * self.render_scale
        x = max(page_rect.left(), min(x, page_rect.right() - width))
        y = max(page_rect.top(), min(y, page_rect.bottom() - height))
        return QRectF(x, y, width, height)

    def _ghost_rect_at(self, scene_pos):
        """Place the ghost under the cursor, keeping it fully inside the sheet."""
        page_rect = self.scene.sceneRect()
        pix = self.ghost_item.pixmap()
        scale = self.ghost_item.scale()
        width = max(1e-6, pix.width() * scale)
        height = max(1e-6, pix.height() * scale)
        factor = min(
            1.0,
            page_rect.width() / width,
            page_rect.height() / height,
        )
        if factor < 1.0:
            self.ghost_item.setScale(scale * factor)
            width *= factor
            height *= factor
        x = scene_pos.x() - width / 2.0
        y = scene_pos.y() - height / 2.0
        x = max(page_rect.left(), min(x, page_rect.right() - width))
        y = max(page_rect.top(), min(y, page_rect.bottom() - height))
        return QRectF(x, y, width, height)

    def move_ghost(self, scene_pos):
        self.last_cursor_pos = scene_pos
        if self.ghost_item and self.placement_active:
            rect = self._ghost_rect_at(scene_pos)
            self.ghost_item.setPos(rect.topLeft())

    def _create_ghost(self):
        if not self.current_stamp_path:
            return
        pix = QPixmap(str(self.current_stamp_path))
        if pix.isNull():
            return
        self.ghost_item = QGraphicsPixmapItem(pix)
        self.ghost_item.setZValue(20)
        self.ghost_item.setOpacity(0.55)
        self.ghost_item.setAcceptedMouseButtons(Qt.NoButton)
        self.scene.addItem(self.ghost_item)
        self.update_stamp_scale(self.stamp_scale_combo.currentText())
        self.move_ghost(self.last_cursor_pos)

    def commit_stamp_at(self, scene_pos):
        if (
            not self.placement_active
            or not self.current_stamp_path
            or not self.ghost_item
            or not self.ghost_item.isVisible()
        ):
            return
        page_rect = self.scene.sceneRect()
        if not page_rect.contains(scene_pos):
            self.status_label.setText(
                "Штамп можно установить только в границах листа."
            )
            return
        rect = self._ghost_rect_at(scene_pos)
        self.ghost_item.setPos(rect.topLeft())
        width_scene = rect.width()
        placement = {
            "path": str(self.current_stamp_path),
            "x": rect.x() / self.render_scale,
            "y": rect.y() / self.render_scale,
            "width": width_scene / self.render_scale,
        }
        self.placements.setdefault(self.page_index, []).append(placement)
        self._undo_stack = getattr(self, "_undo_stack", [])
        self._undo_stack.append((self.page_index, placement))
        self.undo_state = (self.page_index, placement)
        self.stamp_item = None

        if self.page_index < self.doc.page_count - 1:
            self.page_index += 1
            self.render_page()
            self.status_label.setText(
                f"Штамп установлен на странице {self.page_index}. Тот же штамп следует за курсором — щёлкните для следующей страницы."
            )
        else:
            self.placement_active = False
            self.ghost_item = None
            self.render_page()
            total = sum(len(items) for items in self.placements.values())
            QMessageBox.information(
                self, "Штампование завершено",
                f"Все страницы документа проштампованы.\nРазмещено штампов: {total}."
            )

    def change_page(self, delta):
        target = max(0, min(self.doc.page_count - 1, self.page_index + delta))
        self.page_combo.setCurrentIndex(target)

    def goto_page(self, index):
        if index < 0 or not self.doc or index >= self.doc.page_count:
            return
        self.page_index = index
        self.render_page()

    def _load_stamps(self):
        self.stamp_list.clear()
        supported = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
        paths = sorted([p for p in self.stamp_dir.iterdir() if p.suffix.lower() in supported])
        for path in paths:
            pix = QPixmap(str(path))
            if pix.isNull():
                continue
            item = QListWidgetItem(QIcon(pix), path.stem)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.stamp_list.addItem(item)

    def add_stamps(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Добавить изображения штампов", "",
                                                 "Изображения (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        for source in paths:
            src = Path(source)
            target = self.stamp_dir / src.name
            if target.exists():
                target = self.stamp_dir / f"{src.stem}_{len(list(self.stamp_dir.glob(src.stem + '*')))+1}{src.suffix}"
            try:
                import shutil
                shutil.copy2(src, target)
            except Exception as exc:
                QMessageBox.warning(self, "Не удалось добавить штамп", f"{src.name}: {exc}")
        self._load_stamps()

    def remove_stamp(self):
        item = self.stamp_list.currentItem()
        if not item:
            return
        path = Path(item.data(Qt.UserRole))
        answer = QMessageBox.question(self, "Удалить штамп", f"Удалить {path.name} из библиотеки?")
        if answer == QMessageBox.Yes:
            path.unlink(missing_ok=True)
            self._load_stamps()

    def select_stamp_item(self, item):
        self.current_stamp_path = Path(item.data(Qt.UserRole))
        self.place_stamp()

    def place_stamp(self):
        if not self.current_stamp_path or not self.current_stamp_path.is_file():
            return
        self.placement_active = True
        self._create_ghost()
        self.status_label.setText(
            "Штамп привязан к курсору. Щёлкните в нужном месте листа для установки."
        )

    def update_stamp_scale(self, value):
        if not self.ghost_item:
            return
        percent = int(value.replace("%", ""))
        if percent == 0:
            self.ghost_item.setVisible(False)
            self.status_label.setText("Масштаб 0% — предварительный просмотр штампа скрыт.")
            return
        self.ghost_item.setVisible(True)
        pix_width = max(1, self.ghost_item.pixmap().width())
        target_scene_width = 180.0 * percent / 100.0 * self.render_scale
        self.ghost_item.setScale(target_scene_width / pix_width)
        self.move_ghost(self.last_cursor_pos)
        self.status_label.setText(f"Масштаб штампа: {percent}%. Щёлкните для размещения.")

    def undo_stamp(self):
        if self.undo_state:
            page_index, placement = self.undo_state
            page_items = self.placements.get(page_index, [])
            if placement in page_items:
                page_items.remove(placement)
                if not page_items:
                    self.placements.pop(page_index, None)
            self.undo_state = None
            self.page_index = page_index
            self.render_page()
            self.status_label.setText("Последнее размещение штампа отменено.")
        elif self.placement_active:
            self.placement_active = False
            self.ghost_item = None
            self.render_page()
            self.status_label.setText("Режим размещения отменён.")

    def _save_to(self, target: Path):
        if not self.placements:
            raise ValueError("Сначала разместите штамп хотя бы на одной странице.")
        import pymupdf
        out_doc = pymupdf.open(self.pdf_path)
        try:
            for page_index, placements in self.placements.items():
                page = out_doc.load_page(page_index)
                page_rect = page.rect
                for placement in placements:
                    stamp_pix = QPixmap(placement["path"])
                    if stamp_pix.isNull():
                        raise FileNotFoundError(f"Не найден штамп: {placement['path']}")
                    x, y, width = (
                        float(placement["x"]),
                        float(placement["y"]),
                        max(1.0, float(placement["width"])),
                    )
                    height = width * stamp_pix.height() / max(1, stamp_pix.width())
                    # Keep every saved stamp strictly inside the visible sheet,
                    # even if the placement coordinates came from an older build.
                    factor = min(
                        1.0,
                        page_rect.width / max(width, 1e-6),
                        page_rect.height / max(height, 1e-6),
                    )
                    width *= factor
                    height *= factor
                    x = max(0.0, min(x, page_rect.width - width))
                    y = max(0.0, min(y, page_rect.height - height))
                    # Координаты размещения сняты с отрисованной (визуально повёрнутой)
                    # страницы. При сохранении переводим их обратно в PDF-координаты
                    # и компенсируем /Rotate, чтобы печать не становилась боком.
                    from pdftools.core.operations import insert_image_at_visual_rect
                    rect = pymupdf.Rect(x, y, x + width, y + height)
                    insert_image_at_visual_rect(page, placement["path"], rect, overlay=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            out_doc.save(target, garbage=4, deflate=True)
        finally:
            out_doc.close()
        self.saved_path = target

    def save_overwrite(self):
        if not self.placements:
            QMessageBox.information(self, "Сохранение", "Сначала разместите штамп на страницах.")
            return
        answer = QMessageBox.question(
            self, "Перезаписать PDF",
            "Сохранить изменения поверх текущего документа? Рекомендуется сначала сделать копию."
        )
        if answer != QMessageBox.Yes:
            return
        temp = self.pdf_path.with_name(self.pdf_path.stem + "_stamped_tmp.pdf")
        try:
            self._save_to(temp)
            if self.doc:
                self.doc.close()
                self.doc = None
            import shutil
            shutil.move(str(temp), str(self.pdf_path))
            self.saved_path = self.pdf_path
            self.accept()
        except Exception as exc:
            temp.unlink(missing_ok=True)
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))

    def save_copy(self):
        if not self.placements:
            QMessageBox.information(self, "Сохранение", "Сначала разместите штамп на страницах.")
            return
        target = _vpr_path(self.pdf_path)
        if target.exists():
            number = 2
            while _vpr_path(self.pdf_path, number).exists():
                number += 1
            target = _vpr_path(self.pdf_path, number)
        try:
            self._save_to(target)
            if getattr(self, "doc", None) is not None:
                self.doc.close()
                self.doc = None
            _remove_fixed_copy(target, self.pdf_path)
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения копии", str(exc))

    def closeEvent(self, event):
        if self.doc:
            self.doc.close()
        super().closeEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"PDFTools {__version__}")
        self.setWindowIcon(QIcon(resource_path("PDFTools.ico")))
        self.resize(1280, 820)
        self.history = HistoryStore()
        self.job = None
        self.selected_pdf: Path | None = None
        self.fixed_pdf: Path | None = None
        self.documents: list[dict] = []
        self._doc_seq = 0
        self._active_doc_id: int | None = None
        self._build()

    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        side = QVBoxLayout(sidebar)
        brand = QLabel("PDFTools")
        brand.setStyleSheet("font-size:22pt;font-weight:800;padding:14px 8px;")
        side.addWidget(brand)
        side.addWidget(QLabel("РАБОЧЕЕ ПРОСТРАНСТВО"))
        self.stack = QStackedWidget()
        self.pages = {}
        nav = [
            ("Главная", self._dashboard),
            ("HotFix · Восстановление", self._repair_page),
            ("Обработка PDF", self._batch_page),
            ("Штамп", self._stamp_page),
            ("Сравнение PDF", self._compare_page),
            ("История", self._history_page),
        ]
        for name, factory in nav:
            btn = QPushButton(name)
            btn.clicked.connect(lambda checked=False, n=name: self.show_page(n))
            side.addWidget(btn)
            self.pages[name] = factory()
            self.stack.addWidget(self.pages[name])
        side.addStretch()
        update_btn = QPushButton("Проверить обновления")
        update_btn.clicked.connect(self.check_updates)
        side.addWidget(update_btn)
        version = QLabel(f"Версия {__version__}")
        version.setObjectName("Muted")
        side.addWidget(version)
        outer.addWidget(sidebar)
        content = QVBoxLayout()
        self.update_banner = QFrame()
        self.update_banner.setObjectName("UpdateBanner")
        self.update_banner.setStyleSheet(
            "QFrame#UpdateBanner { background:#1e5bd6; border-radius:6px; }"
            "QFrame#UpdateBanner QLabel { color:#ffffff; font-weight:600; }"
            "QFrame#UpdateBanner QPushButton { background:#ffffff; color:#1e5bd6;"
            " font-weight:700; padding:6px 16px; border-radius:5px; }"
        )
        banner_layout = QHBoxLayout(self.update_banner)
        banner_layout.setContentsMargins(14, 8, 14, 8)
        self.update_banner_label = QLabel("")
        self.update_banner_label.setWordWrap(True)
        banner_layout.addWidget(self.update_banner_label, 1)
        self.update_banner_btn = QPushButton("Обновить")
        self.update_banner_btn.clicked.connect(self.open_update_from_banner)
        banner_layout.addWidget(self.update_banner_btn)
        self.update_banner.setVisible(False)
        self.pending_release = None
        self.setMenuWidget(self.update_banner)
        self.page_title = QLabel("Главная")
        self.page_title.setObjectName("Title")
        content.addWidget(self.page_title)
        content.addWidget(self.stack, 1)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        self.log.setPlaceholderText("Журнал операций")
        content.addWidget(self.log)
        outer.addLayout(content, 1)
        from pdftools.ui.newyear import NewYearOverlay
        self.newyear_overlay = NewYearOverlay(central)
        self.show_page("Главная")

    def _simple_page(self, title, description):
        page = QWidget()
        layout = QVBoxLayout(page)
        card = QGroupBox(title)
        form = QVBoxLayout(card)
        label = QLabel(description)
        label.setWordWrap(True)
        form.addWidget(label)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _dashboard(self):
        p = QWidget(); l = QVBoxLayout(p)
        welcome = QLabel("Рабочее пространство для PDF-документов")
        welcome.setStyleSheet("font-size:17pt;font-weight:600;")
        l.addWidget(welcome)
        hint = QLabel("1. Добавьте один или несколько PDF или папку с документами.  2. Выделите документ в списке.  3. Выполните HotFix или Печать.")
        hint.setWordWrap(True)
        l.addWidget(hint)

        file_group = QGroupBox("Документы")
        fg = QVBoxLayout(file_group)
        actions = QHBoxLayout()
        choose = QPushButton("Добавить PDF")
        choose.setObjectName("Primary")
        choose.clicked.connect(self.choose_main_pdfs)
        add_folder = QPushButton("Добавить папку")
        add_folder.clicked.connect(self.choose_main_folder)
        clear = QPushButton("Очистить список")
        clear.clicked.connect(self.clear_main_documents)
        actions.addWidget(choose); actions.addWidget(add_folder); actions.addWidget(clear)
        actions.addStretch()
        self.doc_count_label = QLabel("Документов: 0")
        self.doc_count_label.setObjectName("Muted")
        actions.addWidget(self.doc_count_label)
        fg.addLayout(actions)

        self.doc_list = QTableWidget(0, 3)
        self.doc_list.setHorizontalHeaderLabels(["Документ", "HotFix", "Печать"])
        self.doc_list.verticalHeader().setVisible(False)
        self.doc_list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.doc_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.doc_list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.doc_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.doc_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.doc_list.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.doc_list.setMinimumHeight(200)
        self.doc_list.itemSelectionChanged.connect(self.on_document_selection_changed)
        fg.addWidget(self.doc_list, 1)

        self.selected_pdf_label = QLabel("Документ не выбран")
        self.selected_pdf_label.setWordWrap(True)
        fg.addWidget(self.selected_pdf_label)
        l.addWidget(file_group, 1)

        row = QHBoxLayout()
        for title, desc, action in [
            ("HotFix", "Восстановить выделенный PDF", self.open_hotfix_for_selected),
            ("Печать", "Поставить подпись или печать", self.open_stamp_editor),
        ]:
            box = QGroupBox(title); v = QVBoxLayout(box); v.addWidget(QLabel(desc))
            b = QPushButton(title)
            b.clicked.connect(action)
            v.addWidget(b); row.addWidget(box)
        l.addLayout(row)
        return p

    def choose_main_pdf(self):
        self.choose_main_pdfs()

    def choose_main_pdfs(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Выбрать PDF-документы", "", "PDF (*.pdf)")
        if paths:
            self.add_documents(paths)

    def choose_main_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Выбрать папку с PDF-документами")
        if not folder:
            return
        # Selecting a folder on the main page must only include files from
        # that folder, not PDFs located in nested folders.
        paths = sorted(
            (
                str(path)
                for path in Path(folder).iterdir()
                if path.is_file() and path.suffix.lower() == ".pdf"
            ),
            key=str.lower,
        )
        if not paths:
            QMessageBox.information(self, "PDFTools", "В выбранной папке не найдено PDF-документов.")
            return
        self.add_documents(paths)

    def add_documents(self, paths):
        if not hasattr(self, "doc_list"):
            return 0
        existing = {entry["source"] for entry in self.documents} | {entry["path"] for entry in self.documents}
        added = []
        for raw_path in paths:
            try:
                resolved = Path(raw_path).expanduser().resolve()
            except OSError:
                continue
            if resolved.suffix.lower() != ".pdf" or not resolved.is_file():
                continue
            key = str(resolved)
            if key in existing:
                continue
            existing.add(key)
            self._doc_seq += 1
            entry = {
                "id": self._doc_seq,
                "source": key,
                "path": key,
                "hotfix": False,
                "stamp": False,
            }
            self.documents.append(entry)
            self._append_document_row(entry)
            added.append(entry)
        if added:
            self._update_document_count()
            self._set_active_doc(added[0])
            self.write_log(f"Добавлено документов: {len(added)}")
        return len(added)

    def _append_document_row(self, entry):
        row = self.doc_list.rowCount()
        self.doc_list.insertRow(row)
        name_item = QTableWidgetItem(Path(entry["source"]).name)
        name_item.setData(Qt.UserRole, entry["id"])
        name_item.setToolTip(f"Исходный файл: {entry['source']}\nТекущий файл: {entry['path']}")
        self.doc_list.setItem(row, 0, name_item)
        for column, field in ((1, "hotfix"), (2, "stamp")):
            check_item = QTableWidgetItem("✓" if entry[field] else "")
            check_item.setTextAlignment(Qt.AlignCenter)
            check_item.setForeground(QColor("#4caf50"))
            self.doc_list.setItem(row, column, check_item)

    def _refresh_document_row(self, entry):
        row = self._row_for_doc_id(entry["id"])
        if row is None:
            return
        name_item = self.doc_list.item(row, 0)
        if name_item is not None:
            name_item.setText(Path(entry["source"]).name)
            name_item.setToolTip(f"Исходный файл: {entry['source']}\nТекущий файл: {entry['path']}")
        for column, field in ((1, "hotfix"), (2, "stamp")):
            check_item = self.doc_list.item(row, column)
            if check_item is not None:
                check_item.setText("✓" if entry[field] else "")

    def _update_document_count(self):
        if hasattr(self, "doc_count_label"):
            self.doc_count_label.setText(f"Документов: {len(self.documents)}")

    def _row_for_doc_id(self, doc_id):
        if not hasattr(self, "doc_list"):
            return None
        for row in range(self.doc_list.rowCount()):
            item = self.doc_list.item(row, 0)
            if item is not None and item.data(Qt.UserRole) == doc_id:
                return row
        return None

    def _doc_by_id(self, doc_id):
        for entry in self.documents:
            if entry["id"] == doc_id:
                return entry
        return None

    def _active_doc(self):
        if self._active_doc_id is None:
            return None
        return self._doc_by_id(self._active_doc_id)

    def _find_document_by_path(self, path):
        target = str(Path(path).expanduser().resolve())
        for entry in self.documents:
            if target in (entry["source"], entry["path"]):
                return entry
        return None

    def _selected_row_entry(self):
        if not hasattr(self, "doc_list"):
            return None
        selected = self.doc_list.selectedItems()
        if selected:
            row = selected[0].row()
        else:
            row = self.doc_list.currentRow()
        if row < 0:
            return None
        item = self.doc_list.item(row, 0)
        if item is None:
            return None
        return self._doc_by_id(item.data(Qt.UserRole))

    def _sync_repair_document_selector(self):
        combo = getattr(self, "repair_doc_combo", None)
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        current_index = -1
        for index, entry in enumerate(self.documents):
            combo.addItem(Path(entry["source"]).name, entry["id"])
            combo.setItemData(index, entry["source"], Qt.ToolTipRole)
            if entry["id"] == self._active_doc_id:
                current_index = index
        if current_index >= 0:
            combo.setCurrentIndex(current_index)
        combo.setEnabled(bool(self.documents))
        combo.blockSignals(False)

    def on_repair_document_changed(self, index):
        if index < 0:
            return
        entry = self._doc_by_id(self.repair_doc_combo.itemData(index))
        if entry is None:
            return
        self._set_active_doc(entry)
        self.write_log(f"Выбран документ: {self.selected_pdf}")

    def _ensure_active_document(self):
        entry = self._selected_row_entry() or self._active_doc()
        if entry is None and self.documents:
            entry = self.documents[0]
        if entry is None:
            self._active_doc_id = None
            if self.selected_pdf is None:
                if hasattr(self, "repair_source_label"):
                    self.repair_source_label.setText("Основной документ будет взят с главной страницы.")
            elif hasattr(self, "repair_source_label"):
                self.repair_source_label.setText(str(self.selected_pdf))
            self._sync_repair_document_selector()
            return None
        if self._active_doc_id != entry["id"]:
            self._active_doc_id = entry["id"]
            self._reset_repair_result()
        self.selected_pdf = Path(entry["path"])
        row = self._row_for_doc_id(entry["id"])
        if row is not None:
            selection = self.doc_list.selectionModel()
            selected_rows = {item.row() for item in selection.selectedRows()} if selection is not None else set()
            if selected_rows != {row}:
                self.doc_list.blockSignals(True)
                self.doc_list.selectRow(row)
                self.doc_list.blockSignals(False)
        if hasattr(self, "selected_pdf_label"):
            self.selected_pdf_label.setText(str(self.selected_pdf))
        if hasattr(self, "repair_source_label"):
            self.repair_source_label.setText(str(self.selected_pdf))
        self._sync_repair_document_selector()
        return entry

    def _reset_repair_result(self):
        self.fixed_pdf = None
        if hasattr(self, "repair_table"):
            self.repair_table.setRowCount(0)
        if hasattr(self, "save_fixed_btn"):
            self.save_fixed_btn.setEnabled(False)
        if hasattr(self, "save_fixed_as_btn"):
            self.save_fixed_as_btn.setEnabled(False)
        self._set_hotfix_primary_button("start")

    def _set_hotfix_primary_button(self, button_name):
        """Apply the HotFix primary style explicitly to exactly one button."""
        start = getattr(self, "start_hotfix_btn", None)
        save = getattr(self, "save_fixed_btn", None)
        if start is None or save is None:
            return
        normal_style = ""
        primary_style = (
            "background-color: #356fe5; color: white; border: none; "
            "font-weight: 600;"
        )
        start.setObjectName("Primary" if button_name == "start" else "")
        save.setObjectName("Primary" if button_name == "save" else "")
        start.setStyleSheet(primary_style if button_name == "start" else normal_style)
        save.setStyleSheet(primary_style if button_name == "save" else normal_style)
        start.setProperty("hotfixPrimary", button_name == "start")
        save.setProperty("hotfixPrimary", button_name == "save")
        start.update()
        save.update()

    def _reset_hotfix_page_state(self):
        """Return HotFix controls to their initial state when opening the page."""
        self._reset_repair_result()
        if hasattr(self, "start_hotfix_btn"):
            self.start_hotfix_btn.setEnabled(True)
            self.start_hotfix_btn.setFocus()

    def _set_active_doc(self, entry):
        changed = self._active_doc_id != entry["id"]
        self._active_doc_id = entry["id"]
        self.selected_pdf = Path(entry["path"])
        if changed:
            self._reset_repair_result()
        self._update_selected_pdf_widgets()
        row = self._row_for_doc_id(entry["id"])
        if row is not None:
            selection = self.doc_list.selectionModel()
            selected_rows = {item.row() for item in selection.selectedRows()} if selection is not None else set()
            if selected_rows != {row}:
                self.doc_list.blockSignals(True)
                self.doc_list.selectRow(row)
                self.doc_list.blockSignals(False)
        if hasattr(self, "repair_source_label"):
            self.repair_source_label.setText(str(self.selected_pdf))
        self._sync_repair_document_selector()

    def on_document_selection_changed(self):
        entry = self._selected_row_entry()
        if entry is None:
            return
        self._set_active_doc(entry)
        self.write_log(f"Выбран документ: {self.selected_pdf}")

    def _update_selected_pdf_widgets(self):
        if hasattr(self, "selected_pdf_label"):
            self.selected_pdf_label.setText(str(self.selected_pdf) if self.selected_pdf else "Документ не выбран")
        if not self.selected_pdf:
            return
        if hasattr(self, "stamp_src"):
            self.stamp_src.setText(str(self.selected_pdf))
        if hasattr(self, "watermark_src"):
            self.watermark_src.setText(str(self.selected_pdf))
        if hasattr(self, "compare_a"):
            self.compare_a.setText(str(self.selected_pdf))
        if hasattr(self, "comp_src"):
            self.comp_src.setText(str(self.selected_pdf))
        if hasattr(self, "meta_src"):
            self.meta_src.setText(str(self.selected_pdf))
        if hasattr(self, "extract_src"):
            self.extract_src.setText(str(self.selected_pdf))

    def _sync_selection_to_path(self, path):
        target = str(Path(path).expanduser().resolve())
        for entry in self.documents:
            if target in (entry["source"], entry["path"]):
                self._set_active_doc(entry)
                return entry
        return None

    def _complete_document_step(self, out_path, field):
        resolved = Path(out_path).expanduser().resolve()
        entry = self._active_doc()
        if entry is None and self.selected_pdf:
            entry = self._find_document_by_path(self.selected_pdf)
        if entry is not None:
            entry["path"] = str(resolved)
            entry[field] = True
            self._refresh_document_row(entry)
            self._set_active_doc(entry)
        else:
            self.selected_pdf = resolved
            self._update_selected_pdf_widgets()
            if hasattr(self, "repair_source_label"):
                self.repair_source_label.setText(str(self.selected_pdf))
            self._sync_repair_document_selector()

    def set_selected_pdf(self, path):
        self.selected_pdf = Path(path).expanduser().resolve()
        self._update_selected_pdf_widgets()
        self._sync_selection_to_path(self.selected_pdf)
        if hasattr(self, "repair_source_label"):
            self.repair_source_label.setText(str(self.selected_pdf))
        self._sync_repair_document_selector()
        self.write_log(f"Выбран документ: {self.selected_pdf}")

    def clear_main_documents(self):
        if hasattr(self, "doc_list"):
            self.doc_list.blockSignals(True)
            self.doc_list.setRowCount(0)
            self.doc_list.blockSignals(False)
        self.documents = []
        self._active_doc_id = None
        self.selected_pdf = None
        self.fixed_pdf = None
        if hasattr(self, "save_fixed_btn"):
            self.save_fixed_btn.setEnabled(False)
        if hasattr(self, "save_fixed_as_btn"):
            self.save_fixed_as_btn.setEnabled(False)
        if hasattr(self, "selected_pdf_label"):
            self.selected_pdf_label.setText("Документ не выбран")
        if hasattr(self, "repair_source_label"):
            self.repair_source_label.setText("Основной документ будет взят с главной страницы.")
        self._sync_repair_document_selector()
        self._update_document_count()
        self.write_log("Список документов очищен")

    def clear_main_pdf(self):
        self.selected_pdf = None
        if hasattr(self, "selected_pdf_label"):
            self.selected_pdf_label.setText("Документ не выбран")
        self.write_log("Выбор документа очищен")

    def open_hotfix_for_selected(self):
        self._ensure_active_document()
        self.open_selected_page("HotFix · Восстановление")

    def open_selected_page(self, name):
        self._ensure_active_document()
        if not self.selected_pdf or not self.selected_pdf.exists():
            QMessageBox.information(self, "PDFTools", "Сначала выберите PDF на главной странице.")
            self.show_page("Главная")
            return
        self.show_page(name)

    def _repair_page(self):
        p=QWidget(); l=QVBoxLayout(p)
        picker = QHBoxLayout()
        picker.addWidget(QLabel("Документ:"))
        self.repair_doc_combo = QComboBox()
        self.repair_doc_combo.setEnabled(False)
        self.repair_doc_combo.setMinimumContentsLength(24)
        self.repair_doc_combo.currentIndexChanged.connect(self.on_repair_document_changed)
        picker.addWidget(self.repair_doc_combo, 1)
        l.addLayout(picker)
        self.repair_source_label = QLabel("Основной документ будет взят с главной страницы.")
        self.repair_source_label.setWordWrap(True)
        l.addWidget(self.repair_source_label)
        self.repair_table=QTableWidget(0,5); self.repair_table.setHorizontalHeaderLabels(["Файл","Статус","Метод","Страниц","Результат"])
        repair_header = self.repair_table.horizontalHeader()
        repair_header.setMinimumSectionSize(60)
        repair_header.setSectionResizeMode(0, QHeaderView.Stretch)
        repair_header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        repair_header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        repair_header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        repair_header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.repair_table.setWordWrap(False)
        self.repair_table.verticalHeader().setDefaultSectionSize(32)
        l.addWidget(self.repair_table)
        row=QHBoxLayout()
        add=QPushButton("Выбрать другой PDF"); add.clicked.connect(self.choose_repair_pdf)
        start=QPushButton("Начать HotFix"); start.setObjectName("Primary"); start.clicked.connect(self.run_repair)
        self.start_hotfix_btn = start
        self.save_fixed_as_btn=QPushButton("Сохранить как…")
        self.save_fixed_as_btn.setEnabled(False)
        self.save_fixed_as_btn.clicked.connect(self.save_fixed_as)
        self.save_fixed_btn=QPushButton("Сохранить исправленный PDF")
        self.save_fixed_btn.setEnabled(False)
        self.save_fixed_btn.setToolTip("Сохранит копию с суффиксом _фикс рядом с исходным файлом")
        self.save_fixed_btn.clicked.connect(self.save_fixed_pdf)
        row.addWidget(add); row.addStretch(); row.addWidget(start); row.addWidget(self.save_fixed_as_btn); row.addWidget(self.save_fixed_btn); l.addLayout(row)
        return p

    def choose_repair_pdf(self):
        path,_=QFileDialog.getOpenFileName(self,"Выбрать PDF для HotFix","","PDF (*.pdf)")
        if path:
            self.add_documents([path])
            entry = self._find_document_by_path(path)
            if entry is not None:
                self._set_active_doc(entry)
            else:
                self.set_selected_pdf(path)
            self.repair_source_label.setText(str(self.selected_pdf))

    def _batch_page(self):
        """Единое рабочее пространство для сборки PDF из страниц разных документов."""
        from pathlib import Path
        p = QWidget()
        root = QVBoxLayout(p)
        root.setContentsMargins(8, 4, 8, 4)
        root.setSpacing(10)

        intro = QLabel("Добавляйте PDF, меняйте порядок страниц перетаскиванием и удаляйте ненужные листы. Итоговый документ сохранится в выбранном порядке.")
        intro.setWordWrap(True)
        root.addWidget(intro)

        toolbar = QHBoxLayout()
        add_btn = QPushButton("＋  Добавить PDF")
        add_btn.setObjectName("Primary")
        add_btn.clicked.connect(lambda: self.add_pdfs_to_workspace())
        remove_btn = QPushButton("Удалить выбранные страницы")
        remove_btn.clicked.connect(self.remove_workspace_pages)
        clear_btn = QPushButton("Очистить список")
        clear_btn.clicked.connect(self.clear_pdf_workspace)
        rotate_left = QPushButton("↶ Повернуть влево")
        rotate_left.clicked.connect(lambda: self.rotate_workspace_pages(-90))
        rotate_right = QPushButton("↷ Повернуть вправо")
        rotate_right.clicked.connect(lambda: self.rotate_workspace_pages(90))
        toolbar.addWidget(add_btn)
        toolbar.addWidget(remove_btn)
        toolbar.addWidget(clear_btn)
        toolbar.addWidget(rotate_left)
        toolbar.addWidget(rotate_right)
        toolbar.addStretch()
        self.workspace_count = QLabel("0 страниц")
        self.workspace_count.setObjectName("Muted")
        toolbar.addWidget(self.workspace_count)
        root.addLayout(toolbar)

        self.pdf_workspace = QListWidget()
        self.pdf_workspace.setViewMode(QListWidget.IconMode)
        self.pdf_workspace.setResizeMode(QListWidget.Adjust)
        self.pdf_workspace.setMovement(QListWidget.Snap)
        self.pdf_workspace.setWrapping(True)
        self.pdf_workspace.setSpacing(14)
        self.pdf_workspace.setIconSize(QSize(142, 184))
        self.pdf_workspace.setGridSize(QSize(178, 244))
        self.pdf_workspace.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.pdf_workspace.setDragDropMode(QAbstractItemView.InternalMove)
        self.pdf_workspace.setDefaultDropAction(Qt.MoveAction)
        self.pdf_workspace.setStyleSheet("QListWidget { background:#202632; border:1px solid #394355; border-radius:9px; padding:12px; } QListWidget::item { background:#2b3342; border:1px solid #394355; border-radius:7px; padding:7px; } QListWidget::item:selected { border:2px solid #4a8cff; background:#354157; }")
        self.pdf_workspace.setToolTip("Перетаскивайте миниатюры мышью, чтобы изменить порядок страниц")
        root.addWidget(self.pdf_workspace, 1)

        footer = QHBoxLayout()
        hint = QLabel("Совет: можно добавить несколько PDF. Страницы каждого файла появятся отдельными миниатюрами.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        footer.addWidget(hint, 1)
        save_btn = QPushButton("Сохранить итоговый PDF")
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self.save_pdf_workspace)
        footer.addWidget(save_btn)
        root.addLayout(footer)
        return p

    def add_pdfs_to_workspace(self, paths=None):
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Добавить PDF-документы", "", "PDF (*.pdf)")
        if not paths:
            return
        try:
            import pymupdf as fitz
            for path in paths:
                with fitz.open(path) as doc:
                    for page_no, page in enumerate(doc):
                        pix = page.get_pixmap(matrix=fitz.Matrix(0.34, 0.34), alpha=False)
                        image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                        thumb = QPixmap.fromImage(image).scaled(142, 184, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        item = QListWidgetItem(QIcon(thumb), f"{Path(path).name}\nСтраница {page_no + 1}")
                        item.setData(Qt.UserRole, (str(Path(path).resolve()), page_no))
                        item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)
                        item.setToolTip(f"{path}\nСтраница {page_no + 1}")
                        self.pdf_workspace.addItem(item)
            self.update_workspace_count()
            self.write_log(f"Добавлено PDF: {len(paths)}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка чтения PDF", str(exc))

    def remove_workspace_pages(self):
        for item in self.pdf_workspace.selectedItems():
            self.pdf_workspace.takeItem(self.pdf_workspace.row(item))
        self.update_workspace_count()

    def clear_pdf_workspace(self):
        self.pdf_workspace.clear()
        self.update_workspace_count()

    def rotate_workspace_pages(self, delta: int):
        workspace = getattr(self, "pdf_workspace", None)
        if workspace is None:
            return
        items = workspace.selectedItems()
        if not items:
            QMessageBox.information(self, "Поворот страниц", "Сначала выберите страницы для поворота.")
            return
        for item in items:
            current = int(item.data(_ROTATION_ROLE) or 0)
            item.setData(_ROTATION_ROLE, (current + delta) % 360)
            pixmap = item.icon().pixmap(142, 184)
            if not pixmap.isNull():
                rotated = pixmap.transformed(QTransform().rotate(delta), Qt.SmoothTransformation)
                item.setIcon(QIcon(rotated))
        self.write_log(f"Повёрнуто страниц: {len(items)}")

    def update_workspace_count(self):
        count = self.pdf_workspace.count() if hasattr(self, "pdf_workspace") else 0
        self.workspace_count.setText(f"{count} страниц")

    def save_pdf_workspace(self):
        if not self.pdf_workspace.count():
            QMessageBox.information(self, "Сохранение PDF", "Сначала добавьте хотя бы один PDF-документ.")
            return
        target, _ = QFileDialog.getSaveFileName(self, "Сохранить собранный PDF", "Объединённый документ.pdf", "PDF (*.pdf)")
        if not target:
            return
        if not target.lower().endswith(".pdf"):
            target += ".pdf"
        try:
            import pymupdf as fitz
            result = fitz.open()
            cache = {}
            try:
                for index in range(self.pdf_workspace.count()):
                    data = self.pdf_workspace.item(index).data(Qt.UserRole)
                    source_path, page_no = data
                    if source_path not in cache:
                        cache[source_path] = fitz.open(source_path)
                    result.insert_pdf(cache[source_path], from_page=page_no, to_page=page_no)
                    rotation = int(self.pdf_workspace.item(index).data(_ROTATION_ROLE) or 0)
                    if rotation:
                        page = result[len(result) - 1]
                        page.set_rotation((page.rotation + rotation) % 360)
                result.save(target, garbage=4, deflate=True)
            finally:
                result.close()
                for source in cache.values():
                    source.close()
            self.history.add("Сборка PDF", "; ".join(dict.fromkeys(self.pdf_workspace.item(i).data(Qt.UserRole)[0] for i in range(self.pdf_workspace.count()))), target, details=f"{self.pdf_workspace.count()} страниц")
            self.write_log(f"Собран PDF: {target}")
            QMessageBox.information(self, "PDFTools", f"Документ сохранён:\n{target}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))

    def _stamp_page(self):
        p=QWidget(); l=QVBoxLayout(p)
        l.setContentsMargins(8, 4, 8, 4)
        l.addWidget(QLabel("Разместите выбранный штамп непосредственно на странице документа. Перетаскивайте его мышью."))
        self.stamp_src=QLineEdit()
        self.stamp_src.setReadOnly(True)
        self.stamp_src.setPlaceholderText("Документ выбирается на главной странице")
        l.addWidget(self.stamp_src)
        open_editor = QPushButton("Открыть редактор штампов")
        open_editor.setObjectName("Primary")
        open_editor.clicked.connect(self.open_stamp_editor)
        l.addWidget(open_editor)
        l.addStretch()
        return p

    def open_stamp_editor(self):
        if not self.selected_pdf or not self.selected_pdf.is_file():
            QMessageBox.information(self, "Штамп", "Сначала выберите PDF на главной странице.")
            self.show_page("Главная")
            return
        dialog = StampEditorDialog(self, self.selected_pdf)
        result = dialog.exec()
        if result == QDialog.Accepted and dialog.saved_path:
            self._complete_document_step(dialog.saved_path, "stamp")
            self.write_log(f"Штампованный PDF сохранён: {dialog.saved_path}")
        self.show_page("Главная")

    def _watermark_page(self):
        p=QWidget(); l=QVBoxLayout(p)
        l.addWidget(QLabel("Текстовый водяной знак добавляется на все страницы выбранного PDF."))
        self.watermark_src=QLineEdit(); self.watermark_src.setReadOnly(True)
        row=QHBoxLayout(); row.addWidget(QLabel("Текущий PDF")); row.addWidget(self.watermark_src); l.addLayout(row)
        form=QFormLayout()
        self.watermark_text=QLineEdit("КОПИЯ")
        self.watermark_opacity=QLineEdit("0.22")
        self.watermark_size=QLineEdit("48")
        form.addRow("Текст",self.watermark_text)
        form.addRow("Прозрачность (0.05–1.0)",self.watermark_opacity)
        form.addRow("Размер шрифта",self.watermark_size)
        l.addLayout(form)
        b=QPushButton("Добавить водяной знак"); b.setObjectName("Primary"); b.clicked.connect(self.run_watermark)
        l.addWidget(b); l.addStretch()
        return p

    def _compare_page(self):
        p=QWidget(); l=QVBoxLayout(p)
        self.compare_a=QLineEdit(); self.compare_b=QLineEdit()
        for label,w in [("Исходный PDF",self.compare_a),("Сравниваемый PDF",self.compare_b)]:
            r=QHBoxLayout(); r.addWidget(QLabel(label)); r.addWidget(w); b=QPushButton("Обзор"); b.clicked.connect(lambda _,x=w:self.pick_file(x,"PDF (*.pdf)")); r.addWidget(b); l.addLayout(r)
        b=QPushButton("Сравнить страницы"); b.clicked.connect(self.run_compare); l.addWidget(b); l.addStretch(); return p

    def _metadata_page(self):
        p=QWidget(); l=QFormLayout()
        self.meta_src=QLineEdit(); self.meta_title=QLineEdit(); self.meta_author=QLineEdit(); self.meta_subject=QLineEdit(); self.meta_keywords=QLineEdit()
        r=QHBoxLayout(); r.addWidget(self.meta_src); b=QPushButton("Обзор"); b.clicked.connect(lambda:self.pick_file(self.meta_src,"PDF (*.pdf)")); r.addWidget(b)
        l.addRow("PDF",r); l.addRow("Название",self.meta_title); l.addRow("Автор",self.meta_author); l.addRow("Тема",self.meta_subject); l.addRow("Ключевые слова",self.meta_keywords)
        p=QWidget(); p.setLayout(l); save=QPushButton("Сохранить метаданные в копию"); save.clicked.connect(self.run_metadata); l.addRow(save); return p

    def _extract_page(self):
        p=QWidget(); l=QVBoxLayout(p)
        self.extract_src=QLineEdit(); r=QHBoxLayout(); r.addWidget(self.extract_src); b=QPushButton("Выбрать PDF"); b.clicked.connect(lambda:self.pick_file(self.extract_src,"PDF (*.pdf)")); r.addWidget(b); l.addLayout(r)
        for label, fn in [("Извлечь изображения",self.run_extract_images),("Извлечь таблицы в CSV",self.run_extract_tables)]:
            b=QPushButton(label); b.clicked.connect(fn); l.addWidget(b)
        l.addStretch(); return p

    def _history_page(self):
        p=QWidget(); l=QVBoxLayout(p)
        self.history_table=QTableWidget(0,6); self.history_table.setHorizontalHeaderLabels(["Дата","Операция","Источник","Результат","Статус","Детали"])
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        l.addWidget(self.history_table)
        b=QPushButton("Обновить историю"); b.clicked.connect(self.refresh_history); l.addWidget(b)
        return p

    def show_page(self, name):
        names=list(self.pages.keys()); idx=names.index(name)
        self.stack.setCurrentIndex(idx); self.page_title.setText(name)
        self._ensure_active_document()
        if name == "Обработка PDF" and self.selected_pdf and self.selected_pdf.is_file():
            existing = {self.pdf_workspace.item(i).data(Qt.UserRole)[0] for i in range(self.pdf_workspace.count())}
            if str(self.selected_pdf) not in existing:
                self.add_pdfs_to_workspace([str(self.selected_pdf)])
        if self.selected_pdf and self.selected_pdf.exists():
            for attr in ("stamp_src", "watermark_src", "compare_a", "meta_src", "extract_src"):
                widget = getattr(self, attr, None)
                if widget is not None and (attr != "compare_a" or not widget.text()):
                    widget.setText(str(self.selected_pdf))
        if name=="HotFix · Восстановление":
            self._reset_hotfix_page_state()
            if self.selected_pdf:
                self.repair_source_label.setText(str(self.selected_pdf))
            else:
                self.repair_source_label.setText("Основной документ будет взят с главной страницы.")
            self._sync_repair_document_selector()
        if name=="История": self.refresh_history()
        overlay = getattr(self, "newyear_overlay", None)
        if overlay is not None:
            overlay.show_tree = name == "Главная"
            overlay.update()

    def write_log(self, message):
        self.log.appendPlainText(message)

    def pick_file(self, widget, filter_text):
        path,_=QFileDialog.getOpenFileName(self,"Выбрать файл","",filter_text)
        if path: widget.setText(path)

    def add_files(self, table):
        paths,_=QFileDialog.getOpenFileNames(self,"Выбрать PDF","","PDF (*.pdf)")
        self._add_paths(table,paths)

    def add_folder(self, table):
        folder=QFileDialog.getExistingDirectory(self,"Выбрать папку")
        if folder: self._add_paths(table,[str(p) for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() == ".pdf"])

    def _add_paths(self, table, paths):
        for path in paths:
            row=table.rowCount(); table.insertRow(row); table.setItem(row,0,QTableWidgetItem(path))
            for col in range(1,5): table.setItem(row,col,QTableWidgetItem("Ожидает"))

    def _apply_repair_result(self, result, error=None):
        """Show the repair outcome and keep exactly the relevant action highlighted."""
        if error is not None:
            QMessageBox.critical(self, "HotFix", str(error))
            return
        row = self.repair_table.rowCount()
        self.repair_table.insertRow(row)
        values = [
            str(result.src),
            "OK" if result.ok else "FAIL",
            str(result.method),
            str(result.pages) if result.pages else "—",
            str(result.out_path) if result.out_path else "—",
        ]
        for column, value in enumerate(values):
            # Column 4 is painted by MarqueeLabel; keeping text in the item as
            # well would draw a second clipped copy underneath the label.
            item = QTableWidgetItem("" if column == 4 else value)
            item.setToolTip(value)
            if column == 4:
                item.setData(Qt.UserRole, value)
            self.repair_table.setItem(row, column, item)
        result_label = MarqueeLabel(values[4])
        result_label.setToolTip(values[4])
        self.repair_table.setCellWidget(row, 4, result_label)
        self.history.add(
            "HotFix",
            str(result.src),
            str(result.out_path) if result.out_path else "",
            "OK" if result.ok else "FAIL",
            " | ".join(result.log),
        )
        self.write_log(
            f"{values[1]} · {self.selected_pdf} · {result.method}"
        )
        if result.ok and result.out_path:
            self.fixed_pdf = Path(result.out_path)
            self.save_fixed_btn.setEnabled(True)
            if hasattr(self, "save_fixed_as_btn"):
                self.save_fixed_as_btn.setEnabled(True)
            self._set_hotfix_primary_button("save")
            QMessageBox.information(
                self,
                "HotFix",
                "Восстановление завершено. Нажмите «Сохранить исправленный PDF» — файл сохранится рядом с исходным, после чего откроется главная страница.",
            )
            self.activateWindow()
            self.raise_()
            self.save_fixed_btn.setFocus(Qt.OtherFocusReason)
        else:
            QMessageBox.warning(
                self,
                "HotFix",
                "Не удалось восстановить документ. Подробности находятся в журнале.",
            )

    def run_repair(self):
        if not self.selected_pdf or not self.selected_pdf.exists():
            QMessageBox.information(self, "HotFix", "Сначала выберите PDF на главной странице.")
            return
        self._reset_repair_result()
        try:
            result = repair_file(self.selected_pdf)
        except Exception as exc:
            self._apply_repair_result(None, exc)
            return
        self._apply_repair_result(result)

    def _save_fixed_to(self, out):
        fixed_path = self.fixed_pdf
        out = Path(out).expanduser()
        if out.suffix.lower() != ".pdf":
            out = Path(str(out) + ".pdf")
        out = out.resolve()
        shutil.copy2(fixed_path, out)
        _remove_fixed_copy(out, self.selected_pdf)
        self._complete_document_step(out, "hotfix")
        self._reset_repair_result()
        self.history.add("Сохранение после HotFix", str(fixed_path), str(out))
        self.write_log(f"Исправленный PDF сохранён: {out}")
        self.show_page("Главная")

    def save_fixed_pdf(self):
        if not self.fixed_pdf or not self.fixed_pdf.exists():
            QMessageBox.warning(self,"HotFix","Нет подготовленного исправленного файла.")
            return
        try:
            self._save_fixed_to(_next_fixed_path(self.selected_pdf))
        except Exception as exc:
            QMessageBox.critical(self,"Ошибка сохранения",str(exc))

    def save_fixed_as(self):
        if not self.fixed_pdf or not self.fixed_pdf.exists():
            QMessageBox.warning(self,"HotFix","Нет подготовленного исправленного файла.")
            return
        default = _fixed_path(self.selected_pdf)
        out,_=QFileDialog.getSaveFileName(self,"Сохранить исправленный PDF как…",str(default),"PDF (*.pdf)")
        if not out:
            return
        try:
            self._save_fixed_to(out)
        except Exception as exc:
            QMessageBox.critical(self,"Ошибка сохранения",str(exc))

    def merge_dialog(self):
        paths,_=QFileDialog.getOpenFileNames(self,"Выбрать PDF","","PDF (*.pdf)")
        if len(paths)<2: return
        out,_=QFileDialog.getSaveFileName(self,"Сохранить объединённый PDF","","PDF (*.pdf)")
        if out:
            try: merge_pdfs(paths,out); self.history.add("Объединение",";".join(paths),out); self.write_log(f"Объединено: {out}")
            except Exception as e: QMessageBox.critical(self,"Ошибка",str(e))

    def split_dialog(self):
        src,_=QFileDialog.getOpenFileName(self,"Выбрать PDF","","PDF (*.pdf)")
        if not src:return
        out=QFileDialog.getExistingDirectory(self,"Папка результата")
        if out:
            try: result=split_pdf(src,out); self.history.add("Разделение",src,out,details=f"{len(result)} страниц"); self.write_log(f"Создано файлов: {len(result)}")
            except Exception as e: QMessageBox.critical(self,"Ошибка",str(e))

    def run_stamp(self):
        try:
            src=Path(self.stamp_src.text())
            img=Path(self.stamp_img.text())
            if not src.is_file() or not img.is_file():
                raise FileNotFoundError("Выберите основной PDF на главной странице и файл изображения штампа.")
            # Prepare a temporary stamped copy; final path is chosen by the explicit Save button.
            temp_dir=Path.home()/"AppData"/"Local"/"PDFTools"/"work"
            temp_dir.mkdir(parents=True,exist_ok=True)
            self.stamped_temp=temp_dir/f"{src.stem}_stamped_preview.pdf"
            add_image_stamp(src,img,self.stamped_temp,int(self.stamp_page.text()),float(self.stamp_x.text()),float(self.stamp_y.text()),float(self.stamp_w.text()))
            self.save_stamp_btn.setEnabled(True)
            self.stamp_status.setText("Штамп применён. Проверьте результат и нажмите «Сохранить с суффиксом _ВПР».")
            self.write_log(f"Штамп подготовлен: {self.stamped_temp}")
        except Exception as e:
            QMessageBox.critical(self,"Ошибка штампа",str(e))

    def save_stamped_pdf(self):
        try:
            if not getattr(self,"stamped_temp",None) or not self.stamped_temp.exists():
                raise FileNotFoundError("Сначала примените штамп.")
            src=Path(self.stamp_src.text())
            default=_vpr_path(src)
            out,_=QFileDialog.getSaveFileName(self,"Сохранить PDF со штампом",str(default),"PDF (*.pdf)")
            if not out:return
            shutil.copy2(self.stamped_temp,out)
            _remove_fixed_copy(Path(out), src)
            self.history.add("Штамп",str(src),out)
            self.set_selected_pdf(out)
            self.stamp_status.setText(f"Сохранено: {out}")
            self.save_stamp_btn.setEnabled(False)
            self.write_log(f"Файл со штампом сохранён: {out}")
            QMessageBox.information(self,"PDFTools","Файл сохранён с суффиксом _ВПР.")
        except Exception as e:
            QMessageBox.critical(self,"Ошибка сохранения штампа",str(e))

    def run_watermark(self):
        try:
            src=Path(self.watermark_src.text())
            if not src.is_file():
                raise FileNotFoundError("Сначала выберите PDF на главной странице.")
            default=src.with_name(f"{src.stem}_watermark.pdf")
            out,_=QFileDialog.getSaveFileName(self,"Сохранить PDF с водяным знаком",str(default),"PDF (*.pdf)")
            if not out:return
            add_text_watermark(src,out,self.watermark_text.text(),float(self.watermark_opacity.text()),float(self.watermark_size.text()))
            self.history.add("Водяной знак",str(src),out)
            self.write_log(f"Водяной знак сохранён: {out}")
            QMessageBox.information(self,"PDFTools","Водяной знак добавлен.")
        except Exception as e:
            QMessageBox.critical(self,"Ошибка водяного знака",str(e))

    def run_compare(self):
        try:
            out=QFileDialog.getExistingDirectory(self,"Папка для изображений различий")
            if not out:return
            results=compare_pdfs(self.compare_a.text(),self.compare_b.text(),out)
            self.history.add("Сравнение",self.compare_a.text(),out,details=f"{len(results)} страниц")
            QMessageBox.information(self,"Сравнение",f"Создано изображений различий: {len(results)}")
        except Exception as e: QMessageBox.critical(self,"Ошибка сравнения",str(e))

    def run_metadata(self):
        try:
            src=Path(self.meta_src.text()); out,_=QFileDialog.getSaveFileName(self,"Сохранить копию","","PDF (*.pdf)")
            if not out:return
            set_metadata(src,out,{"title":self.meta_title.text(),"author":self.meta_author.text(),"subject":self.meta_subject.text(),"keywords":self.meta_keywords.text()})
            self.history.add("Метаданные",str(src),out); self.write_log(f"Метаданные сохранены: {out}")
        except Exception as e: QMessageBox.critical(self,"Ошибка метаданных",str(e))

    def run_extract_images(self):
        try:
            out=QFileDialog.getExistingDirectory(self,"Папка для изображений")
            if not out:return
            result=extract_images(self.extract_src.text(),out); self.history.add("Извлечение изображений",self.extract_src.text(),out,details=f"{len(result)} файлов")
            self.write_log(f"Извлечено изображений: {len(result)}")
        except Exception as e: QMessageBox.critical(self,"Ошибка",str(e))

    def run_extract_tables(self):
        try:
            out=QFileDialog.getExistingDirectory(self,"Папка для таблиц")
            if not out:return
            result=extract_tables(self.extract_src.text(),out); self.history.add("Извлечение таблиц",self.extract_src.text(),out,details=f"{len(result)} файлов")
            self.write_log(f"Извлечено таблиц: {len(result)}")
        except Exception as e: QMessageBox.critical(self,"Ошибка",str(e))

    def refresh_history(self):
        rows=self.history.recent()
        self.history_table.setRowCount(0)
        for record in rows:
            row=self.history_table.rowCount(); self.history_table.insertRow(row)
            for col,value in enumerate(record):
                self.history_table.setItem(row,col,QTableWidgetItem(str(value or "")))

    def check_auto_updates(self):
        self._auto_update_worker = Job(updater.latest_release)
        self._auto_update_worker.finished_one.connect(self.on_auto_update_probe)
        self._auto_update_worker.start()

    def on_auto_update_probe(self, result):
        if isinstance(result, Exception):
            return
        updater.mark_auto_check()
        latest = result.get("tag_name", "").lstrip("v")
        if updater.is_newer(latest, __version__):
            self.show_update_banner(result)

    def show_update_banner(self, release):
        self.pending_release = release
        latest = release.get("tag_name", "").lstrip("v") or "неизвестной версии"
        self.update_banner_label.setText(
            f'Доступно обновление до {latest} - "РОСКОМНАДЗОР рекомендует обновится"'
        )
        self.update_banner.setVisible(True)

    def open_update_from_banner(self):
        if self.pending_release is None:
            return
        dialog = UpdateDialog(self, release=self.pending_release)
        dialog.exec()

    def check_updates(self):
        dialog=UpdateDialog(self); dialog.exec()


