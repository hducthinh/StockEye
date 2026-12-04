# Kế hoạch Tổng thể Cập nhật & Tối ưu Hiệu năng (Master Update Plan)

> **File:** `docs/PERFORMANCE_UPDATE_PLAN.md`  
> **Trạng thái:** Sẵn sàng triển khai (Ready for Implementation)  
> **Nhánh mục tiêu:** `feature/chess-ai-agent`  
> **Yêu cầu trọng tâm:** Tối ưu toàn diện pipeline CV – Tracker – Engine – UI và đặt **mặc định thời gian suy nghĩ `1 ms` cho Stockfish**.

---

## 1. Bối cảnh & Số liệu Baseline Thực tế

Qua kiểm tra mã nguồn và đo benchmark trực tiếp trên máy phát triển (với bộ kiểm thử `43 passed` hiện tại), hệ thống đang có 6 nút thắt hiệu năng và 4 rủi ro đồng bộ luồng:

1. **Chốt chặn cứng thời gian Stockfish:** Hệ thống đang đặt mặc định `20 ms` (`10 ms` trong `config.json`) và ép ngưỡng tối thiểu ở nhiều tầng: `max(10, ...)` tại `core/config.py`, `core/worker.py`, `QSpinBox.setRange(10, 50)` tại `ui/control_panel.py`, và `max(0.005, ...)` (`5 ms`) tại `core/engine_logic.py`. Do đó hiện không thể cấu hình `1 ms` nếu không cập nhật đồng bộ cả 6 điểm trong code và bộ test.
2. **`BoardCapture.changed_squares` quá nặng khi nhàn rỗi (~19.9 ms/frame):** Lớn hơn chu kỳ `16.67 ms` của `60 FPS` do chạy 128 lần `cv2.Canny` + `cvtColor` mỗi frame trên cả ảnh tham chiếu tĩnh lẫn ảnh mới.
3. **`TemplateRecognizer` tính toán lặp hàng nghìn lần khi Resync (~216–600 ms):** Nạp 36 ảnh mẫu chưa khử trùng lặp và tính lại biên Canny/ép kiểu `float32` cho cả mẫu tĩnh lẫn ô đang xét ở từng cặp so khớp.
4. **Cấp phát bản sao `chess.Board` và parse FEN dư thừa:** `LegalMoveResolver` copy bàn cờ ~40 lần mỗi nước đi; cùng một chuỗi `fen` bị khởi tạo lại thành `chess.Board` ở 4 nơi khác nhau; `SecondaryBoardUI` vẫn xử lý logic bàn cờ ngay cả khi đang ẩn.
5. **`OverlayUI` phủ toàn bộ Virtual Desktop & Ghi đĩa đồng bộ trên luồng GUI:** Gây tốn băng thông compositing của Windows DWM và tạo độ khựng UI khi bấm liên tiếp `QSpinBox` hoặc khi tự nhận diện hướng bàn cờ.
6. **Thiếu khóa đồng bộ trên `BoardCapture` & `CaptureWorker` không ngủ khi Pause:** Dễ gây đọc lệch tọa độ khi đổi preset/xoay bàn cờ và tiêu thụ CPU/RAM vô ích khi đã tạm dừng.

---

## 2. Kiến trúc Luồng Dữ liệu Sau Cập nhật (Sub-5ms Pipeline)

```mermaid
flowchart LR
    subgraph CaptureThread["CaptureWorker (Adaptive 60/15 FPS, Event Pause)"]
        Grab["MSS Grab (bbox)"] --> Packet["FramePacket (BGR)"]
    end

    subgraph TrackerThread["BoardTrackingWorker"]
        Packet --> FastDiff["Fast Vectorized Diff (~0.4ms idle)"]
        FastDiff -- "2-4 ô đổi" --> Bitmask["Bitmask LegalMoveResolver (~0.02ms)"]
        FastDiff -- ">4 ô / Resync" --> CachedRec["Precomputed TemplateRecognizer (~10ms)"]
        Bitmask --> State["BoardState (push + move_stack)"]
        CachedRec --> State
    end

    subgraph EngineThread["EngineWorker (Stockfish Default 1ms)"]
        State -- "Snapshot (rev, fen, moves, game_id)" --> SF["Stockfish 19 UCI (movetime=1ms, Hash=64)"]
    end

    subgraph GUIThread["Main / UI Thread"]
        SF -- "Top MultiPV (~1.7ms)" --> Overlay["Bbox-Scoped OverlayUI"]
        SF -- "Chỉ cập nhật khi hiển thị" --> SecBoard["Pixmap-Cached SecondaryBoardUI"]
        Panel["ControlPanelUI (Debounced Config I/O)"] -.-> EngineThread
    end
```

---

## 3. Lộ trình Triển khai theo 5 Phase (Thứ tự Thực thi)

### Phase A — Cập nhật Stockfish Mặc định `1 ms` & Tối ưu Giao tiếp UCI
- **Tài liệu đặc tả:** [optimization/01_STOCKFISH_1MS_ENGINE.md](optimization/01_STOCKFISH_1MS_ENGINE.md)
- **Phạm vi file:**
  - `core/config.py` (dòng `32`, `117–118`, `141`)
  - `config.json` (dòng `33`)
  - `core/engine_logic.py` (dòng `19–79`)
  - `core/worker.py` (dòng `23–27`, `293–345`)
  - `ui/control_panel.py` (dòng `76–80`)
  - `tests/test_config.py`, `tests/test_engine_worker.py`
- **Thay đổi chính:**
  1. Đặt `DEFAULT_CONFIG["engine_time_ms"] = 1` và cập nhật `config.json` về `"engine_time_ms": 1`.
  2. Mở dải hợp lệ `engine_time_ms` thành `[1, 500]` ms tại `validate_config()`, `_migrate()`, `EngineWorker.update_settings()` và `ControlPanelUI.time_ms`.
  3. Hạ ngưỡng sàn tại `ChessEngine.analyse()` từ `max(0.005, ...)` xuống `max(0.001, time_ms / 1000.0)` (tương ứng đúng `go movetime 1`).
  4. Cấu hình Stockfish `{"Threads": threads, "Hash": 64}`, truyền định danh ván cờ `game=game_id` (chỉ xóa Hash khi sang ván/puzzle mới), giới hạn cờ parse `info=chess.engine.INFO_SCORE | chess.engine.INFO_PV` và giữ lịch sử nước đi (`move_stack`) để nhận diện hòa lặp 3 lần.
- **Kỳ vọng:** Thời gian phản hồi thực tế của Stockfish đạt **~1.7 ms** (gồm cả IPC pipe Windows), giữ ấm bảng băm Transposition Table giữa các nước đi.

---

### Phase B — Tối ưu Thị giác Máy tính (`BoardCapture`, `TemplateRecognizer`) & `CaptureWorker`
- **Tài liệu đặc tả:** [optimization/02_VISION_CAPTURE_PIPELINE.md](optimization/02_VISION_CAPTURE_PIPELINE.md)
- **Phạm vi file:**
  - `core/capture.py` (dòng `67–311`)
  - `core/worker.py` (dòng `40–176`, `195–268`)
  - `main.py` (dòng `258–260`, kết nối trạng thái Pause tới cả `CaptureWorker`)
  - `tests/test_capture.py`
- **Thay đổi chính:**
  1. **Đồng bộ hóa `BoardCapture`:** Dùng `RLock` bảo vệ nhất quán `bbox`, `sq_width`, `sq_height`, `orientation` thông qua snapshot bất biến `GeometrySnapshot`.
  2. **Tăng tốc `changed_squares()`:**
     - Bước 1: Kiểm tra nhanh `cv2.absdiff` toàn khung hình / từng ô bằng slicing mảng NumPy. Nếu không có ô nào vượt ngưỡng sơ bộ `pixel_ratio`, thoát sớm trong **~0.4 ms** (không gọi `Canny`).
     - Bước 2: Lưu cache biên Canny của ảnh tham chiếu (`_reference_edges`) ngay khi nhận diện xong, chỉ tính `Canny` mới trên đúng các ô có thay đổi pixel.
  3. **Tăng tốc `TemplateRecognizer`:**
     - Khử trùng lặp mẫu quân giống hệt nhau trong `reload()` (từ 36 ảnh xuống tối đa 24 ảnh theo `(piece_type, square_color)`).
     - Tiền tính toán toàn bộ đặc trưng tĩnh của mẫu (`masked_float`, `mean_lum`, `edges`, `dilated_edges`, `edge_count`) vào dataclass `CompiledTemplate`.
     - Tính đặc trưng của ô `candidate` đúng 1 lần mỗi ô (tái sử dụng `edges` từ bước kiểm tra ô trống) và chỉ khớp với nhóm mẫu cùng màu ô sáng/tối `(row + col) % 2`.
  4. **Ngủ thực sự khi Pause & Adaptive FPS cho `CaptureWorker`:**
     - Bổ sung `threading.Event` để `CaptureWorker` dừng chụp hoàn toàn (0% CPU) khi `paused=True`.
     - Chạy `60 FPS` khi đang có chuyển động trên bàn cờ và tự hạ xuống `15 FPS` sau `2.5s` đứng yên; bỏ phát tín hiệu `*_latency` khi không có listener.

---

### Phase C — Tối ưu `BoardState` & Bitmask `LegalMoveResolver`
- **Tài liệu đặc tả:** [optimization/03_TRACKER_BITMASK_STATE.md](optimization/03_TRACKER_BITMASK_STATE.md)
- **Phạm vi file:**
  - `core/tracker.py` (dòng `19–110`, `112–228`)
  - `core/worker.py` (dòng `75–81`, `215–267`)
  - `main.py` (dòng `60–96`)
  - `tests/test_tracker.py`
- **Thay đổi chính:**
  1. Thay `changed_squares_for_move()` sang hàm `move_changed_mask(board, move) -> chess.Bitboard` tính bằng phép OR bit 64-bit trong `O(1)`, loại bỏ 100% lệnh `board.copy()` và vòng lặp 64 ô.
  2. Nâng cấp `reconcile_from_starting_board()` dùng `board.push(m)` / `board.pop()` tại chỗ + bảng `visited` lưu khóa Zobrist (`board._transposition_key()`) + so khớp trực tiếp bitboard quân cờ thay vì sinh chuỗi `board_fen()`.
  3. Mở rộng dữ liệu sự kiện bàn cờ (`BoardUpdatePayload` hoặc tham số signal) mang sẵn `fen`, `turn`, `last_move_uci`, `game_id`, giúp `AppCoordinator`, `SecondaryBoardUI` và `EngineWorker` không phải parse lại `chess.Board(fen)` hay dò ngược `last_move`.

---

### Phase D — Tối ưu Giao diện (`OverlayUI`, `SecondaryBoardUI`) & Debounce Ghi File Cấu hình
- **Tài liệu đặc tả:** [optimization/04_UI_OVERLAY_IO_OPTIMIZATION.md](optimization/04_UI_OVERLAY_IO_OPTIMIZATION.md)
- **Phạm vi file:**
  - `ui/overlay.py` (toàn bộ 84 dòng)
  - `ui/secondary_board.py` (dòng `124–340`, `512–559`)
  - `ui/control_panel.py` (dòng `76–80`, `136–142`, `311–335`)
  - `main.py` (dòng `136–138`, `208–216`)
  - `tests/test_control_panel.py`, `tests/test_secondary_board.py`
- **Thay đổi chính:**
  1. **`OverlayUI` theo vùng `bbox`:** Đặt khung cửa sổ overlay bao vừa khít `bbox` (+ padding `48 px` cho nhãn điểm số) thay vì toàn bộ Virtual Desktop; cập nhật lại vị trí khi đổi preset/bbox; khởi tạo sẵn `QFont`, `QPen`, `QColor` một lần.
  2. **Lazy-update & Pixmap Cache cho `SecondaryBoardUI`:**
     - Khi cửa sổ đang ẩn (`not isVisible()`), chỉ lưu biến trạng thái nhẹ (`_pending_fen`, `_pending_moves`, `_pending_last_move`), hoàn toàn không parse cờ hay dựng hình; chỉ đồng bộ khi mở cửa sổ (`showEvent`).
     - Thay việc sinh chuỗi XML `chess.svg.board()` toàn bàn ở mỗi nước đi bằng bộ đệm **1 `QPixmap` nền bàn cờ 8×8 + 12 `QPixmap` quân cờ** (chỉ rasterize lại khi đổi kích thước cửa sổ `resizeEvent`).
  3. **Debounce I/O `save_config`:**
     - Dùng `QTimer` single-shot `300 ms` trên `ControlPanelUI` để gom các thao tác chỉnh `QSpinBox`/`QComboBox` liên tiếp thành 1 lần ghi đĩa duy nhất (trong khi signal `settings_changed` tới RAM của worker vẫn phản hồi tức thì).
     - Trong `apply_detected_side()`, kiểm tra nếu hướng bàn cờ và trạng thái khóa không đổi thì bỏ qua hoàn toàn `save_config()`.

---

### Phase E — Hiệu chỉnh Kiến trúc nền cho Chess AI Agent (Chuẩn bị trước Phase 1–7 của `PLAN.md`)
- **Tài liệu đặc tả:** [optimization/05_AI_ARCHITECTURE_REFINEMENTS.md](optimization/05_AI_ARCHITECTURE_REFINEMENTS.md)
- **Phạm vi tài liệu & thiết kế liên quan:**
  - `docs/ai/ARCHITECTURE.md`, `docs/ai/MODEL_DESIGN.md`, `docs/ai/COMPUTER_VISION.md`
- **Thay đổi chính:**
  1. Quy chuẩn hóa cơ chế xác minh sau thao tác chuột (Post-Action Verification) đọc frame qua hàng đợi/event từ `CaptureWorker` thay vì gọi `mss.grab()` trực tiếp từ luồng chuột.
  2. Chuẩn hóa quy tắc đối xứng góc nhìn (Perspective Flip) cho cả tensor bàn cờ lẫn chỉ số nước đi `[0..1967]`, tách 4 kênh quyền nhập thành độc lập (tăng tensor đầu vào lên `20×8×8` hoặc giữ `18×8×8` gọn sạch), mở rộng cổ chai Value Head từ `1` lên `4` kênh và loại bỏ `Dropout` ở Value Head.
  3. Chọn **ONNX Runtime (`onnxruntime`)** làm runtime suy luận mặc định trên Desktop CPU thay vì phụ thuộc trực tiếp vào `torch` khi đóng gói `.exe`.

---

## 4. Ma trận Tổng hợp File Cần Cập nhật

| File | Phase | Mức độ thay đổi | Nội dung tóm tắt |
|---|:---:|:---:|---|
| `config.json` | A | Nhỏ | Đổi `"engine_time_ms": 1` |
| `core/config.py` | A | Nhỏ | `DEFAULT_CONFIG["engine_time_ms"] = 1`, mở dải validate/migrate `[1, 500]` ms |
| `core/engine_logic.py` | A | Trung bình | Mặc định `time_ms=1`, `Limit(time>=0.001)`, `Hash=64`, `game_id`, `INFO_SCORE \| INFO_PV`, hỗ trợ `board` có `move_stack` |
| `core/capture.py` | B | Lớn | `RLock` + `GeometrySnapshot`, fast-path + cached Canny cho `changed_squares`, `CompiledTemplate` khử trùng lặp cho `TemplateRecognizer` |
| `core/worker.py` | A, B, C | Trung bình | Mở dải `1 ms` ở `EngineWorker`, `Event` pause & Adaptive FPS ở `CaptureWorker`, cache `_reference_edges`, truyền `last_move` & `game_id` |
| `core/tracker.py` | C | Trung bình | Bitmask `O(1)` cho `LegalMoveResolver`, `push/pop` + Zobrist `visited` cho `reconcile_from_starting_board` |
| `ui/overlay.py` | D | Trung bình | Đặt geometry bám sát `bbox` (+ padding), cache `QFont`/`QPen`/`QColor` |
| `ui/secondary_board.py` | D | Lớn | Ngắt cập nhật khi ẩn, nhận `last_move` trực tiếp, cache `QPixmap` bàn cờ + 12 quân cờ |
| `ui/control_panel.py` | A, D | Trung bình | `time_ms.setRange(1, 500)` mặc định `1 ms`, `QTimer` debounce ghi đĩa `300 ms`, chặn ghi thừa ở `apply_detected_side` |
| `main.py` | B, C, D | Nhỏ | Nối `pause_changed` vào `CaptureWorker`, cập nhật khung `OverlayUI` khi đổi `bbox`, truyền payload mới |
| `tests/test_*.py` | A–D | Trung bình | Cập nhật `test_config.py` cho `1 ms`, bổ sung test hiệu năng/đúng đắn cho bitmask, template cache, overlay bbox và debounce config |

---

## 5. Quy trình Kiểm thử & Tiêu chí Nghiệm thu (Definition of Done)

1. **Tương thích ngược & Đúng đắn 100%:** Toàn bộ `43` bài test hiện hành (sau khi cập nhật kỳ vọng `engine_time_ms = 1` trong `tests/test_config.py`) cùng các bài test mới phải vượt qua 100% (`python -m pytest -q`).
2. **Xác nhận mặc định Stockfish `1 ms`:**
   - Khi xóa hoặc tạo mới `config.json`, `load_config()["engine_time_ms"] == 1`.
   - Giao diện `ControlPanelUI` hiển thị `Stockfish: 1 ms` và cho phép chỉnh từ `1 ms` trở lên.
   - `ChessEngine.analyse()` thực thi lệnh UCI `go movetime 1` và trả về đủ `MultiPV` hợp lệ trong `< 3 ms` trên máy local.
3. **Đạt ngưỡng SLA Hiệu năng:**
   - `changed_squares` trên bàn cờ tĩnh: **≤ 1.0 ms / frame**.
   - `recognize_board_auto` trên bàn cờ 32 quân: **≤ 20 ms / lần**.
   - CPU của tiến trình khi bấm Pause (`Phím 4`): **< 0.5%**.
