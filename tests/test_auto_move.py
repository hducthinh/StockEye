from __future__ import annotations

from types import SimpleNamespace

import chess
from PyQt5.QtWidgets import QApplication

import ui.control_panel as control_panel_module
from core.auto_move import (
    AutoMoveWorker,
    _normalize_virtual_desktop,
    compute_move_waypoints,
    interpolate_directional_path,
)
from core.capture import BoardCapture
from core.tracker import BoardSnapshot
from main import AppCoordinator
from ui.control_panel import ControlPanelUI


class FakeMouseDriver:
    def __init__(self, initial_pos: tuple[int, int] = (0, 0), escape_on_move: int | None = None):
        self.cursor = initial_pos
        self.events: list[tuple] = []
        self.escape_on_move = escape_on_move
        self._move_count = 0

    def get_cursor_pos(self) -> tuple[int, int]:
        return self.cursor

    def move_to(self, x: int, y: int) -> None:
        self._move_count += 1
        self.cursor = (x, y)
        self.events.append(("move", x, y))

    def mouse_down(self) -> None:
        self.events.append(("down", self.cursor[0], self.cursor[1]))

    def mouse_up(self) -> None:
        self.events.append(("up", self.cursor[0], self.cursor[1]))

    def is_escape_pressed(self) -> bool:
        return self.escape_on_move is not None and self._move_count >= self.escape_on_move


class DummyOverlay:
    def clear_moves(self):
        pass

    def update_moves(self, moves):
        pass


class DummyTracker:
    def __init__(self, side="white"):
        self.state = SimpleNamespace(selected_side=side)
        self.config = {"active_preset": "standard"}

    def update_preset(self, preset):
        pass

    def update_side_and_orientation(self, side, orient, lock=False):
        pass


class DummyEngine:
    def __init__(self):
        self.calls = []

    def submit(self, revision, fen, board=None, game_id=0):
        self.calls.append((revision, fen, game_id))

    def update_settings(self, threads, multipv, time_ms):
        pass


def test_compute_move_waypoints_white_and_black_orientations():
    bbox = {"left": 100, "top": 200, "width": 800, "height": 800}
    cap_white = BoardCapture(bbox, orientation="white")
    wp = compute_move_waypoints(cap_white, "e2e4", revision=3)
    assert wp is not None
    assert wp.revision == 3
    assert wp.move_uci == "e2e4"
    # e2 -> col 4, row 6; e4 -> col 4, row 4 (100px per square)
    assert wp.from_center == (100 + 4.5 * 100, 200 + 6.5 * 100)
    assert wp.to_center == (100 + 4.5 * 100, 200 + 4.5 * 100)
    assert wp.is_queen_promotion is False

    cap_black = BoardCapture(bbox, orientation="black")
    wp_b = compute_move_waypoints(cap_black, "e7e8q", revision=4)
    assert wp_b is not None
    assert wp_b.is_queen_promotion is True
    # black orientation: e7 -> col 3, row 6; e8 -> col 3, row 7
    assert wp_b.from_center == (100 + 3.5 * 100, 200 + 6.5 * 100)
    assert wp_b.to_center == (100 + 3.5 * 100, 200 + 7.5 * 100)

    assert compute_move_waypoints(cap_white, "e2e2") is None
    assert compute_move_waypoints(cap_white, "z9a1") is None
    assert compute_move_waypoints(cap_white, "bad") is None


def test_interpolate_directional_path_follows_vector_to_exact_endpoint():
    start = (100.0, 200.0)
    end = (400.0, 350.0)
    path = interpolate_directional_path(start, end)
    assert len(path) >= 4
    assert path[-1] == (400, 350)

    # Progress along x and y must be monotonically non-decreasing along the direction
    xs = [p[0] for p in path]
    ys = [p[1] for p in path]
    assert xs == sorted(xs)
    assert ys == sorted(ys)
    for px, py in path:
        assert 100 <= px <= 400
        assert 200 <= py <= 350


def test_normalize_virtual_desktop_maps_boundaries():
    assert _normalize_virtual_desktop(0, 0, 0, 0, 1920, 1080) == (0, 0)
    assert _normalize_virtual_desktop(1919, 1079, 0, 0, 1920, 1080) == (65535, 65535)
    # Multi-monitor negative left offset
    assert _normalize_virtual_desktop(-1920, 0, -1920, 0, 3840, 1080) == (0, 0)


def test_auto_move_worker_executes_click_to_move_and_queen_promotion():
    bbox = {"left": 0, "top": 0, "width": 800, "height": 800}
    cap = BoardCapture(bbox, orientation="white")
    driver = FakeMouseDriver(initial_pos=(10, 10))
    worker = AutoMoveWorker(
        driver=driver,
        step_delay_sec=0.0,
        click_hold_sec=0.0,
        between_clicks_sec=0.0,
        promo_delay_sec=0.0,
    )
    executed = []
    worker.move_executed.connect(lambda rev, uci: executed.append((rev, uci)))

    wp = compute_move_waypoints(cap, "e2e4", revision=7)
    assert wp is not None
    assert worker.submit(7, "e2e4", cap) is True
    with worker._lock:
        pending = worker._pending
        worker._pending = None
    assert pending == wp
    assert worker.execute_waypoints(pending) is True

    app = QApplication.instance() or QApplication([])
    app.processEvents()
    assert executed == [(7, "e2e4")]

    downs = [ev for ev in driver.events if ev[0] == "down"]
    ups = [ev for ev in driver.events if ev[0] == "up"]
    assert downs == [("down", 450, 650), ("down", 450, 450)]
    assert ups == [("up", 450, 650), ("up", 450, 450)]

    # Promotion to Queen clicks destination once more to confirm popup
    driver_promo = FakeMouseDriver(initial_pos=(0, 0))
    worker_promo = AutoMoveWorker(
        driver=driver_promo,
        step_delay_sec=0.0,
        click_hold_sec=0.0,
        between_clicks_sec=0.0,
        promo_delay_sec=0.0,
    )
    wp_promo = compute_move_waypoints(cap, "a7a8q", revision=8)
    assert wp_promo is not None
    worker_promo._active_revision = 8
    assert worker_promo.execute_waypoints(wp_promo) is True
    downs_promo = [ev for ev in driver_promo.events if ev[0] == "down"]
    assert downs_promo == [("down", 50, 150), ("down", 50, 50), ("down", 50, 50)]


def test_auto_move_worker_emergency_stop_aborts_before_click():
    bbox = {"left": 0, "top": 0, "width": 800, "height": 800}
    cap = BoardCapture(bbox, orientation="white")
    driver = FakeMouseDriver(initial_pos=(0, 0), escape_on_move=2)
    worker = AutoMoveWorker(
        driver=driver,
        step_delay_sec=0.0,
        click_hold_sec=0.0,
        between_clicks_sec=0.0,
        promo_delay_sec=0.0,
    )
    stopped = []
    worker.emergency_stopped.connect(lambda: stopped.append(True))

    wp = compute_move_waypoints(cap, "e2e4", revision=1)
    worker._active_revision = 1
    assert worker.execute_waypoints(wp) is False
    app = QApplication.instance() or QApplication([])
    app.processEvents()
    assert stopped == [True]
    assert [ev for ev in driver.events if ev[0] == "down"] == []


def test_coordinator_triggers_auto_move_once_per_turn_and_respects_toggle(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))

    bbox = {"left": 0, "top": 0, "width": 800, "height": 800}
    capture = BoardCapture(bbox, orientation="white")
    tracker = DummyTracker("white")
    engine = DummyEngine()
    overlay = DummyOverlay()
    panel = ControlPanelUI({
        "board_orientation": "white",
        "selected_side": "white",
        "suggest_for": "mine",
        "auto_move": False,
    })

    submitted = []
    cancelled = []

    class StubAutoMoveWorker:
        def submit(self, revision, move_uci, cap):
            submitted.append((revision, move_uci))
            return True

        def cancel(self, min_revision=None):
            cancelled.append(min_revision)

    coordinator = AppCoordinator(
        capture,
        tracker,
        engine,
        overlay,
        panel,
        auto_move_worker=StubAutoMoveWorker(),
    )
    panel.auto_move_toggled.connect(coordinator.on_toggle_auto_move)

    board = chess.Board()
    snap1 = BoardSnapshot(
        revision=1,
        game_id=1,
        fen=board.fen(),
        turn=chess.WHITE,
        is_valid=True,
        last_move_uci=None,
        board_copy=board.copy(stack=False),
    )
    coordinator.on_board_snapshot(snap1)
    coordinator.on_analysis_ready(1, [{"move": "e2e4", "score": "+0.30"}])
    # Auto-move is OFF -> nothing submitted yet
    assert submitted == []

    # Turn auto-move ON while analysis is already ready -> executes current turn move once
    panel.trigger_toggle_auto_move()
    app.processEvents()
    assert submitted == [(1, "e2e4")]

    # Re-emitting analysis for same (revision, fen) must NOT double-execute
    coordinator.on_analysis_ready(1, [{"move": "e2e4", "score": "+0.30"}])
    assert submitted == [(1, "e2e4")]

    # Opponent turn (Black) -> must NOT auto-move
    board.push_uci("e2e4")
    snap2 = BoardSnapshot(
        revision=2,
        game_id=1,
        fen=board.fen(),
        turn=chess.BLACK,
        is_valid=True,
        last_move_uci="e2e4",
        board_copy=board.copy(stack=False),
    )
    coordinator.on_board_snapshot(snap2)
    coordinator.on_analysis_ready(2, [{"move": "e7e5", "score": "+0.25"}])
    assert submitted == [(1, "e2e4")]

    # Back to our turn (White) -> executes new move
    board.push_uci("e7e5")
    snap3 = BoardSnapshot(
        revision=3,
        game_id=1,
        fen=board.fen(),
        turn=chess.WHITE,
        is_valid=True,
        last_move_uci="e7e5",
        board_copy=board.copy(stack=False),
    )
    coordinator.on_board_snapshot(snap3)
    coordinator.on_analysis_ready(3, [{"move": "g1f3", "score": "+0.35"}])
    assert submitted == [(1, "e2e4"), (3, "g1f3")]

    # Turning OFF cancels pending auto-move
    panel.trigger_toggle_auto_move()
    app.processEvents()
    assert None in cancelled

    panel.close()
