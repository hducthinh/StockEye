from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import sys
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from PyQt5.QtCore import QThread, pyqtSignal


class MouseDriver(Protocol):
    """Abstraction over OS mouse input for hardware-independent testing."""

    def get_cursor_pos(self) -> tuple[int, int]: ...

    def move_to(self, x: int, y: int) -> None: ...

    def mouse_down(self) -> None: ...

    def mouse_up(self) -> None: ...

    def is_escape_pressed(self) -> bool: ...


_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000

_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_VK_ESCAPE = 0x1B

if sys.platform == "win32":
    _ULONG_PTR = getattr(wintypes, "ULONG_PTR", ctypes.c_size_t)

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("union", _INPUT_UNION),
        ]


def _normalize_virtual_desktop(
    x: int, y: int, vx: int, vy: int, vw: int, vh: int
) -> tuple[int, int]:
    """Map physical desktop coordinates into Win32 [0, 65535] virtual desktop space."""
    span_x = max(1, vw - 1)
    span_y = max(1, vh - 1)
    nx = round(((x - vx) * 65535) / span_x)
    ny = round(((y - vy) * 65535) / span_y)
    return (max(0, min(65535, nx)), max(0, min(65535, ny)))


class Win32MouseDriver:
    """Native Windows SendInput mouse driver."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Win32MouseDriver is only supported on Windows")
        self._user32 = ctypes.windll.user32

    def get_cursor_pos(self) -> tuple[int, int]:
        pt = wintypes.POINT()
        if self._user32.GetCursorPos(ctypes.byref(pt)):
            return (int(pt.x), int(pt.y))
        return (0, 0)

    def _send_mouse(self, dx: int, dy: int, flags: int) -> None:
        inp = _INPUT(
            type=_INPUT_MOUSE,
            union=_INPUT_UNION(
                mi=_MOUSEINPUT(
                    dx=dx,
                    dy=dy,
                    mouseData=0,
                    dwFlags=flags,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def move_to(self, x: int, y: int) -> None:
        vx = int(self._user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
        vy = int(self._user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
        vw = int(self._user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN))
        vh = int(self._user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN))
        if vw <= 0 or vh <= 0:
            self._user32.SetCursorPos(int(x), int(y))
            return
        nx, ny = _normalize_virtual_desktop(int(x), int(y), vx, vy, vw, vh)
        self._send_mouse(
            nx,
            ny,
            _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
        )

    def mouse_down(self) -> None:
        self._send_mouse(0, 0, _MOUSEEVENTF_LEFTDOWN)

    def mouse_up(self) -> None:
        self._send_mouse(0, 0, _MOUSEEVENTF_LEFTUP)

    def is_escape_pressed(self) -> bool:
        return bool(self._user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8000)


@dataclass(frozen=True)
class MoveWaypoints:
    revision: int
    move_uci: str
    from_center: tuple[float, float]
    to_center: tuple[float, float]
    is_queen_promotion: bool = False


def compute_move_waypoints(
    capture,
    move_uci: str,
    revision: int = 0,
) -> MoveWaypoints | None:
    """Compute source and target square center coordinates inside board bbox."""
    uci = str(move_uci or "").strip().lower()
    if len(uci) < 4:
        return None
    from_sq = uci[:2]
    to_sq = uci[2:4]
    if from_sq == to_sq:
        return None
    if not (
        "a" <= from_sq[0] <= "h"
        and "1" <= from_sq[1] <= "8"
        and "a" <= to_sq[0] <= "h"
        and "1" <= to_sq[1] <= "8"
    ):
        return None

    snap = capture.geometry_snapshot() if hasattr(capture, "geometry_snapshot") else None
    bbox = (
        {
            "left": snap.left,
            "top": snap.top,
            "width": snap.width,
            "height": snap.height,
        }
        if snap is not None
        else getattr(capture, "bbox", None)
    )
    if not bbox or bbox["width"] <= 0 or bbox["height"] <= 0:
        return None

    from_xy = capture.square_center(from_sq)
    to_xy = capture.square_center(to_sq)

    min_x = bbox["left"]
    max_x = bbox["left"] + bbox["width"]
    min_y = bbox["top"]
    max_y = bbox["top"] + bbox["height"]
    for px, py in (from_xy, to_xy):
        if not (min_x <= px <= max_x and min_y <= py <= max_y):
            return None

    is_queen_promo = len(uci) >= 5 and uci[4] == "q"
    return MoveWaypoints(
        revision=revision,
        move_uci=uci,
        from_center=(float(from_xy[0]), float(from_xy[1])),
        to_center=(float(to_xy[0]), float(to_xy[1])),
        is_queen_promotion=is_queen_promo,
    )


def interpolate_directional_path(
    start: tuple[float, float],
    end: tuple[float, float],
    steps: int | None = None,
    step_px: float = 12.0,
) -> list[tuple[int, int]]:
    """
    Generate smooth minimum-jerk waypoints strictly along the vector (start -> end).
    Always ends at the rounded `end` coordinate.
    """
    dx = float(end[0]) - float(start[0])
    dy = float(end[1]) - float(start[1])
    dist = math.hypot(dx, dy)
    end_pt = (round(end[0]), round(end[1]))
    if dist < 1.0:
        return [end_pt]

    if steps is None:
        steps = max(4, min(28, round(dist / max(4.0, step_px))))
    else:
        steps = max(2, int(steps))

    points: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        tau = i / steps
        # Minimum-jerk easing: zero velocity at start/end, smooth glide along direction
        progress = (10.0 * (tau ** 3)) - (15.0 * (tau ** 4)) + (6.0 * (tau ** 5))
        px = round(start[0] + dx * progress)
        py = round(start[1] + dy * progress)
        pt = (px, py)
        if not points or pt != points[-1]:
            points.append(pt)
    if not points or points[-1] != end_pt:
        points.append(end_pt)
    return points


class AutoMoveWorker(QThread):
    """
    Background worker that moves the mouse smoothly along the direction from
    each source square center to its target square center and performs Click-to-Move.
    """

    move_executed = pyqtSignal(int, str)
    emergency_stopped = pyqtSignal()
    move_error = pyqtSignal(str)

    def __init__(
        self,
        driver: MouseDriver | None = None,
        step_delay_sec: float = 0.004,
        click_hold_sec: float = 0.015,
        between_clicks_sec: float = 0.025,
        promo_delay_sec: float = 0.08,
    ):
        super().__init__()
        self._driver = driver
        self._step_delay_sec = max(0.0, float(step_delay_sec))
        self._click_hold_sec = max(0.0, float(click_hold_sec))
        self._between_clicks_sec = max(0.0, float(between_clicks_sec))
        self._promo_delay_sec = max(0.0, float(promo_delay_sec))

        self._running = True
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._cancel_event = threading.Event()
        self._pending: MoveWaypoints | None = None
        self._active_revision: int = -1

    def _ensure_driver(self) -> MouseDriver:
        if self._driver is None:
            self._driver = Win32MouseDriver()
        return self._driver

    def submit(self, revision: int, move_uci: str, capture) -> bool:
        waypoints = compute_move_waypoints(capture, move_uci, revision=revision)
        if waypoints is None:
            return False
        with self._lock:
            self._active_revision = revision
            self._pending = waypoints
            self._cancel_event.clear()
        self._wake_event.set()
        return True

    def cancel(self, min_revision: int | None = None) -> None:
        with self._lock:
            if min_revision is not None and self._active_revision >= min_revision:
                return
            self._pending = None
            self._cancel_event.set()

    def stop(self) -> None:
        self._running = False
        self.cancel()
        self._wake_event.set()

    def _aborted(self, driver: MouseDriver, revision: int) -> bool:
        if not self._running or self._cancel_event.is_set():
            return True
        with self._lock:
            if self._active_revision != revision:
                return True
        if driver.is_escape_pressed():
            self._cancel_event.set()
            self.emergency_stopped.emit()
            return True
        return False

    def _sleep_checked(self, driver: MouseDriver, revision: int, duration: float) -> bool:
        if duration <= 0.0:
            return not self._aborted(driver, revision)
        deadline = time.perf_counter() + duration
        while True:
            if self._aborted(driver, revision):
                return False
            remaining = deadline - time.perf_counter()
            if remaining <= 0.0:
                return True
            time.sleep(min(0.01, remaining))

    def _glide_to(
        self,
        driver: MouseDriver,
        revision: int,
        start: tuple[float, float],
        end: tuple[float, float],
    ) -> bool:
        path = interpolate_directional_path(start, end)
        for px, py in path:
            if self._aborted(driver, revision):
                return False
            driver.move_to(px, py)
            if not self._sleep_checked(driver, revision, self._step_delay_sec):
                return False
        return True

    def _click(self, driver: MouseDriver, revision: int) -> bool:
        if self._aborted(driver, revision):
            return False
        driver.mouse_down()
        if not self._sleep_checked(driver, revision, self._click_hold_sec):
            driver.mouse_up()
            return False
        driver.mouse_up()
        return True

    def execute_waypoints(self, waypoints: MoveWaypoints) -> bool:
        driver = self._ensure_driver()
        rev = waypoints.revision
        if self._aborted(driver, rev):
            return False

        cur_x, cur_y = driver.get_cursor_pos()
        if not self._glide_to(driver, rev, (float(cur_x), float(cur_y)), waypoints.from_center):
            return False
        if not self._click(driver, rev):
            return False
        if not self._sleep_checked(driver, rev, self._between_clicks_sec):
            return False
        if not self._glide_to(driver, rev, waypoints.from_center, waypoints.to_center):
            return False
        if not self._click(driver, rev):
            return False

        if waypoints.is_queen_promotion:
            if not self._sleep_checked(driver, rev, self._promo_delay_sec):
                return False
            if not self._click(driver, rev):
                return False

        self.move_executed.emit(rev, waypoints.move_uci)
        return True

    def run(self) -> None:
        while self._running:
            self._wake_event.wait(0.1)
            self._wake_event.clear()
            if not self._running:
                break
            with self._lock:
                waypoints = self._pending
                self._pending = None
            if waypoints is None:
                continue
            try:
                self.execute_waypoints(waypoints)
            except Exception as exc:
                self.move_error.emit(str(exc))
