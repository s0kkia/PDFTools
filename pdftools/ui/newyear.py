from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QWidget

BULB_COLORS = (
    QColor("#ff5a5a"),
    QColor("#ffd35a"),
    QColor("#6dff8a"),
    QColor("#5aa8ff"),
    QColor("#ff6ad5"),
)


def _bulb(painter: QPainter, point: QPointF, color: QColor, radius: float, lit: bool) -> None:
    glow = QColor(color)
    glow.setAlpha(80 if lit else 25)
    painter.setPen(Qt.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(point, radius * 2.1, radius * 2.1)
    core = QColor(color) if lit else QColor(color).darker(180)
    painter.setBrush(core)
    painter.drawEllipse(point, radius, radius)


def paint_garland(painter: QPainter, width: float, top: float, phase: bool) -> None:
    if width < 220:
        return
    painter.setPen(QPen(QColor("#55606f"), 1.4))
    count = 17
    points = []
    for index in range(count):
        x = width * index / (count - 1)
        y = top + (8.0 if index % 2 else 0.0)
        points.append(QPointF(x, y))
    for start, end in zip(points, points[1:]):
        painter.drawLine(start, end)
    for index, point in enumerate(points):
        color = BULB_COLORS[index % len(BULB_COLORS)]
        bulb_lit = phase if index % 2 == 0 else not phase
        _bulb(painter, point, color, 3.2, bulb_lit)


def _tree(painter: QPainter, cx: float, base_y: float, height: float, phase: bool) -> None:
    if height < 60:
        return
    width = height * 0.62
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#6b4a2b"))
    painter.drawRect(QRectF(cx - width * 0.07, base_y - height * 0.12, width * 0.14, height * 0.14))
    for level in range(3):
        layer_h = height * (0.42 - level * 0.06)
        top_y = base_y - height * (0.12 + level * 0.24)
        half = width * (0.5 - level * 0.1)
        polygon = QPolygonF(
            [
                QPointF(cx, top_y - layer_h),
                QPointF(cx - half, top_y),
                QPointF(cx + half, top_y),
            ]
        )
        painter.setBrush(QColor("#1d5c3a"))
        painter.drawPolygon(polygon)
    ornaments = (
        (cx - width * 0.16, base_y - height * 0.34),
        (cx + width * 0.12, base_y - height * 0.42),
        (cx - width * 0.08, base_y - height * 0.56),
        (cx + width * 0.18, base_y - height * 0.62),
        (cx, base_y - height * 0.72),
    )
    for index, (ox, oy) in enumerate(ornaments):
        color = BULB_COLORS[index % len(BULB_COLORS)]
        bulb_lit = phase if index % 2 == 0 else not phase
        _bulb(painter, QPointF(ox, oy), color, 4.0, bulb_lit)


def _solar_table(painter: QPainter, cx: float, base_y: float, scale: float) -> None:
    scale = max(0.6, min(scale, 1.4))
    width = 96.0 * scale
    height = 34.0 * scale
    left = cx - width / 2.0
    top = base_y - height
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#4a4f59"))
    painter.drawRect(QRectF(left - width * 0.08, base_y - height * 0.16, width * 1.16, height * 0.16))
    for column in range(3):
        panel = QRectF(left + column * width * 0.32, top, width * 0.28, height * 0.78)
        painter.setBrush(QColor("#1b3a6b"))
        painter.drawRect(panel)
        painter.setPen(QPen(QColor("#3f6fb5"), 1.0))
        painter.drawLine(
            QPointF(panel.left(), panel.center().y()),
            QPointF(panel.right(), panel.center().y()),
        )
        painter.drawLine(
            QPointF(panel.center().x(), panel.top()),
            QPointF(panel.center().x(), panel.bottom()),
        )
        painter.setPen(Qt.NoPen)


def _child_frost(painter: QPainter, x: float, base_y: float, scale: float) -> None:
    scale = max(0.6, min(scale, 1.3))
    body = QRectF(x - 11 * scale, base_y - 34 * scale, 22 * scale, 30 * scale)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#c0392b"))
    painter.drawRoundedRect(body, 6 * scale, 6 * scale)
    painter.setBrush(QColor("#f0c9a0"))
    painter.drawEllipse(QPointF(x, base_y - 40 * scale), 9 * scale, 9 * scale)
    painter.setBrush(QColor("#ffffff"))
    painter.drawEllipse(QPointF(x, base_y - 36 * scale), 8 * scale, 6 * scale)
    painter.setBrush(QColor("#c0392b"))
    hat = QPolygonF(
        [
            QPointF(x - 10 * scale, base_y - 45 * scale),
            QPointF(x + 10 * scale, base_y - 45 * scale),
            QPointF(x + 2 * scale, base_y - 57 * scale),
        ]
    )
    painter.drawPolygon(hat)
    painter.setBrush(QColor("#ffffff"))
    painter.drawEllipse(QPointF(x + 2 * scale, base_y - 57 * scale), 2.4 * scale, 2.4 * scale)


def _sled_with_deer(painter: QPainter, x: float, base_y: float, scale: float) -> None:
    s = max(0.7, min(scale, 1.3))
    bx = x - 34 * s
    painter.setPen(QPen(QColor("#6b4420"), 3 * s))
    for lx in (bx - 14 * s, bx - 6 * s, bx + 6 * s, bx + 14 * s):
        painter.drawLine(QPointF(lx, base_y - 22 * s), QPointF(lx, base_y))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#8a5a2b"))
    painter.drawEllipse(QPointF(bx, base_y - 28 * s), 22 * s, 12 * s)
    neck = QPolygonF(
        [
            QPointF(bx + 14 * s, base_y - 30 * s),
            QPointF(bx + 24 * s, base_y - 44 * s),
            QPointF(bx + 30 * s, base_y - 40 * s),
            QPointF(bx + 20 * s, base_y - 26 * s),
        ]
    )
    painter.drawPolygon(neck)
    painter.setBrush(QColor("#8a5a2b"))
    painter.drawEllipse(QPointF(bx + 28 * s, base_y - 45 * s), 8 * s, 6 * s)
    painter.setPen(QPen(QColor("#c9b28a"), 2 * s))
    for dx in (-3 * s, 3 * s):
        painter.drawLine(
            QPointF(bx + 28 * s + dx, base_y - 49 * s),
            QPointF(bx + 30 * s + dx * 1.4, base_y - 60 * s),
        )
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#f0e6d2"))
    painter.drawEllipse(QPointF(bx - 22 * s, base_y - 30 * s), 4 * s, 4 * s)

    painter.setPen(QPen(QColor("#c0c6d0"), 2.4 * s))
    painter.drawLine(QPointF(x, base_y - 3 * s), QPointF(x + 70 * s, base_y - 3 * s))
    painter.drawLine(QPointF(x, base_y - 9 * s), QPointF(x + 66 * s, base_y - 9 * s))
    painter.drawLine(QPointF(x + 70 * s, base_y - 3 * s), QPointF(x + 74 * s, base_y - 14 * s))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#8b5a2b"))
    painter.drawRoundedRect(QRectF(x + 10 * s, base_y - 22 * s, 48 * s, 12 * s), 3 * s, 3 * s)
    painter.drawRect(QRectF(x + 10 * s, base_y - 36 * s, 6 * s, 26 * s))
    painter.setBrush(QColor("#6b4420"))
    painter.drawRect(QRectF(x + 34 * s, base_y - 48 * s, 4 * s, 28 * s))
    painter.setBrush(QColor("#f2e6c9"))
    plate = QRectF(x + 2 * s, base_y - 70 * s, 68 * s, 20 * s)
    painter.drawRoundedRect(plate, 2 * s, 2 * s)
    painter.setPen(QColor("#3a2a12"))
    painter.setFont(QFont("Segoe UI", max(5, int(7 * s)), QFont.Bold))
    painter.drawText(plate, Qt.AlignCenter, "дежневка")


def _extension_cord(painter: QPainter, x: float, base_y: float, lit: bool) -> None:
    painter.setPen(QPen(QColor("#2c313a"), 2.2))
    painter.setBrush(QColor("#3a404b"))
    painter.drawRoundedRect(QRectF(x, base_y - 16, 54, 16), 4, 4)
    for index in range(3):
        painter.setBrush(QColor("#1b1e24"))
        painter.drawEllipse(QPointF(x + 10 + index * 15, base_y - 8), 2.4, 2.4)
    painter.setPen(QPen(QColor("#8a94a6"), 2.0))
    points = (
        QPointF(x - 6, base_y - 10),
        QPointF(x - 22, base_y - 26),
        QPointF(x - 14, base_y - 44),
        QPointF(x - 30, base_y - 60),
    )
    for start, end in zip(points, points[1:]):
        painter.drawLine(start, end)
    for index, point in enumerate(points[1:]):
        if lit:
            _bulb(painter, point, BULB_COLORS[index % len(BULB_COLORS)], 2.4, True)


def paint_newyear(painter: QPainter, width: float, height: float, phase: bool, show_tree: bool) -> None:
    if width < 320 or height < 240:
        return
    painter.save()
    paint_garland(painter, width, 8.0, phase)
    _extension_cord(painter, 18.0, height - 16.0, phase)
    _solar_table(painter, width * 0.5, height - 10.0, width / 900.0)
    _child_frost(painter, width * 0.42, height - 12.0, width / 1100.0)
    _sled_with_deer(painter, width * 0.63, height - 12.0, width / 1100.0)
    if show_tree:
        _tree(painter, width - 96.0, height - 12.0, min(height * 0.4, 190.0), phase)
    painter.restore()


class NewYearOverlay(QWidget):
    """Mouse-transparent vector decorations drawn over every page of the window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.show_tree = True
        self._phase = True
        self._timer = QTimer(self)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self._toggle_lights)
        self._timer.start()
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.raise_()

    def _toggle_lights(self) -> None:
        self._phase = not self._phase
        self.update()

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
            self.raise_()
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        paint_newyear(
            painter,
            float(self.width()),
            float(self.height()),
            self._phase,
            self.show_tree,
        )
        painter.end()
