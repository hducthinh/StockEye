# Báo cáo Kỹ thuật Triển khai & Kiểm chứng Hiệu năng — StockEye (Phases A → E)

> **File:** `docs/IMPLEMENTATION_REPORT.md`  
> **Trạng thái:** Đã hoàn tất triển khai & Nghiệm thu 100% (Verified & Benchmarked)  
> **Nhánh phát triển:** `feature/chess-ai-agent`  
> **Cấu hình mặc định mới:** `engine_time_ms = 1` (`1 ms` cho Stockfish 19, `Hash = 64 MB`)  
> **Tài liệu liên quan:** [README.md](README.md) | [PERFORMANCE_UPDATE_PLAN.md](PERFORMANCE_UPDATE_PLAN.md) | [01_STOCKFISH_1MS_ENGINE.md](optimization/01_STOCKFISH_1MS_ENGINE.md) | [02_VISION_CAPTURE_PIPELINE.md](optimization/02_VISION_CAPTURE_PIPELINE.md) | [03_TRACKER_BITMASK_STATE.md](optimization/03_TRACKER_BITMASK_STATE.md) | [04_UI_OVERLAY_IO_OPTIMIZATION.md](optimization/04_UI_OVERLAY_IO_OPTIMIZATION.md) | [05_AI_ARCHITECTURE_REFINEMENTS.md](optimization/05_AI_ARCHITECTURE_REFINEMENTS.md)

---

## 1. Tổng quan Mục tiêu & Phạm vi Thực thi

Đợt nâng cấp này thực hiện trọn vẹn lộ trình **5 Phase (Phase A → Phase E)** theo [PERFORMANCE_UPDATE_PLAN.md](PERFORMANCE_UPDATE_PLAN.md), giải quyết triệt để các nút thắt độ trễ và đồng bộ luồng trên toàn bộ pipeline **Capture → Vision → Tracker → Stockfish UCI → PyQt5 UI**, đồng thời chuẩn hóa nền tảng kiến trúc cho **Chess AI Agent**:

1. **Phase A — Stockfish 19 mặc định `1 ms` & Tối ưu giao thức UCI:** Gỡ bỏ hoàn toàn các chốt chặn sàn cũ (`20 ms` / `10 ms` / `5 ms`), đưa mặc định hệ thống về đúng **`1 ms`** (`Limit(time=0.001)`), mở dải tùy chỉnh `[1, 500] ms`, cấp `Hash = 64 MB`, quản lý bảng băm ấm theo `game_id`, tối giản cờ phân tích `INFO_SCORE | INFO_PV`, và xử lý triệt để race condition xóa bảng băm lười (`lazy TT clear`) của Stockfish 19 khi chuyển ván mới (`ucinewgame`) ở ngân sách `1 ms`.
2. **Phase B — Tăng tốc Thị giác Máy tính & Điều tiết Luồng Chụp:** Bảo vệ an toàn đa luồng cho `BoardCapture` bằng `RLock` + `GeometrySnapshot`; rút ngắn `changed_squares()` xuống dưới `0.07 ms` khi bàn cờ tĩnh nhờ kiểm tra chuẩn vô cùng SIMD (`cv2.NORM_INF`) và `ReferenceFrameCache`; khử trùng lặp mẫu quân cờ `36 → 24` (`CompiledTemplate`) kết hợp lọc chẵn lẻ màu ô bất biến `(row + col) % 2`; bổ sung chế độ ngủ `0% CPU` khi Pause (`threading.Event`) và Adaptive FPS (`60 FPS` khi hoạt động / `20 FPS` sau `2.5s` nhàn rỗi).
3. **Phase C — Giải nước đi Bitmask 64-bit `O(1)` & Luồng Trạng thái Không Parse Lặp:** Thay thế việc nhân bản `chess.Board` ~40 lần/frame bằng phép toán bitmask `move_changed_bb()` trong `O(1)`; nâng cấp khôi phục khai cuộc `reconcile_from_starting_board()` bằng duyệt tại chỗ `push/pop` kèm cắt tỉa bảng băm Zobrist (`_transposition_key()`) và chữ ký 8-bitboard; đóng gói `BoardSnapshot` truyền xuyên suốt từ `BoardTrackingWorker` sang `AppCoordinator` và `EngineWorker` mà không khởi tạo lại `chess.Board(fen)` dư thừa.
4. **Phase D — Thu gọn Vùng DWM `OverlayUI`, Cache `QPixmap` & Debounce Ghi Cấu hình:** Giới hạn cửa sổ trong suốt `OverlayUI` bám sát `bbox` bàn cờ (`+48 px` lề mỗi cạnh), giảm **83.67%** diện tích pixel alpha-blending trên hệ thống đa màn hình; thay thế việc sinh lại XML `chess.svg.board()` mỗi nước đi trên `SecondaryBoardUI` bằng bộ đệm `QPixmap` HiDPI (1 nền bàn cờ + 12 sprite quân cờ) kèm cơ chế hoãn tính toán khi cửa sổ ẩn; gom các thao tác chỉnh cấu hình liên tiếp trên `ControlPanelUI` bằng `QTimer` debounce `300 ms`.
5. **Phase E — Hiệu chỉnh Kiến trúc Chess AI Agent (`docs/ai/`):** Quy chuẩn hóa nguyên tắc **Single-Thread `mss` Ownership** cho bước xác minh sau click chuột, chuẩn hóa đối xứng hàng nước đi `canonicalize_uci` khi tới lượt Đen, tách quyền nhập thành không gian nửa bàn cờ trên Planes 13–14 (`18×8×8`), mở rộng Value Head từ `1` lên `4` kênh (bỏ `Dropout`), và chọn **ONNX Runtime (`onnxruntime`)** làm runtime suy luận mặc định trên Desktop CPU.

---

## 2. Bảng Đối chiếu Hiệu năng Trước vs Sau (Đo Thực tế trên Máy)

Số liệu dưới đây được đo trực tiếp bằng script benchmark tự động trên máy phát triển Windows (`Python 3.14.8`, `OpenCV`, `PyQt5`, `Stockfish 19` NNUE `nn-1a298aa575a0.nnue`, kích thước vùng bàn cờ chuẩn `728×728` / `727×727` trên Virtual Desktop `3840×1080`) sau giai đoạn khởi động làm ấm (warmup):

| Hạng mục Đo lường | Baseline Kế hoạch / Thuật toán Cũ | Sau Tối ưu (Trung bình / Trung vị) | Phân vị `p95` / `Min` | Mức Cải thiện & Đánh giá SLA |
|---|---|---|---|---|
| **Thời gian nghĩ Stockfish mặc định (`engine_time_ms`)** | `20 ms` (`10 ms` trong `config.json`), sàn cứng `10 ms` / `5 ms` | **`1 ms`** (`Limit(time=0.001)`), dải `[1, 500] ms` | — | Đạt chuẩn yêu cầu mặc định **`1 ms`** trên toàn bộ 6 tầng |
| **Stockfish 19 `analyse` (`1 ms`, `MultiPV=3`, ấm `game_id`, `Hash=64`)** | `~12 – 25 ms` (ở sàn cũ `10–20 ms`, `INFO_ALL`, `Hash=16`) | **`1.93 ms` / `1.89 ms`** | `p95: 2.68 ms` / `min: 1.17 ms` | **Nhanh hơn ~6–12×** — Đạt SLA `< 3.0 ms`, trả đủ 3 PV hợp lệ |
| **Stockfish 19 `analyse` (`1 ms`, `MultiPV=4`, ấm `game_id`, `Hash=64`)** | `~14 – 28 ms` | **`1.82 ms` / `1.79 ms`** | `p95: 2.46 ms` / `min: 1.11 ms` | **Nhanh hơn ~8–15×** — Đạt SLA `< 3.0 ms`, trả đủ 4 PV hợp lệ |
| **Stockfish 19 `analyse` ván/puzzle mới (`game_id` tăng, xóa `64 MB` TT)** | Tỷ lệ ~35% bị hụt `seldepth=0` nếu không xử lý lazy TT clear | **`10.15 ms` / `10.01 ms`** (gồm xóa `64 MB` RAM + retry an toàn) | `p95: 12.02 ms` / `min: 7.37 ms` | **100% (`30/30` ván mới)** tìm đúng `M1` (`h5f7#`) & trả đủ MultiPV |
| **`BoardCapture.changed_squares` — Bàn cờ đứng yên (`728×728`)** | `19.89 ms` (`27.20 ms` đo trực tiếp hàm cũ trên cùng máy) | **`0.067 ms` / `0.062 ms`** | `p95: 0.095 ms` / `min: 0.058 ms` | **Nhanh hơn 299× – 408×** — Vượt xa SLA `≤ 1.0 ms` |
| **`BoardCapture.changed_squares` — Nước đi 2 ô (`e2→e4`, cache ấm)** | `19.89 ms` (`27.20 ms` đo hàm cũ) | **`1.49 ms` / `1.41 ms`** (`1.66 ms` khi cache lạnh) | `p95: 2.10 ms` / `min: 1.04 ms` | **Nhanh hơn 13.4× – 18.3×** — Chỉ chạy Canny trên đúng 2 ô đổi |
| **Số lượng mẫu `TemplateRecognizer` sau khử trùng lặp** | `36` ảnh mẫu thô / mỗi preset (`standard`, `puzzle`) | **`24` `CompiledTemplate`** (`12` ô sáng + `12` ô tối, `12` phép so/ô) | — | Giảm **33.3%** bộ nhớ mẫu, giảm **66.7%** số phép so khớp mỗi ô (`36 → 12`) |
| **`TemplateRecognizer.recognize_board_auto` (`728×728`, đủ 32 quân)** | `216.27 – 613.19 ms` | **`15.20 ms` / `15.09 ms`** | `p95: 16.58 ms` / `min: 13.95 ms` | **Nhanh hơn 14.2× – 40.3×** — Đạt SLA `≤ 20 ms`, chính xác 100% Trắng & Đen |
| **`LegalMoveResolver.resolve` — Thế xuất phát (20 nước hợp lệ)** | `1.055 ms` | **`0.034 ms` / `0.031 ms`** | `p95: 0.047 ms` / `min: 0.030 ms` | **Nhanh hơn 31.5×** — `0` lần gọi `board.copy()` |
| **`LegalMoveResolver.resolve` — Thế phức tạp KiwiPete (48 nước hợp lệ)** | `2.94 ms` (đo hàm copy-board cũ trên KiwiPete) | **`0.083 ms` / `0.074 ms`** | `p95: 0.132 ms` / `min: 0.067 ms` | **Nhanh hơn 35.6×** — Khớp tuyệt đối 48/48 nước hợp lệ |
| **`reconcile_from_starting_board` — Khôi phục 4 ply có hoán vị** | Duyệt cây copy chuỗi `board_fen()` không cắt tỉa | **`6.16 ms` / `5.75 ms`** | `p95: 8.04 ms` / `min: 4.99 ms` | So khớp tuple 8-bitboard + cắt tỉa khóa Zobrist |
| **Diện tích bề mặt `OverlayUI` (`bbox 727×727` + lề `48 px` = `823×823`)** | `3840×1080` (`4,147,200 px` = `15.82 MB` RGBA) | **`677,329 px` (`2.58 MB` RGBA)** | — | **Giảm 83.67%** tải DWM (`-67.34%` so với 1 màn `1080p`, `-91.83%` so với `4K`) |
| **Vẽ `ChessBoardWidget` (`340×340`, 32 quân + highlight + 4 mũi tên)** | `8.14 ms` / `7.78 ms` (`chess.svg.board` XML + `QSvgRenderer`) | **`1.15 ms` / `0.92 ms`** (`0.00 ms` khi cửa sổ ẩn) | `p95: 2.09 ms` / `min: 0.70 ms` | **Nhanh hơn 7.1× – 8.4×** (blit `QPixmap` trực tiếp) |
| **Tổng độ trễ End-to-End 1 nước đi thường (Diff + Resolve + SF `1 ms`)** | `~33 – 45 ms` | **`~3.40 ms`** (`1.49 + 0.034 + 1.89 ms`) | — | **Nhanh hơn ~10× – 13×**, nhỏ hơn 1/4 chu kỳ quét màn hình `60 Hz` |

---

## 3. Chi tiết Kỹ thuật theo Từng Phân hệ & Tập tin

### 3.1. Phân hệ Cấu hình & Động cơ Stockfish 19 (Phase A)
- **[config.json](../config.json) & [core/config.py](../core/config.py):**
  - Đặt `DEFAULT_CONFIG["engine_time_ms"] = 1` và cập nhật `config.json` về `"engine_time_ms": 1` (bảo toàn nguyên vẹn tọa độ `bbox` và các preset hiện hữu của người dùng).
  - Cập nhật `_migrate()` và `validate_config()`: quy đổi mượt cấu hình cũ `time_limit` (giây → mili-giây), mặc định trả về `1` khi khuyết tham số, và mở dải kẹp hợp lệ lên `[1, 500] ms`.
- **[core/engine_logic.py](../core/engine_logic.py) (`ChessEngine`):**
  - Khởi tạo UCI với `hash_mb: int = 64` (`{"Threads": target_threads, "Hash": target_hash}`, kèm cơ chế fallback sang `{"Threads": ...}` cho mock engine trong kiểm thử).
  - Nâng cấp `analyse(fen, multipv=3, time_ms=1, board=None, game_id=0)`:
    - Hạ sàn thời gian từ `0.005s` xuống `chess.engine.Limit(time=max(0.001, int(time_ms) / 1000.0))`.
    - Nhận trực tiếp đối tượng `board` có đầy đủ lịch sử `move_stack` (nhận biết chính xác luật hòa lặp 3 lần / 50 nước mà không phải parse lại chuỗi `fen`), truyền `game=game_id` và lọc `info=chess.engine.INFO_SCORE | chess.engine.INFO_PV`.
    - **Xử lý an toàn Race Condition `ucinewgame` ở `1 ms`:** Trong Stockfish 19, khi `game_id` thay đổi, lệnh `ucinewgame` trì hoãn việc xóa bảng băm `64 MB` vào bên trong lệnh `go movetime 1` đầu tiên. Nếu tác vụ xóa RAM chiếm trọn `1 ms`, Stockfish dừng sớm ở `seldepth=0` và trả về duy nhất nước gốc đầu tiên có điểm `Cp(0)`. `ChessEngine.analyse` tự động phát hiện trạng thái hụt biên này và thực hiện đúng **1 lần truy vấn lại** trên cùng `game_id` (lúc này bảng băm đã sạch nên hoàn tất Depth 5–8 chỉ trong `~1.8 ms`), bảo đảm độ chính xác 100% ngay cả ở các màn Puzzle Rush chuyển liên tục.

### 3.2. Phân hệ Thị giác Máy tính & Điều tiết Chụp Màn hình (Phase B)
- **[core/capture.py](../core/capture.py) (`BoardCapture`, `ReferenceFrameCache`, `TemplateRecognizer`):**
  - **An toàn đa luồng:** Bổ sung dataclass bất biến `GeometrySnapshot` và nâng cấp `BoardCapture._lock` lên `threading.RLock()` bao bọc toàn bộ các phương thức `set_geometry`, `set_orientation`, `geometry_snapshot`, `open`, `close`, `get_board_image`, `square_name`, `square_center`.
  - **Lọc biến động 2 tầng & Cache biên Canny (`ReferenceFrameCache`):**
    1. *Fast-path toàn bàn cờ:* Dùng hàm C++ SIMD `cv2.norm(reference, current, cv2.NORM_INF) <= noise_floor` thoát ngay trong **`0.067 ms`** khi bàn cờ đứng yên.
    2. *Fast-path từng ô & Cache tham chiếu:* Tính `cv2.absdiff` một lần cho toàn bàn, cắt lát theo tọa độ 64 ô tính sẵn (`16%` lề trong), bỏ qua hoàn toàn `cv2.Canny` ở các ô tĩnh, dùng phép OR bit 3 kênh `(d0 > T) | (d1 > T) | (d2 > T)` thay cho `np.max(..., axis=2)`, và lưu lười biên Canny của ảnh tham chiếu qua `ReferenceFrameCache.get_edge(idx)`.
  - **Tiền biên dịch & Khử trùng lặp mẫu (`CompiledTemplate`):**
    - Trong `reload()`, phân tích hậu tố `{piece}_{row}_{col}.png` để xác định màu nền bất biến `square_parity = (row + col) % 2`, khử các mẫu trùng lặp (`MAD < 2.0`) từ **`36` xuống `24` mẫu** cho cả hai chế độ `standard` và `puzzle`, đồng thời tiền tính toán mặt nạ, độ sáng trung bình, biên Canny và biên giãn nở (`cv2.dilate`).
    - Trong `classify_square_details()`, lọc sớm các ô trống phẳng qua độ chênh biên độ xám `cv2.minMaxLoc` + tỷ lệ biên Canny, đối chiếu trực tiếp bằng `cv2.norm(..., cv2.NORM_L1, mask=...)` và `cv2.bitwise_and` chỉ với `12` mẫu khớp `square_parity`.
- **[core/worker.py](../core/worker.py) (`CaptureWorker`):**
  - Bổ sung `self._active_event = threading.Event()` và `set_paused(paused)`: khi tạm dừng (Phím `4`), luồng chụp ngủ hoàn toàn ở mức **0% CPU** và không gọi `get_board_image()`; tự mở khóa an toàn khi gọi `stop()`.
  - Cơ chế **Adaptive FPS**: chạy tốc độ tối đa `60 FPS` trong cửa sổ `2.5 giây` sau khi khởi động, Resync hoặc có biến động cờ (`notify_activity()`), và tự động hạ nhịp xuống `20 FPS` khi bàn cờ tĩnh để tiết kiệm tài nguyên.
  - Chặn phát tín hiệu đo lường (`capture_latency`, `tracking_latency`, `engine_latency`) khi `self.receivers(...) == 0`.

### 3.3. Phân hệ Giải Nước đi Bitmask & Quản lý Trạng thái (Phase C)
- **[core/tracker.py](../core/tracker.py) (`move_changed_bb`, `LegalMoveResolver`, `BoardState`, `BoardSnapshot`):**
  - Hàm `move_changed_bb(board, move) -> int` xác định tập ô biến đổi bằng phép OR bit 64-bit `chess.BB_SQUARES` trong thời gian hằng số `O(1)` cho mọi loại nước đi: đi thường / ăn quân / phong cấp (`2` bit), bắt Tốt qua đường En Passant (`3` bit), và nhập thành cánh Vua / cánh Hậu (`4` bit). Giữ hàm wrapper `changed_squares_for_move()` tương thích ngược 100%.
  - Hàm `reconcile_from_starting_board()` và `BoardState._reconcile_with_history()` sử dụng chữ ký 8 bitboard (`_board_piece_signature`), kiểm tra sớm `popcount(diff_bb)`, thao tác `push/pop` tại chỗ và bảng nhớ khóa băm Zobrist `board._transposition_key()` theo độ sâu còn lại — chỉ nhân bản `chess.Board` đúng 1 lần khi khớp đích.
  - Bổ sung `BoardState.game_id` (giữ nguyên khi `push()` hoặc `resync()` nối tiếp lịch sử 1 nước; tự tăng `+= 1` khi sang ván mới / màn Puzzle mới) và phương thức `snapshot()` xuất `BoardSnapshot` bất biến.
- **[core/worker.py](../core/worker.py) & [main.py](../main.py) (`BoardTrackingWorker`, `EngineWorker`, `AppCoordinator`):**
  - `BoardTrackingWorker` phát đồng thời `snapshot_updated(BoardSnapshot)` (cho luồng chính tối ưu) và `board_updated(revision, fen)` (đảm bảo tương thích ngược tuyệt đối).
  - `AppCoordinator.on_board_snapshot()` sử dụng trực tiếp `snapshot.is_valid`, `snapshot.turn`, `snapshot.last_move_uci`, `snapshot.board_copy` và `snapshot.game_id` mà **không gọi lại `chess.Board(fen)`** trên luồng điều phối hay luồng Engine.
  - **Đồng bộ khóa hướng tạm thời (`lock_orientation`) khi cầm quân Đen / đổi ván mới:** Tách bạch khóa vĩnh viễn (`permanent_lock_orientation`) với khóa tạm thời của từng ván (`lock_orientation`): tự động reset khóa tạm thời trong RAM khi khởi chạy `main()`, tự động mở khóa khi phát hiện bàn cờ xuất phát/khai cuộc (`0–4` ply qua `reconcile_from_starting_board`) ở hướng ngược lại dù đang khóa tạm thời (nhưng vẫn bảo toàn khóa thủ công `[9]` trên các thế cờ tàn Puzzle), và cập nhật xuyên suốt `AppCoordinator` → `ControlPanelUI` (`Đen ở dưới` + chờ nước đầu `1. e4` của Trắng mà không gợi ý nhầm bên).

### 3.4. Phân hệ Giao diện PyQt5, Thiết kế Compact Dark UI & Tối ưu I/O Đĩa (Phase D)
- **[ui/overlay.py](../ui/overlay.py) (`OverlayUI`):**
  - Bổ sung `OVERLAY_MARGIN = 48` và `set_target_bbox(bbox)` đặt khung cửa sổ overlay bao vừa khít vùng bàn cờ `(left - 48, top - 48, width + 96, height + 96)` (tự fallback về toàn Virtual Desktop khi `bbox is None`), đồng bộ tức thì mỗi khi đổi preset/vùng chụp trong `AppCoordinator.on_settings_changed()`.
  - Khởi tạo một lần và tái sử dụng toàn bộ đối tượng đồ họa Qt (`_score_font`, `_arrow_colors`, `_arrow_pens`, `_text_shadow_pen`, `_text_pen`).
- **[ui/secondary_board.py](../ui/secondary_board.py) (`ChessBoardWidget`, `SecondaryBoardUI`):**
  - Thay thế hoàn toàn việc tạo chuỗi SVG toàn bàn ở mỗi nước đi bằng bộ đệm HiDPI `_board_bg_pixmap` (theo `(side, orientation, dpr)`) và 12 sprite quân cờ `_piece_pixmaps` (theo `(sq_px, dpr)`), kết hợp tô sáng ô `last_move` (`#f5f682`) và hiệu ứng gradient đỏ khi Vua bị chiếu.
  - Nhận trực tiếp `last_move` từ `BoardSnapshot` (hoặc `""` khi mới Resync) để bỏ qua vòng lặp dò 40 nước hợp lệ; khi cửa sổ đang ẩn (`not isVisible()`), hoãn toàn bộ việc suy diễn `last_move` và vẽ lại cho tới sự kiện `showEvent`.
- **[ui/control_panel.py](../ui/control_panel.py) (`ControlPanelUI` — Compact Dark UI & Debounced I/O):**
  - **Thiết kế lại giao diện tối gọn đồng bộ (`Zinc Dark Palette`):** Áp dụng bảng màu `#121214` / `#18181b` / `#27272a` đồng nhất với `SecondaryBoardUI`, thu gọn kích thước cửa sổ (`360×331 px` khi thu gọn phần nâng cao, giảm ~30% chiều cao để không chồng lấn `SecondaryBoardUI` ở màn hình DPI 125%–150%), bố cục Segmented Mode Bar (`[5] Bàn thường` | `[6] Puzzle Rush`) trong khung `#1c1c21` (vẫn giữ `self.board_preset` ẩn đồng bộ 100% với mã gọi/unit test), thẻ cài đặt gom gọn (`Hướng` + nút `⇄ Đổi [9]` trên 1 dòng; `Stockfish` + `Số gợi ý` 2 cột trên 1 dòng; mục thu gọn `▸ Tùy chọn nâng cao` chứa `Lượt khi Resync`), cùng cặp nút trạng thái Emerald ON (`#0f2922` / `#10b981`) & Zinc OFF (`#1e1e22` / `#3f3f46`) cho Mũi tên gợi ý `[1]` và Bàn cờ phụ `[8]`.
  - **Thanh trạng thái ngữ nghĩa 4 cấp độ (`status_level`):** Tự động phân loại thông minh giữa `"idle"` (xanh Slate-Blue `#16202e` dịu mắt cho các trạng thái chờ ván mới / đang đồng bộ / đợi đối thủ thay vì báo đỏ gây hiểu nhầm), `"active"` (xanh ngọc `#0f2922`), `"paused"` (vàng hổ phách `#292014`) và `"error"` (đỏ sẫm `#2c1518` chỉ dành cho lỗi thực sự).
  - **Cấu hình Stockfish `1 ms` & Tối ưu I/O:** Mở dải `self.time_ms.setRange(1, 500)` mặc định `1 ms`; tách biệt phản hồi runtime tức thì (`settings_changed.emit` ngay trên RAM) và ghi đĩa bất đồng bộ qua `QTimer` `SAVE_DEBOUNCE_MS = 300` (tự gọi `flush_config()` khi đóng cửa sổ / `app.aboutToQuit`); thoát sớm không ghi thừa trong `apply_detected_side(side)` khi trạng thái không đổi.

### 3.5. Hiệu chỉnh Đặc tả Kiến trúc Chess AI Agent (Phase E)
- Cập nhật đồng bộ 4 tài liệu kiến trúc trong `docs/ai/`:
  - [docs/ai/ARCHITECTURE.md](ai/ARCHITECTURE.md): Chuẩn hóa **Single-Thread `mss` Ownership** (chỉ `CaptureWorker` gọi `mss.grab()`, `BehaviorSimulator` xác minh nước đi không khóa qua `BoardSnapshot` / `latest_packet.captured_at_ns > t_click_ns`), cập nhật Stockfish mặc định `1 ms` (`64 MB` Hash) và `ONNXChessEngineAdapter`.
  - [docs/ai/MODEL_DESIGN.md](ai/MODEL_DESIGN.md): Nâng cấp Value Head lên `Conv2d(128, 4, kernel_size=1)` (`256` đặc trưng phẳng, loại bỏ `Dropout`), tách quyền nhập thành không gian nửa bàn cờ trên Planes 13–14 (`cột a–d = O-O-O`, `cột e–h = O-O`), quy định hàm lật đối xứng nước đi bắt buộc `canonicalize_uci` cho lượt Đen, và chọn `onnxruntime` (`IntraOpNumThreads=2`, `ORT_ENABLE_ALL`, `~3–6 ms` CPU) làm runtime chính trên Desktop.
  - [docs/ai/COMPUTER_VISION.md](ai/COMPUTER_VISION.md): Cập nhật kiến trúc pipeline thị giác sub-5ms (`ReferenceFrameCache`, `24` `CompiledTemplate` lọc theo parity, `move_changed_bb` `O(1)`).
  - [docs/ai/DECISIONS.md](ai/DECISIONS.md): Bổ sung hai hồ sơ quyết định kiến trúc mới **ADR-009** (ONNX Runtime, Spatial Castling & Canonical Move Flipping) và **ADR-010** (Sub-5ms Vision-Tracker Pipeline & 1ms Default Stockfish UCI).

---

## 4. Kết quả Kiểm thử Tự động (`pytest`) & Kiểm chứng Tương thích Ngược

Toàn bộ bộ kiểm thử tự động đã được mở rộng từ **`43` lên `69` bài kiểm thử** (`+26` bài test mới kiểm chứng hiệu năng, tính tương đương toán học, đồng bộ đa luồng, giao diện Compact Dark UI, đồng bộ hướng quân Đen và các ca biên) và vượt qua **100% (`69 passed, 0 failed` trong `14.76s`)**:

| Tập tin Kiểm thử | Số lượng Test | Trạng thái | Nội dung Kiểm chứng Trọng tâm |
|---|:---:|:---:|---|
| [tests/test_capture.py](../tests/test_capture.py) | `10` | **10/10 PASSED** | Tương đương tuyệt đối giữa `changed_squares` mới và cũ, lazy `ReferenceFrameCache`, `RLock` + `GeometrySnapshot` đa luồng, khử trùng lặp `24` `CompiledTemplate`, SLA `< 2 ms` idle & `< 25 ms` nhận diện 32 quân. |
| [tests/test_config.py](../tests/test_config.py) | `8` | **8/8 PASSED** | Mặc định `engine_time_ms == 1`, migrate cấu hình cũ (`time_limit`), kẹp biên `[1, 500] ms`, `Limit(time=0.001)`, `Hash=64`, truyền `board` & `game_id`, retry an toàn khi `ucinewgame` chạm ngưỡng `1 ms`. |
| [tests/test_control_panel.py](../tests/test_control_panel.py) | `11` | **11/11 PASSED** | `QSpinBox` `1–500 ms` mặc định `1 ms`, thanh trạng thái ngữ nghĩa 4 cấp (`idle`/`active`/`paused`/`error`), bố cục Compact Dark UI (`< 360 px`), ẩn đồng bộ `board_preset`, đóng/mở mục nâng cao, bỏ qua ghi thừa ở `apply_detected_side`, debounce `300 ms` và `flush_config()`. |
| [tests/test_engine_worker.py](../tests/test_engine_worker.py) | `11` | **11/11 PASSED** | Hủy kết quả trễ nhịp, `EngineWorker` mặc định `1 ms`, `CaptureWorker.set_paused(True)` dừng chụp 100% + Adaptive `60/20` FPS, `BoardSnapshot` zero-reparse, và tự mở khóa / đồng bộ hướng `Đen ở dưới` khi sang ván mới hoặc `Resync` bàn cờ xuất phát. |
| [tests/test_hotkey.py](../tests/test_hotkey.py) | `1` | **1/1 PASSED** | Khởi tạo và dừng an toàn luồng lắng nghe phím nóng toàn cục Windows. |
| [tests/test_secondary_board.py](../tests/test_secondary_board.py) | `11` | **11/11 PASSED** | `OverlayUI.set_target_bbox` (`OVERLAY_MARGIN = 48`) & tái sử dụng bút vẽ Qt, cache `QPixmap` HiDPI theo DPR, truyền trực tiếp `last_move` và hoãn suy diễn khi `SecondaryBoardUI` đang ẩn. |
| [tests/test_tracker.py](../tests/test_tracker.py) | `17` | **17/17 PASSED** | Bitmask `move_changed_bb` trên nước thường, ăn quân, phong cấp dưới (Mã), En Passant Trắng/Đen, Nhập thành 4 hướng, tương đương 100% trên thế cờ KiwiPete, cắt tỉa Zobrist và quản lý vòng đời `game_id` / `BoardSnapshot`. |
| **Tổng cộng** | **`69`** | **`69/69 PASSED`** | **0 lỗi, 0 hồi quy; kiểm tra toàn bộ liên kết Markdown trong `docs/` đạt `0` liên kết gãy.** |

---

## 5. Hướng dẫn Vận hành & Cấu hình Mới

1. **Khởi chạy ứng dụng với cấu hình Stockfish `1 ms` mặc định:**
   ```powershell
   python main.py
   ```
   - Ứng dụng tự động nạp `"engine_time_ms": 1` từ `config.json`, khởi tạo Stockfish 19 với `Hash = 64 MB` và đặt vùng phủ `OverlayUI` khớp gọn theo `bbox` bàn cờ hiện tại.
2. **Tùy chỉnh thời gian suy nghĩ theo nhu cầu thực tế:**
   - Trên cửa sổ **StockEye Tracker (`ControlPanelUI`)**, mục **Stockfish** hiện mặc định **`1 ms`** (tối ưu tốc độ phản hồi tức thì cho Bullet / Blitz / Puzzle Rush).
   - Khi phân tích thế cờ phức tạp cần chiều sâu lớn hơn, người dùng có thể tăng trực tiếp trên ô chọn từ **`1 ms` đến `500 ms`** — thay đổi có hiệu lực ngay lập tức trên Engine trong khi việc ghi xuống `config.json` được gom mượt sau `300 ms`.
3. **Các phím tắt vận hành nhanh:**
   - **Phím `1`:** Bật / Ẩn mũi tên gợi ý trên bàn cờ chính.
   - **Phím `3`:** Đồng bộ lại toàn bộ 64 ô (`Resync` siêu tốc `~15 ms`).
   - **Phím `4`:** Tạm dừng / Tiếp tục (`Pause` đưa luồng chụp màn hình về `0% CPU`).
   - **Phím `5` / `6`:** Chuyển nhanh giữa chế độ *Bàn cờ thông thường* và *Puzzle Rush* (tự động dịch chuyển khung `OverlayUI` và bộ `CompiledTemplate` tương ứng).
   - **Phím `7`:** Ẩn / Hiện giao diện điều khiển (mũi tên gợi ý vẫn hoạt động bình thường).
   - **Phím `8`:** Bật / Tắt cửa sổ *Bàn cờ phụ* (`SecondaryBoardUI` dùng cache `QPixmap`).
   - **Phím `9`:** Đảo nhanh hướng bàn cờ (Trắng ⮂ Đen) và khóa hướng tạm thời cho ván hiện tại.
4. **Chạy lại bộ kiểm thử tự động bất kỳ lúc nào:**
   ```powershell
   python -m pytest -v
   ```
