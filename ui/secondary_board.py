from __future__ import annotations

import math
import sys
import chess
import chess.svg
from PyQt5.QtCore import QByteArray, QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import QApplication, QMenu, QShortcut, QWidget


# Màu mũi tên đồng bộ tuyệt đối với bàn cờ thật (ui/overlay.py)
ARROW_COLORS = [
    QColor(0, 255, 127, 220),   # 1st move: Emerald Green
    QColor(0, 190, 255, 210),   # 2nd move: Sky Blue
    QColor(255, 215, 0, 200),   # 3rd move: Golden Yellow
    QColor(255, 82, 82, 190),   # 4th move: Coral Red
]

RANK_TEXT_COLORS = [
    QColor(0, 255, 127),
    QColor(0, 190, 255),
    QColor(255, 215, 0),
    QColor(255, 82, 82),
]

# Giao diện bàn cờ xanh lá chuẩn Chess.com (như trên bàn cờ thật)
BOARD_COLORS = {
    "square light": "#eeeed2",
    "square dark": "#769656",
    "margin": "#18181b",
    "coord": "#71717a",
    "arrow green": "#00ff7fdc",
    "arrow blue": "#00beffd2",
    "arrow yellow": "#ffd700c8",
    "arrow red": "#ff5252be",
}

PIECE_SYMBOLS = ("P", "N", "B", "R", "Q", "K", "p", "n", "b", "r", "q", "k")
LAST_MOVE_HIGHLIGHT_COLOR = QColor(245, 246, 130, 175)  # #f5f682 translucent yellow-green


class EvalBarWidget(QWidget):
    """
    Thanh đánh giá điểm số (Evaluation Bar) phong cách Lichess / Chess.com.
    Hiển thị trực quan lợi thế giữa Trắng và Đen.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.score_str = "0.00"
        self.orientation = chess.WHITE
        self.setToolTip("Thanh đánh giá thế cờ (Evaluation)")

    def set_score(self, score_str: str, orientation: chess.Color = chess.WHITE) -> None:
        self.score_str = str(score_str) if score_str else "0.00"
        self.orientation = orientation
        if self.isVisible():
            self.update()

    @staticmethod
    def _parse_score_to_cp(score_str: str) -> float:
        if not score_str:
            return 0.0
        score_str = score_str.strip()
        if score_str.startswith("M"):
            try:
                mate_in = int(score_str[1:])
                return 10000.0 if mate_in > 0 else -10000.0
            except ValueError:
                return 10000.0
        try:
            return float(score_str) * 100.0
        except ValueError:
            return 0.0

    def _white_percentage(self) -> float:
        cp = self._parse_score_to_cp(self.score_str)
        clamped_cp = max(-1500.0, min(1500.0, cp))
        pct = 1.0 / (1.0 + 10.0 ** (-clamped_cp / 400.0)) * 100.0
        return max(4.0, min(96.0, pct))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        radius = 4

        # Vẽ nền tối (Đen)
        bg_color = QColor("#27272a")
        painter.setPen(Qt.NoPen)
        painter.setBrush(bg_color)
        painter.drawRoundedRect(0, 0, w, h, radius, radius)

        # Tính toán chiều cao phần Trắng
        white_pct = self._white_percentage()
        white_h = round(h * (white_pct / 100.0))

        # Nếu Trắng ở dưới: phần Trắng vẽ từ dưới lên
        # Nếu Đen ở dưới: phần Trắng vẽ từ trên xuống
        white_color = QColor("#f4f4f5")
        painter.setBrush(white_color)

        if self.orientation == chess.WHITE:
            y_white = h - white_h
            painter.drawRoundedRect(0, y_white, w, white_h, radius, radius)
        else:
            painter.drawRoundedRect(0, 0, w, white_h, radius, radius)

        # Đường kẻ giữa (50% cân bằng)
        painter.setPen(QPen(QColor("#71717a"), 1, Qt.DashLine))
        painter.drawLine(0, h // 2, w, h // 2)

        # Vẽ nhãn điểm số
        painter.setPen(QColor("#18181b" if white_pct > 50 else "#f4f4f5"))
        font = QFont("Segoe UI", max(7, min(10, w // 3)), QFont.Bold)
        painter.setFont(font)

        text = self.score_str
        if text.startswith("+"):
            text = text[1:]
        text_y = h - 8 if self.orientation == chess.WHITE else 16
        painter.drawText(QRectF(0, text_y - 10, w, 20), Qt.AlignCenter, text)


class ChessBoardWidget(QWidget):
    """
    Widget hiển thị bàn cờ sắc nét với bộ đệm QPixmap (nền 8x8 + 12 sprite quân cờ),
    cùng các mũi tên gợi ý và điểm số đồng bộ màu sắc với bàn cờ thật.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.board = chess.Board()
        self.orientation = chess.WHITE
        self.moves: list[dict] = []
        self.show_arrows = True
        self.last_move: chess.Move | None = None

        self._prev_board: chess.Board | None = None
        self._pending_last_move_infer = False

        self._board_bg_pixmap: QPixmap | None = None
        self._board_bg_key: tuple[int, chess.Color, float] | None = None
        self._piece_pixmaps: dict[str, QPixmap] = {}
        self._piece_cache_key: tuple[int, float] | None = None

    @staticmethod
    def _infer_last_move(prev_board: chess.Board | None, new_board: chess.Board) -> chess.Move | None:
        if prev_board is None or not prev_board.is_valid():
            return None
        target_sig = (
            new_board.occupied,
            new_board.occupied_co[chess.WHITE],
            new_board.pawns,
            new_board.knights,
            new_board.bishops,
            new_board.rooks,
            new_board.queens,
            new_board.kings,
        )
        probe = prev_board.copy(stack=False)
        for m in probe.legal_moves:
            probe.push(m)
            matched = (
                probe.occupied == target_sig[0]
                and probe.occupied_co[chess.WHITE] == target_sig[1]
                and probe.pawns == target_sig[2]
                and probe.knights == target_sig[3]
                and probe.bishops == target_sig[4]
                and probe.rooks == target_sig[5]
                and probe.queens == target_sig[6]
                and probe.kings == target_sig[7]
            )
            probe.pop()
            if matched:
                return m
        return None

    def set_position(
        self,
        fen: str,
        orientation: chess.Color | None = None,
        last_move: chess.Move | str | None = None,
    ) -> None:
        try:
            new_board = chess.Board(fen)
        except Exception:
            return

        resolved_last_move: chess.Move | None = None
        if isinstance(last_move, chess.Move):
            resolved_last_move = last_move
            self._pending_last_move_infer = False
            self._prev_board = None
        elif isinstance(last_move, str):
            stripped = last_move.strip()
            if stripped:
                try:
                    resolved_last_move = chess.Move.from_uci(stripped)
                except ValueError:
                    resolved_last_move = None
            self._pending_last_move_infer = False
            self._prev_board = None
        else:
            if self.isVisible():
                resolved_last_move = self._infer_last_move(self.board, new_board)
                self._pending_last_move_infer = False
                self._prev_board = None
            else:
                self._prev_board = self.board
                self._pending_last_move_infer = True

        self.last_move = resolved_last_move
        self.board = new_board
        if orientation is not None:
            self.orientation = orientation
        if self.isVisible():
            self.update()

    def set_moves(self, moves: list[dict]) -> None:
        self.moves = list(moves or [])
        if self.isVisible():
            self.update()

    def clear_moves(self) -> None:
        if self.moves:
            self.moves = []
            if self.isVisible():
                self.update()

    def set_orientation(self, orientation: chess.Color) -> None:
        if self.orientation != orientation:
            self.orientation = orientation
            if self.isVisible():
                self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._pending_last_move_infer:
            self.last_move = self._infer_last_move(self._prev_board, self.board)
            self._pending_last_move_infer = False
            self._prev_board = None
        self.update()

    def _square_geom(self, sq: int, side: float) -> tuple[QPointF, QRectF]:
        """Tính toán tâm và khung hình chữ nhật của ô cờ tương ứng với side và orientation."""
        scale = side / 390.0
        file_idx = chess.square_file(sq)
        rank_idx = chess.square_rank(sq)
        if self.orientation == chess.WHITE:
            col = file_idx
            row = 7 - rank_idx
        else:
            col = 7 - file_idx
            row = rank_idx
        sq_x = (15 + col * 45) * scale
        sq_y = (15 + row * 45) * scale
        sq_size = 45 * scale
        center = QPointF(sq_x + sq_size / 2.0, sq_y + sq_size / 2.0)
        rect = QRectF(sq_x, sq_y, sq_size, sq_size)
        return center, rect

    def _ensure_board_bg_pixmap(self, side: int, dpr: float) -> QPixmap:
        bg_key = (int(side), self.orientation, round(dpr, 3))
        if self._board_bg_pixmap is not None and self._board_bg_key == bg_key:
            return self._board_bg_pixmap

        px_side = max(1, int(round(side * dpr)))
        pixmap = QPixmap(px_side, px_side)
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(QColor(BOARD_COLORS["margin"]))

        scale = side / 390.0
        light_color = QColor(BOARD_COLORS["square light"])
        dark_color = QColor(BOARD_COLORS["square dark"])
        coord_color = QColor(BOARD_COLORS["coord"])

        p = QPainter(pixmap)
        p.setRenderHint(QPainter.Antialiasing, False)

        # Vẽ nền sáng phủ toàn bộ 8x8 rồi phủ các ô tối để không bị khe hở subpixel
        board_origin = 15.0 * scale
        board_span = 360.0 * scale
        p.fillRect(QRectF(board_origin, board_origin, board_span, board_span), light_color)

        for row in range(8):
            y0 = (15 + row * 45) * scale
            y1 = (15 + (row + 1) * 45) * scale
            for col in range(8):
                if (row + col) % 2 == 1:
                    x0 = (15 + col * 45) * scale
                    x1 = (15 + (col + 1) * 45) * scale
                    p.fillRect(QRectF(x0, y0, x1 - x0, y1 - y0), dark_color)

        # Vẽ nhãn tọa độ cột (a-h) và hàng (1-8) trên viền margin 15*scale
        p.setRenderHint(QPainter.TextAntialiasing, True)
        coord_font = QFont("Segoe UI")
        coord_font.setBold(True)
        coord_font.setPixelSize(max(8, int(round(10.0 * scale))))
        p.setFont(coord_font)
        p.setPen(coord_color)

        margin_px = 15.0 * scale
        sq_span = 45.0 * scale
        far_margin = 375.0 * scale

        for col in range(8):
            file_idx = col if self.orientation == chess.WHITE else 7 - col
            file_label = chess.FILE_NAMES[file_idx]
            x = (15 + col * 45) * scale
            p.drawText(QRectF(x, 0.0, sq_span, margin_px), Qt.AlignCenter, file_label)
            p.drawText(QRectF(x, far_margin, sq_span, margin_px), Qt.AlignCenter, file_label)

        for row in range(8):
            rank_idx = 7 - row if self.orientation == chess.WHITE else row
            rank_label = chess.RANK_NAMES[rank_idx]
            y = (15 + row * 45) * scale
            p.drawText(QRectF(0.0, y, margin_px, sq_span), Qt.AlignCenter, rank_label)
            p.drawText(QRectF(far_margin, y, margin_px, sq_span), Qt.AlignCenter, rank_label)

        p.end()
        self._board_bg_pixmap = pixmap
        self._board_bg_key = bg_key
        return pixmap

    def _ensure_piece_pixmaps(self, side: int, dpr: float) -> dict[str, QPixmap]:
        sq_size = 45.0 * (side / 390.0)
        sq_px = max(1, int(round(sq_size * dpr)))
        piece_key = (sq_px, round(dpr, 3))
        if self._piece_pixmaps and self._piece_cache_key == piece_key:
            return self._piece_pixmaps

        pixmaps: dict[str, QPixmap] = {}
        target_rect = QRectF(0.0, 0.0, float(sq_px), float(sq_px))
        for sym in PIECE_SYMBOLS:
            piece = chess.Piece.from_symbol(sym)
            svg_str = chess.svg.piece(piece, size=sq_px)
            renderer = QSvgRenderer(QByteArray(svg_str.encode("utf-8")))
            pm = QPixmap(sq_px, sq_px)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            if renderer.isValid():
                renderer.render(p, target_rect)
            p.end()
            pm.setDevicePixelRatio(dpr)
            pixmaps[sym] = pm

        self._piece_pixmaps = pixmaps
        self._piece_cache_key = piece_key
        return pixmaps

    def _draw_arrows_and_scores(self, painter: QPainter, side: float) -> None:
        scale = side / 390.0

        # 1. Vẽ các mũi tên (vẽ theo thứ tự ngược lại để rank 1 luôn nằm trên cùng)
        for idx in reversed(range(len(self.moves))):
            item = self.moves[idx]
            mv = item.get("move", "")
            if len(mv) < 4:
                continue
            try:
                from_sq = chess.parse_square(mv[:2])
                to_sq = chess.parse_square(mv[2:4])
            except Exception:
                continue

            p1, _ = self._square_geom(from_sq, side)
            p2, _ = self._square_geom(to_sq, side)

            color = ARROW_COLORS[min(idx, len(ARROW_COLORS) - 1)]

            dx = p2.x() - p1.x()
            dy = p2.y() - p1.y()
            dist = math.hypot(dx, dy)
            if dist < 1e-4:
                continue
            angle = math.atan2(dy, dx)

            shaft_width = max(3.5, 6.0 * scale)
            head_len = min(dist * 0.42, max(13.0, 19.0 * scale))
            head_width = head_len * 0.62

            tip_margin = 2.0 * scale
            tip_x = p2.x() - math.cos(angle) * tip_margin
            tip_y = p2.y() - math.sin(angle) * tip_margin

            base_x = tip_x - math.cos(angle) * head_len
            base_y = tip_y - math.sin(angle) * head_len

            start_margin = 5.0 * scale
            start_x = p1.x() + math.cos(angle) * start_margin
            start_y = p1.y() + math.sin(angle) * start_margin

            sin_a = math.sin(angle)
            cos_a = math.cos(angle)
            left_x = base_x - sin_a * head_width
            left_y = base_y + cos_a * head_width
            right_x = base_x + sin_a * head_width
            right_y = base_y - cos_a * head_width

            poly = QPolygonF([QPointF(tip_x, tip_y), QPointF(left_x, left_y), QPointF(right_x, right_y)])

            # Đổ bóng / viền tương phản nhẹ giúp mũi tên nổi bật trên cả ô sáng và ô tối
            outline_pen = QPen(QColor(0, 0, 0, 70), shaft_width + 2.0 * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(outline_pen)
            painter.drawLine(QPointF(start_x, start_y), QPointF(base_x, base_y))

            # Thân mũi tên
            pen = QPen(color, shaft_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(QPointF(start_x, start_y), QPointF(base_x, base_y))

            # Đầu mũi tên
            painter.setPen(QPen(QColor(0, 0, 0, 70), 1.0 * scale))
            painter.setBrush(QBrush(color))
            painter.drawPolygon(poly)

        # 2. Vẽ nhãn điểm số ở góc ô đích (tránh che khuất đầu mũi tên và quân cờ)
        seen_targets: dict[int, int] = {}
        for idx, item in enumerate(self.moves):
            score = item.get("score", "")
            mv = item.get("move", "")
            if len(mv) < 4 or not score:
                continue
            try:
                to_sq = chess.parse_square(mv[2:4])
                _, sq_rect = self._square_geom(to_sq, side)

                badge_text = str(score)
                font_size = max(8, int(round(9.0 * scale)))
                painter.setFont(QFont("Segoe UI", font_size, QFont.Bold))
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(badge_text)
                th = fm.height()
                pad_x, pad_y = 3.5 * scale, 2.0 * scale

                stack_idx = seen_targets.get(to_sq, 0)
                seen_targets[to_sq] = stack_idx + 1

                badge_x = sq_rect.right() - tw - pad_x - 1.5 * scale
                badge_y = sq_rect.top() + th + 1.0 * scale + stack_idx * (th + 3.0 * scale)

                # Giới hạn không bị tràn ra ngoài bàn cờ
                if badge_x - pad_x < sq_rect.left():
                    badge_x = sq_rect.left() + pad_x + 1.0 * scale

                badge_rect = QRectF(badge_x - pad_x, badge_y - th + pad_y, tw + 2 * pad_x, th)

                # Nền badge tối bo tròn với viền sáng mờ
                painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
                painter.setBrush(QColor(18, 18, 20, 230))
                painter.drawRoundedRect(badge_rect, 3.5, 3.5)

                # Chữ theo màu rank của mũi tên
                text_color = RANK_TEXT_COLORS[min(idx, len(RANK_TEXT_COLORS) - 1)]
                painter.setPen(text_color)
                painter.drawText(QPointF(badge_x, badge_y), badge_text)
            except Exception:
                pass

    def render_board(self, painter: QPainter, side: int, dpr: float) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        bg_pixmap = self._ensure_board_bg_pixmap(side, dpr)
        piece_pixmaps = self._ensure_piece_pixmaps(side, dpr)

        painter.drawPixmap(
            QRectF(0.0, 0.0, float(side), float(side)),
            bg_pixmap,
            QRectF(0.0, 0.0, float(bg_pixmap.width()), float(bg_pixmap.height())),
        )

        valid_board = self.board is not None and self.board.is_valid()
        render_target = self.board if valid_board else chess.Board()

        # Highlight nước đi gần nhất (#f5f682 / vàng xanh bán trong suốt)
        if self.last_move is not None:
            for sq in {self.last_move.from_square, self.last_move.to_square}:
                _, sq_rect = self._square_geom(sq, side)
                painter.fillRect(sq_rect, LAST_MOVE_HIGHLIGHT_COLOR)

        # Highlight ô Vua đang bị chiếu
        if valid_board and self.board.is_check():
            check_sq = self.board.king(self.board.turn)
            if check_sq is not None:
                center, sq_rect = self._square_geom(check_sq, side)
                grad = QRadialGradient(center, sq_rect.width() * 0.55)
                grad.setColorAt(0.0, QColor(255, 0, 0, 235))
                grad.setColorAt(0.55, QColor(231, 0, 0, 180))
                grad.setColorAt(1.0, QColor(169, 0, 0, 0))
                painter.fillRect(sq_rect, QBrush(grad))

        # Blit các QPixmap quân cờ đang hiện diện trên bàn
        for sq, piece in render_target.piece_map().items():
            pm = piece_pixmaps.get(piece.symbol())
            if pm is not None:
                _, sq_rect = self._square_geom(sq, side)
                painter.drawPixmap(
                    sq_rect,
                    pm,
                    QRectF(0.0, 0.0, float(pm.width()), float(pm.height())),
                )

        # Vẽ mũi tên và điểm số sắc nét bằng QPainter
        if self.show_arrows and self.moves and valid_board:
            self._draw_arrows_and_scores(painter, float(side))

    def paintEvent(self, event) -> None:
        side = min(self.width(), self.height())
        if side < 50:
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        painter = QPainter(self)
        self.render_board(painter, side, dpr)


class SecondaryBoardUI(QWidget):
    """
    Cửa sổ Bàn cờ phụ tối giản (Minimal Secondary Board).
    Chỉ bao gồm bàn cờ và thanh đánh giá thế cờ, không có chi tiết thừa.
    Có thể click chuột phải để đảo chiều bàn cờ hoặc ghim trên cùng.
    """

    visibility_changed = pyqtSignal(bool)
    always_on_top_changed = pyqtSignal(bool)
    toggle_visibility_requested = pyqtSignal()
    toggle_arrows_requested = pyqtSignal()
    flip_orientation_requested = pyqtSignal()
    auto_move_requested = pyqtSignal()

    def __init__(self, config: dict | None = None, control_panel: QWidget | None = None):
        super().__init__()
        self.config = dict(config or {})
        sb_cfg = self.config.get("secondary_board", {})
        self.auto_orientation = sb_cfg.get("auto_orientation", True)

        self.setWindowTitle("StockEye — Bàn Cờ Phụ")
        self.setMinimumSize(260, 240)
        self.resize(340, 310)
        self.setStyleSheet("background-color: #121214;")

        if sb_cfg.get("always_on_top", True):
            self.setWindowFlag(Qt.WindowStaysOnTopHint, True)

        self._control_panel = control_panel
        self._has_positioned = False

        self.eval_bar = EvalBarWidget(self)
        self.board_widget = ChessBoardWidget(self)
        self.board_widget.show_arrows = sb_cfg.get("show_arrows", True)

        # Phím tắt cục bộ chỉ dùng trên non-Windows (Windows đã có GlobalHotkeyListener toàn cục)
        if sys.platform != "win32":
            self.shortcut_1 = QShortcut(QKeySequence("1"), self)
            self.shortcut_1.activated.connect(self.toggle_arrows_requested.emit)
            self.shortcut_2 = QShortcut(QKeySequence("2"), self)
            self.shortcut_2.activated.connect(self.auto_move_requested.emit)
            self.shortcut_7 = QShortcut(QKeySequence("7"), self)
            self.shortcut_7.activated.connect(self.toggle_visibility_requested.emit)
            self.shortcut_8 = QShortcut(QKeySequence("8"), self)
            self.shortcut_8.activated.connect(self.toggle_visibility)
            self.shortcut_9 = QShortcut(QKeySequence("9"), self)
            self.shortcut_9.activated.connect(self.flip_orientation_requested.emit)

        self._permanently_closed = False
        self._update_layout()
        self.align_below(control_panel)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._has_positioned:
            self.align_below()
            self._has_positioned = True
        self.board_widget.update()
        self.eval_bar.update()

    def align_below(self, panel: QWidget | None = None) -> None:
        """
        Căn chỉnh cửa sổ bàn cờ phụ nằm ngay bên dưới menu điều khiển.
        Khớp mép X và khoảng cách lề trên dưới, tự động giới hạn
        trong vùng hiển thị của màn hình để không bị tràn ra ngoài.
        """
        if panel is not None:
            self._control_panel = panel
        target_panel = getattr(self, "_control_panel", None)

        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None

        if target_panel is not None:
            p_geo = target_panel.frameGeometry()
            x = p_geo.x()
            y = p_geo.bottom() + 8
        elif avail is not None:
            x = avail.x() + avail.width() - self.width() - 20
            y = avail.y() + 380
        else:
            x, y = 1200, 380

        if avail is not None:
            frame_h = self.frameGeometry().height()
            target_h = frame_h if frame_h > 50 else (self.height() + 38)
            frame_w = self.frameGeometry().width()
            target_w = frame_w if frame_w > 50 else (self.width() + 16)

            if y + target_h > avail.bottom():
                y = max(avail.top(), avail.bottom() - target_h)
            if x + target_w > avail.right():
                x = max(avail.left(), avail.right() - target_w)
            if x < avail.left():
                x = avail.left()
            if y < avail.top():
                y = avail.top()

        self.move(int(x), int(y))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_layout()

    def _update_layout(self) -> None:
        W = self.width()
        H = self.height()
        bar_w = 26
        gap = 8
        margin = 10

        side = max(100, min(W - bar_w - gap - margin * 2, H - margin * 2))
        total_w = bar_w + gap + side
        start_x = (W - total_w) // 2
        start_y = (H - side) // 2

        self.eval_bar.setGeometry(start_x, start_y, bar_w, side)
        self.board_widget.setGeometry(start_x + bar_w + gap, start_y, side, side)

    def contextMenuEvent(self, event) -> None:
        """Menu chuột phải tiện lợi khi cần xoay bàn cờ hoặc ghim cửa sổ."""
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #27272a;
                color: #f4f4f5;
                border: 1px solid #3f3f46;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 3px;
            }
            QMenu::item:selected {
                background-color: #3f3f46;
            }
        """)
        act_flip = menu.addAction("🔄 Xoay bàn cờ")
        act_arrows = menu.addAction("🎯 Hiển thị mũi tên gợi ý")
        act_arrows.setCheckable(True)
        act_arrows.setChecked(self.board_widget.show_arrows)
        act_top = menu.addAction("📌 Luôn trên cùng")
        act_top.setCheckable(True)
        act_top.setChecked(bool(self.windowFlags() & Qt.WindowStaysOnTopHint))
        act_align = menu.addAction("📍 Đặt dưới Menu điều khiển")
        act_flip_side = menu.addAction("🔄 Đổi hướng thế cờ [9] (Trắng ⮂ Đen)")

        action = menu.exec_(self.mapToGlobal(event.pos()))
        if action == act_flip:
            self._flip_board()
        elif action == act_arrows:
            self.board_widget.show_arrows = act_arrows.isChecked()
            self.board_widget.update()
        elif action == act_top:
            self._toggle_always_on_top(act_top.isChecked())
        elif action == act_align:
            self.align_below()
        elif action == act_flip_side:
            self.flip_orientation_requested.emit()

    def _flip_board(self) -> None:
        new_orientation = chess.BLACK if self.board_widget.orientation == chess.WHITE else chess.WHITE
        self.board_widget.set_orientation(new_orientation)
        self.eval_bar.orientation = new_orientation
        if self.isVisible():
            self.eval_bar.update()

    def _toggle_always_on_top(self, checked: bool) -> None:
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, checked)
        if was_visible:
            self.show()
        if "secondary_board" not in self.config:
            self.config["secondary_board"] = {}
        self.config["secondary_board"]["always_on_top"] = checked
        self.always_on_top_changed.emit(checked)

    def update_board(
        self,
        fen: str,
        orientation: str | None = None,
        last_move: chess.Move | str | None = None,
    ) -> None:
        """Cập nhật thế cờ mới và tự động xoay bàn cờ nếu bật auto_orientation."""
        color = None
        if orientation and self.auto_orientation:
            color = chess.WHITE if orientation.lower() == "white" else chess.BLACK

        self.board_widget.set_position(fen, color, last_move=last_move)
        if color is not None:
            self.eval_bar.orientation = color
            if self.isVisible():
                self.eval_bar.update()

    def update_analysis(self, revision: int, moves: list[dict]) -> None:
        """Cập nhật các nước gợi ý từ Engine."""
        self.board_widget.set_moves(moves)
        if moves:
            top_score = moves[0].get("score", "")
            self.eval_bar.set_score(top_score, self.board_widget.orientation)

    def clear_moves(self) -> None:
        """Xóa các gợi ý cũ."""
        self.board_widget.clear_moves()
        self.eval_bar.set_score("", self.board_widget.orientation)

    def set_orientation(self, orientation_str: str) -> None:
        """Đồng bộ hướng bàn cờ theo hệ thống."""
        if not self.auto_orientation:
            return
        color = chess.WHITE if orientation_str.lower() == "white" else chess.BLACK
        self.board_widget.set_orientation(color)
        self.eval_bar.orientation = color
        if self.isVisible():
            self.eval_bar.update()

    def set_status(self, text: str, turn: chess.Color | None = None) -> None:
        pass

    def on_tracker_status(self, status: str, healthy: bool) -> None:
        pass

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
            self.visibility_changed.emit(False)
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self.visibility_changed.emit(True)

    def keyPressEvent(self, event) -> None:
        if Qt.Key_1 <= event.key() <= Qt.Key_9 or event.key() == Qt.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        """Khi người dùng nhấn nút X của cửa sổ, ẩn cửa sổ thay vì tắt ứng dụng."""
        if self._permanently_closed:
            event.accept()
            return
        event.ignore()
        self.hide()
        self.visibility_changed.emit(False)

    def close_permanently(self) -> None:
        self._permanently_closed = True
        self.close()
