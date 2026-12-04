# StockEye — Chess Vision & Autonomous AI Agent

> **Phiên bản:** 2.0 (Phát triển: `feature/chess-ai-agent`)  
> **Mục tiêu:** Hệ thống thị giác máy tính nhận diện bàn cờ thời gian thực và Chess AI Agent mô phỏng người chơi cờ chiến lược **~1600 Elo**.

---

## 1. Giới thiệu tổng quan

**StockEye** là giải pháp phân tích và tương tác cờ vua trên desktop chạy trên Windows 10/11. Dự án đang được nâng cấp từ công cụ phân tích thụ động (Screen Tracking + Stockfish 19 Overlay) thành một **Chess AI Agent** toàn diện có khả năng:
1. **Quan sát (Perception):** Chụp màn hình siêu tốc (MSS 60 FPS), phân tích 2–4 ô thay đổi qua thuật toán Frame Differencing kết hợp đối chiếu luật cờ (`python-chess`).
2. **Nhận thức (Cognition):** Sử dụng mạng nơ-ron **ResNet Policy/Value Network** riêng biệt (huấn luyện từ ván đấu người thật Lichess Rapid nhóm rating 1500–1700), ưu tiên phong cách cờ chiến lược/vị trí (positional chess).
3. **Mô phỏng hành vi (Behavior Simulation):** Dự đoán thời gian suy nghĩ linh hoạt theo độ phức tạp thế cờ (Log-Normal distribution, 1.2s – 8.5s), mô phỏng quỹ đạo chuột phi tuyến sinh học (Cubic Bezier theo định luật Fitts).
4. **Hành động & Xác minh (Action & Verification):** Điều khiển chuột mượt mà trong môi trường luyện tập bot offline và tự động quan sát lại màn hình để xác minh nước đi thành công.

---

## 2. Hai chế độ hoạt động (Operational Modes)

Hệ thống được thiết kế theo hướng module hóa (`IChessEngine`), hỗ trợ hai chế độ độc lập:

| Chế độ | Mô tả | Công cụ tính toán | Giao diện tương tác |
|---|---|---|---|
| **Analysis Mode (Mặc định)** | Phân tích thế cờ theo thời gian thực và gợi ý nước đi tối ưu (Top 3 MultiPV). | Stockfish 19 UCI Engine | PyQt5 Transparent Click-Through Overlay (vẽ mũi tên trực tiếp lên bàn cờ). |
| **Offline AI Mode** | AI Agent tự động quan sát, suy nghĩ, lựa chọn nước đi và tự đánh với bot trong môi trường thử nghiệm offline. | ResNet-6 Policy/Value Network (~1600 Elo) | Mô phỏng suy nghĩ + Bộ điều khiển chuột Bezier + Xác minh nước đi. |

---

## 3. Kiến trúc hệ thống mục tiêu

```text
[Màn hình Desktop]
       ↓ (MSS Screen Grabber)
[Nhận diện ô thay đổi (2–4 ô)] / [Quét toàn bộ 64 ô khi Resync]
       ↓
[Tái tạo trạng thái BoardState & Đối chiếu Legal Move]
       ↓
[IChessEngine Router]
   ├── [Analysis Mode] ---> Stockfish 19 UCI ---> Overlay vẽ mũi tên gợi ý
   └── [Offline AI Mode] -> ResNet-6 Neural Net (18 kênh đầu vào, 1968 nước đi)
                                ↓
                            [Mô phỏng thời gian suy nghĩ (Log-Normal)]
                                ↓
                            [Bộ điều khiển chuột Bezier (Fitts's Law)]
                                ↓
                            [Xác minh trạng thái sau nước đi & Phục hồi lỗi]
```

Chi tiết kiến trúc và thiết kế từng hệ thống con được đặc tả tại:
- [Tài liệu Kiến trúc Hệ thống (`docs/ai/ARCHITECTURE.md`)](docs/ai/ARCHITECTURE.md)
- [Thiết kế Mạng Nơ-ron (`docs/ai/MODEL_DESIGN.md`)](docs/ai/MODEL_DESIGN.md)
- [Pipeline Dữ liệu Huấn luyện (`docs/ai/DATASET.md`)](docs/ai/DATASET.md)
- [Quy trình Huấn luyện ML (`docs/ai/TRAINING.md`)](docs/ai/TRAINING.md)
- [Hệ thống Thị giác Máy tính (`docs/ai/COMPUTER_VISION.md`)](docs/ai/COMPUTER_VISION.md)
- [Mô phỏng Hành vi & Điều khiển Chuột (`docs/ai/HUMAN_BEHAVIOR.md`)](docs/ai/HUMAN_BEHAVIOR.md)
- [Khung Đánh giá & Benchmark Elo (`docs/ai/EVALUATION.md`)](docs/ai/EVALUATION.md)
- [Kế hoạch Kiểm thử (`docs/ai/TESTING.md`)](docs/ai/TESTING.md)
- [Hồ sơ Quyết định Kiến trúc — ADR (`docs/ai/DECISIONS.md`)](docs/ai/DECISIONS.md)

---

## 4. Cài đặt & Môi trường

Yêu cầu Windows 10/11 x64 và Python 3.9+ (khuyến nghị Python 3.10–3.12).

### 4.1. Cài đặt thư viện

```powershell
# Cài đặt thư viện chạy ứng dụng cơ bản
python -m pip install -r requirements.txt

# Cài đặt thư viện kiểm thử & phát triển
python -m pip install -r requirements-dev.txt
```

### 4.2. Chuẩn bị Engine Stockfish (cho Analysis Mode)

Đặt file thực thi Stockfish tại:
```text
engine/stockfish19.exe
```

---

## 5. Hiệu chuẩn tọa độ bàn cờ (Auto Setup)

Trước khi chạy lần đầu hoặc khi đổi độ phân giải màn hình, mở bàn cờ ở thế xuất phát (theme xanh lá chuẩn hoặc Puzzle Rush), tắt toàn bộ hoạt ảnh (animation), rồi chạy:

```powershell
python auto_setup.py
```

Bộ hiệu chuẩn sẽ tự động quét cấu trúc 8×8 trên toàn bộ virtual desktop (bao gồm cả màn hình phụ), lưu bounding box (`bbox`) và trích xuất mẫu 32 quân cờ chuẩn vào thư mục `templates/`.

---

## 6. Hướng dẫn sử dụng & Phím tắt

Khởi động ứng dụng:
```powershell
python main.py
```

### Phím tắt toàn hệ thống (Global Hotkeys):
- **Phím 1:** **Ẩn / Hiện mũi tên gợi ý** trực tiếp trên bàn cờ chính (người dùng hoàn toàn không thấy gợi ý khi ẩn).
- **Phím 3:** Kích hoạt **Resync** lại toàn bộ bàn cờ 64 ô.
- **Phím 4:** **Tạm dừng / Tiếp tục** quá trình tracking.
- **Phím 5:** Chuyển ngay sang cấu hình **Bàn cờ thông thường** (standard).
- **Phím 6:** Chuyển ngay sang cấu hình **Puzzle Rush** (puzzle).
- **Phím 7:** **Ẩn / Hiện toàn bộ giao diện tool** (Control Panel & Console) trong khi gợi ý nước đi vẫn tiếp tục hiển thị trên màn hình.
- **Phím 8:** **Bật / Tắt Bàn cờ phụ (Secondary Board)** — Cửa sổ chuyên dụng để share màn hình qua Discord, OBS, Zoom, Teams kèm các mũi tên gợi ý và điểm số thời gian thực mà không bị Windows chặn quay màn hình.
- **Phím 9:** **Đảo hướng bàn cờ** (Trắng ⮂ Đen) và tạm khóa góc nhìn cho ván/puzzle hiện tại.
- **Phím ESC (Dự kiến trong AI Mode):** **Dừng khẩn cấp (Emergency Stop)** toàn bộ thao tác chuột của AI Agent.

---

## 7. Kế hoạch triển khai & Trạng thái phát triển

Dự án được phân kỳ thành 11 giai đoạn (Phases 0–10). Chi tiết lộ trình xem tại [PLAN.md](PLAN.md) và danh mục công việc tại [TASKS.md](TASKS.md).

- **Trạng thái hiện tại:** **Phase 0 — Repository Audit & Technical Baseline (Hoàn thành 100%)**
- **Giai đoạn tiếp theo:** **Phase 1 — Architecture Refactoring** (Tách interface `IChessEngine` và chuẩn hóa state).
- **Nhánh phát triển:** `feature/chess-ai-agent`
- **Tiến độ chi tiết:** Theo dõi cập nhật liên tục tại [PROGRESS.md](PROGRESS.md).

---

## 8. Kiểm thử & Đảm bảo chất lượng

Chạy toàn bộ bộ kiểm thử tự động:
```powershell
python -m pytest -q
```
*(Hiện tại 29/29 bài kiểm thử baseline đã vượt qua 100%)*

---

## 9. Giới hạn & Cảnh báo an toàn

- Dự án phục vụ mục đích **nghiên cứu khoa học, giáo dục, phân tích cờ offline và luyện tập với bot offline**.
- Không hỗ trợ hoặc khuyến khích việc sử dụng để gian lận (fair-play violation) trên các nền tảng trực tuyến đối kháng với người thật.
- Module điều khiển chuột có trang bị cơ chế bảo vệ: Bounding box clamping, Corner flick abort và Phím dừng khẩn cấp.
