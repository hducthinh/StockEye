from core.hotkey import GlobalHotkeyListener, ShiftTapDetector


def test_global_hotkey_listener_initialization_and_stop():
    listener = GlobalHotkeyListener()
    assert listener._running is True
    # Verify hotkey signals are present
    assert hasattr(listener, "toggle_arrows_requested")
    assert hasattr(listener, "resync_requested")
    assert hasattr(listener, "pause_toggled")
    assert hasattr(listener, "preset_requested")
    assert hasattr(listener, "toggle_visibility_requested")
    assert hasattr(listener, "auto_move_toggled")
    assert hasattr(listener, "emergency_stop_requested")

    recorded = []
    listener.toggle_arrows_requested.connect(lambda: recorded.append("toggle_arrows"))
    listener.auto_move_toggled.connect(lambda: recorded.append("auto_move"))
    listener.resync_requested.connect(lambda: recorded.append("resync"))
    listener.pause_toggled.connect(lambda: recorded.append("pause"))
    listener.preset_requested.connect(lambda p: recorded.append(p))
    listener.toggle_visibility_requested.connect(lambda: recorded.append("toggle_vis"))
    listener.emergency_stop_requested.connect(lambda: recorded.append("estop"))

    listener.toggle_arrows_requested.emit()
    listener.auto_move_toggled.emit()
    listener.resync_requested.emit()
    listener.pause_toggled.emit()
    listener.preset_requested.emit("standard")
    listener.toggle_visibility_requested.emit()
    listener.emergency_stop_requested.emit()
    assert recorded == [
        "toggle_arrows",
        "auto_move",
        "resync",
        "pause",
        "standard",
        "toggle_vis",
        "estop",
    ]

    listener.stop()
    assert listener._running is False


def test_shift_tap_detector_triggers_on_clean_tap_and_ignores_combos():
    detector = ShiftTapDetector(max_hold_sec=0.65, debounce_sec=0.35)

    # Clean standalone Shift tap
    assert detector.update(True, False, 1.0) is False
    assert detector.update(True, False, 1.1) is False
    assert detector.update(False, False, 1.15) is True

    # Debounced if tapped again too quickly
    assert detector.update(True, False, 1.20) is False
    assert detector.update(False, False, 1.25) is False

    # Shift + another key (e.g. Shift+A or Ctrl+Shift) must NOT trigger
    assert detector.update(True, False, 2.0) is False
    assert detector.update(True, True, 2.05) is False
    assert detector.update(False, False, 2.10) is False

    # Long hold (> max_hold_sec) must NOT trigger
    assert detector.update(True, False, 3.0) is False
    assert detector.update(False, False, 3.8) is False

    # Next clean tap after debounce triggers again
    assert detector.update(True, False, 4.0) is False
    assert detector.update(False, False, 4.1) is True
