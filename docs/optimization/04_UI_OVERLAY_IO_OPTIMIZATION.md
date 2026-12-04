# Đặc tả Chi tiết 04 — Tối ưu Giao diện (`OverlayUI`, `SecondaryBoardUI`) & Debounce Ghi Cấu hình

> **File:** `docs/optimization/04_UI_OVERLAY_IO_OPTIMIZATION.md`  
> **Phase:** Phase D  
> **Mục tiêu:** Giảm 75%–93% vùng nhớ đồ họa alpha-blending của `OverlayUI`, triệt tiêu chi phí dựng lại SVG toàn bàn ở `SecondaryBoardUI`, và loại bỏ hiện tượng ghi đĩa đồng bộ liên tiếp trên luồng GUI.

---

## 1. Thu gọn Cửa sổ `OverlayUI` Theo Đúng Vùng `bbox` (`ui/overlay.py`)

### Hiện trạng
- `OverlayUI._fit_virtual_desktop()` (`ui/overlay.py:23-30`) gộp tất cả các màn hình thành một cửa sổ `WA_TranslucentBackground` khổng lồ (ví dụ `1920×1080` = 8.3 MB hoặc đa màn hình `3840×2160` = 33.1 MB RGBA surface).
- Mỗi lần gọi `update_moves()` hoặc `clear_moves()`, Windows Desktop Window Manager (DWM) phải tổng hợp alpha trên toàn bộ màn hình, đồng thời dễ lệch tỷ lệ khi nối ngang 2 màn hình khác mức DPI (100% và 125%/150%).
- Trong `paintEvent()` (`dòng 54–68`), các đối tượng `QFont`, `QColor`, `QPen` được khởi tạo mới liên tục ở mỗi lần vẽ.

### Thiết kế cập nhật
1. **Đặt khung `OverlayUI` bám sát `bbox` bàn cờ (`set_target_bbox`):**
   - Thêm hằng số đệm `OVERLAY_MARGIN = 48` (đủ rộng để hiển thị trọn vẹn nhãn điểm số `+1.25` / `M3` nằm sát mép phải/dưới ô cờ mà không bao giờ bị cắt chữ).
   - Thêm phương thức `set_target_bbox(bbox: dict | None)`:
     ```python
     def set_target_bbox(self, bbox: dict | None) -> None:
         if not bbox:
             return
         m = self.OVERLAY_MARGIN
         target_rect = QRect(
             int(bbox["left"]) - m,
             int(bbox["top"]) - m,
             int(bbox["width"]) + m * 2,
             int(bbox["height"]) + m * 2,
         )
         if self.geometry() != target_rect:
             self.setGeometry(target_rect)
     ```
   - Trong `main.py`:
     - Ngay khi khởi tạo `overlay = OverlayUI(config["bbox"])`, áp dụng `set_target_bbox(config["bbox"])` trước `overlay.show()` và `overlay.enable_capture_exclusion()`.
     - Trong `AppCoordinator.on_settings_changed()`, khi `bbox_changed` là `True`, gọi `self.overlay.set_target_bbox(new_bbox)`.
   - Giữ lại `_fit_virtual_desktop()` làm fallback chỉ khi `bbox is None` (đảm bảo tương thích với các test khởi tạo `OverlayUI()` không tham số).
2. **Cache sẵn tài nguyên đồ họa Qt trong `OverlayUI.__init__`:**
   - Khởi tạo 1 lần:
     - `self._score_font = QFont("Segoe UI", 11, QFont.Bold)`
     - `self._arrow_colors = (...)`
     - `self._arrow_pens = tuple(QPen(c, 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin) for c in self._arrow_colors)`
     - `self._text_bg_pen` / `self._text_pen` (kèm viền tối nhẹ quanh chữ điểm số để đọc rõ trên cả ô trắng lẫn ô xanh).

---

## 2. Ngắt Xử lý Ngầm & Bộ Đệm `QPixmap` cho `SecondaryBoardUI` (`ui/secondary_board.py`)

### Hiện trạng
1. **Chạy ngầm lãng phí khi cửa sổ đang tắt:** Mặc định `secondary_board.enabled = false`, nhưng ở mọi nước đi, `main.py:66-68` và `117-118` vẫn gọi `secondary_board.update_board(fen, orientation)` → `ChessBoardWidget.set_position()` parse `chess.Board(fen)` và chạy vòng lặp ~40 lần `board.copy() + push() + board_fen()` tìm `last_move`.
2. **Dựng lại chuỗi XML SVG toàn bàn ở mỗi nước đi khi đang bật:** Tại `ChessBoardWidget.paintEvent()` (`dòng 317–335`), mỗi khi có nước đi mới (`self._dirty = True`), hàm gọi `chess.svg.board(...)` tạo chuỗi XML hàng chục KB (chứa đường cong vector của cả 32 quân cờ + 64 ô + chữ tọa độ) rồi nạp lại vào `QSvgRenderer` ngay trên luồng GUI.

### Thiết kế cập nhật

#### 2.1. Cơ chế Lazy Update khi cửa sổ đang ẩn (`not self.isVisible()`)
- Trong `SecondaryBoardUI`:
  - Lưu trữ trạng thái chờ nhẹ: `self._latest_fen`, `self._latest_orientation`, `self._latest_last_move`, `self._latest_moves`.
  - Trong `update_board(...)` và `update_analysis(...)`: nếu `not self.isVisible()`, **chỉ gán biến và return ngay lập tức (`O(1)`, 0 ms)**!
  - Trong `showEvent(event)`: nếu có dữ liệu chờ mới chưa đồng bộ xuống `self.board_widget` / `self.eval_bar`, mới thực hiện áp dụng và vẽ một lần duy nhất.

#### 2.2. Truyền trực tiếp `last_move` thay vì dò tìm vét cạn
- Sửa `ChessBoardWidget.set_position(self, fen: str, orientation: chess.Color | None = None, last_move: chess.Move | str | None = None)`:
  - Nếu `last_move` được truyền vào (từ `BoardSnapshot.last_move_uci`), dùng ngay lập tức mà không chạy vòng lặp `for m in self.board.legal_moves`.
  - Chỉ giữ vòng lặp dò tìm làm fallback khi `last_move is None` (đảm bảo tương thích 100% với toàn bộ bài test hiện có trong `tests/test_secondary_board.py` vốn gọi `set_position(fen)` chỉ với 1 tham số!).

#### 2.3. Thay `chess.svg.board` mỗi nước đi bằng Bộ đệm `QPixmap` (Board Grid + 12 Piece Sprites)
- Ở một kích thước cửa sổ `side` cố định:
  1. **Cache mặt bàn cờ trống (`_board_bg_pixmap`):** Vẽ 64 ô sáng/tối (`#eeeed2` / `#769656`), lề `#18181b` và nhãn tọa độ `a–h`, `1–8` bằng `QPainter` thuần vào 1 `QPixmap(side, side)` (chỉ vẽ lại khi `side` hoặc `orientation` thay đổi!).
  2. **Cache 12 sprite quân cờ (`_piece_pixmaps: dict[str, QPixmap]`):** Dùng `chess.svg.piece(chess.Piece.from_symbol(sym), size=sq_size)` rasterize sẵn **đúng 12 quân cờ (`P, N, B, R, Q, K, p, n, b, r, q, k`)** thành 12 `QPixmap` sắc nét có khử răng cưa theo tỷ lệ `devicePixelRatioF()` của màn hình (chỉ tạo lại khi người dùng kéo giãn đổi kích thước cửa sổ!).
  3. **Khi có nước đi mới (`paintEvent`):**
     - Vẽ `_board_bg_pixmap` (1 lệnh blit GPU).
     - Tô màu highlight 2 ô `last_move` và ô Vua đang bị chiếu `check_sq` (2 lệnh `fillRect`).
     - Đặt các `QPixmap` quân cờ lên tối đa 32 ô có quân (`board.piece_map()`).
     - Vẽ mũi tên và điểm số `_draw_arrows_and_scores()`.
  - **Hiệu quả:** Thời gian vẽ bàn cờ phụ mỗi nước đi giảm từ **~3.5–5.0 ms (sinh & parse XML SVG)** xuống **< 0.15 ms (blit Pixmap trên GPU)**!

---

## 3. Debounce Ghi File `config.json` & Tránh Ghi Thừa (`ui/control_panel.py`)

### Hiện trạng
- Mỗi lần bấm nút cộng/trừ trên `QSpinBox` (`time_ms`, `multipv`) hoặc đổi `QComboBox`, `_save_and_emit()` (`ui/control_panel.py:311-313`) gọi ngay `save_config()` đồng bộ trên luồng UI (tạo file `.tmp` + `os.replace` xuống ổ đĩa).
- Mỗi lần Resync phát tín hiệu `orientation_detected`, `apply_detected_side()` (`dòng 319–335`) luôn gọi `save_config()` kể cả khi hướng bàn cờ không hề thay đổi.

### Thiết kế cập nhật
1. **Tách bạch "Phản hồi Runtime tức thì" và "Ghi đĩa có Debounce (`300 ms`)":**
   - Trong `ControlPanelUI.__init__`:
     ```python
     self._save_timer = QTimer(self)
     self._save_timer.setSingleShot(True)
     self._save_timer.setInterval(300)
     self._save_timer.timeout.connect(self._flush_config_to_disk)
     self._config_dirty = False
     self._last_saved_snapshot: dict | None = None
     ```
   - Khi người dùng thay đổi điều khiển trên UI (`_save_and_emit`):
     1. Cập nhật `self._current_settings()` trong bộ nhớ và **`self.settings_changed.emit(dict(self.config))` ngay lập tức** (để Engine / Tracker đổi cấu hình 0 độ trễ).
     2. Đánh dấu `self._config_dirty = True` và khởi động lại `self._save_timer.start(300)` (nếu đang trong môi trường chạy app bình thường; hỗ trợ hàm `flush_config()` gọi ngay trong `closeEvent` để không bao giờ mất cấu hình khi đóng cửa sổ!).
   - *Lưu ý tương thích Unit Test:* Trong `tests/test_control_panel.py`, các bài test monkeypatch `control_panel_module.save_config` và kiểm tra `panel.config` ngay sau sự kiện. Vì `self.config` đã được chuẩn hóa qua `validate_config()` ngay trong `_save_and_emit()`, mọi `assert panel.config[...] == ...` và `emitted[-1][...]` đều đúng tức thì; đồng thời gọi `_flush_config_to_disk()` khi đóng cửa sổ (`closeEvent`).
2. **Chặn ghi thừa trong `apply_detected_side(side)` (`dòng 319–335`):**
   - Kiểm tra trước ở đầu hàm:
     ```python
     if (
         self.config.get("board_orientation") == side
         and self.config.get("selected_side") == side
         and self.config.get("lock_orientation") is False
     ):
         return
     ```
   - Nếu trạng thái đã khớp sẵn, thoát ngay `0 ms`, không đụng tới widget hay ổ đĩa!

---

## 4. Kế hoạch Kiểm thử (`tests/test_control_panel.py`, `tests/test_secondary_board.py`)

1. Kiểm tra `ControlPanelUI.time_ms`: xác nhận `minimum() == 1`, giá trị khởi tạo mặc định khi không truyền `engine_time_ms` là `1`.
2. Kiểm tra `apply_detected_side("white")` khi cấu hình đang sẵn là `"white"` và `lock_orientation=False`: xác nhận `save_config` **không bị gọi thừa**.
3. Kiểm tra `OverlayUI.set_target_bbox(bbox)`: xác nhận kích thước cửa sổ bằng đúng `(width + 2*margin, height + 2*margin)` và mũi tên quy đổi tọa độ `(start - origin)` vẫn khớp chính xác tâm ô.
4. Kiểm tra `SecondaryBoardUI` khi ẩn (`hide()`): cập nhật `update_board` + `update_analysis`, sau đó gọi `show()` và xác nhận bàn cờ cùng thanh `EvalBarWidget` hiển thị đầy đủ trạng thái mới nhất.
