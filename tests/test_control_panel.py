from PyQt5.QtWidgets import QApplication

import ui.control_panel as control_panel_module
from ui.control_panel import ControlPanelUI


def test_detected_side_updates_orientation_and_turn(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda config: dict(config))
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 20,
        "multipv": 3,
    }
    panel = ControlPanelUI(config)
    panel.apply_detected_side("black")
    app.processEvents()

    assert panel.orientation.currentData() == "black"
    assert panel.selected_side.currentData() == "black"
    assert panel.config["board_orientation"] == "black"
    assert panel.config["selected_side"] == "black"
    panel.close()


def test_suggest_for_setting_saves_and_emits(monkeypatch):
    app = QApplication.instance() or QApplication([])
    saved_records = []
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    config = {
        "board_orientation": "black",
        "selected_side": "black",
        "engine_time_ms": 20,
        "multipv": 3,
        "suggest_for": "mine",
    }
    panel = ControlPanelUI(config)
    emitted = []
    panel.settings_changed.connect(lambda cfg: emitted.append(cfg))

    idx = panel.suggest_for.findData("both")
    panel.suggest_for.setCurrentIndex(idx)
    app.processEvents()

    assert panel.suggest_for.currentData() == "both"
    assert panel.config["suggest_for"] == "both"
    assert len(emitted) > 0
    assert emitted[-1]["suggest_for"] == "both"
    panel.close()


def test_preset_switching_updates_bbox_and_emits(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 20,
        "multipv": 3,
        "suggest_for": "mine",
        "active_preset": "standard",
        "board_presets": {
            "standard": {"name": "Bàn cờ thông thường", "bbox": {"left": 10, "top": 10, "width": 400, "height": 400}},
            "puzzle": {"name": "Puzzle Rush", "bbox": {"left": 500, "top": 50, "width": 300, "height": 300}},
        },
        "bbox": {"left": 10, "top": 10, "width": 400, "height": 400},
    }
    panel = ControlPanelUI(config)
    emitted = []
    panel.settings_changed.connect(lambda cfg: emitted.append(cfg))

    idx = panel.board_preset.findData("puzzle")
    panel.board_preset.setCurrentIndex(idx)
    app.processEvents()

    assert panel.board_preset.currentData() == "puzzle"
    assert panel.config["active_preset"] == "puzzle"
    assert panel.config["bbox"] == {"left": 500, "top": 50, "width": 300, "height": 300}
    assert len(emitted) > 0
    assert emitted[-1]["active_preset"] == "puzzle"
    assert emitted[-1]["bbox"]["left"] == 500
    panel.close()


def test_preset_quick_buttons_and_switch_preset(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 20,
        "multipv": 3,
        "suggest_for": "mine",
        "active_preset": "standard",
        "board_presets": {
            "standard": {"name": "Bàn cờ thông thường", "bbox": {"left": 10, "top": 10, "width": 400, "height": 400}},
            "puzzle": {"name": "Puzzle Rush", "bbox": {"left": 500, "top": 50, "width": 300, "height": 300}},
        },
        "bbox": {"left": 10, "top": 10, "width": 400, "height": 400},
    }
    panel = ControlPanelUI(config)
    resync_events = []
    panel.resync_requested.connect(lambda: resync_events.append(True))

    # Test button [6] / switch_preset("puzzle")
    panel.btn_preset_puzzle.click()
    app.processEvents()
    assert panel.config["active_preset"] == "puzzle"
    assert panel.board_preset.currentData() == "puzzle"
    assert panel.config["bbox"]["left"] == 500
    assert len(resync_events) == 1

    # Test button [5] / switch_preset("standard")
    panel.btn_preset_standard.click()
    app.processEvents()
    assert panel.config["active_preset"] == "standard"
    assert panel.board_preset.currentData() == "standard"
    assert panel.config["bbox"]["left"] == 10
    assert len(resync_events) == 2

    # Test trigger_resync (Hot key 3)
    panel.trigger_resync()
    app.processEvents()
    assert len(resync_events) == 3

    # Test toggle_pause (Hot key 4)
    pause_events = []
    panel.pause_changed.connect(lambda paused: pause_events.append(paused))
    assert panel.paused is False
    panel.toggle_pause()
    app.processEvents()
    assert panel.paused is True
    assert pause_events[-1] is True
    assert "TIẾP TỤC" in panel.pause_button.text()

    panel.toggle_pause()
    app.processEvents()
    assert panel.paused is False
    assert pause_events[-1] is False
    assert "TẠM DỪNG" in panel.pause_button.text()

    # Test toggle_visibility (Hot key 7)
    panel.show()
    app.processEvents()
    assert panel.isVisible() is True
    panel.toggle_visibility()
    app.processEvents()
    assert panel.isVisible() is False
    panel.toggle_visibility()
    app.processEvents()
    assert panel.isVisible() is True

    panel.close()


def test_flip_orientation_and_lock(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 20,
        "multipv": 3,
        "lock_orientation": False,
    }
    panel = ControlPanelUI(config)
    flipped = []
    panel.flip_orientation_requested.connect(lambda side: flipped.append(side))

    assert panel.orientation.currentData() == "white"

    # 1. Trigger flip orientation (Key 9) - flips and temporarily locks
    panel.trigger_flip_orientation()
    app.processEvents()

    assert panel.orientation.currentData() == "black"
    assert panel.selected_side.currentData() == "black"
    assert panel.config["lock_orientation"] is True
    assert flipped[-1] == "black"

    # 2. When a new puzzle is auto-detected, apply_detected_side updates orientation and unlocks
    panel.apply_detected_side("white")
    app.processEvents()
    assert panel.orientation.currentData() == "white"
    assert panel.config["lock_orientation"] is False

    panel.close()


def test_toggle_arrows_hotkey_1(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "draw_on_main_board": True,
    }
    panel = ControlPanelUI(config)
    emitted = []
    panel.toggle_arrows_requested.connect(lambda val: emitted.append(val))

    assert panel.config["draw_on_main_board"] is True
    assert "ĐANG HIỆN" in panel.toggle_arrows_button.text()

    # Trigger toggle (Key 1 / Button click) -> Ẩn mũi tên gợi ý
    panel.trigger_toggle_arrows()
    app.processEvents()

    assert panel.config["draw_on_main_board"] is False
    assert "ĐANG ẨN" in panel.toggle_arrows_button.text()
    assert emitted[-1] is False

    # Trigger toggle again -> Bật lại mũi tên gợi ý
    panel.trigger_toggle_arrows()
    app.processEvents()

    assert panel.config["draw_on_main_board"] is True
    assert "ĐANG HIỆN" in panel.toggle_arrows_button.text()
    assert emitted[-1] is True

    panel.close()


def test_time_ms_range_and_1ms_default(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))

    panel = ControlPanelUI({})
    assert panel.time_ms.minimum() == 1
    assert panel.time_ms.maximum() == 500
    assert panel.time_ms.value() == 1

    emitted = []
    panel.settings_changed.connect(lambda cfg: emitted.append(cfg))

    panel.time_ms.setValue(500)
    app.processEvents()
    assert panel.config["engine_time_ms"] == 500
    assert emitted[-1]["engine_time_ms"] == 500

    panel.time_ms.setValue(1)
    app.processEvents()
    assert panel.config["engine_time_ms"] == 1
    assert emitted[-1]["engine_time_ms"] == 1
    panel.close()


def test_apply_detected_side_noop_skips_save(monkeypatch):
    app = QApplication.instance() or QApplication([])
    save_calls = []

    def fake_save(cfg):
        saved = dict(cfg)
        save_calls.append(saved)
        return saved

    monkeypatch.setattr(control_panel_module, "save_config", fake_save)
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "lock_orientation": False,
        "engine_time_ms": 1,
    }
    panel = ControlPanelUI(config)

    # Matching side & unlocked -> must be an immediate no-op with zero dirty/disk writes
    panel.apply_detected_side("white")
    app.processEvents()
    assert panel._config_dirty is False
    panel.flush_config()
    assert len(save_calls) == 0

    # If lock_orientation was True, apply_detected_side must unlock and mark dirty
    panel.config["lock_orientation"] = True
    panel.apply_detected_side("white")
    app.processEvents()
    assert panel.config["lock_orientation"] is False
    assert panel._config_dirty is True
    panel.flush_config()
    assert len(save_calls) == 1

    panel.close()
    assert len(save_calls) == 1


def test_debounced_save_coalesces_rapid_changes_and_flushes_on_close(monkeypatch):
    app = QApplication.instance() or QApplication([])
    save_calls = []

    def fake_save(cfg):
        saved = dict(cfg)
        save_calls.append(saved)
        return saved

    monkeypatch.setattr(control_panel_module, "save_config", fake_save)
    panel = ControlPanelUI({"engine_time_ms": 1, "multipv": 3})
    emitted = []
    panel.settings_changed.connect(lambda cfg: emitted.append(cfg))

    # Rapid UI adjustments within debounce window
    for ms in (2, 3, 4, 5):
        panel.time_ms.setValue(ms)
    panel.multipv.setValue(2)
    app.processEvents()

    # Runtime settings_changed fires immediately on every adjustment, disk I/O is still 0
    assert len(emitted) == 5
    assert panel.config["engine_time_ms"] == 5
    assert panel.config["multipv"] == 2
    assert panel._config_dirty is True
    assert panel._save_timer.isActive() is True
    assert len(save_calls) == 0

    # Explicit flush writes once and clears dirty flag
    panel.flush_config()
    assert len(save_calls) == 1
    assert save_calls[-1]["engine_time_ms"] == 5
    assert save_calls[-1]["multipv"] == 2
    assert panel._config_dirty is False
    assert panel._save_timer.isActive() is False

    # Calling flush_config again while clean is a no-op
    panel.flush_config()
    assert len(save_calls) == 1

    # Pending change is flushed immediately when closing window
    panel.time_ms.setValue(1)
    assert panel._config_dirty is True
    assert len(save_calls) == 1
    panel.close()
    assert len(save_calls) == 2
    assert save_calls[-1]["engine_time_ms"] == 1


def test_four_state_semantic_status_pill(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    panel = ControlPanelUI({"engine_time_ms": 1, "multipv": 4})

    # Initial state is calm Slate-Blue idle
    assert panel.status_level == "idle"
    assert panel.status_label.text().startswith("● ")

    # Waiting / auto-polling states must be "idle" (NOT red error!) even when healthy=False
    panel.set_status("Đang chờ ván mới...", False)
    assert panel.status_level == "idle"
    assert panel.status_label.text() == "● Đang chờ ván mới..."
    assert "#16202e" in panel.status_label.styleSheet()

    # No duplicate bullet dots when message already starts with "●"
    panel.set_status("● Đang nhận diện 64 ô...", False)
    assert panel.status_level == "idle"
    assert panel.status_label.text() == "● Đang nhận diện 64 ô..."

    # Opponent turn waiting is also calm "idle"
    panel.set_status("Đang đợi đối thủ đi...", True)
    assert panel.status_level == "idle"

    # Synced / active suggestions -> "active" emerald pill
    panel.set_status("Đến lượt bạn — đang tính gợi ý...", True)
    assert panel.status_level == "active"
    assert "#0f2922" in panel.status_label.styleSheet()

    # Paused -> "paused" amber pill
    panel.toggle_pause()
    app.processEvents()
    assert panel.paused is True
    assert panel.status_level == "paused"
    assert "#292014" in panel.status_label.styleSheet()

    # Resume -> back to "idle" while syncing
    panel.toggle_pause()
    app.processEvents()
    assert panel.paused is False
    assert panel.status_level == "idle"

    # Real error -> "error" crimson pill
    panel.set_status("Lỗi Stockfish: Engine process terminated", False)
    assert panel.status_level == "error"
    assert "#2c1518" in panel.status_label.styleSheet()

    # Explicit level override works cleanly
    panel.set_status("Trạng thái tùy chỉnh", False, level="active")
    assert panel.status_level == "active"

    panel.close()


def test_compact_dark_layout_hidden_preset_and_collapsible_advanced(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    config = {
        "active_preset": "standard",
        "board_orientation": "white",
        "selected_side": "white",
        "engine_time_ms": 1,
        "multipv": 4,
        "draw_on_main_board": True,
        "secondary_board": {"enabled": False},
        "board_presets": {
            "standard": {"name": "Bàn cờ thông thường", "bbox": {"left": 0, "top": 0, "width": 400, "height": 400}},
            "puzzle": {"name": "Puzzle Rush", "bbox": {"left": 100, "top": 50, "width": 400, "height": 400}},
        },
    }
    panel = ControlPanelUI(config)
    panel.show()
    app.processEvents()

    # 1. Compact height (< 360 px) when advanced row is collapsed by default
    assert panel.advanced_expanded is False
    assert panel.advanced_container.isVisible() is False
    assert "▸" in panel.advanced_toggle_btn.text()
    collapsed_height = panel.height()
    assert collapsed_height < 360

    # 2. board_preset QComboBox is hidden visually but remains synced programmatically
    assert panel.board_preset.isVisible() is False
    panel.switch_preset("puzzle")
    app.processEvents()
    assert panel.board_preset.currentData() == "puzzle"
    assert "#2563eb" in panel.btn_preset_puzzle.styleSheet()

    # 3. Collapsible advanced section expands & collapses cleanly
    panel.advanced_toggle_btn.click()
    app.processEvents()
    assert panel.advanced_expanded is True
    assert panel.advanced_container.isVisible() is True
    assert "▾" in panel.advanced_toggle_btn.text()
    assert panel.height() > collapsed_height

    panel.advanced_toggle_btn.click()
    app.processEvents()
    assert panel.advanced_expanded is False
    assert panel.advanced_container.isVisible() is False
    assert "▸" in panel.advanced_toggle_btn.text()
    assert panel.height() < 360

    # 4. Unified ON/OFF toggle styling for arrows & secondary board
    assert "ĐANG HIỆN" in panel.toggle_arrows_button.text()
    assert "#0f2922" in panel.toggle_arrows_button.styleSheet()
    assert "ĐANG TẮT" in panel.secondary_board_button.text()
    assert "#1e1e22" in panel.secondary_board_button.styleSheet()

    panel.set_secondary_board_active(True)
    assert "ĐANG BẬT" in panel.secondary_board_button.text()
    assert "#0f2922" in panel.secondary_board_button.styleSheet()

    panel.close()


def test_control_panel_disables_main_board_arrows_when_overlay_unsupported(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    panel = ControlPanelUI({"draw_on_main_board": True}, overlay_supported=False)
    emitted = []
    panel.toggle_arrows_requested.connect(lambda val: emitted.append(val))

    assert panel.config["draw_on_main_board"] is False
    assert panel.toggle_arrows_button.isEnabled() is False
    assert "TẮT" in panel.toggle_arrows_button.text()

    panel.trigger_toggle_arrows()
    app.processEvents()
    assert panel.config["draw_on_main_board"] is False
    assert emitted == []

    panel.close()


def test_toggle_auto_move_button_and_shortcut(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(control_panel_module, "save_config", lambda cfg: dict(cfg))
    panel = ControlPanelUI({"auto_move": False})
    emitted = []
    panel.auto_move_toggled.connect(lambda val: emitted.append(val))

    assert panel.config["auto_move"] is False
    assert "TẮT" in panel.auto_move_button.text()

    panel.auto_move_button.click()
    app.processEvents()
    assert panel.config["auto_move"] is True
    assert "BẬT" in panel.auto_move_button.text()
    assert emitted[-1] is True

    panel.trigger_toggle_auto_move()
    app.processEvents()
    assert panel.config["auto_move"] is False
    assert "TẮT" in panel.auto_move_button.text()
    assert emitted[-1] is False

    panel.close()
