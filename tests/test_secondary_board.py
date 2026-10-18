import chess
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from ui.secondary_board import EvalBarWidget, SecondaryBoardUI
from ui.control_panel import ControlPanelUI
from main import AppCoordinator


def test_eval_bar_percentage_and_scores():
    app = QApplication.instance() or QApplication([])
    bar = EvalBarWidget()
    # Centered / even
    bar.set_score("0.00", chess.WHITE)
    assert abs(bar._white_percentage() - 50.0) < 0.1

    # White is significantly better (+4.00)
    bar.set_score("+4.00", chess.WHITE)
    assert bar._white_percentage() > 85.0

    # Black is significantly better (-4.00)
    bar.set_score("-4.00", chess.WHITE)
    assert bar._white_percentage() < 15.0

    # Mate scores
    bar.set_score("M2", chess.WHITE)
    assert bar._white_percentage() >= 95.0
    bar.set_score("M-1", chess.WHITE)
    assert bar._white_percentage() <= 5.0


def test_secondary_board_initialization_and_board_updates():
    app = QApplication.instance() or QApplication([])
    config = {
        "secondary_board": {
            "enabled": False,
            "always_on_top": False,
            "auto_orientation": True,
        }
    }
    board_ui = SecondaryBoardUI(config)
    board_ui.show()
    app.processEvents()

    # Geometry layout check: only eval_bar and board_widget
    assert board_ui.eval_bar.width() == 26
    assert board_ui.board_widget.width() > 0
    assert board_ui.eval_bar.height() == board_ui.board_widget.height()

    # Update position with e2-e4
    board_ui.update_board(chess.STARTING_FEN, "white")
    assert board_ui.board_widget.board.fen() == chess.STARTING_FEN
    assert board_ui.board_widget.orientation == chess.WHITE

    # Push a move to test last move detection
    b = chess.Board()
    b.push_san("e4")
    board_ui.update_board(b.fen(), "white")
    assert board_ui.board_widget.last_move == chess.Move.from_uci("e2e4")

    # Update analysis moves (scores and arrows)
    moves = [
        {"move": "e7e5", "score": "-0.20"},
        {"move": "c7c5", "score": "-0.15"},
    ]
    board_ui.update_analysis(1, moves)
    assert len(board_ui.board_widget.moves) == 2
    assert board_ui.eval_bar.score_str == "-0.20"

    # Clear moves
    board_ui.clear_moves()
    assert len(board_ui.board_widget.moves) == 0

    # Flip board
    board_ui._flip_board()
    assert board_ui.board_widget.orientation == chess.BLACK

    # Toggle visibility
    board_ui.hide()
    app.processEvents()
    assert board_ui.isVisible() is False
    # Toggle always on top
    board_ui._toggle_always_on_top(True)
    assert bool(board_ui.windowFlags() & Qt.WindowStaysOnTopHint) is True
    assert board_ui.config.get("secondary_board", {}).get("always_on_top") is True

    board_ui.close_permanently()


def test_app_coordinator_secondary_board_integration():
    app = QApplication.instance() or QApplication([])

    class MockCapture:
        orientation = "white"
        bbox = {"left": 0, "top": 0, "width": 400, "height": 400}
        def square_center(self, sq):
            return (100, 100)

    class MockState:
        selected_side = "white"

    class MockTracker:
        config = {"active_preset": "standard"}
        state = MockState()

    class MockEngine:
        def __init__(self):
            self.submitted = []
        def submit(self, rev, fen):
            self.submitted.append((rev, fen))

    class MockOverlay:
        def __init__(self):
            self.moves = []
        def update_moves(self, drawing):
            self.moves = drawing
        def clear_moves(self):
            self.moves = []

    class MockPanel:
        config = {"suggest_for": "both", "draw_on_main_board": True}
        def set_status(self, msg, healthy):
            pass
        def apply_detected_side(self, side):
            pass

    capture = MockCapture()
    tracker = MockTracker()
    engine = MockEngine()
    overlay = MockOverlay()
    panel = MockPanel()
    secondary = SecondaryBoardUI()

    coordinator = AppCoordinator(capture, tracker, engine, overlay, panel, secondary)

    # Board update
    coordinator.on_board_updated(1, chess.STARTING_FEN)
    assert secondary.board_widget.board.fen() == chess.STARTING_FEN
    assert len(engine.submitted) == 1

    # Analysis ready
    moves = [{"move": "e2e4", "score": "+0.35"}]
    coordinator.on_analysis_ready(1, moves)
    assert len(secondary.board_widget.moves) == 1
    assert len(overlay.moves) == 1

    # Orientation detected
    coordinator.on_orientation_detected("black")
    assert secondary.board_widget.orientation == chess.BLACK

    secondary.close_permanently()


def test_chessboard_widget_square_geom():
    app = QApplication.instance() or QApplication([])
    from ui.secondary_board import ChessBoardWidget
    widget = ChessBoardWidget()
    side = 390.0

    # WHITE orientation
    widget.orientation = chess.WHITE
    c_a1, r_a1 = widget._square_geom(chess.A1, side)
    c_h1, r_a1 = widget._square_geom(chess.H1, side)
    c_a8, r_a8 = widget._square_geom(chess.A8, side)
    c_h8, r_h8 = widget._square_geom(chess.H8, side)

    # a1 should be bottom-left (low x, high y)
    assert c_a1.x() < c_h1.x()
    assert c_a1.y() > c_a8.y()
    # h8 should be top-right (high x, low y)
    assert c_h8.x() > c_a8.x()
    assert c_h8.y() < c_h1.y()

    # BLACK orientation
    widget.orientation = chess.BLACK
    c_a1_b, _ = widget._square_geom(chess.A1, side)
    c_h8_b, _ = widget._square_geom(chess.H8, side)
    # in black orientation, a1 is top-right (high x, low y)
    assert c_a1_b.x() > c_h8_b.x()
    assert c_a1_b.y() < c_h8_b.y()


def test_chessboard_widget_paint_with_arrows():
    from PyQt5.QtGui import QImage, QPainter
    from ui.secondary_board import ChessBoardWidget

    app = QApplication.instance() or QApplication([])
    widget = ChessBoardWidget()
    widget.resize(400, 400)
    widget.set_position("1r2r1k1/2r2pp1/2p2n1p/2Pp4/BPnP4/5R1P/3QNPP1/1R4K1 b - - 0 1", chess.BLACK)
    moves = [
        {"move": "c4d2", "score": "-8.84"},
        {"move": "f6e4", "score": "-5.40"},
        {"move": "c7e7", "score": "-4.89"},
        {"move": "c7a7", "score": "-3.77"},
    ]
    widget.set_moves(moves)

    img = QImage(400, 400, QImage.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    widget.paintEvent(None)  # Can also draw directly via painter
    painter.end()

    # Verify moves are updated and show_arrows toggling works
    assert len(widget.moves) == 4
    widget.show_arrows = False
    widget.clear_moves()
    assert len(widget.moves) == 0


def test_chessboard_widget_invalid_and_empty_moves():
    from ui.secondary_board import ChessBoardWidget
    app = QApplication.instance() or QApplication([])
    widget = ChessBoardWidget()
    widget.resize(300, 300)
    widget.set_position(chess.STARTING_FEN, chess.WHITE)

    # Malformed moves should not crash _draw_arrows_and_scores
    widget.set_moves([
        {"move": "", "score": ""},
        {"move": "e2", "score": "+0.1"},
        {"move": "xxxx", "score": "+0.2"},
        {"move": "e2e4", "score": ""},
    ])
    from PyQt5.QtGui import QImage, QPainter
    img = QImage(300, 300, QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    widget._draw_arrows_and_scores(p, 300.0)
    p.end()


def test_toggle_all_visibility_hides_secondary_board():
    from ui.control_panel import ControlPanelUI
    from ui.secondary_board import SecondaryBoardUI

    app = QApplication.instance() or QApplication([])
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 20,
        "multipv": 3,
        "secondary_board": {"enabled": True, "always_on_top": True},
    }
    panel = ControlPanelUI(config)
    secondary = SecondaryBoardUI(config)

    panel.show()
    secondary.show()
    app.processEvents()
    assert panel.isVisible() is True
    assert secondary.isVisible() is True

    secondary_board_was_visible = False

    def toggle_all_visibility() -> None:
        nonlocal secondary_board_was_visible
        is_any_visible = panel.isVisible() or secondary.isVisible()
        if is_any_visible:
            secondary_board_was_visible = secondary.isVisible()
            panel.hide()
            if secondary.isVisible():
                secondary.hide()
        else:
            panel.show()
            if secondary_board_was_visible:
                secondary.show()

    # Trigger hide
    toggle_all_visibility()
    app.processEvents()
    assert panel.isVisible() is False
    assert secondary.isVisible() is False

    # Trigger restore
    toggle_all_visibility()
    app.processEvents()
    assert panel.isVisible() is True
    assert secondary.isVisible() is True

    # When secondary board was hidden before toggle
    secondary.hide()
    app.processEvents()
    toggle_all_visibility()
    app.processEvents()
    assert panel.isVisible() is False
    assert secondary.isVisible() is False

    toggle_all_visibility()
    app.processEvents()
    assert panel.isVisible() is True
    assert secondary.isVisible() is False

    panel.close()
    secondary.close_permanently()


def test_secondary_board_align_below():
    app = QApplication.instance() or QApplication([])
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 20,
        "multipv": 3,
        "secondary_board": {"enabled": True, "always_on_top": True},
    }
    panel = ControlPanelUI(config)
    panel.move(1000, 50)
    panel.show()
    app.processEvents()

    secondary = SecondaryBoardUI(config, control_panel=panel)
    secondary.align_below(panel)
    secondary.show()
    app.processEvents()

    # Geometry check: secondary board should be located at panel.frameGeometry().x()
    # and below panel's frameGeometry().bottom()
    p_geo = panel.frameGeometry()
    s_geo = secondary.frameGeometry()
    assert secondary.width() == 340
    assert secondary.height() == 310
    assert s_geo.x() == p_geo.x()
    assert s_geo.top() >= p_geo.bottom()

    panel.close()
    secondary.close_permanently()

