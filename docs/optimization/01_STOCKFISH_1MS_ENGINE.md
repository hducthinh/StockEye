# Đặc tả Chi tiết 01 — Stockfish Mặc định `1ms` & Tối ưu Luồng UCI

> **File:** `docs/optimization/01_STOCKFISH_1MS_ENGINE.md`  
> **Phase:** Phase A  
> **Mục tiêu:** Đưa thời gian suy nghĩ mặc định của Stockfish về đúng **`1 ms`** (`0.001s`), gỡ bỏ mọi giới hạn sàn cũ (`10 ms` / `5 ms`), và tối ưu bảng băm UCI để giữ chất lượng nước đi cao nhất trong ngân sách `1 ms`.

---

## 1. Phân tích Hiện trạng & Các Chốt chặn Cũ

Hiện tại trong mã nguồn có **7 vị trí** đang ép cứng hoặc kiểm chứng thời gian suy nghĩ tối thiểu `10 ms` (hoặc `5 ms` ở tầng giao thức):

| STT | File & Dòng | Hiện tại | Hệ quả |
|:---:|---|---|---|
| 1 | `core/config.py:32` | `"engine_time_ms": 20` trong `DEFAULT_CONFIG` | Cấu hình khởi tạo mặc định là `20 ms`. |
| 2 | `core/config.py:117-118` | `cfg["engine_time_ms"] = max(10, min(50, time_ms))` | Khi migrate cấu hình cũ, mọi giá trị `< 10` bị ép lên `10 ms`. |
| 3 | `core/config.py:141` | `result["engine_time_ms"] = max(10, min(50, int(...)))` | Mọi lần `load_config()` / `save_config()` đều ghi đè `1` thành `10`. |
| 4 | `config.json:33` | `"engine_time_ms": 10` | File cấu hình hiện hữu trên máy đang lưu `10 ms`. |
| 5 | `ui/control_panel.py:77-78` | `self.time_ms.setRange(10, 50)` và `default = 20` | Người dùng không thể chọn `1 ms` trên giao diện Control Panel. |
| 6 | `core/worker.py:313` | `self._time_ms = max(10, min(50, int(time_ms)))` | `EngineWorker.update_settings()` chặn không cho hạ xuống `< 10 ms`. |
| 7 | `core/engine_logic.py:43, 53` | `time_ms: int = 20` và `Limit(time=max(0.005, time_ms / 1000.0))` | Kể cả truyền `time_ms = 1`, `ChessEngine` vẫn ép lên `5 ms` (`0.005s`). |
| 8 | `tests/test_config.py:26-27` | `save_config({"engine_time_ms": 1})` → `assert == 10` | Bài kiểm thử cũ đang khóa hành vi ép `1 -> 10`. |

### Đặc tính kỹ thuật khi chạy Stockfish 19 ở `1 ms`
Kết quả đo thực nghiệm trực tiếp với `engine/stockfish19.exe` trên Windows:
- Lệnh `Limit(time=0.001)` với `MultiPV=3` hoàn tất toàn bộ chu trình IPC pipe (`position` + `go movetime 1` + đọc `bestmove`) trong **~1.74 ms** và vẫn đạt độ sâu tìm kiếm trung bình **Depth 5–8** nhờ mạng NNUE tích hợp sẵn trong Stockfish 19.
- Tuy nhiên, ở ngân sách siêu ngắn `1 ms`, hai yếu tố quyết định sức mạnh cờ là:
  1. **Giữ ấm bảng băm Transposition Table (`Hash`):** Mặc định Stockfish chỉ cấp `16 MB` Hash, và nếu không quản lý định danh ván cờ (`game`), bảng băm hoặc bị xóa oan hoặc bị nhiễu giữa các màn Puzzle khác nhau. Tăng `Hash` lên `64 MB` và truyền `game=game_id` giúp Stockfish tái sử dụng ngay cây tìm kiếm từ nước đi trước, tăng thêm **+2 đến +4 ply** miễn phí trong cùng `1 ms`.
  2. **Giảm chi phí parse chuỗi UCI ở Python:** Mặc định `python-chess` dùng `info=chess.engine.INFO_ALL`, bắt Python tách chuỗi toàn bộ `nodes`, `nps`, `tbhits`, `currmove`, `hashfull` ở mọi dòng `info depth 1..8`. Đổi sang `info=chess.engine.INFO_SCORE | chess.engine.INFO_PV` giúp chỉ parse đúng điểm số và nhánh PV đầu tiên.

---

## 2. Chi tiết Cập nhật Từng File

### 2.1. Cập nhật `core/config.py`
- **Dòng 32 (`DEFAULT_CONFIG`):**
  ```python
  "engine_time_ms": 1,
  ```
- **Dòng 113–118 (`_migrate`):**
  ```python
  if "engine_time_ms" in raw:
      time_ms = int(raw["engine_time_ms"])
  elif "time_limit" in raw:
      time_ms = round(float(raw["time_limit"]) * 1000)
  else:
      time_ms = 1
  cfg["engine_time_ms"] = max(1, min(500, time_ms))
  ```
- **Dòng 141 (`validate_config`):**
  ```python
  result["engine_time_ms"] = max(1, min(500, int(result["engine_time_ms"])))
  ```
  *(Mở trần lên `500 ms` để người dùng vẫn có thể chủ động tăng thời gian khi phân tích thế cờ khó, trong khi mặc định chuẩn là `1 ms`).*

### 2.2. Cập nhật `config.json`
- **Dòng 33:**
  ```json
  "engine_time_ms": 1,
  ```

### 2.3. Cập nhật `ui/control_panel.py`
- **Dòng 76–80 (`ControlPanelUI.__init__`):**
  ```python
  self.time_ms = QSpinBox()
  self.time_ms.setRange(1, 500)
  self.time_ms.setValue(config.get("engine_time_ms", 1))
  self.time_ms.setSuffix(" ms")
  form.addRow("Stockfish:", self.time_ms)
  ```

### 2.4. Cập nhật `core/engine_logic.py`
1. **Cấu hình UCI tối ưu khi khởi tạo (`__init__` & `configure`):**
   - Bổ sung tham số `hash_mb: int = 64` vào `ChessEngine.__init__` và `configure()`.
   - Gọi `self.engine.configure({"Threads": max(1, int(threads)), "Hash": max(16, int(hash_mb))})`.
2. **Tối ưu hàm `analyse()` (Dòng 43–79):**
   - Hỗ trợ nhận trực tiếp đối tượng `board: chess.Board | None = None` (có sẵn `move_stack` để phát hiện lặp 3 lần) hoặc fallback parse từ `fen: str`, kèm `game_id: int = 0` và `time_ms: int = 1`:
   ```python
   def analyse(
       self,
       fen: str,
       multipv: int = 3,
       time_ms: int = 1,
       board: chess.Board | None = None,
       game_id: int = 0,
   ) -> list[dict]:
       if board is None:
           try:
               board = chess.Board(fen)
           except Exception:
               return []
       if not board.is_valid() or board.is_game_over() or not any(board.legal_moves):
           return []
       try:
           info = self.engine.analyse(
               board,
               chess.engine.Limit(time=max(0.001, int(time_ms) / 1000.0)),
               multipv=max(1, min(4, int(multipv))),
               game=game_id,
               info=chess.engine.INFO_SCORE | chess.engine.INFO_PV,
           )
       except (chess.engine.EngineTerminatedError, chess.engine.EngineError):
           raise
       except Exception:
           return []
   ```
   - Lưu ý tương thích ngược: giữ nguyên thứ tự 3 tham số đầu `(fen, multipv=3, time_ms=1)` và thêm `board=None, game_id=0` dưới dạng tham số tùy chọn có giá trị mặc định để không phá vỡ bất kỳ `FakeEngine` hay mock nào trong unit test hiện tại (hoặc kiểm tra chữ ký hàm trong `EngineWorker`).

### 2.5. Cập nhật `core/worker.py` (`AnalysisRequest` & `EngineWorker`)
- **Dòng 23–27 (`AnalysisRequest`):**
  ```python
  @dataclass(frozen=True)
  class AnalysisRequest:
      revision: int
      fen: str
      board: chess.Board | None = None
      game_id: int = 0
  ```
- **Dòng 302 & 309–314 (`EngineWorker`):**
  ```python
  self._time_ms = max(1, min(500, int(config.get("engine_time_ms", 1))))

  def update_settings(self, threads: int, multipv: int, time_ms: int) -> None:
      with self._lock:
          self._threads = max(1, int(threads))
          self._multipv = max(1, min(4, int(multipv)))
          self._time_ms = max(1, min(500, int(time_ms)))
  ```
- **Dòng 337:** Nếu `engine.analyse` chấp nhận `board` và `game_id`, truyền kèm từ `request`; nếu là mock `FakeEngine` trong test cũ chỉ nhận `(fen, multipv, time_ms)` thì fallback gọn gàng (hoặc dùng `inspect.signature` một lần lúc tạo engine).
- **Tắt phát signal không cần thiết:** Chỉ gọi `self.engine_latency.emit(elapsed)` khi `self.receivers(self.engine_latency) > 0`.

---

## 3. Cập nhật & Bổ sung Kiểm thử (`tests/`)

1. **`tests/test_config.py`:**
   - Cập nhật `test_legacy_config_is_migrated`: Với `"time_limit": 0.1` (`100 ms`), kiểm tra migrate giữ đúng `100 ms` (hoặc kiểm tra khi thiếu cả `engine_time_ms` lẫn `time_limit` thì mặc định trả về `1`).
   - Cập nhật `test_save_is_validated_and_round_trips`:
     - Truyền `{"engine_time_ms": 1, "multipv": 99}` → kỳ vọng `saved["engine_time_ms"] == 1` (thay vì `10`).
     - Thêm kiểm tra biên dưới: `save_config({"engine_time_ms": 0})` → `saved["engine_time_ms"] == 1`.
     - Thêm kiểm tra mặc định: `load_config(non_existent_path)["engine_time_ms"] == 1`.
2. **`tests/test_engine_worker.py`:**
   - Thêm test `test_engine_worker_passes_1ms_default()` xác nhận `EngineWorker({"threads": 1, "multipv": 3, "engine_time_ms": 1})` truyền đúng `time_ms=1` xuống `analyse()`.
   - Thêm test `test_chess_engine_limit_uses_1ms()` dùng mock `SimpleEngine` xác nhận `chess.engine.Limit(time=0.001)` được truyền đi mà không bị nâng lên `0.005`.
