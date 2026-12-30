from __future__ import annotations

import sys
import time
from PyQt5.QtCore import QThread, pyqtSignal

VK_KEY_1 = 0x31
VK_KEY_2 = 0x32
VK_KEY_3 = 0x33
VK_KEY_4 = 0x34
VK_KEY_5 = 0x35
VK_KEY_6 = 0x36
VK_KEY_7 = 0x37
VK_KEY_8 = 0x38
VK_KEY_9 = 0x39

VK_NUMPAD_1 = 0x61
VK_NUMPAD_2 = 0x62
VK_NUMPAD_3 = 0x63
VK_NUMPAD_4 = 0x64
VK_NUMPAD_5 = 0x65
VK_NUMPAD_6 = 0x66
VK_NUMPAD_7 = 0x67
VK_NUMPAD_8 = 0x68
VK_NUMPAD_9 = 0x69

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_LWIN = 0x5B
VK_RWIN = 0x5C

_MODIFIER_VKS = (VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)
_OTHER_CHECK_VKS = (
    0x01,  # LBUTTON
    0x02,  # RBUTTON
    *range(0x30, 0x3A),  # 0-9
    *range(0x41, 0x5B),  # A-Z
    *range(0x60, 0x6A),  # Numpad 0-9
)


class ShiftTapDetector:
    """Detects clean standalone Shift taps while ignoring Shift+key / Ctrl+Shift / Alt+Shift combos."""

    def __init__(self, max_hold_sec: float = 0.65, debounce_sec: float = 0.35) -> None:
        self.max_hold_sec = float(max_hold_sec)
        self.debounce_sec = float(debounce_sec)
        self._down = False
        self._pressed_at = 0.0
        self._dirty = False
        self._last_trigger = 0.0

    def update(self, shift_down: bool, other_key_down: bool, now: float) -> bool:
        if shift_down:
            if not self._down:
                self._down = True
                self._pressed_at = now
                self._dirty = bool(other_key_down)
            elif other_key_down:
                self._dirty = True
            return False

        if not self._down:
            return False

        held_for = now - self._pressed_at
        was_clean = (not self._dirty) and (not other_key_down) and (held_for <= self.max_hold_sec)
        self._down = False
        self._dirty = False
        if was_clean and (now - self._last_trigger) >= self.debounce_sec:
            self._last_trigger = now
            return True
        return False


class GlobalHotkeyListener(QThread):
    """
    Background worker that listens for global key presses on Windows.
    - Key 1: toggle_arrows_requested
    - Key 2 / Shift: auto_move_toggled
    - Key 3: resync_requested
    - Key 4: pause_toggled
    - Key 5: preset_requested("standard")
    - Key 6: preset_requested("puzzle")
    - Key 7: toggle_visibility_requested
    - Key 8: secondary_board_toggled
    - Key 9: flip_orientation_requested
    - ESC: emergency_stop_requested
    """

    toggle_arrows_requested = pyqtSignal()
    auto_move_toggled = pyqtSignal()
    resync_requested = pyqtSignal()
    pause_toggled = pyqtSignal()
    preset_requested = pyqtSignal(str)
    toggle_visibility_requested = pyqtSignal()
    secondary_board_toggled = pyqtSignal()
    flip_orientation_requested = pyqtSignal()
    emergency_stop_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        if sys.platform != "win32":
            return

        import ctypes
        user32 = ctypes.windll.user32

        prev_keys = {k: False for k in (1, 2, 3, 4, 5, 6, 7, 8, 9)}
        prev_esc = False
        last_trigger_times = {k: 0.0 for k in (1, 2, 3, 4, 5, 6, 7, 8, 9)}
        last_esc_time = 0.0
        debounce_sec = 0.35
        shift_detector = ShiftTapDetector(debounce_sec=debounce_sec)

        key_bindings = (
            (1, VK_KEY_1, VK_NUMPAD_1, self.toggle_arrows_requested, None),
            (2, VK_KEY_2, VK_NUMPAD_2, self.auto_move_toggled, None),
            (3, VK_KEY_3, VK_NUMPAD_3, self.resync_requested, None),
            (4, VK_KEY_4, VK_NUMPAD_4, self.pause_toggled, None),
            (5, VK_KEY_5, VK_NUMPAD_5, self.preset_requested, "standard"),
            (6, VK_KEY_6, VK_NUMPAD_6, self.preset_requested, "puzzle"),
            (7, VK_KEY_7, VK_NUMPAD_7, self.toggle_visibility_requested, None),
            (8, VK_KEY_8, VK_NUMPAD_8, self.secondary_board_toggled, None),
            (9, VK_KEY_9, VK_NUMPAD_9, self.flip_orientation_requested, None),
        )

        while self._running:
            try:
                now = time.monotonic()
                for key_id, vk_main, vk_num, sig, arg in key_bindings:
                    is_down = bool(
                        (user32.GetAsyncKeyState(vk_main) & 0x8000)
                        or (user32.GetAsyncKeyState(vk_num) & 0x8000)
                    )
                    if is_down and not prev_keys[key_id]:
                        if now - last_trigger_times[key_id] >= debounce_sec:
                            last_trigger_times[key_id] = now
                            if arg is None:
                                sig.emit()
                            else:
                                sig.emit(arg)
                    prev_keys[key_id] = is_down

                shift_down = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                other_down = any(
                    bool(user32.GetAsyncKeyState(vk) & 0x8000) for vk in _MODIFIER_VKS
                )
                if shift_down and not other_down:
                    other_down = any(
                        bool(user32.GetAsyncKeyState(vk) & 0x8000) for vk in _OTHER_CHECK_VKS
                    )
                if shift_detector.update(shift_down, other_down, now):
                    self.auto_move_toggled.emit()

                esc_down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
                if esc_down and not prev_esc and (now - last_esc_time) >= 0.2:
                    last_esc_time = now
                    self.emergency_stop_requested.emit()
                prev_esc = esc_down

            except Exception:
                pass

            time.sleep(0.04)
