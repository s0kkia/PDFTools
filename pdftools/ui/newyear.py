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


def paint_garland(painter: QPainter, width: float, top: float, lit: bool) -> None:
    if width < 220:
        return
    painter.setPen(QPen(QColor("#55606f"), 1.4))
    points = []
    for index in range(13):
        x = width * index / 12.0
        y = top + (10.0 if index % 2 else 0.0)
        points.append(QPointF(x, y))
    for start, end in zip(points, points[1:]):
        painter.drawLine(start, end)
    for index, point in enumerate(points):
        color = BULB_COLORS[index % len(BULB_COLORS)]
        _bulb(painter, point, color, 3.2, lit)


def _spruce_branch(painter: QPainter, x: float, y: float, size: float, flip: bool) -> None:
    direction = -1.0 if flip else 1.0
    layers = (
        (0.0, 1.0, QColor("#173d2a")),
        (0.22, 0.78, QColor("#1f4d33")),
        (0.42, 0.56, QColor("#2a5f40")),
    )
    for offset, scale, color in layers:
        length = size * scale
        polygon = QPolygonF(
            [
                QPointF(x, y + size * offset),
                QPointF(x + direction * length, y + size * (offset + 0.55)),
                QPointF(x, y + size * (offset + 0.38)),
            ]
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(polygon)


def _tree(painter: QPainter, cx: float, base_y: float, height: float, lit: bool) -> None:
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
        _bulb(painter, QPointF(ox, oy), color, 4.0, lit)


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


def _electrical_panel(painter: QPainter, x: float, y: float, width: float, height: float) -> None:
    painter.setPen(QPen(QColor("#8892a6"), 1.4))
    painter.setBrush(QColor("#5b6472"))
    painter.drawRoundedRect(QRectF(x, y, width, height), 4, 4)
    painter.setBrush(QColor("#3d4552"))
    painter.drawRect(QRectF(x + width * 0.12, y + height * 0.14, width * 0.76, height * 0.34))
    for row in range(3):
        for column in range(2):
            sx = x + width * (0.2 + column * 0.42)
            sy = y + height * (0.18 + row * 0.09)
            painter.setBrush(QColor("#c9ced8"))
            painter.drawRect(QRectF(sx, sy, width * 0.16, height * 0.05))
    painter.setPen(Qt.NoPen)
    sign = QRectF(x + width * 0.06, y + height * 0.56, width * 0.88, height * 0.34)
    painter.setBrush(QColor("#d9c34a"))
    painter.drawRect(sign)
    painter.setPen(QColor("#1a1a1a"))
    painter.setFont(QFont("Segoe UI", max(6, int(width * 0.13)), QFont.Bold))
    painter.drawText(sign, Qt.AlignCenter | Qt.TextWordWrap, "не влезай\nобъет")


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


def _crypto_santa(painter: QPainter, x: float, y: float, width: float, height: float) -> None:
    painter.setPen(QPen(QColor("#7a5230"), 1.6))
    painter.setBrush(QColor("#5a3b22"))
    painter.drawRect(QRectF(x, y, width, height))
    painter.setPen(QPen(QColor("#3c2715"), 1.0))
    painter.drawLine(QPointF(x + width / 2.0, y), QPointF(x + width / 2.0, y + height))
    painter.setPen(Qt.NoPen)
    face = QPointF(x + width * 0.72, y + height * 0.32)
    painter.setBrush(QColor("#f0c9a0"))
    painter.drawEllipse(face, width * 0.13, width * 0.13)
    painter.setBrush(QColor("#ffffff"))
    painter.drawEllipse(QPointF(face.x(), face.y() + width * 0.1), width * 0.12, width * 0.08)
    painter.setBrush(QColor("#c0392b"))
    hat = QPolygonF(
        [
            QPointF(face.x() - width * 0.15, face.y() - width * 0.05),
            QPointF(face.x() + width * 0.15, face.y() - width * 0.05),
            QPointF(face.x() + width * 0.02, face.y() - width * 0.28),
        ]
    )
    painter.drawPolygon(hat)
    coin = QPointF(x + width * 0.3, y + height * 0.68)
    painter.setBrush(QColor("#f1c40f"))
    painter.drawEllipse(coin, width * 0.13, width * 0.13)
    painter.setPen(QColor("#7a5b00"))
    painter.setFont(QFont("Segoe UI", max(6, int(width * 0.18)), QFont.Bold))
    painter.drawText(
        QRectF(coin.x() - width * 0.13, coin.y() - width * 0.13, width * 0.26, width * 0.26),
        Qt.AlignCenter,
        "₿",
    )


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


def paint_newyear(painter: QPainter, width: float, height: float, lit: bool, show_tree: bool) -> None:
    if width < 320 or height < 240:
        return
    painter.save()
    paint_garland(painter, width, 8.0, lit)
    _spruce_branch(painter, -10.0, -6.0, width * 0.22, False)
    _spruce_branch(painter, width + 10.0, -6.0, width * 0.22, True)
    _extension_cord(painter, 18.0, height - 16.0, lit)
    _solar_table(painter, width * 0.5, height - 10.0, width / 900.0)
    _electrical_panel(painter, width - 92.0, height * 0.5, 76.0, 106.0)
    _child_frost(painter, width * 0.42, height - 12.0, width / 1100.0)
    _crypto_santa(painter, 14.0, height * 0.36, 74.0, 108.0)
    if show_tree:
        _tree(painter, width - 96.0, height - 12.0, min(height * 0.4, 190.0), lit)
    painter.restore()


class NewYearOverlay(QWidget):
    """Mouse-transparent vector decorations drawn over every page of the window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.show_tree = True
        self._lights_on = True
        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self._toggle_lights)
        self._timer.start()
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.raise_()

    def _toggle_lights(self) -> None:
        self._lights_on = not self._lights_on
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
            self._lights_on,
            self.show_tree,
        )
        painter.end()
