from __future__ import annotations

import ctypes
import math

from PyQt5.QtCore import QPoint, QRect, Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QPolygon
from PyQt5.QtWidgets import QApplication, QWidget


OVERLAY_MARGIN = 48


class OverlayUI(QWidget):
    OVERLAY_MARGIN = OVERLAY_MARGIN

    def __init__(self, bbox: dict | None = None):
        super().__init__()
        self.moves_to_draw: list = []
        self.capture_excluded = False

        # Pre-create and cache graphics primitives to avoid per-frame allocations
        self._score_font = QFont("Segoe UI", 11, QFont.Bold)
        self._arrow_colors = (
            QColor(0, 255, 127, 220),
            QColor(0, 190, 255, 210),
            QColor(255, 215, 0, 200),
            QColor(255, 82, 82, 190),
        )
        self._arrow_pens = tuple(
            QPen(color, 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            for color in self._arrow_colors
        )
        self._text_shadow_pen = QPen(QColor(0, 0, 0, 220), 2)
        self._text_pen = QPen(QColor(255, 255, 255, 245), 1)

        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowTransparentForInput
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)

        if bbox is not None:
            self.set_target_bbox(bbox)
        else:
            self._fit_virtual_desktop()

    def set_target_bbox(self, bbox: dict | None) -> None:
        if (
            bbox is None
            or not isinstance(bbox, dict)
            or not {"left", "top", "width", "height"}.issubset(bbox)
            or int(bbox["width"]) <= 0
            or int(bbox["height"]) <= 0
        ):
            self._fit_virtual_desktop()
            return

        margin = self.OVERLAY_MARGIN
        target_rect = QRect(
            int(bbox["left"]) - margin,
            int(bbox["top"]) - margin,
            int(bbox["width"]) + margin * 2,
            int(bbox["height"]) + margin * 2,
        )
        if self.geometry() != target_rect:
            self.setGeometry(target_rect)

    def _fit_virtual_desktop(self) -> None:
        screens = QApplication.screens()
        if not screens:
            return
        geometry = QRect(screens[0].geometry())
        for screen in screens[1:]:
            geometry = geometry.united(screen.geometry())
        self.setGeometry(geometry)

    def enable_capture_exclusion(self) -> bool:
        if not hasattr(ctypes, "windll"):
            return False
        hwnd = int(self.winId())
        result = ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x00000011)
        self.capture_excluded = bool(result)
        return self.capture_excluded

    def update_moves(self, moves: list) -> None:
        self.moves_to_draw = list(moves)
        self.update()

    def clear_moves(self) -> None:
        if self.moves_to_draw:
            self.moves_to_draw = []
            self.update()

    def paintEvent(self, event) -> None:
        if not self.moves_to_draw:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(self._score_font)
        origin = self.geometry().topLeft()
        max_idx = len(self._arrow_colors) - 1

        for index, (start, end, score) in enumerate(self.moves_to_draw):
            color_idx = min(index, max_idx)
            color = self._arrow_colors[color_idx]
            pen = self._arrow_pens[color_idx]

            p1 = QPoint(round(start[0] - origin.x()), round(start[1] - origin.y()))
            p2 = QPoint(round(end[0] - origin.x()), round(end[1] - origin.y()))

            painter.setPen(pen)
            painter.drawLine(p1, p2)
            self._draw_arrow_head(painter, p1, p2, color)

            if score is not None and score != "":
                score_text = str(score)
                tx = p2.x() + 10
                ty = p2.y() + 18
                painter.setPen(self._text_shadow_pen)
                painter.drawText(tx + 1, ty + 1, score_text)
                painter.drawText(tx - 1, ty + 1, score_text)
                painter.drawText(tx + 1, ty - 1, score_text)
                painter.drawText(tx - 1, ty - 1, score_text)
                painter.setPen(self._text_pen)
                painter.drawText(tx, ty, score_text)

    @staticmethod
    def _draw_arrow_head(painter: QPainter, start: QPoint, end: QPoint, color: QColor) -> None:
        angle = math.atan2(end.y() - start.y(), end.x() - start.x())
        size = 20
        left = QPoint(
            round(end.x() - size * math.cos(angle - math.pi / 6)),
            round(end.y() - size * math.sin(angle - math.pi / 6)),
        )
        right = QPoint(
            round(end.x() - size * math.cos(angle + math.pi / 6)),
            round(end.y() - size * math.sin(angle + math.pi / 6)),
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygon([end, left, right]))
