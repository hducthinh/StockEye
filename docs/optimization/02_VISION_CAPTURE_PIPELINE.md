# Đặc tả Chi tiết 02 — Tối ưu Thị giác Máy tính (`BoardCapture`, `TemplateRecognizer`) & `CaptureWorker`

> **File:** `docs/optimization/02_VISION_CAPTURE_PIPELINE.md`  
> **Phase:** Phase B  
> **Mục tiêu:** Giảm thời gian `changed_squares` khi bàn cờ đứng yên từ **~19.9 ms xuống ~0.4 ms/frame**, giảm thời gian Resync 64 ô từ **>216 ms xuống ~8–15 ms**, đồng bộ khóa an toàn cho `BoardCapture` và dừng hẳn luồng chụp khi Pause.

---

## 1. Đồng bộ hóa Đa luồng trên `BoardCapture` (`core/capture.py:67-123`)

### Hiện trạng
- `self._lock` hiện chỉ bảo vệ dòng `self._sct.grab(self.bbox)` (`dòng 101`), trong khi `set_geometry()` (`dòng 78–83`) ghi đè `self.bbox`, `self.sq_width`, `self.sq_height`, `self.orientation` không có khóa, và `BoardTrackingWorker` gán trực tiếp `self.capture.orientation = ...` từ luồng khác.

### Thiết kế cập nhật
1. Thêm `@dataclass(frozen=True) class GeometrySnapshot`:
   ```python
   @dataclass(frozen=True)
   class GeometrySnapshot:
       left: int
       top: int
       width: int
       height: int
       sq_width: float
       sq_height: float
       orientation: str
   ```
2. Đổi `self._lock = threading.RLock()` trong `BoardCapture.__init__`.
3. Mọi phương thức đọc/ghi (`set_geometry`, `set_orientation`, `geometry_snapshot`, `square_name`, `square_center`) đều thao tác qua `self._lock` hoặc đọc từ một bản `GeometrySnapshot` lấy ra nguyên tử ở đầu hàm.
4. Tuyệt đối chỉ gọi `self._sct.grab(...)` bên trong luồng `CaptureWorker` (tuân thủ giới hạn GDI thread-local của thư viện `mss` trên Windows).

---

## 2. Vector hóa & Cache Canny trong `BoardCapture.changed_squares` (`core/capture.py:124-156`)

### Hiện trạng
Ở mỗi frame (`60 FPS`):
- Chạy vòng lặp 64 ô bằng Python.
- Ở từng ô: tính `np.max(cv2.absdiff(before, after), axis=2)` + chạy `cv2.Canny` cho **ảnh cũ `before`** + chạy `cv2.Canny` cho **ảnh mới `after`** → **128 lệnh `Canny` mỗi frame** ngay cả khi 2 frame giống hệt nhau 100%.

### Thiết kế cập nhật (2 tầng lọc + Cache biên ảnh tham chiếu)

1. **Tạo bộ đệm ảnh tham chiếu `ReferenceFrameCache`:**
   Khi `BoardTrackingWorker` chốt được trạng thái mới (`_perform_resync` hoặc `push` nước đi), khởi tạo một lần duy nhất:
   - `bgr: np.ndarray` (`H × W × 3`)
   - `cell_slices: tuple[tuple[slice, slice], ...]` (tính sẵn tọa độ cắt 64 ô đã trừ lề `16%` margin `mx, my`)
   - `cell_edges: list[np.ndarray | None]` (mảng 64 phần tử kiểu lazy: chỉ tính `cv2.Canny` cho ô thứ `i` ở lần đầu tiên ô đó cần so biên, rồi giữ nguyên cho tới khi `_reference_image` thay đổi!).

2. **Thuật toán `changed_squares` mới (3 bước lọc tăng dần chi phí):**
   - **Bước 0 — Thoát tức thì toàn bàn cờ (`~0.35 - 0.45 ms`):**
     ```python
     full_diff = cv2.absdiff(reference, current)
     # Nếu độ lệch kênh màu lớn nhất trên toàn bộ bàn cờ <= pixel_threshold -> 0 ô thay đổi!
     if int(full_diff.max()) <= pixel_threshold:
         return []
     ```
     Khi người chơi hoặc đối thủ đang suy nghĩ và không lia chuột qua bàn cờ, hàm kết thúc ngay tại dòng này sau **~0.4 ms**!
   - **Bước 1 — Lọc sơ bộ theo `pixel_ratio` từng ô (không chạy Canny):**
     Với mỗi ô `(row, col)`, cắt `cell_diff = full_diff[sy, sx]` (không cần gọi lại `cv2.absdiff` 64 lần!). Kiểm tra nhanh:
     ```python
     # Một pixel có max(B,G,R) > pixel_threshold tương đương any(channel > pixel_threshold)
     active_mask = (cell_diff[:, :, 0] > pixel_threshold) | (cell_diff[:, :, 1] > pixel_threshold) | (cell_diff[:, :, 2] > pixel_threshold)
     pixel_ratio = float(np.count_nonzero(active_mask)) / active_mask.size
     ```
     *Lưu ý toán học:* Phép OR bit 3 kênh `(d0 > T) | (d1 > T) | (d2 > T)` cho kết quả **tương đương 100%** với `np.max(cell_diff, axis=2) > T` nhưng nhanh hơn **3–4 lần** vì tránh tạo mảng trung gian bằng phép rút gọn `np.max(..., axis=2)` của NumPy trên mảng nhỏ!
     Ngoài ra, nếu `pixel_ratio == 0.0` (0 pixel vượt ngưỡng), hai vùng ảnh gần như đồng nhất → bỏ qua luôn bước Canny cho ô đó (`edge_ratio` bằng `0` hoặc dưới ngưỡng nhiễu).
   - **Bước 2 — Chỉ tính `cv2.Canny` trên các ô có biến động pixel (thường 2–4 ô):**
     - Lấy `edge_a` từ cache `ref_cache.get_edge(idx)` (tính tối đa 1 lần trong suốt thời gian sống của `_reference_image`).
     - Tính `edge_b = cv2.Canny(cv2.cvtColor(after, cv2.COLOR_BGR2GRAY), 50, 140)` chỉ cho đúng ô đang biến động.
     - Giữ nguyên công thức chấm điểm đã kiểm chứng:
       `score = 0.35 * pixel_ratio + 0.65 * edge_ratio`.

---

## 3. Khử trùng lặp & Tiền tính toán trong `TemplateRecognizer` (`core/capture.py:158-311`)

### Hiện trạng
- Thư mục `templates/standard` chứa **36 ảnh**: 8 `wp`, 8 `bp`, mỗi quân Xe/Mã/Tượng/Hậu/Vua có 2 ảnh (trên ô sáng và ô tối). Trong đó 4 quân Tốt cùng màu trên ô sáng là bản sao giống hệt nhau, 4 quân Tốt trên ô tối cũng giống hệt nhau.
- Hàm `_masked_similarity()` tính lại `candidate.astype(np.float32)`, `template.astype(np.float32)`, `cv2.Canny(candidate)`, `cv2.Canny(template)`, `cv2.dilate(...)` ở **mỗi cặp `(candidate, template)`** — tốn hơn **2.300 lệnh `Canny` + `dilate`** cho một lần quét bàn cờ!

### Thiết kế cập nhật

1. **Định nghĩa cấu trúc `CompiledTemplate` tiền tính toán trong `reload()`:**
   ```python
   @dataclass(frozen=True)
   class CompiledTemplate:
       piece_type: str
       square_parity: int | None       # 0 = ô sáng, 1 = ô tối (trích từ tên file *_row_col.png nếu có)
       active_mask: np.ndarray         # bool mask (64, 64)
       tpl_active_f32: np.ndarray      # float32 (N_active, 3) đã cắt sẵn theo active_mask!
       tpl_mean_lum: float             # float(np.mean(tpl_active_f32)) tính sẵn 1 lần!
       edges_bool: np.ndarray          # bool (64, 64) của template_edges > 0
       dilated_bool: np.ndarray        # bool (64, 64) của cv2.dilate(template_edges, k) > 0
       edge_count: int                 # int(np.count_nonzero(template_edges))
   ```
2. **Khử trùng lặp thông minh khi nạp mẫu (`reload()`):**
   - Với các file mẫu có dạng `{piece}_{row}_{col}.png` (ví dụ `wp_6_0.png` .. `wp_6_7.png`), xác định `parity = (row + col) % 2`.
   - Nếu hai mẫu của cùng `piece_type` và cùng `parity` có độ lệch pixel trung bình `< 2.0` (tức cùng một theme chuẩn không có hiệu ứng gradient toàn bàn), chỉ giữ lại **1 mẫu đại diện duy nhất** cho `(piece_type, parity)` → giảm tổng số mẫu từ **36 xuống 24** mà không mất bất kỳ biến thể màu nền nào (nếu theme có hiệu ứng ánh sáng khác biệt giữa các cột `>= 2.0`, tự động giữ cả hai để an toàn tuyệt đối!).
3. **Đóng gói đặc trưng ô đang xét `CandidateFeatures` (tính 1 lần/ô trong `classify_square_details`):**
   - Ngay tại đầu `classify_square_details(square, square_parity=None)`:
     1. Chuẩn hóa kích thước `candidate = self._normalized_square(square)`.
     2. Chuyển xám & tính `cand_edges = cv2.Canny(...)` **1 lần duy nhất**.
     3. Nếu `edge_ratio < 0.035`: trả về ô trống `(None, 1.0, False, [])` ngay lập tức.
     4. Tính 1 lần:
        - `cand_f32 = candidate.astype(np.float32)`
        - `cand_edges_bool = cand_edges > 0`
        - `cand_dilated_bool = cv2.dilate(cand_edges, KERNEL_3X3) > 0`
        - `cand_edge_cnt = int(np.count_nonzero(cand_edges_bool))`
4. **Lọc theo màu ô nền (`square_parity`) khi có thông tin vị trí:**
   - Trên bàn cờ vua chuẩn (bất kể xoay hướng Trắng ở dưới hay Đen ở dưới!), ô `(0, 0)` góc trên bên trái **luôn luôn là ô sáng** (`a8` nếu Trắng ở dưới, `h1` nếu Đen ở dưới đều là ô sáng!). Tương tự mọi ô `(row, col)` trên lưới màn hình luôn có tính chẵn lẻ màu ô bất biến `(row + col) % 2`!
   - Nhờ tính chất bất biến hình học này của bàn cờ vua (`a8` và `h1` cùng màu sáng, `h8` và `a1` cùng màu tối), khi trích mẫu ở `auto_setup.py` lẫn khi quét ở `_scan_screen(row, col)`, `(row + col) % 2` **luôn khớp chính xác màu nền ô sáng/tối dù bàn cờ đang xoay chiều nào**!
   - Do đó, ở ô `(row, col)`, chỉ cần so với các `CompiledTemplate` có `square_parity in (None, (row + col) % 2)` → giảm số phép so khớp mỗi ô từ **36 xuống đúng 12** (mỗi loại quân 1 mẫu đúng màu nền), kết hợp đặc trưng đã tính sẵn giúp tăng tốc `recognize_board` lên **~20–30 lần**!
   *(Fallback an toàn: nếu vì lý do thủ công người dùng tự thêm ảnh mẫu không theo quy ước tên `_row_col`, `square_parity = None` vẫn được đối chiếu đầy đủ ở mọi ô).*

---

## 4. Tối ưu `CaptureWorker`: Ngủ khi Pause & Adaptive FPS (`core/worker.py:40-73`)

### Hiện trạng
- `CaptureWorker` chạy vòng lặp `while self.running:` liên tục ở `60 FPS`, không biết trạng thái `paused` của ứng dụng.
- Phát tín hiệu `capture_latency.emit(...)` và `tracking_latency.emit(...)` 120 lần/giây dù không có widget nào kết nối.

### Thiết kế cập nhật
1. **Dừng thực sự bằng `threading.Event` khi Pause:**
   - Thêm `self._active_event = threading.Event(); self._active_event.set()` trong `CaptureWorker`.
   - Thêm phương thức `set_paused(paused: bool)`: xóa `_active_event` khi `paused=True`, bật lại khi `paused=False`; gọi `self._active_event.set()` trong `stop()` để thoát luồng mượt mà.
   - Trong `run()`: gọi `if not self._active_event.wait(timeout=0.1): continue` trước khi chụp màn hình → CPU của `CaptureWorker` về **0.0%** khi tạm dừng.
   - Trong `main.py`: nối thêm `panel.pause_changed.connect(capture_worker.set_paused)`.
2. **Adaptive FPS (Co giãn tần số chụp thông minh):**
   - Cho phép `BoardTrackingWorker` báo hiệu thời điểm cuối cùng có biến động pixel (`notify_activity()`).
   - Khi vừa có biến động pixel (trong vòng `2.5 giây` gần nhất) hoặc đang chờ Resync: `CaptureWorker` duy trì tốc độ tối đa `config["capture_fps"]` (`60 FPS`, chu kỳ `16.6 ms`) để bắt nước đi tức thì.
   - Khi bàn cờ đứng yên liên tục quá `2.5 giây`: tự động giãn nhịp ngủ lên `20 FPS` (`50 ms`), và ngay khoảnh khắc phát hiện bất kỳ pixel nào thay đổi trên bàn cờ sẽ lập tức bật lại `60 FPS` ở frame kế tiếp.
3. **Kiểm tra Receiver trước khi phát Signal đo lường:**
   - Chỉ gọi `self.capture_latency.emit(...)` khi `self.receivers(self.capture_latency) > 0` (tương tự cho `tracking_latency`).

---

## 5. Kế hoạch Kiểm thử (`tests/test_capture.py`)

1. Giữ nguyên toàn bộ test hiện có trong `tests/test_capture.py`.
2. Thêm bài test **tương đương kết quả (Equivalence Test)**: tạo ảnh bàn cờ giả lập có 2–4 ô thay đổi, xác nhận `changed_squares` mới trả về danh sách tên ô **giống hệt** thuật toán cũ nhưng thời gian chạy trên bàn cờ tĩnh `< 2.0 ms`.
3. Thêm bài test `TemplateRecognizer`: xác nhận `recognize_board` và `recognize_board_auto` nhận diện chính xác 100% cả chiều Trắng lẫn chiều Đen với bộ `CompiledTemplate` mới.
4. Thêm bài test `CaptureWorker.set_paused(True)`: xác nhận `get_board_image()` không bị gọi thêm lần nào trong thời gian đang tạm dừng.
