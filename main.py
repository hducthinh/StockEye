import os
import queue
import signal
import sys


def enable_per_monitor_dpi() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass


enable_per_monitor_dpi()

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

import chess
from PyQt5.QtCore import QObject, Qt, pyqtSlot
from PyQt5.QtWidgets import QApplication, QMessageBox

from core.capture import BoardCapture
from core.config import load_config, save_config
from core.hotkey import GlobalHotkeyListener
from core.process_guard import init_process_guard
from core.worker import BoardTrackingWorker, CaptureWorker, EngineWorker
from ui.control_panel import ControlPanelUI
from ui.overlay import OverlayUI
from ui.secondary_board import SecondaryBoardUI


class AppCoordinator(QObject):
    def __init__(self, capture, tracker, engine, overlay, panel, secondary_board=None):
        super().__init__()
        self.capture = capture
        self.tracker = tracker
        self.engine = engine
        self.overlay = overlay
        self.panel = panel
        self.secondary_board = secondary_board
        self.current_revision = -1
        self.current_fen = None
        self.orientation = capture.orientation
        self.selected_side = tracker.state.selected_side
        self.active_preset = tracker.config.get("active_preset", "standard")
        self.current_drawing = []

    @pyqtSlot(int, str)
    def on_board_updated(self, revision: int, fen: str) -> None:
        self.current_revision = revision
        self.current_fen = fen
        self.current_drawing = []
        self.overlay.clear_moves()
        if self.secondary_board:
            self.secondary_board.update_board(fen, self.orientation)
            self.secondary_board.clear_moves()

        try:
            board = chess.Board(fen)
        except Exception:
            return

        if not board.is_valid():
            return

        suggest_for = self.panel.config.get("suggest_for", "mine")
        is_my_turn = (
            suggest_for == "both"
            or (suggest_for == "mine" and board.turn == (chess.WHITE if self.orientation == "white" else chess.BLACK))
            or (suggest_for == "white" and board.turn == chess.WHITE)
            or (suggest_for == "black" and board.turn == chess.BLACK)
        )

        if not is_my_turn:
            self.panel.set_status("Đang đợi đối thủ đi...", True)
            if self.secondary_board:
                self.secondary_board.set_status("Đang đợi đối thủ đi...", board.turn)
            return

        self.panel.set_status("Đến lượt bạn — đang tính gợi ý...", True)
        if self.secondary_board:
            self.secondary_board.set_status("Đến lượt bạn — đang tính gợi ý...", board.turn)
        self.engine.submit(revision, fen)

    @pyqtSlot(int, list)
    def on_analysis_ready(self, revision: int, moves: list) -> None:
        if revision != self.current_revision:
            return
        drawing = []
        for item in moves:
            move = item.get("move", "")
            if len(move) < 4:
                continue
            drawing.append((
                self.capture.square_center(move[:2]),
                self.capture.square_center(move[2:4]),
                item.get("score", ""),
            ))
        self.current_drawing = drawing
        if self.panel.config.get("draw_on_main_board", True):
            self.overlay.update_moves(drawing)
        else:
            self.overlay.clear_moves()

        if self.secondary_board:
            self.secondary_board.update_analysis(revision, moves)

    @pyqtSlot(dict)
    def on_settings_changed(self, config: dict) -> None:
        new_preset = config.get("active_preset", "standard")
        preset_changed = new_preset != self.active_preset
        if preset_changed:
            self.active_preset = new_preset
            self.tracker.update_preset(new_preset)

        new_bbox = config.get("bbox")
        bbox_changed = new_bbox is not None and new_bbox != self.capture.bbox
        geometry_changed = (
            config["board_orientation"] != self.orientation
            or config["selected_side"] != self.selected_side
            or bbox_changed
            or preset_changed
        )
        if bbox_changed:
            self.capture.set_geometry(new_bbox, config["board_orientation"])
        if geometry_changed:
            self.orientation = config["board_orientation"]
            self.selected_side = config["selected_side"]
            self.tracker.update_side_and_orientation(
                self.selected_side, self.orientation, lock=config.get("lock_orientation", False)
            )
            if self.secondary_board:
                self.secondary_board.set_orientation(self.orientation)
        self.engine.update_settings(
            config["threads"], config["multipv"], config["engine_time_ms"]
        )
        if geometry_changed:
            self.overlay.clear_moves()
            if self.secondary_board:
                self.secondary_board.clear_moves()
        elif self.current_fen and self.current_revision != -1:
            self.on_board_updated(self.current_revision, self.current_fen)

    @pyqtSlot(str)
    def on_orientation_detected(self, side: str) -> None:
        if self.panel.config.get("lock_orientation", False):
            return
        self.orientation = side
        self.selected_side = side
        self.panel.apply_detected_side(side)
        if self.secondary_board:
            self.secondary_board.set_orientation(side)

    @pyqtSlot(str)
    def on_flip_orientation(self, new_side: str) -> None:
        self.orientation = new_side
        self.selected_side = new_side
        self.capture.set_geometry(self.capture.bbox, new_side)
        self.tracker.update_side_and_orientation(new_side, new_side, lock=True)
        self.current_drawing = []
        if self.secondary_board:
            self.secondary_board.set_orientation(new_side)
            self.secondary_board.clear_moves()
        self.overlay.clear_moves()


    @pyqtSlot(bool)
    def on_toggle_arrows(self, enabled: bool) -> None:
        if enabled:
            if self.current_drawing:
                self.overlay.update_moves(self.current_drawing)
        else:
            self.overlay.clear_moves()


def main() -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    init_process_guard()
    config = save_config(load_config())
    app = QApplication(sys.argv)
    app.setApplicationName("StockEye")

    if not config.get("bbox"):
        QMessageBox.critical(
            None, "StockEye",
            "Chưa có vùng bàn cờ. Hãy chạy auto_setup.py trước.",
        )
        return 1

    capture = BoardCapture(config["bbox"], config["board_orientation"])
    frame_queue = queue.Queue(maxsize=1)
    capture_worker = CaptureWorker(capture, frame_queue, config["capture_fps"])
    tracker = BoardTrackingWorker(capture, frame_queue, config)
    engine = EngineWorker(config)

    overlay = OverlayUI()
    overlay.show()
    if not overlay.enable_capture_exclusion():
        QMessageBox.critical(
            None, "StockEye",
            "Windows không cho phép loại overlay khỏi ảnh chụp. Tracking đã dừng để tránh tự nhận diện mũi tên.",
        )
        overlay.close()
        return 2

    panel = ControlPanelUI(config)
    panel.show()
    secondary_board = SecondaryBoardUI(config, control_panel=panel)
    secondary_board.align_below(panel)
    if config.get("secondary_board", {}).get("enabled", False):
        secondary_board.show()
        panel.set_secondary_board_active(True)

    def on_secondary_board_visibility_changed(visible: bool) -> None:
        panel.set_secondary_board_active(visible)
        if "secondary_board" not in config:
            config["secondary_board"] = {}
        config["secondary_board"]["enabled"] = visible
        save_config(config)

    def on_secondary_board_always_on_top_changed(checked: bool) -> None:
        if "secondary_board" not in config:
            config["secondary_board"] = {}
        config["secondary_board"]["always_on_top"] = checked
        save_config(config)

    secondary_board.visibility_changed.connect(on_secondary_board_visibility_changed)
    secondary_board.always_on_top_changed.connect(on_secondary_board_always_on_top_changed)

    coordinator = AppCoordinator(capture, tracker, engine, overlay, panel, secondary_board)

    tracker.board_updated.connect(coordinator.on_board_updated, Qt.QueuedConnection)
    tracker.orientation_detected.connect(coordinator.on_orientation_detected, Qt.QueuedConnection)
    tracker.status_changed.connect(panel.set_status, Qt.QueuedConnection)
    tracker.status_changed.connect(secondary_board.on_tracker_status, Qt.QueuedConnection)
    tracker.clear_overlay.connect(overlay.clear_moves, Qt.QueuedConnection)
    tracker.clear_overlay.connect(secondary_board.clear_moves, Qt.QueuedConnection)
    engine.analysis_ready.connect(coordinator.on_analysis_ready, Qt.QueuedConnection)
    engine.engine_error.connect(lambda message: panel.set_status("Lỗi Stockfish: " + message, False))
    engine.engine_error.connect(overlay.clear_moves)
    engine.engine_error.connect(secondary_board.clear_moves)
    capture_worker.capture_error.connect(lambda message: panel.set_status("Lỗi capture: " + message, False))
    capture_worker.capture_error.connect(overlay.clear_moves)
    capture_worker.capture_error.connect(secondary_board.clear_moves)

    panel.resync_requested.connect(tracker.request_resync)
    panel.pause_changed.connect(tracker.set_paused)
    panel.settings_changed.connect(coordinator.on_settings_changed)
    panel.flip_orientation_requested.connect(coordinator.on_flip_orientation)
    panel.secondary_board_requested.connect(secondary_board.toggle_visibility)
    panel.exit_requested.connect(app.quit)
    panel.toggle_arrows_requested.connect(coordinator.on_toggle_arrows)
    secondary_board.flip_orientation_requested.connect(panel.trigger_flip_orientation)
    secondary_board.toggle_arrows_requested.connect(panel.trigger_toggle_arrows)

    secondary_board_was_visible = False

    def toggle_all_visibility() -> None:
        nonlocal secondary_board_was_visible
        is_any_visible = panel.isVisible() or secondary_board.isVisible()
        if is_any_visible:
            secondary_board_was_visible = secondary_board.isVisible()
            panel.hide()
            panel._set_console_visible(False)
            if secondary_board.isVisible():
                secondary_board.hide()
        else:
            panel.show()
            panel.raise_()
            panel.activateWindow()
            panel._set_console_visible(True)
            if secondary_board_was_visible:
                secondary_board.show()
                secondary_board.raise_()
                secondary_board.activateWindow()

    panel.toggle_visibility_requested.connect(toggle_all_visibility)
    secondary_board.toggle_visibility_requested.connect(toggle_all_visibility)
    hotkey_worker = GlobalHotkeyListener()
    hotkey_worker.toggle_arrows_requested.connect(panel.trigger_toggle_arrows, Qt.QueuedConnection)
    hotkey_worker.preset_requested.connect(panel.switch_preset, Qt.QueuedConnection)
    hotkey_worker.resync_requested.connect(panel.trigger_resync, Qt.QueuedConnection)
    hotkey_worker.pause_toggled.connect(panel.toggle_pause, Qt.QueuedConnection)
    hotkey_worker.toggle_visibility_requested.connect(toggle_all_visibility, Qt.QueuedConnection)
    hotkey_worker.secondary_board_toggled.connect(secondary_board.toggle_visibility, Qt.QueuedConnection)
    hotkey_worker.flip_orientation_requested.connect(panel.trigger_flip_orientation, Qt.QueuedConnection)

    engine.start()
    tracker.start()
    capture_worker.start()
    hotkey_worker.start()
    exit_code = app.exec_()

    hotkey_worker.stop()
    capture_worker.stop()
    tracker.stop()
    engine.stop()
    hotkey_worker.wait(1000)
    capture_worker.wait(1500)
    tracker.wait(1500)
    engine.wait(3000)
    overlay.close()
    secondary_board.close_permanently()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
