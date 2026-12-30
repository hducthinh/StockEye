from __future__ import annotations

import sys
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QShortcut,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.config import save_config, validate_config


DARK_PANEL_STYLESHEET = """
QWidget#ControlPanelRoot {
    background-color: #121214;
    color: #f4f4f5;
    font-family: "Segoe UI";
    font-size: 12px;
}
QLabel {
    color: #a1a1aa;
    font-family: "Segoe UI";
    font-size: 11.5px;
    background: transparent;
}
QFrame#ModeBarFrame {
    background-color: #1c1c21;
    border: 1px solid #2e2e36;
    border-radius: 7px;
}
QFrame#SettingsCard {
    background-color: #18181b;
    border: 1px solid #27272a;
    border-radius: 8px;
}
QComboBox, QSpinBox {
    background-color: #1e1e22;
    color: #f4f4f5;
    border: 1px solid #3f3f46;
    border-radius: 5px;
    padding: 3px 8px;
    min-height: 20px;
    font-family: "Segoe UI";
    font-size: 12px;
}
QComboBox:hover, QSpinBox:hover {
    border: 1px solid #52525b;
}
QComboBox:focus, QSpinBox:focus {
    border: 1px solid #3b82f6;
}
QComboBox QAbstractItemView {
    background-color: #1e1e22;
    color: #f4f4f5;
    border: 1px solid #3f3f46;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
    outline: 0;
    padding: 3px;
}
"""

STATUS_PILL_STYLES = {
    "paused": (
        "background-color:#292014;color:#fbbf24;border:1px solid #78350f;"
        "border-radius:6px;padding:6px 10px;font-weight:600;font-size:11.5px;"
    ),
    "idle": (
        "background-color:#16202e;color:#7dd3fc;border:1px solid #1e3a5f;"
        "border-radius:6px;padding:6px 10px;font-weight:600;font-size:11.5px;"
    ),
    "active": (
        "background-color:#0f2922;color:#6ee7b7;border:1px solid #065f46;"
        "border-radius:6px;padding:6px 10px;font-weight:600;font-size:11.5px;"
    ),
    "error": (
        "background-color:#2c1518;color:#fca5a5;border:1px solid #7f1d1d;"
        "border-radius:6px;padding:6px 10px;font-weight:600;font-size:11.5px;"
    ),
}

TOGGLE_ON_STYLE = (
    "QPushButton {"
    "background-color:#0f2922;color:#6ee7b7;border:1px solid #10b981;"
    "font-weight:600;font-size:11px;padding:7px 6px;border-radius:6px;"
    "}"
    "QPushButton:hover { background-color:#13362d; }"
)

TOGGLE_OFF_STYLE = (
    "QPushButton {"
    "background-color:#1e1e22;color:#a1a1aa;border:1px solid #3f3f46;"
    "font-weight:600;font-size:11px;padding:7px 6px;border-radius:6px;"
    "}"
    "QPushButton:hover { background-color:#27272a;color:#e4e4e7; }"
)

IDLE_STATUS_KEYWORDS = (
    "đang chờ",
    "đang đợi",
    "đang nhận diện",
    "đang đồng bộ",
    "đang tiếp tục",
    "đang khởi tạo",
    "tự động resync",
)

ERROR_STATUS_KEYWORDS = (
    "lỗi",
    "thất bại",
    "chưa có tọa độ",
)


class ControlPanelUI(QWidget):
    SAVE_DEBOUNCE_MS = 300

    resync_requested = pyqtSignal()
    pause_changed = pyqtSignal(bool)
    settings_changed = pyqtSignal(dict)
    secondary_board_requested = pyqtSignal()
    toggle_visibility_requested = pyqtSignal()
    flip_orientation_requested = pyqtSignal(str)
    toggle_arrows_requested = pyqtSignal(bool)
    auto_move_toggled = pyqtSignal(bool)
    exit_requested = pyqtSignal()

    def __init__(self, config: dict, overlay_supported: bool = True):
        super().__init__()
        self.config = dict(config)
        self.overlay_supported = bool(overlay_supported)
        if not self.overlay_supported:
            self.config["draw_on_main_board"] = False
        self.paused = False
        self.status_level = "idle"
        self.advanced_expanded = False
        self._config_dirty = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(self.SAVE_DEBOUNCE_MS)
        self._save_timer.timeout.connect(self.flush_config)

        self.setObjectName("ControlPanelRoot")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle("StockEye Tracker")
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.WindowCloseButtonHint)
        self.setMinimumWidth(350)
        self.resize(360, 320)
        self.setStyleSheet(DARK_PANEL_STYLESHEET)

        # Đặt cửa sổ ở góc trên bên phải màn hình khi khởi động
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            x = avail.x() + avail.width() - self.width() - 20
            y = avail.y() + 20
            self.move(x, y)
        else:
            self.move(1200, 20)

        # Giữ QComboBox board_preset ẩn để tương thích hoàn toàn với API & unit tests
        active_preset = config.get("active_preset", "standard")
        self.board_preset = QComboBox(self)
        self.board_preset.addItem("[5] Bàn cờ thông thường", "standard")
        self.board_preset.addItem("[6] Puzzle Rush", "puzzle")
        self.board_preset.setCurrentIndex(0 if active_preset == "standard" else 1)
        self.board_preset.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)

        # 1. Semantic 4-State Status Pill
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.set_status("Đang khởi tạo...", True)

        # 2. Segmented Mode Bar ([5] Bàn thường | [6] Puzzle Rush)
        self.mode_bar_frame = QFrame(self)
        self.mode_bar_frame.setObjectName("ModeBarFrame")
        mode_layout = QHBoxLayout(self.mode_bar_frame)
        mode_layout.setContentsMargins(2, 2, 2, 2)
        mode_layout.setSpacing(2)
        self.btn_preset_standard = QPushButton("[5] Bàn thường")
        self.btn_preset_puzzle = QPushButton("[6] Puzzle Rush")
        self.btn_preset_standard.setCursor(Qt.PointingHandCursor)
        self.btn_preset_puzzle.setCursor(Qt.PointingHandCursor)
        mode_layout.addWidget(self.btn_preset_standard, 1)
        mode_layout.addWidget(self.btn_preset_puzzle, 1)
        self._update_preset_button_styles(active_preset)
        layout.addWidget(self.mode_bar_frame)

        # 3. Primary Action Row (RESYNC [3] | TẠM DỪNG [4])
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.resync_button = QPushButton("↻ RESYNC [3]")
        self.resync_button.setCursor(Qt.PointingHandCursor)
        self.resync_button.setStyleSheet(
            "QPushButton {"
            "background-color:#2563eb;color:#ffffff;font-weight:bold;font-size:11.5px;"
            "border:1px solid #3b82f6;border-radius:6px;padding:7px 8px;"
            "}"
            "QPushButton:hover { background-color:#1d4ed8; }"
        )
        self.pause_button = QPushButton()
        self.pause_button.setCursor(Qt.PointingHandCursor)
        self._update_pause_button_style()
        buttons.addWidget(self.resync_button, 1)
        buttons.addWidget(self.pause_button, 1)
        layout.addLayout(buttons)

        # 4. Compact Settings Card
        self.settings_card = QFrame(self)
        self.settings_card.setObjectName("SettingsCard")
        card_layout = QVBoxLayout(self.settings_card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(6)

        # Row 1: Hướng bàn + Nút đảo nhanh [9]
        orient_row = QHBoxLayout()
        orient_row.setSpacing(6)
        lbl_orient = QLabel("Hướng")
        lbl_orient.setFixedWidth(58)
        self.orientation = QComboBox()
        self.orientation.addItem("Trắng ở dưới", "white")
        self.orientation.addItem("Đen ở dưới", "black")
        self.orientation.setCurrentIndex(0 if config.get("board_orientation", "white") == "white" else 1)

        self.flip_button = QPushButton("⇄ Đổi [9]")
        self.flip_button.setCursor(Qt.PointingHandCursor)
        self.flip_button.setToolTip("Đảo hướng bàn cờ Trắng ⮂ Đen [Phím 9]")
        self.flip_button.setStyleSheet(
            "QPushButton {"
            "background-color:#27272a;color:#e4e4e7;border:1px solid #3f3f46;"
            "border-radius:5px;padding:4px 10px;font-weight:600;font-size:11px;"
            "}"
            "QPushButton:hover { background-color:#3f3f46;color:#ffffff; }"
        )
        orient_row.addWidget(lbl_orient)
        orient_row.addWidget(self.orientation, 1)
        orient_row.addWidget(self.flip_button)
        card_layout.addLayout(orient_row)

        # Row 2: Stockfish (ms) + Số gợi ý (MultiPV) trên 1 hàng 2 cột
        engine_row = QHBoxLayout()
        engine_row.setSpacing(8)
        lbl_sf = QLabel("Stockfish")
        lbl_sf.setFixedWidth(58)
        self.time_ms = QSpinBox()
        self.time_ms.setRange(1, 500)
        self.time_ms.setValue(config.get("engine_time_ms", 1))
        self.time_ms.setSuffix(" ms")

        lbl_mpv = QLabel("Số gợi ý")
        self.multipv = QSpinBox()
        self.multipv.setRange(1, 4)
        self.multipv.setValue(config.get("multipv", 3))

        engine_row.addWidget(lbl_sf)
        engine_row.addWidget(self.time_ms, 1)
        engine_row.addWidget(lbl_mpv)
        engine_row.addWidget(self.multipv, 1)
        card_layout.addLayout(engine_row)

        # Row 3: Gợi ý cho
        suggest_row = QHBoxLayout()
        suggest_row.setSpacing(6)
        lbl_suggest = QLabel("Gợi ý cho")
        lbl_suggest.setFixedWidth(58)
        self.suggest_for = QComboBox()
        self.suggest_for.addItem("Chỉ bên tôi (quân ở dưới)", "mine")
        self.suggest_for.addItem("Cả hai bên", "both")
        self.suggest_for.addItem("Chỉ quân Trắng", "white")
        self.suggest_for.addItem("Chỉ quân Đen", "black")
        suggest_val = config.get("suggest_for", "mine")
        self.suggest_for.setCurrentIndex(max(0, self.suggest_for.findData(suggest_val)))
        suggest_row.addWidget(lbl_suggest)
        suggest_row.addWidget(self.suggest_for, 1)
        card_layout.addLayout(suggest_row)

        # Collapsible Advanced Row (Lượt khi Resync)
        self.advanced_toggle_btn = QPushButton("▸ Tùy chọn nâng cao")
        self.advanced_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.advanced_toggle_btn.setStyleSheet(
            "QPushButton {"
            "background:transparent;color:#71717a;border:none;text-align:left;"
            "padding:1px 0px;font-size:11px;font-weight:500;"
            "}"
            "QPushButton:hover { color:#a1a1aa; }"
        )
        card_layout.addWidget(self.advanced_toggle_btn)

        self.advanced_container = QWidget(self.settings_card)
        adv_row = QHBoxLayout(self.advanced_container)
        adv_row.setContentsMargins(0, 2, 0, 0)
        adv_row.setSpacing(6)
        lbl_side = QLabel("Lượt khi Resync")
        self.selected_side = QComboBox()
        self.selected_side.addItem("Lượt Trắng", "white")
        self.selected_side.addItem("Lượt Đen", "black")
        self.selected_side.setCurrentIndex(0 if config.get("selected_side", "white") == "white" else 1)
        adv_row.addWidget(lbl_side)
        adv_row.addWidget(self.selected_side, 1)
        self.advanced_container.hide()
        card_layout.addWidget(self.advanced_container)

        layout.addWidget(self.settings_card)

        # 5. Unified Display Toggles (2-column row + stealth hide button)
        toggles_row = QHBoxLayout()
        toggles_row.setSpacing(6)
        self.toggle_arrows_button = QPushButton()
        self.toggle_arrows_button.setCursor(Qt.PointingHandCursor)
        self._update_toggle_arrows_button(config.get("draw_on_main_board", True))

        self.secondary_board_button = QPushButton()
        self.secondary_board_button.setCursor(Qt.PointingHandCursor)
        sb_enabled = bool(config.get("secondary_board", {}).get("enabled", False))
        self.set_secondary_board_active(sb_enabled)

        toggles_row.addWidget(self.toggle_arrows_button, 1)
        toggles_row.addWidget(self.secondary_board_button, 1)
        layout.addLayout(toggles_row)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(6)

        self.auto_move_button = QPushButton()
        self.auto_move_button.setCursor(Qt.PointingHandCursor)
        self.auto_move_button.setToolTip(
            "Tự động di chuyển chuột theo tâm ô đi -> ô đích và click [Phím 2 hoặc Shift, ESC để dừng]"
        )
        self._update_auto_move_button(bool(self.config.get("auto_move", False)))

        self.hide_button = QPushButton("👁 Ẩn giao diện [7]")
        self.hide_button.setCursor(Qt.PointingHandCursor)
        self.hide_button.setToolTip("Ẩn giao diện [Phím 7] · Gợi ý vẫn chạy ngầm")
        self.hide_button.setStyleSheet(
            "QPushButton {"
            "background-color:#18181b;color:#a1a1aa;border:1px solid #27272a;"
            "border-radius:6px;padding:5px 6px;font-size:11px;font-weight:600;"
            "}"
            "QPushButton:hover { background-color:#222226;color:#e4e4e7;border-color:#3f3f46; }"
        )
        bottom_row.addWidget(self.auto_move_button, 1)
        bottom_row.addWidget(self.hide_button, 1)
        layout.addLayout(bottom_row)

        # Kết nối tín hiệu điều khiển
        self.resync_button.clicked.connect(self._resync)
        self.pause_button.clicked.connect(self._toggle_pause)
        self.flip_button.clicked.connect(self.trigger_flip_orientation)
        self.secondary_board_button.clicked.connect(self.trigger_secondary_board)
        self.auto_move_button.clicked.connect(self.trigger_toggle_auto_move)
        self.hide_button.clicked.connect(self.trigger_toggle_visibility)
        self.toggle_arrows_button.clicked.connect(self.trigger_toggle_arrows)
        self.advanced_toggle_btn.clicked.connect(self.toggle_advanced_options)
        self.btn_preset_standard.clicked.connect(lambda: self.switch_preset("standard"))
        self.btn_preset_puzzle.clicked.connect(lambda: self.switch_preset("puzzle"))
        self.board_preset.currentIndexChanged.connect(self._on_preset_changed)
        self.orientation.currentIndexChanged.connect(self._on_orientation_changed)
        self.selected_side.currentIndexChanged.connect(self._save_and_emit)
        self.time_ms.valueChanged.connect(self._save_and_emit)
        self.multipv.valueChanged.connect(self._save_and_emit)
        self.suggest_for.currentIndexChanged.connect(self._save_and_emit)

        # Hotkeys khi Control Panel có focus
        self.shortcut_1 = QShortcut(QKeySequence("1"), self)
        self.shortcut_1.activated.connect(self.trigger_toggle_arrows)

        self.shortcut_2 = QShortcut(QKeySequence("2"), self)
        self.shortcut_2.activated.connect(self.trigger_toggle_auto_move)

        self.shortcut_3 = QShortcut(QKeySequence("3"), self)
        self.shortcut_3.activated.connect(self._resync)

        self.shortcut_4 = QShortcut(QKeySequence("4"), self)
        self.shortcut_4.activated.connect(self._toggle_pause)

        self.shortcut_5 = QShortcut(QKeySequence("5"), self)
        self.shortcut_5.activated.connect(lambda: self.switch_preset("standard"))

        self.shortcut_6 = QShortcut(QKeySequence("6"), self)
        self.shortcut_6.activated.connect(lambda: self.switch_preset("puzzle"))

        self.shortcut_7 = QShortcut(QKeySequence("7"), self)
        self.shortcut_7.activated.connect(self.trigger_toggle_visibility)

        self.shortcut_8 = QShortcut(QKeySequence("8"), self)
        self.shortcut_8.activated.connect(self.trigger_secondary_board)

        self.shortcut_9 = QShortcut(QKeySequence("9"), self)
        self.shortcut_9.activated.connect(self.trigger_flip_orientation)

        self.adjustSize()
        self.resize(360, max(310, self.sizeHint().height()))

    def toggle_advanced_options(self) -> None:
        self.advanced_expanded = not self.advanced_expanded
        self.advanced_container.setVisible(self.advanced_expanded)
        self.advanced_toggle_btn.setText(
            "▾ Tùy chọn nâng cao" if self.advanced_expanded else "▸ Tùy chọn nâng cao"
        )
        self.adjustSize()
        self.resize(self.width(), self.sizeHint().height())

    def _update_pause_button_style(self) -> None:
        if self.paused:
            self.pause_button.setText("▶ TIẾP TỤC [4]")
            self.pause_button.setStyleSheet(
                "QPushButton {"
                "background-color:#b45309;color:#ffffff;font-weight:bold;font-size:11.5px;"
                "border:1px solid #d97706;border-radius:6px;padding:7px 8px;"
                "}"
                "QPushButton:hover { background-color:#92400e; }"
            )
        else:
            self.pause_button.setText("⏸ TẠM DỪNG [4]")
            self.pause_button.setStyleSheet(
                "QPushButton {"
                "background-color:#27272a;color:#f4f4f5;font-weight:600;font-size:11.5px;"
                "border:1px solid #3f3f46;border-radius:6px;padding:7px 8px;"
                "}"
                "QPushButton:hover { background-color:#323238; }"
            )

    def _schedule_config_save(self) -> None:
        self.config = validate_config(self.config)
        self._config_dirty = True
        self._save_timer.start(self.SAVE_DEBOUNCE_MS)

    def flush_config(self) -> dict:
        if self._save_timer.isActive():
            self._save_timer.stop()
        if not self._config_dirty:
            return self.config
        self._config_dirty = False
        self.config = save_config(self.config)
        return self.config

    def trigger_toggle_visibility(self) -> None:
        self.toggle_visibility_requested.emit()

    def trigger_secondary_board(self) -> None:
        self.secondary_board_requested.emit()

    def set_secondary_board_active(self, active: bool) -> None:
        if active:
            self.secondary_board_button.setText("📺 Bàn phụ: ĐANG BẬT [8]")
            self.secondary_board_button.setStyleSheet(TOGGLE_ON_STYLE)
        else:
            self.secondary_board_button.setText("📺 Bàn phụ: ĐANG TẮT [8]")
            self.secondary_board_button.setStyleSheet(TOGGLE_OFF_STYLE)

    def _update_toggle_arrows_button(self, visible: bool) -> None:
        if not self.overlay_supported:
            self.toggle_arrows_button.setText("🎯 Mũi tên: TẮT (Win cũ)")
            self.toggle_arrows_button.setToolTip(
                "Windows bản hiện tại không hỗ trợ ẩn overlay khỏi ảnh chụp — dùng Bàn cờ phụ [Phím 8]"
            )
            self.toggle_arrows_button.setEnabled(False)
            self.toggle_arrows_button.setStyleSheet(TOGGLE_OFF_STYLE)
            return
        self.toggle_arrows_button.setEnabled(True)
        if visible:
            self.toggle_arrows_button.setText("🎯 Mũi tên: ĐANG HIỆN [1]")
            self.toggle_arrows_button.setStyleSheet(TOGGLE_ON_STYLE)
        else:
            self.toggle_arrows_button.setText("🎯 Mũi tên: ĐANG ẨN [1]")
            self.toggle_arrows_button.setStyleSheet(TOGGLE_OFF_STYLE)

    def _update_auto_move_button(self, enabled: bool) -> None:
        if enabled:
            self.auto_move_button.setText("⚡ Tự đi: BẬT [2·Shift]")
            self.auto_move_button.setStyleSheet(TOGGLE_ON_STYLE)
        else:
            self.auto_move_button.setText("⚡ Tự đi: TẮT [2·Shift]")
            self.auto_move_button.setStyleSheet(TOGGLE_OFF_STYLE)

    def set_auto_move_enabled(self, enabled: bool, *, emit_status: bool = False) -> None:
        new_val = bool(enabled)
        self.config["auto_move"] = new_val
        self._update_auto_move_button(new_val)
        self._schedule_config_save()
        self.auto_move_toggled.emit(new_val)
        if emit_status:
            status_txt = (
                "Đã BẬT tự động đi quân [Phím 2 / Shift]"
                if new_val
                else "Đã TẮT tự động đi quân [Phím 2 / Shift]"
            )
            self.set_status(status_txt, True)

    def trigger_toggle_auto_move(self) -> None:
        """Bật / tắt tự động đi quân theo hướng chuột dịch chuyển."""
        current = bool(self.config.get("auto_move", False))
        self.set_auto_move_enabled(not current, emit_status=True)

    def trigger_toggle_arrows(self) -> None:
        """Bật / tắt hiển thị mũi tên gợi ý trên màn hình."""
        if not self.overlay_supported:
            self.config["draw_on_main_board"] = False
            self._update_toggle_arrows_button(False)
            self.set_status(
                "Windows bản hiện tại không hỗ trợ vẽ trên bàn cờ chính — dùng Bàn cờ phụ [Phím 8]",
                True,
            )
            return
        current = self.config.get("draw_on_main_board", True)
        new_val = not current
        self.config["draw_on_main_board"] = new_val
        self._update_toggle_arrows_button(new_val)
        self._schedule_config_save()
        self.toggle_arrows_requested.emit(new_val)
        status_txt = "Đã BẬT mũi tên gợi ý [Phím 1]" if new_val else "Đã ẨN mũi tên gợi ý [Phím 1]"
        self.set_status(status_txt, True)

    def toggle_visibility(self) -> None:
        """Ẩn/hiện toàn bộ giao diện tool và cửa sổ console, trong khi gợi ý nước đi vẫn tiếp tục hoạt động."""
        if self.isVisible():
            self.hide()
            self._set_console_visible(False)
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            self._set_console_visible(True)

    @staticmethod
    def _set_console_visible(visible: bool) -> None:
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = ctypes.windll.kernel32.GetConsoleWindow()
                if hwnd:
                    ctypes.windll.user32.ShowWindow(hwnd, 5 if visible else 0)
            except Exception:
                pass

    def trigger_resync(self) -> None:
        self.set_status("Đang đồng bộ lại toàn bộ bàn cờ (Phím 3)...", True)
        self._resync()

    def toggle_pause(self) -> None:
        self._toggle_pause()

    def switch_preset(self, preset_key: str) -> None:
        if preset_key not in {"standard", "puzzle"}:
            return
        idx = 0 if preset_key == "standard" else 1
        if self.board_preset.currentIndex() != idx:
            self.board_preset.setCurrentIndex(idx)
        else:
            self._on_preset_changed()

    def _update_preset_button_styles(self, active_key: str) -> None:
        active_style = (
            "QPushButton {"
            "background-color:#2563eb;color:#ffffff;font-weight:600;font-size:11.5px;"
            "border:none;border-radius:5px;padding:6px 8px;"
            "}"
            "QPushButton:hover { background-color:#1d4ed8; }"
        )
        inactive_style = (
            "QPushButton {"
            "background-color:transparent;color:#a1a1aa;font-weight:500;font-size:11.5px;"
            "border:none;border-radius:5px;padding:6px 8px;"
            "}"
            "QPushButton:hover { background-color:#27272a;color:#e4e4e7; }"
        )
        if active_key == "standard":
            self.btn_preset_standard.setStyleSheet(active_style)
            self.btn_preset_puzzle.setStyleSheet(inactive_style)
        else:
            self.btn_preset_standard.setStyleSheet(inactive_style)
            self.btn_preset_puzzle.setStyleSheet(active_style)

    def _current_settings(self) -> dict:
        preset_key = self.board_preset.currentData()
        self.config["active_preset"] = preset_key
        presets = self.config.get("board_presets", {})
        if preset_key in presets and presets[preset_key].get("bbox"):
            self.config["bbox"] = presets[preset_key]["bbox"]
        self.config["board_orientation"] = self.orientation.currentData()
        self.config["selected_side"] = self.selected_side.currentData()
        self.config["engine_time_ms"] = self.time_ms.value()
        self.config["multipv"] = self.multipv.value()
        self.config["suggest_for"] = self.suggest_for.currentData()
        self.config["draw_on_main_board"] = bool(self.config.get("draw_on_main_board", True))
        self.config["auto_move"] = bool(self.config.get("auto_move", False))
        return self.config

    def _on_orientation_changed(self) -> None:
        self.config["lock_orientation"] = True
        self._save_and_emit()
        self.resync_requested.emit()

    def trigger_flip_orientation(self) -> None:
        """Đảo hướng bàn cờ (Trắng ⮂ Đen) và tạm khóa hướng cho màn puzzle hiện tại."""
        current = self.orientation.currentData()
        new_side = "black" if current == "white" else "white"
        self.orientation.blockSignals(True)
        self.selected_side.blockSignals(True)
        try:
            self.orientation.setCurrentIndex(self.orientation.findData(new_side))
            self.selected_side.setCurrentIndex(self.selected_side.findData(new_side))
        finally:
            self.orientation.blockSignals(False)
            self.selected_side.blockSignals(False)

        self.config["board_orientation"] = new_side
        self.config["selected_side"] = new_side
        self.config["lock_orientation"] = True
        self._schedule_config_save()
        self.settings_changed.emit(dict(self.config))
        self.flip_orientation_requested.emit(new_side)
        side_name = "Trắng ở dưới" if new_side == "white" else "Đen ở dưới"
        self.set_status(f"Đã đổi sang: {side_name} cho màn này [Phím 9]", True)

    def _on_preset_changed(self) -> None:
        preset_key = self.board_preset.currentData()
        presets = self.config.get("board_presets", {})
        preset_bbox = presets.get(preset_key, {}).get("bbox")
        preset_name = "Puzzle Rush (Phím 6)" if preset_key == "puzzle" else "Bàn cờ thông thường (Phím 5)"
        self._update_preset_button_styles(preset_key)
        if preset_bbox is None:
            self.set_status(f"'{preset_name}' chưa có tọa độ! Hãy chạy: py .\\auto_setup.py", False)
        else:
            self.set_status(f"Đã chuyển sang: {preset_name} — đang đồng bộ...", True)
        self._save_and_emit()
        self.resync_requested.emit()

    def _save_and_emit(self) -> None:
        self._current_settings()
        self._schedule_config_save()
        self.settings_changed.emit(dict(self.config))

    def _resync(self) -> None:
        self._save_and_emit()
        self.resync_requested.emit()

    def apply_detected_side(self, side: str) -> None:
        """Phản ánh hướng bàn cờ được hệ thống tự động nhận diện."""
        if side not in {"white", "black"}:
            return
        if (
            self.config.get("board_orientation") == side
            and self.config.get("selected_side") == side
            and not self.config.get("lock_orientation", False)
        ):
            return
        self.orientation.blockSignals(True)
        self.selected_side.blockSignals(True)
        try:
            self.orientation.setCurrentIndex(self.orientation.findData(side))
            self.selected_side.setCurrentIndex(self.selected_side.findData(side))
        finally:
            self.orientation.blockSignals(False)
            self.selected_side.blockSignals(False)
        self.config["board_orientation"] = side
        self.config["selected_side"] = side
        self.config["lock_orientation"] = False
        self._schedule_config_save()

    def _toggle_pause(self) -> None:
        self.paused = not self.paused
        self._update_pause_button_style()
        if self.paused:
            self.set_status("Đã tạm dừng tracking (Phím 4). Nhấn [4] để tiếp tục.", False)
        else:
            self.set_status("Đang tiếp tục tracking (Phím 4)...", True)
        self.pause_changed.emit(self.paused)

    def _infer_status_level(self, message: str, healthy: bool) -> str:
        msg_low = (message or "").lower()
        if not healthy and any(kw in msg_low for kw in ERROR_STATUS_KEYWORDS):
            return "error"
        if self.paused or "tạm dừng" in msg_low:
            return "paused"
        if any(kw in msg_low for kw in IDLE_STATUS_KEYWORDS):
            return "idle"
        if healthy:
            return "active"
        return "error"

    def set_status(self, message: str, healthy: bool, level: str | None = None) -> None:
        resolved_level = level if level in STATUS_PILL_STYLES else self._infer_status_level(message, healthy)
        self.status_level = resolved_level
        clean_msg = str(message or "").lstrip()
        while clean_msg.startswith("●"):
            clean_msg = clean_msg[1:].lstrip()
        self.status_label.setText(f"● {clean_msg}" if clean_msg else "●")
        self.status_label.setStyleSheet(STATUS_PILL_STYLES[resolved_level])

    def closeEvent(self, event) -> None:
        self.flush_config()
        self._set_console_visible(True)
        self.exit_requested.emit()
        event.accept()
