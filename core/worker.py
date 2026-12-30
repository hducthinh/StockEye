from __future__ import annotations

import inspect
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import chess
from PyQt5.QtCore import QThread, pyqtSignal

from core.capture import BoardCapture, ReferenceFrameCache, TemplateRecognizer
from core.engine_logic import ChessEngine
from core.tracker import (
    BoardSnapshot,
    BoardState,
    LegalMoveResolver,
    reconcile_from_starting_board,
    square_crop,
)


@dataclass(frozen=True)
class FramePacket:
    frame_id: int
    captured_at_ns: int
    image: object


@dataclass(frozen=True)
class AnalysisRequest:
    revision: int
    fen: str
    board: chess.Board | None = None
    game_id: int = 0


def put_latest(target: queue.Queue, item) -> None:
    try:
        target.put_nowait(item)
    except queue.Full:
        try:
            target.get_nowait()
        except queue.Empty:
            pass
        target.put_nowait(item)


class CaptureWorker(QThread):
    ACTIVE_WINDOW_SEC = 2.5
    IDLE_FPS_CAP = 20

    capture_error = pyqtSignal(str)
    capture_latency = pyqtSignal(float)

    def __init__(self, capture: BoardCapture, output_queue: queue.Queue, fps: int = 60):
        super().__init__()
        self.capture = capture
        self.output_queue = output_queue
        self.fps = max(10, int(fps))
        self.idle_fps = min(self.fps, self.IDLE_FPS_CAP)
        self.active_window_sec = self.ACTIVE_WINDOW_SEC
        self.running = True
        self.paused = False
        self._active_event = threading.Event()
        self._active_event.set()
        self._last_activity_ts = time.perf_counter()
        self.latest_packet: FramePacket | None = None

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        if self.paused:
            self._active_event.clear()
        else:
            self.notify_activity()
            self._active_event.set()

    def notify_activity(self) -> None:
        self._last_activity_ts = time.perf_counter()

    def current_target_fps(self) -> int:
        if (time.perf_counter() - self._last_activity_ts) <= self.active_window_sec:
            return self.fps
        return min(self.fps, self.IDLE_FPS_CAP)

    def run(self) -> None:
        frame_id = 0
        try:
            self.capture.open()
            while self.running:
                if not self._active_event.wait(0.1):
                    continue
                if not self.running:
                    break
                target_fps = self.current_target_fps()
                interval = 1.0 / target_fps
                started = time.perf_counter()
                image = self.capture.get_board_image()
                captured_at = time.perf_counter_ns()
                packet = FramePacket(frame_id, captured_at, image)
                self.latest_packet = packet
                put_latest(self.output_queue, packet)
                frame_id += 1
                elapsed = time.perf_counter() - started
                if self.receivers(self.capture_latency) > 0:
                    self.capture_latency.emit(elapsed * 1000.0)
                if elapsed < interval:
                    self.msleep(max(1, round((interval - elapsed) * 1000)))
        except Exception as exc:
            self.capture_error.emit(str(exc))
        finally:
            self.capture.close()

    def stop(self) -> None:
        self.running = False
        self._active_event.set()


class BoardTrackingWorker(QThread):
    board_updated = pyqtSignal(int, str)
    snapshot_updated = pyqtSignal(object)
    orientation_detected = pyqtSignal(str)
    status_changed = pyqtSignal(str, bool)
    tracking_latency = pyqtSignal(float)
    clear_overlay = pyqtSignal()

    def __init__(
        self,
        capture: BoardCapture,
        input_queue: queue.Queue,
        config: dict,
        capture_worker: CaptureWorker | None = None,
        on_activity: Callable[[], None] | None = None,
    ):
        super().__init__()
        self.capture = capture
        self.input_queue = input_queue
        self.config = dict(config)
        self.capture_worker = capture_worker
        self.on_activity = on_activity
        self.recognizer = TemplateRecognizer(
            threshold=float(config["recognition_threshold"]),
            ambiguity_margin=float(config["recognition_margin"]),
            preset=config.get("active_preset", "standard"),
        )
        self.state = BoardState(config["selected_side"])
        self.resolver = LegalMoveResolver()
        self.running = True
        self.paused = False
        self._resync_requested = threading.Event()
        self._resync_requested.set()
        self._state_lock = threading.RLock()
        self._reference_image = None
        self._reference_cache: ReferenceFrameCache | None = None
        self._last_auto_poll = 0.0
        self._auto_poll_interval = 0.5

    @property
    def revision(self) -> int:
        with self._state_lock:
            return self.state.revision

    def _notify_activity(self) -> None:
        if self.capture_worker is not None:
            self.capture_worker.notify_activity()
        if self.on_activity is not None:
            self.on_activity()

    def _get_capture_orientation(self) -> str:
        if hasattr(self.capture, "geometry_snapshot"):
            return self.capture.geometry_snapshot().orientation or "white"
        return getattr(self.capture, "orientation", None) or "white"

    def _set_capture_orientation(self, orientation: str) -> None:
        if hasattr(self.capture, "set_orientation"):
            self.capture.set_orientation(orientation)
        else:
            self.capture.orientation = orientation

    def _clear_reference(self) -> None:
        self._reference_image = None
        self._reference_cache = None

    def _update_reference(self, image) -> None:
        ref = image.copy()
        self._reference_image = ref
        if hasattr(self.capture, "build_reference_cache"):
            self._reference_cache = self.capture.build_reference_cache(ref)
        else:
            self._reference_cache = None

    def request_resync(self) -> None:
        self._resync_requested.set()
        self._notify_activity()
        self.status_changed.emit("Đang chờ frame để đồng bộ...", False)

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        if paused:
            self.clear_overlay.emit()
            self.status_changed.emit("Đã tạm dừng", False)
        else:
            self._resync_requested.set()
            self._notify_activity()
            self.status_changed.emit("Tiếp tục — đang đồng bộ lại", False)

    def update_preset(self, preset: str) -> None:
        with self._state_lock:
            self.recognizer.set_preset(preset)
            self._clear_reference()
            self._resync_requested.set()
        self._notify_activity()

    def update_settings(self, config: dict) -> None:
        with self._state_lock:
            self.config.update(config)

    def update_side_and_orientation(self, selected_side: str, orientation: str, lock: bool | None = None) -> None:
        with self._state_lock:
            self.state.selected_side = selected_side
            self._set_capture_orientation(orientation)
            if lock is not None:
                self.config["lock_orientation"] = lock
            self._clear_reference()
            self._resync_requested.set()
        self._notify_activity()

    def flip_orientation(self) -> str:
        """Đảo hướng bàn cờ hiện tại (Trắng ⮂ Đen) và khóa hướng để không bị tự đổi."""
        with self._state_lock:
            current = self._get_capture_orientation()
            new_side = "black" if current == "white" else "white"
            self._set_capture_orientation(new_side)
            self.state.selected_side = new_side
            self.config["board_orientation"] = new_side
            self.config["selected_side"] = new_side
            self.config["lock_orientation"] = True
            self._clear_reference()
            self._resync_requested.set()
        self._notify_activity()
        return new_side

    def stop(self) -> None:
        self.running = False

    def run(self) -> None:
        while self.running:
            try:
                packet: FramePacket = self.input_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if self.paused:
                continue
            started = time.perf_counter()
            if self._resync_requested.is_set():
                self._perform_resync(packet)
            elif self.state.synced and self._reference_image is not None:
                self._track_frame(packet)
            else:
                now = time.perf_counter()
                if now - self._last_auto_poll >= self._auto_poll_interval:
                    self._last_auto_poll = now
                    self._perform_resync(packet, is_auto_poll=True)
            if self.receivers(self.tracking_latency) > 0:
                self.tracking_latency.emit((time.perf_counter() - started) * 1000.0)

    def _run_recognize_board_auto(self, image, current_orientation: str):
        try:
            return self.recognizer.recognize_board_auto(image, current_orientation)
        except TypeError:
            return self.recognizer.recognize_board_auto(image)

    def _perform_resync(self, packet: FramePacket, is_auto_poll: bool = False) -> None:
        self._resync_requested.clear()
        if not is_auto_poll:
            self._notify_activity()
            self.status_changed.emit("Đang nhận diện 64 ô...", False)
        snapshot: BoardSnapshot | None = None
        locked = False
        try:
            with self._state_lock:
                perm_locked = bool(self.config.get("permanent_lock_orientation", False))
                locked = perm_locked or bool(self.config.get("lock_orientation", False))
                current_orientation = self._get_capture_orientation()
                forced_orientation = current_orientation if locked else None

            recognition = None
            if locked and forced_orientation in {"white", "black"}:
                if not perm_locked and hasattr(self.recognizer, "recognize_board_auto"):
                    auto_rec = self._run_recognize_board_auto(packet.image, current_orientation)
                    if (
                        auto_rec is not None
                        and auto_rec.board_fen
                        and auto_rec.orientation in {"white", "black"}
                        and auto_rec.orientation != forced_orientation
                        and reconcile_from_starting_board(auto_rec.board_fen, max_depth=4) is not None
                    ):
                        with self._state_lock:
                            locked = False
                            self.config["lock_orientation"] = False
                        recognition = auto_rec
                if recognition is None:
                    recognition = self.recognizer.recognize_board(packet.image, forced_orientation)
            else:
                recognition = self._run_recognize_board_auto(packet.image, current_orientation)

            with self._state_lock:
                if not locked and recognition.orientation in {"white", "black"}:
                    self._set_capture_orientation(recognition.orientation)
                    self.state.selected_side = recognition.orientation
                ok, message = self.state.resync(recognition)
                if ok:
                    self._update_reference(packet.image)
                    snapshot = self.state.snapshot(last_move_uci=None)
                    revision = snapshot.revision
                    fen = snapshot.fen
                else:
                    self.state.synced = False
                    revision = None
                    fen = None
        except Exception as exc:
            ok = False
            message = f"Lỗi nhận diện: {exc}"
            revision = None
            fen = None
            recognition = None

        if ok and snapshot is not None:
            if is_auto_poll:
                self._notify_activity()
            if not locked and recognition and recognition.orientation in {"white", "black"}:
                self.orientation_detected.emit(recognition.orientation)
            self.status_changed.emit(message, True)
            self.snapshot_updated.emit(snapshot)
            self.board_updated.emit(revision, fen)
        else:
            if not locked and recognition and recognition.orientation in {"white", "black"}:
                self.orientation_detected.emit(recognition.orientation)
            self.clear_overlay.emit()
            if is_auto_poll:
                self.status_changed.emit("Đang chờ ván mới...", False)
            else:
                self.status_changed.emit("Resync thất bại: " + message, False)

    def _track_frame(self, packet: FramePacket) -> None:
        try:
            changed = self.capture.changed_squares(
                self._reference_image,
                packet.image,
                int(self.config["pixel_diff_threshold"]),
                float(self.config["square_change_threshold"]),
                ref_cache=self._reference_cache,
            )
            if not changed:
                return
            self._notify_activity()
            if len(changed) == 1:
                return
            if len(changed) > 4:
                self._schedule_auto_resync(len(changed))
                return

            destination = None
            with self._state_lock:
                board = self.state.board.copy(stack=False)
            promotion_targets = {
                move.to_square for move in board.legal_moves
                if move.promotion and {
                    chess.square_name(move.from_square), chess.square_name(move.to_square)
                }.issubset(set(changed))
            }
            if len(promotion_targets) == 1:
                target_name = chess.square_name(next(iter(promotion_targets)))
                destination = square_crop(
                    packet.image, target_name, self._get_capture_orientation()
                )

            resolution = self.resolver.resolve(board, changed, destination, self.recognizer)
            if resolution.move is None:
                self._mark_desynced(resolution.reason or "Không xác định được nước đi")
                return
            move_uci = resolution.move.uci()
            with self._state_lock:
                self.state.push(resolution.move)
                snapshot = self.state.snapshot(last_move_uci=move_uci)
                revision = snapshot.revision
                fen = snapshot.fen
                self._update_reference(packet.image)
            self.status_changed.emit(f"Đã nhận nước {move_uci}", True)
            self.snapshot_updated.emit(snapshot)
            self.board_updated.emit(revision, fen)
        except Exception as exc:
            self._mark_desynced(f"Lỗi tracking: {exc}")

    def _mark_desynced(self, reason: str) -> None:
        with self._state_lock:
            self.state.synced = False
        self.clear_overlay.emit()
        self.status_changed.emit(reason + " — đang tự động đồng bộ lại...", False)

    def _schedule_auto_resync(self, changed_count: int) -> None:
        with self._state_lock:
            self.state.synced = False
            # Tự động mở khóa khi phát hiện màn Puzzle / ván mới (> 4 ô thay đổi)
            if changed_count >= 5 and not self.config.get("permanent_lock_orientation", False):
                self.config["lock_orientation"] = False
        self.clear_overlay.emit()
        self.status_changed.emit(
            f"Phát hiện {changed_count} ô thay đổi (Màn mới) — tự động Resync...", False
        )
        # Resync ở frame kế tiếp để không dùng lại frame đã kích hoạt thay đổi.
        self._resync_requested.set()
        self._notify_activity()


class EngineWorker(QThread):
    analysis_ready = pyqtSignal(int, list)
    engine_error = pyqtSignal(str)
    engine_latency = pyqtSignal(float)

    def __init__(self, config: dict, engine_factory=ChessEngine):
        super().__init__()
        self.engine_factory = engine_factory
        self.requests: queue.Queue = queue.Queue(maxsize=1)
        self.running = True
        self._lock = threading.Lock()
        self._latest_revision = -1
        self._threads = max(1, int(config.get("threads", 1)))
        self._multipv = max(1, min(4, int(config.get("multipv", 3))))
        self._time_ms = max(1, min(5000, int(config.get("engine_time_ms", 1000))))

    @staticmethod
    def _supports_extended_analyse(engine_obj) -> bool:
        try:
            params = inspect.signature(engine_obj.analyse).parameters
        except (TypeError, ValueError):
            return False
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return True
        return "board" in params and "game_id" in params

    def submit(
        self,
        revision: int,
        fen: str,
        board: chess.Board | None = None,
        game_id: int = 0,
    ) -> None:
        with self._lock:
            self._latest_revision = max(self._latest_revision, revision)
        put_latest(
            self.requests,
            AnalysisRequest(revision=revision, fen=fen, board=board, game_id=game_id),
        )

    def update_settings(self, threads: int, multipv: int, time_ms: int) -> None:
        with self._lock:
            self._threads = max(1, int(threads))
            self._multipv = max(1, min(4, int(multipv)))
            self._time_ms = max(1, min(5000, int(time_ms)))

    def stop(self) -> None:
        self.running = False

    def run(self) -> None:
        engine = None
        configured_threads = None
        supports_extended_analyse = False
        try:
            while self.running:
                try:
                    request: AnalysisRequest = self.requests.get(timeout=0.1)
                except queue.Empty:
                    continue
                try:
                    with self._lock:
                        threads, multipv, time_ms = self._threads, self._multipv, self._time_ms
                    if engine is None:
                        engine = self.engine_factory(threads=threads)
                        configured_threads = threads
                        supports_extended_analyse = self._supports_extended_analyse(engine)
                    elif configured_threads != threads:
                        engine.configure(threads)
                        configured_threads = threads
                    started = time.perf_counter()
                    if supports_extended_analyse:
                        moves = engine.analyse(
                            request.fen,
                            multipv=multipv,
                            time_ms=time_ms,
                            board=request.board,
                            game_id=request.game_id,
                        )
                    else:
                        moves = engine.analyse(
                            request.fen,
                            multipv=multipv,
                            time_ms=time_ms,
                        )
                    elapsed = (time.perf_counter() - started) * 1000.0
                    if self.receivers(self.engine_latency) > 0:
                        self.engine_latency.emit(elapsed)
                    with self._lock:
                        is_current = request.revision == self._latest_revision
                    if is_current:
                        self.analysis_ready.emit(request.revision, moves)
                except Exception as exc:
                    if engine:
                        try:
                            engine.close()
                        except Exception:
                            pass
                        engine = None
                    self.engine_error.emit(str(exc))
                    time.sleep(0.3)
        finally:
            if engine:
                engine.close()
