import queue
import time

import chess
import numpy as np
from PyQt5.QtCore import QCoreApplication
from PyQt5.QtWidgets import QApplication

import main as main_module
from core.capture import BoardCapture, RecognitionResult
from core.tracker import BoardSnapshot
from core.worker import (
    BoardTrackingWorker,
    CaptureWorker,
    EngineWorker,
    FramePacket,
)
from main import AppCoordinator


class FakeEngine:
    def __init__(self, threads=1):
        self.threads = threads

    def configure(self, threads):
        self.threads = threads

    def analyse(self, fen, multipv=3, time_ms=20):
        time.sleep(0.04)
        return [{"move": "e2e4", "score": "+0.10", "fen": fen}]

    def close(self):
        pass


def test_stale_engine_result_is_discarded():
    app = QCoreApplication.instance() or QCoreApplication([])
    config = {"threads": 1, "multipv": 3, "engine_time_ms": 20}
    worker = EngineWorker(config, engine_factory=FakeEngine)
    results = []
    worker.analysis_ready.connect(lambda revision, moves: results.append(revision))
    worker.start()
    worker.submit(1, "first")
    time.sleep(0.01)
    worker.submit(2, "second")
    deadline = time.time() + 1.0
    while time.time() < deadline and not results:
        app.processEvents()
        time.sleep(0.01)
    worker.stop()
    worker.wait(1000)
    app.processEvents()
    assert results == [2]


def test_more_than_four_changes_schedule_automatic_resync():
    config = {
        "selected_side": "white",
        "recognition_threshold": 0.62,
        "recognition_margin": 0.01,
        "pixel_diff_threshold": 35,
        "square_change_threshold": 0.08,
    }
    capture = BoardCapture({"left": 0, "top": 0, "width": 800, "height": 800}, "white")
    worker = BoardTrackingWorker(capture, queue.Queue(maxsize=1), config)
    worker._resync_requested.clear()
    worker.state.synced = True
    worker._schedule_auto_resync(5)
    assert worker._resync_requested.is_set()
    assert not worker.state.synced


def test_auto_poll_resync_recovers_state():
    config = {
        "selected_side": "white",
        "recognition_threshold": 0.62,
        "recognition_margin": 0.01,
        "pixel_diff_threshold": 35,
        "square_change_threshold": 0.08,
    }
    capture = BoardCapture({"left": 0, "top": 0, "width": 800, "height": 800}, "white")
    worker = BoardTrackingWorker(capture, queue.Queue(maxsize=1), config)
    worker._resync_requested.clear()
    worker.state.synced = False

    # Mock recognizer returning starting board
    dummy_img = np.zeros((800, 800, 3), dtype=np.uint8)
    worker.recognizer.recognize_board_auto = lambda img: RecognitionResult(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR", 0.95, (), None, "white"
    )

    packet = FramePacket(1, 1000, dummy_img)
    worker._perform_resync(packet, is_auto_poll=True)

    assert worker.state.synced is True
    assert worker.state.board.turn == 1  # chess.WHITE
    assert worker.state.revision > 0


def test_chess_engine_rejects_invalid_fens_safely():
    from core.engine_logic import ChessEngine

    class MockSimpleEngine:
        def configure(self, *args, **kwargs):
            pass

        def analyse(self, *args, **kwargs):
            raise AssertionError("Stockfish should not be called with invalid board!")

        def quit(self):
            pass

    engine = ChessEngine.__new__(ChessEngine)
    engine.engine = MockSimpleEngine()
    engine.pid = 99999

    # Pawns on 8th rank
    assert engine.analyse("k3P3/8/8/8/8/8/8/K7 w - - 0 1") == []
    # Missing king
    assert engine.analyse("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQ1BNR w - - 0 1") == []
    # Opposite check
    assert engine.analyse("rnb1kbnr/ppppQppp/8/8/8/8/PPPP1PPP/RNB1KBNR w - - 0 1") == []
    # Checkmate / game over
    assert engine.analyse("k1R5/8/K7/8/8/8/8/8 b - - 0 1") == []


def test_engine_worker_does_not_loop_on_fatal_error():
    app = QCoreApplication.instance() or QCoreApplication([])

    class CrashingEngine:
        def __init__(self, threads=1):
            pass

        def configure(self, threads):
            pass

        def analyse(self, fen, multipv=3, time_ms=20):
            raise RuntimeError("Engine died unexpectedly")

        def close(self):
            pass

    config = {"threads": 1, "multipv": 3, "engine_time_ms": 20}
    worker = EngineWorker(config, engine_factory=CrashingEngine)
    errors = []
    worker.engine_error.connect(lambda err: errors.append(err))
    worker.start()

    worker.submit(1, "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")

    deadline = time.time() + 1.0
    while time.time() < deadline and not errors:
        app.processEvents()
        time.sleep(0.02)

    worker.stop()
    worker.wait(1000)
    app.processEvents()

    assert len(errors) == 1
    assert "Engine died unexpectedly" in errors[0]
    assert worker.requests.empty()


def test_engine_worker_1ms_default_range_and_extended_analyse():
    app = QCoreApplication.instance() or QCoreApplication([])
    recorded_calls = []

    class ExtendedFakeEngine:
        def __init__(self, threads=1):
            self.threads = threads

        def configure(self, threads):
            self.threads = threads

        def analyse(self, fen, multipv=3, time_ms=1, board=None, game_id=0):
            recorded_calls.append({
                "fen": fen,
                "multipv": multipv,
                "time_ms": time_ms,
                "board": board,
                "game_id": game_id,
            })
            return [{"move": "e2e4", "score": "+0.25"}]

        def close(self):
            pass

    # Default time_ms when omitted is 1000 ms
    worker = EngineWorker({"threads": 1, "multipv": 3}, engine_factory=ExtendedFakeEngine)
    assert worker._time_ms == 1000

    # Clamping [1, 5000] in update_settings
    worker.update_settings(threads=2, multipv=4, time_ms=0)
    assert worker._time_ms == 1
    worker.update_settings(threads=2, multipv=4, time_ms=9999)
    assert worker._time_ms == 5000
    worker.update_settings(threads=1, multipv=3, time_ms=1000)
    assert worker._time_ms == 1000

    ready = []
    worker.analysis_ready.connect(lambda rev, moves: ready.append((rev, moves)))
    worker.start()

    b = chess.Board()
    b.push_san("e4")
    worker.submit(5, b.fen(), board=b, game_id=42)

    deadline = time.time() + 1.0
    while time.time() < deadline and not ready:
        app.processEvents()
        time.sleep(0.01)

    worker.stop()
    worker.wait(1000)
    app.processEvents()

    assert len(ready) == 1
    assert ready[0][0] == 5
    assert len(recorded_calls) == 1
    assert recorded_calls[0]["time_ms"] == 1000
    assert recorded_calls[0]["multipv"] == 3
    assert recorded_calls[0]["board"] is b
    assert len(recorded_calls[0]["board"].move_stack) == 1
    assert recorded_calls[0]["game_id"] == 42


def test_capture_worker_set_paused_halts_grabs_and_adaptive_fps():
    class FakeCapture:
        def __init__(self):
            self.grab_count = 0
            self.opened = False
            self.closed = False

        def open(self):
            self.opened = True

        def close(self):
            self.closed = True

        def get_board_image(self):
            self.grab_count += 1
            return np.zeros((64, 64, 3), dtype=np.uint8)

    fake_capture = FakeCapture()
    frame_queue = queue.Queue(maxsize=1)
    worker = CaptureWorker(fake_capture, frame_queue, fps=60)

    # Adaptive FPS: 60 FPS on startup, relaxes to 20 FPS after > 2.5s idle, wakes on notify_activity()
    assert worker.current_target_fps() == 60
    worker._last_activity_ts = time.perf_counter() - 3.0
    assert worker.current_target_fps() == 20
    worker.notify_activity()
    assert worker.current_target_fps() == 60

    worker.start()
    deadline = time.time() + 1.0
    while time.time() < deadline and fake_capture.grab_count < 2:
        time.sleep(0.01)
    assert fake_capture.grab_count >= 2

    # Pause halts screen grabs completely
    worker.set_paused(True)
    time.sleep(0.06)  # Allow any in-flight iteration to settle on _active_event.wait
    grabs_at_pause = fake_capture.grab_count
    time.sleep(0.16)
    assert fake_capture.grab_count == grabs_at_pause

    # Resuming wakes grabs and restores full 60 FPS window
    worker._last_activity_ts = time.perf_counter() - 5.0
    worker.set_paused(False)
    assert worker.current_target_fps() == 60
    deadline = time.time() + 1.0
    while time.time() + 0.0 < deadline and fake_capture.grab_count <= grabs_at_pause:
        time.sleep(0.01)
    assert fake_capture.grab_count > grabs_at_pause

    # Stopping while paused must never hang
    worker.set_paused(True)
    time.sleep(0.03)
    worker.stop()
    assert worker.wait(1000) is True
    assert fake_capture.closed is True


def test_board_tracking_worker_emits_snapshot_with_game_id_and_last_move():
    config = {
        "selected_side": "white",
        "recognition_threshold": 0.62,
        "recognition_margin": 0.01,
        "pixel_diff_threshold": 35,
        "square_change_threshold": 0.08,
    }
    capture = BoardCapture({"left": 0, "top": 0, "width": 640, "height": 640}, "white")
    capture_worker = CaptureWorker(capture, queue.Queue(maxsize=1), fps=60)
    capture_worker._last_activity_ts = time.perf_counter() - 5.0
    assert capture_worker.current_target_fps() == 20

    worker = BoardTrackingWorker(
        capture, queue.Queue(maxsize=1), config, capture_worker=capture_worker
    )
    snapshots: list[BoardSnapshot] = []
    legacy_updates: list[tuple[int, str]] = []
    worker.snapshot_updated.connect(lambda snap: snapshots.append(snap))
    worker.board_updated.connect(lambda rev, fen: legacy_updates.append((rev, fen)))

    img0 = np.zeros((640, 640, 3), dtype=np.uint8)
    worker.recognizer.recognize_board_auto = lambda img, side="white": RecognitionResult(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR", 0.98, (), None, "white"
    )
    worker._perform_resync(FramePacket(1, 1000, img0))

    assert len(snapshots) == 1
    assert len(legacy_updates) == 1
    snap_resync = snapshots[0]
    assert snap_resync.revision == 1
    assert snap_resync.fen == chess.STARTING_FEN
    assert snap_resync.last_move_uci is None
    assert snap_resync.game_id >= 1
    assert worker._reference_cache is not None
    assert capture_worker.current_target_fps() == 60

    # Simulate idle before a 2-square move e2e4
    capture_worker._last_activity_ts = time.perf_counter() - 5.0
    assert capture_worker.current_target_fps() == 20

    img1 = np.ones((640, 640, 3), dtype=np.uint8) * 50
    capture.changed_squares = lambda ref, cur, pt, st, ref_cache=None: ["e2", "e4"]
    worker._track_frame(FramePacket(2, 2000, img1))

    assert len(snapshots) == 2
    assert len(legacy_updates) == 2
    snap_move = snapshots[1]
    assert snap_move.revision == 2
    assert snap_move.game_id == snap_resync.game_id
    assert snap_move.last_move_uci == "e2e4"
    assert snap_move.turn == chess.BLACK
    assert len(snap_move.board_copy.move_stack) == 1
    assert capture_worker.current_target_fps() == 60


def test_app_coordinator_on_board_snapshot_forwards_board_game_id_and_last_move(monkeypatch):
    app = QApplication.instance() or QApplication([])

    class MockCapture:
        orientation = "white"
        bbox = {"left": 100, "top": 100, "width": 640, "height": 640}

        def set_geometry(self, bbox, orientation=None):
            self.bbox = dict(bbox)
            if orientation:
                self.orientation = orientation

        def square_center(self, sq):
            return (150.0, 150.0)

    class MockState:
        selected_side = "white"

    class MockTracker:
        config = {"active_preset": "standard"}
        state = MockState()

        def update_preset(self, preset):
            pass

        def update_side_and_orientation(self, side, orient, lock=False):
            pass

    class RecordingEngine:
        def __init__(self):
            self.calls = []

        def submit(self, revision, fen, board=None, game_id=0):
            self.calls.append({
                "revision": revision,
                "fen": fen,
                "board": board,
                "game_id": game_id,
            })

        def update_settings(self, threads, multipv, time_ms):
            pass

    class RecordingOverlay:
        def __init__(self):
            self.target_bboxes = []
            self.moves = []

        def set_target_bbox(self, bbox):
            self.target_bboxes.append(dict(bbox))

        def update_moves(self, drawing):
            self.moves = list(drawing)

        def clear_moves(self):
            self.moves = []

    class RecordingSecondaryBoard:
        def __init__(self):
            self.board_updates = []

        def update_board(self, fen, orientation=None, last_move=None):
            self.board_updates.append((fen, orientation, last_move))

        def clear_moves(self):
            pass

        def set_status(self, text, turn=None):
            pass

        def set_orientation(self, side):
            pass

    class MockPanel:
        config = {"suggest_for": "both", "draw_on_main_board": True}

        def set_status(self, msg, healthy):
            pass

        def apply_detected_side(self, side):
            pass

    b_start = chess.Board()
    snap1 = BoardSnapshot(
        revision=1,
        game_id=7,
        fen=b_start.fen(),
        turn=b_start.turn,
        is_valid=True,
        last_move_uci=None,
        board_copy=b_start,
    )

    b_after = b_start.copy(stack=True)
    b_after.push_san("e4")
    snap2 = BoardSnapshot(
        revision=2,
        game_id=7,
        fen=b_after.fen(),
        turn=b_after.turn,
        is_valid=True,
        last_move_uci="e2e4",
        board_copy=b_after,
    )

    capture = MockCapture()
    tracker = MockTracker()
    engine = RecordingEngine()
    overlay = RecordingOverlay()
    panel = MockPanel()
    secondary = RecordingSecondaryBoard()
    coordinator = AppCoordinator(capture, tracker, engine, overlay, panel, secondary)

    # Guard against any redundant chess.Board(fen) instantiation inside on_board_snapshot
    def forbid_board_parse(*args, **kwargs):
        raise AssertionError("on_board_snapshot must not re-parse chess.Board(fen)!")

    monkeypatch.setattr(main_module.chess, "Board", forbid_board_parse)

    # 1. Resync snapshot (last_move_uci=None -> forwards "" to skip 40-move search)
    coordinator.on_board_snapshot(snap1)
    assert secondary.board_updates[-1] == (snap1.fen, "white", "")
    assert len(engine.calls) == 1
    assert engine.calls[-1]["revision"] == 1
    assert engine.calls[-1]["board"] is b_start
    assert engine.calls[-1]["game_id"] == 7

    # 2. Move snapshot (last_move_uci="e2e4")
    coordinator.on_board_snapshot(snap2)
    assert secondary.board_updates[-1] == (snap2.fen, "white", "e2e4")
    assert len(engine.calls) == 2
    assert engine.calls[-1]["revision"] == 2
    assert engine.calls[-1]["board"] is b_after
    assert engine.calls[-1]["game_id"] == 7

    # 3. Settings change with updated bbox forwards set_target_bbox to OverlayUI
    new_bbox = {"left": 250, "top": 120, "width": 500, "height": 500}
    coordinator.on_settings_changed({
        "active_preset": "standard",
        "bbox": new_bbox,
        "board_orientation": "white",
        "selected_side": "white",
        "lock_orientation": False,
        "threads": 1,
        "multipv": 3,
        "engine_time_ms": 1,
    })
    assert overlay.target_bboxes == [new_bbox]


def test_new_game_black_at_bottom_clears_panel_lock_and_waits_for_white_first_move(monkeypatch):
    import ui.control_panel as control_panel_module
    from ui.control_panel import ControlPanelUI

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))

    config = {
        "bbox": {"left": 0, "top": 0, "width": 640, "height": 640},
        "board_orientation": "white",
        "selected_side": "white",
        "lock_orientation": True,  # Stale lock persisted from previous session/flip
        "suggest_for": "mine",
        "draw_on_main_board": True,
        "recognition_threshold": 0.62,
        "recognition_margin": 0.01,
        "pixel_diff_threshold": 35,
        "square_change_threshold": 0.08,
        "threads": 1,
        "multipv": 3,
        "engine_time_ms": 1,
    }
    capture = BoardCapture(config["bbox"], "white")
    tracker = BoardTrackingWorker(capture, queue.Queue(maxsize=1), config)

    class RecordingEngine:
        def __init__(self):
            self.calls = []

        def submit(self, revision, fen, board=None, game_id=0):
            self.calls.append({
                "revision": revision,
                "fen": fen,
                "board": board,
                "game_id": game_id,
            })

        def update_settings(self, threads, multipv, time_ms):
            pass

    class DummyOverlay:
        def set_target_bbox(self, bbox):
            pass

        def update_moves(self, moves):
            pass

        def clear_moves(self):
            pass

    engine = RecordingEngine()
    overlay = DummyOverlay()
    panel = ControlPanelUI(config)
    coordinator = AppCoordinator(capture, tracker, engine, overlay, panel, secondary_board=None)

    tracker.orientation_detected.connect(coordinator.on_orientation_detected)
    tracker.status_changed.connect(panel.set_status)
    tracker.snapshot_updated.connect(coordinator.on_board_snapshot)
    tracker.clear_overlay.connect(overlay.clear_moves)

    # 1. Board flips / new game starts (> 4 squares changed) with Black pieces at bottom
    tracker._schedule_auto_resync(16)
    img0 = np.zeros((640, 640, 3), dtype=np.uint8)
    tracker.recognizer.recognize_board_auto = lambda img, side="white": RecognitionResult(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR", 0.99, (), None, "black"
    )
    tracker._perform_resync(FramePacket(1, 1000, img0))
    app.processEvents()

    assert coordinator.orientation == "black"
    assert capture.orientation == "black"
    assert panel.orientation.currentData() == "black"
    assert panel.config["board_orientation"] == "black"
    assert panel.config["lock_orientation"] is False
    assert "Đang đợi đối thủ đi..." in panel.status_label.text()
    assert len(engine.calls) == 0

    # 2. White plays 1. e4 -> turn becomes Black, so Stockfish is immediately invoked
    img1 = np.ones((640, 640, 3), dtype=np.uint8) * 60
    capture.changed_squares = lambda ref, cur, pt, st, ref_cache=None: ["e2", "e4"]
    tracker._track_frame(FramePacket(2, 2000, img1))
    app.processEvents()

    assert len(engine.calls) == 1
    assert engine.calls[-1]["board"].turn == chess.BLACK
    assert "Đến lượt bạn" in panel.status_label.text()
    panel.close()


def test_resync_while_temporarily_locked_auto_unlocks_starting_board_and_preserves_endgame_lock(monkeypatch):
    import ui.control_panel as control_panel_module
    from ui.control_panel import ControlPanelUI

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))

    config = {
        "bbox": {"left": 0, "top": 0, "width": 640, "height": 640},
        "board_orientation": "white",
        "selected_side": "white",
        "lock_orientation": True,  # Temporarily locked to "white"
        "suggest_for": "mine",
        "draw_on_main_board": True,
        "recognition_threshold": 0.62,
        "recognition_margin": 0.01,
        "pixel_diff_threshold": 35,
        "square_change_threshold": 0.08,
        "threads": 1,
        "multipv": 3,
        "engine_time_ms": 1,
    }
    capture = BoardCapture(config["bbox"], "white")
    tracker = BoardTrackingWorker(capture, queue.Queue(maxsize=1), config)

    class RecordingEngine:
        def __init__(self):
            self.calls = []

        def submit(self, revision, fen, board=None, game_id=0):
            self.calls.append((revision, fen, board, game_id))

        def update_settings(self, threads, multipv, time_ms):
            pass

    class DummyOverlay:
        def set_target_bbox(self, bbox):
            pass

        def update_moves(self, moves):
            pass

        def clear_moves(self):
            pass

    engine = RecordingEngine()
    overlay = DummyOverlay()
    panel = ControlPanelUI(config)
    coordinator = AppCoordinator(capture, tracker, engine, overlay, panel, secondary_board=None)

    tracker.orientation_detected.connect(coordinator.on_orientation_detected)
    tracker.status_changed.connect(panel.set_status)
    tracker.snapshot_updated.connect(coordinator.on_board_snapshot)
    panel.settings_changed.connect(coordinator.on_settings_changed)
    panel.resync_requested.connect(tracker.request_resync)
    panel.flip_orientation_requested.connect(coordinator.on_flip_orientation)

    # Forced "white" would misread a Black-at-bottom starting board upside down!
    tracker.recognizer.recognize_board = lambda img, orient: RecognitionResult(
        "RNBKQBNR/PPPPPPPP/8/8/8/8/pppppppp/rnbkqbnr" if orient == "white"
        else "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR",
        0.98,
        (),
        None,
        orient,
    )
    tracker.recognizer.recognize_board_auto = lambda img, side="white": RecognitionResult(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR", 0.99, (), None, "black"
    )

    # 1. User clicks RESYNC while temporarily locked to "white" -> auto-unlocks via reconcile_from_starting_board
    panel.trigger_resync()
    tracker._perform_resync(FramePacket(1, 1000, np.zeros((640, 640, 3), dtype=np.uint8)))
    app.processEvents()

    assert tracker.config["lock_orientation"] is False
    assert panel.config["lock_orientation"] is False
    assert coordinator.orientation == "black"
    assert panel.orientation.currentData() == "black"
    assert tracker.state.board.fen() == chess.STARTING_FEN
    assert "Đang đợi đối thủ đi..." in panel.status_label.text()
    assert len(engine.calls) == 0

    # 2. Intentional manual lock ([9] flip -> "white") on a 3-piece endgame puzzle is NOT overwritten
    tracker.recognizer.recognize_board = lambda img, orient: RecognitionResult(
        "8/8/4k3/8/8/4K3/4P3/8", 0.97, (), None, orient
    )
    tracker.recognizer.recognize_board_auto = lambda img, side="white": RecognitionResult(
        "8/4p3/3k4/8/8/3K4/8/8", 0.95, (), None, "black"
    )
    panel.trigger_flip_orientation()  # Flips black -> white and sets lock_orientation = True
    app.processEvents()
    assert panel.config["lock_orientation"] is True
    assert coordinator.orientation == "white"

    tracker._perform_resync(FramePacket(2, 2000, np.zeros((640, 640, 3), dtype=np.uint8)))
    app.processEvents()

    assert tracker.config["lock_orientation"] is True
    assert panel.config["lock_orientation"] is True
    assert coordinator.orientation == "white"
    assert panel.orientation.currentData() == "white"
    panel.close()
