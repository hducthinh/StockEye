# Tài liệu Kỹ thuật & Kế hoạch Tối ưu — StockEye

> **Thư mục:** `docs/`  
> **Nhánh phát triển:** `feature/chess-ai-agent`  
> **Cấu hình mặc định mục tiêu:** `engine_time_ms = 1` (`1 ms` cho Stockfish 19)

---

## 1. Cấu trúc Thư mục `docs/`

```text
docs/
├── README.md                                      # Mục lục điều hướng trung tâm (file này)
├── PERFORMANCE_UPDATE_PLAN.md                     # Master Plan: Lộ trình cập nhật tối ưu toàn diện (Phase A -> E)
├── IMPLEMENTATION_REPORT.md                       # Báo cáo kỹ thuật triển khai & số liệu benchmark thực tế (Phases A -> E)
├── optimization/                                  # Đặc tả kỹ thuật chi tiết cấp độ từng file / hàm / dòng code
│   ├── 01_STOCKFISH_1MS_ENGINE.md                 # Stockfish mặc định 1ms, tối ưu UCI & EngineWorker
│   ├── 02_VISION_CAPTURE_PIPELINE.md              # Vector hóa changed_squares, cache TemplateRecognizer & Adaptive FPS
│   ├── 03_TRACKER_BITMASK_STATE.md                # Bitmask O(1) LegalMoveResolver, Zobrist DFS & truyền trạng thái
│   ├── 04_UI_OVERLAY_IO_OPTIMIZATION.md           # Thu gọn OverlayUI theo bbox, cache Pixmap & Debounce I/O
│   └── 05_AI_ARCHITECTURE_REFINEMENTS.md          # Hiệu chỉnh thiết kế AI Agent (MSS thread-safe, ONNX, Encoder)
└── ai/                                            # Đặc tả kiến trúc Chess AI Agent (~1600 Elo, Phases 0–10)
    ├── ARCHITECTURE.md                            # Kiến trúc tổng thể 6 phân hệ AI Agent
    ├── MODEL_DESIGN.md                            # Thiết kế mạng ResNet-6 Policy/Value
    ├── DATASET.md                                 # Pipeline dữ liệu Lichess Rapid
    ├── TRAINING.md                                # Quy trình huấn luyện ML đa giai đoạn
    ├── COMPUTER_VISION.md                         # Đặc tả nhận diện bàn cờ & CNN fallback
    ├── HUMAN_BEHAVIOR.md                          # Mô phỏng thời gian nghĩ & quỹ đạo chuột Bezier
    ├── EVALUATION.md                              # Đánh giá Elo & phong cách cờ
    ├── TESTING.md                                 # Ma trận kiểm thử tự động
    └── DECISIONS.md                               # Hồ sơ quyết định kiến trúc (ADR)
```

---

## 2. Tóm tắt Mục tiêu Hiệu năng & Thay đổi Cốt lõi

| Hạng mục | Hiện trạng (Baseline đo thực tế) | Sau cập nhật theo Plan | Tài liệu chi tiết |
|---|---|---|---|
| **Thời gian suy nghĩ Stockfish mặc định** | `20 ms` trong code (`10 ms` trong `config.json`), khóa cứng tối thiểu `10 ms` (config) và `5 ms` (UCI) | **Mặc định `1 ms`** (`0.001s`), dải chỉnh `1 – 500 ms`, tổng round-trip UCI **~1.7 ms** | [01_STOCKFISH_1MS_ENGINE.md](optimization/01_STOCKFISH_1MS_ENGINE.md) |
| **Quét ô thay đổi (`changed_squares`)** | **~19.9 ms / frame** ngay cả khi bàn cờ đứng yên (vượt ngân sách `16.67 ms` của 60 FPS) | **~0.4 ms / frame** khi đứng yên, **~1.2 ms** khi có nước đi (nhanh hơn **15–45×**) | [02_VISION_CAPTURE_PIPELINE.md](optimization/02_VISION_CAPTURE_PIPELINE.md) |
| **Đồng bộ toàn bàn cờ 64 ô (`Resync`)** | **~216 – 600 ms / lần** (nạp 36 mẫu trùng lặp, tính lại Canny cho mẫu tĩnh hàng nghìn lần) | **~8 – 15 ms / lần** (khử trùng lặp mẫu, cache đặc trưng tĩnh, lọc theo màu ô) | [02_VISION_CAPTURE_PIPELINE.md](optimization/02_VISION_CAPTURE_PIPELINE.md) |
| **Đối chiếu nước đi hợp lệ (`resolve`)** | **~1.05 ms** (~40 lần `board.copy()` + 2.560 lần gọi `piece_at()`) | **~0.02 ms** (phép toán Bitmask 64-bit `O(1)`, không copy board) | [03_TRACKER_BITMASK_STATE.md](optimization/03_TRACKER_BITMASK_STATE.md) |
| **Độ trễ End-to-End (Từ lúc đi quân → Hiện mũi tên)** | **~33 – 45 ms** (nước đi thường) / **~250 – 620 ms** (màn Puzzle mới) | **~3.5 – 4.5 ms** (nước đi thường) / **~12 – 18 ms** (màn Puzzle mới) | [PERFORMANCE_UPDATE_PLAN.md](PERFORMANCE_UPDATE_PLAN.md) |
| **Hiển thị Overlay & I/O Cấu hình** | Cửa sổ trong suốt phủ toàn Virtual Desktop (`2–8 MP`); ghi đĩa đồng bộ mỗi lần đổi spinbox/resync | Overlay chỉ phủ gọn `bbox` (`0.5 MP`, giảm **75%–93%** tải DWM); debounce ghi file `300 ms` | [04_UI_OVERLAY_IO_OPTIMIZATION.md](optimization/04_UI_OVERLAY_IO_OPTIMIZATION.md) |

---

## 3. Hướng dẫn Sử dụng Bộ Kế hoạch

1. Đọc **[PERFORMANCE_UPDATE_PLAN.md](PERFORMANCE_UPDATE_PLAN.md)** để nắm thứ tự triển khai 5 Phase (A → E), danh mục file bị ảnh hưởng và quy trình kiểm thử không hồi quy (zero-regression).
2. Khi thực thi từng phần, mở tài liệu tương ứng trong `docs/optimization/01_*.md` → `05_*.md` để đối chiếu chính xác tên hàm, số dòng, cấu trúc dữ liệu thay thế và các bài kiểm thử cần cập nhật/bổ sung.
3. Xem **[IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)** để tra cứu báo cáo nghiệm thu kỹ thuật toàn diện, bảng số liệu benchmark Trước vs Sau đo thực tế trên máy và kết quả kiểm thử tự động (`69 passed`).
