# Đặc tả Chi tiết 05 — Hiệu chỉnh Kiến trúc & Hiệu năng cho Phân hệ Chess AI Agent

> **File:** `docs/optimization/05_AI_ARCHITECTURE_REFINEMENTS.md`  
> **Phase:** Phase E (Áp dụng đồng bộ khi triển khai Phases 1–7 trong `PLAN.md`)  
> **Mục tiêu:** Ngăn chặn trước các lỗi kiến trúc và nút thắt hiệu năng trong thiết kế AI Agent (`docs/ai/`) trước khi viết code huấn luyện và điều khiển chuột.

---

## 1. Xác minh Sau Click Chuột An toàn Đa luồng với `mss` (`docs/ai/ARCHITECTURE.md` & `COMPUTER_VISION.md`)

### Vấn đề phát hiện
Trong sơ đồ tuần tự tại `docs/ai/ARCHITECTURE.md:271-273`, `BehaviorSimulator` sau khi điều khiển chuột sẽ gọi trực tiếp vào `Capture` để chụp ảnh xác minh nước đi (`Request immediate verification frame`).
- Trên Windows, đối tượng `mss.mss()` lưu trữ Device Context (`srcdc`, `memdc`) bên trong `threading.local()`.
- Nếu `CaptureWorker` khởi tạo `mss` ở Thread A, mà `BehaviorWorker` gọi `capture.get_board_image()` ở Thread B, `mss` sẽ ném ngoại lệ hoặc tạo rò rỉ GDI handle ngầm.

### Thiết kế chuẩn hóa
- **Nguyên tắc duy nhất 1 chủ sở hữu (Single-Thread Handle Ownership):** Chỉ `CaptureWorker` được quyền gọi `mss.grab()`.
- Bổ sung cơ chế đọc frame mới nhất không khóa cho các tác vụ xác minh:
  1. `CaptureWorker` lưu tham chiếu nguyên tử `self.latest_packet: FramePacket | None` (kèm `captured_at_ns`) và gọi `self.wake_up()` (đẩy FPS về `60 FPS` ngay tức khắc khi Agent vừa thả chuột).
  2. `BehaviorSimulator` sau khi nhả chuột chờ `250 ms`, ghi dấu mốc `t_click_ns = time.perf_counter_ns()`, rồi đọc frame từ `BoardTrackingWorker` / `CaptureWorker` có `packet.captured_at_ns > t_click_ns` (hoặc lắng nghe trực tiếp tín hiệu `board_updated` từ `BoardTrackingWorker` xác nhận `BoardState` đã tiến lên `revision + 1` với đúng nước đi dự kiến!).
  - *Ưu điểm lớn:* Tận dụng luôn kết quả của `BoardTrackingWorker` giúp không phải chụp màn hình 2 lần hay nhận diện chồng chéo!

---

## 2. Chuẩn hóa Mã hóa Bàn cờ & Đối xứng Nước đi (`docs/ai/MODEL_DESIGN.md`)

### 2.1. Quy tắc Lật Nước đi Bắt buộc khi Dùng Perspective Invariance
Tại `docs/ai/MODEL_DESIGN.md:108-112`, bàn cờ đầu vào được lật dọc (`rank 1 ↔ rank 8`) và đảo màu quân khi tới lượt Đen đi để giảm một nửa không gian trạng thái học.
- **Cập nhật bắt buộc trong `ai/encoders/move_lut.py`:**
  Khi `board.turn == chess.BLACK`, mọi nước đi UCI dùng làm nhãn huấn luyện (Target) lẫn mặt nạ nước đi hợp lệ (Legal Move Mask) và kết quả giải mã (Decoded Move) **đều phải đi qua hàm đối xứng hàng `mirror_move_uci(uci)`**:
  ```python
  def mirror_square_name(sq: str) -> str:
      return f"{sq[0]}{9 - int(sq[1])}"

  def canonicalize_uci(uci: str, turn: chess.Color) -> str:
      if turn == chess.WHITE:
          return uci
      # Ví dụ lượt Đen: "e7e5" <-> "e2e4", "e2e1q" <-> "e7e8q"
      promo = uci[4:] if len(uci) > 4 else ""
      return mirror_square_name(uci[:2]) + mirror_square_name(uci[2:4]) + promo
  ```
- Đồng thời khi đã chuẩn hóa góc nhìn theo phe đang đi (`Side-to-Move Canonical Form`), Plane 12 (`Active Color` toàn `1.0` hoặc `0.0`) không còn mang thông tin đối xứng mà đóng vai trò nhận biết màu quân gốc (ví dụ Trắng có xu hướng khai cuộc chủ động hơn Đen một chút) — cần ghi chú rõ trong docstring của `board_encoder.py`.

### 2.2. Tách bạch Rõ Quyền Nhập thành Cánh Vua và Cánh Hậu
Tại `docs/ai/MODEL_DESIGN.md:103-104`, quyền nhập thành của mỗi bên đang gộp chung vào 1 plane với giá trị `{0.0, 0.5, 1.0}` — dẫn đến mạng nơ-ron **không thể phân biệt** trạng thái "chỉ còn quyền nhập thành cánh Vua (`0.5`)" với "chỉ còn quyền nhập thành cánh Hậu (`0.5`)".
- **Thiết kế cập nhật (Giữ nguyên kích thước gọn nhẹ `20×8×8` hoặc mã hóa không gian trên `18×8×8`):**
  - **Phương án khuyến nghị (Không đổi số kênh `18×8×8`):** Trên Plane 13 (Quyền nhập thành của phe đang đi) và Plane 14 (Quyền nhập thành của đối thủ):
    - Điền `1.0` vào nửa cánh Hậu (`cột a–d`, files `0..3`) nếu còn quyền `Queenside Castling`.
    - Điền `1.0` vào nửa cánh Vua (`cột e–h`, files `4..7`) nếu còn quyền `Kingside Castling`.
  - *Lợi ích kép:* Vừa giữ nguyên đúng tensor `18×8×8` như thiết kế ban đầu, vừa phân biệt rạch ròi 4 trạng thái (`Không`, `Chỉ O-O`, `Chỉ O-O-O`, `Cả hai`), lại khớp trực tiếp với vị trí không gian của Vua và Xe trên các lớp tích chập `Conv2d 3×3`!

### 2.3. Gỡ bỏ Cổ chai 1-Kênh và `Dropout` ở Value Head (`docs/ai/MODEL_DESIGN.md:84-88`)
- Thay `Conv2d(128, 1, kernel_size=1)` (`64` đặc trưng phẳng) bằng `Conv2d(128, 4, kernel_size=1)` (`4 × 8 × 8 = 256` đặc trưng phẳng) → `Linear(256, 128)` → `ReLU` → `Linear(128, 1)` → `Tanh`. Chi phí tính toán tăng chưa tới `0.03 ms` nhưng giữ được thông tin cấu trúc Tốt và an toàn Vua trên khắp 4 góc bàn cờ.
- Bỏ lớp `Dropout(p=0.2)` trong Value Head để đầu ra hồi quy giá trị thế cờ (`MSE Loss`) ổn định và định chuẩn xác suất thắng chính xác hơn.

---

## 3. Chiến lược Runtime Suy luận trên Desktop: Ưu tiên ONNX Runtime (`onnxruntime`)

### Phân tích Hiệu năng & Đóng gói
- Nếu `NeuralChessEngineAdapter` nạp trực tiếp `import torch` trong ứng dụng PyQt5:
  - Thời gian khởi động app chậm thêm `2 – 4 giây`.
  - Chiếm thêm `~350 – 500 MB` RAM tĩnh.
  - File thực thi đóng gói qua `build_exe.bat` (PyInstaller) phình lên **> 800 MB – 2 GB**.
  - Suy luận `batch=1` trên CPU chịu overhead điều phối Python/ATen của PyTorch.
- **Thiết kế cập nhật cho Phase 5 & Phase 9:**
  1. Quá trình huấn luyện (Phases 3–4) vẫn dùng **PyTorch** bình thường.
  2. Xuất mô hình chuẩn ra định dạng **ONNX (`opset=17`, gộp sẵn BatchNorm vào Conv2d)**.
  3. Tại runtime desktop (`ai/inference/onnx_adapter.py`), ưu tiên dùng **`onnxruntime.InferenceSession`** với `IntraOpNumThreads = 2`, `GraphOptimizationLevel.ORT_ENABLE_ALL` (chỉ nặng ~40 MB, khởi động `< 50 ms`, suy luận `ResNet-6 (1×18×8×8)` trên CPU chỉ mất **~3 – 6 ms**, nhanh hơn PyTorch CPU từ **3–5 lần**).
  4. Chỉ fallback sang `torch` khi đang chạy script đánh giá nội bộ trong môi trường huấn luyện ML.
