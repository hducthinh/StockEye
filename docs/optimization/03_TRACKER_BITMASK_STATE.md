# Đặc tả Chi tiết 03 — Tối ưu Bộ Giải Nước đi Bitmask (`LegalMoveResolver`) & Trạng thái (`BoardState`)

> **File:** `docs/optimization/03_TRACKER_BITMASK_STATE.md`  
> **Phase:** Phase C  
> **Mục tiêu:** Thay toàn bộ phép `board.copy()` + quét 64 ô trong `LegalMoveResolver` bằng toán tử Bitmask 64-bit `O(1)` (~50× nhanh hơn), tối ưu DFS khôi phục ván cờ bằng khóa Zobrist và loại bỏ việc khởi tạo lại `chess.Board(fen)` lặp 3–4 lần mỗi nước đi.

---

## 1. Toán tử Bitmask `O(1)` cho `LegalMoveResolver` (`core/tracker.py:19-52`)

### Hiện trạng
Hàm `changed_squares_for_move(board, move)` (`dòng 19–27`) đang thực hiện cho **từng nước hợp lệ** (~35–45 nước/thế cờ):
1. `after = board.copy(stack=False)`
2. `after.push(move)`
3. Quét vòng lặp 64 ô `for square in chess.SQUARES: if board.piece_at(square) != after.piece_at(square)`
4. Cấp phát chuỗi tên ô `chess.square_name(square)` và đóng gói `frozenset`.

Tổng cộng ~2.560 lệnh truy vấn `piece_at()` + ~40 lần nhân bản đối tượng `Board` trên mỗi frame có biến động.

### Thiết kế cập nhật (`move_changed_bb`)
Trong cờ vua tiêu chuẩn, tập hợp các ô thay đổi trạng thái hiển thị sau một nước đi hợp lệ `move` trên `board` luôn xác định được **trực tiếp bằng hằng số thời gian `O(1)` qua số nguyên 64-bit (`chess.Bitboard`)**:

```python
def move_changed_bb(board: chess.Board, move: chess.Move) -> int:
    """Trả về bitmask 64-bit các ô thay đổi hình ảnh khi đi nước `move` trên `board`."""
    mask = chess.BB_SQUARES[move.from_square] | chess.BB_SQUARES[move.to_square]

    # 1. Bắt Tốt qua đường (En Passant): ô Tốt đối phương bị ăn nằm cùng cột to_square, cùng hàng from_square
    if board.is_en_passant(move):
        ep_captured_sq = chess.square(
            chess.square_file(move.to_square),
            chess.square_rank(move.from_square),
        )
        mask |= chess.BB_SQUARES[ep_captured_sq]

    # 2. Nhập thành (Castling): cộng thêm ô xuất phát và ô đích của Xe
    elif board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        if board.is_kingside_castling(move):
            rook_from = chess.square(7, rank)   # cột h (h1 / h8)
            rook_to = chess.square(5, rank)     # cột f (f1 / f8)
        else:
            rook_from = chess.square(0, rank)   # cột a (a1 / a8)
            rook_to = chess.square(3, rank)     # cột d (d1 / d8)
        mask |= chess.BB_SQUARES[rook_from] | chess.BB_SQUARES[rook_to]

    return mask
```

- **Chuyển danh sách tên ô quan sát được sang Bitmask đúng 1 lần duy nhất ở đầu `LegalMoveResolver.resolve()`:**
  ```python
  observed_bb = 0
  for sq_name in changed_squares:
      try:
          observed_bb |= chess.BB_SQUARES[chess.parse_square(sq_name)]
      except ValueError:
          return MoveResolution(None, (), f"Tên ô không hợp lệ: {sq_name}")

  candidates = tuple(
      move for move in board.legal_moves
      if move_changed_bb(board, move) == observed_bb
  )
  ```
- **Giữ tương thích ngược cho Test:** Giữ hàm `changed_squares_for_move(board, move)` như một wrapper nhẹ gọi `chess.SquareSet(move_changed_bb(board, move))` nếu có bài test cũ gọi trực tiếp tên hàm này.

---

## 2. Tối ưu `reconcile_from_starting_board` bằng `push/pop` & Bảng Băm Zobrist (`core/tracker.py:77-110`)

### Hiện trạng
- Sử dụng tìm kiếm sâu dần `d = 1..4`, ở mỗi nhánh gọi `next_b = b.copy(stack=True)` và sinh chuỗi `next_b.board_fen() == target_board_fen`.
- Không có bộ nhớ chống trùng lặp hoán vị nước đi (ví dụ `1.e4 e5 2.Nf3 Nc6` và `1.Nf3 Nc6 2.e4 e5` duyệt lại cùng một nút), và tốn hàng nghìn lần nối chuỗi FEN khi tìm không thấy (như các thế cờ Puzzle Rush ít biến đổi ô so với bàn xuất phát).

### Thiết kế cập nhật
1. **Trích xuất sẵn chữ ký Bitboard của `target_board` (1 lần duy nhất):**
   ```python
   target_sig = (
       target_board.occupied_co[chess.WHITE],
       target_board.occupied_co[chess.BLACK],
       target_board.pawns,
       target_board.knights,
       target_board.bishops,
       target_board.rooks,
       target_board.queens,
       target_board.kings,
   )
   ```
   So sánh 8 số nguyên 64-bit (`int`) nhanh hơn sinh chuỗi `board_fen()` khoảng **40 lần**.
2. **Duyệt tại chỗ (`b.push(m)` / `b.pop()`) kèm bảng `visited` theo độ sâu còn lại:**
   - Lưu `state_key = b._transposition_key()` vào `best_remaining_depth: dict[tuple, int]`. Nếu đã từng thăm `state_key` với độ sâu còn lại `>= depth`, cắt nhánh ngay lập tức!
   - Khi tìm thấy trạng thái khớp `target_sig`, trả về `b.copy(stack=True)` (chỉ copy **đúng 1 lần duy nhất khi trúng đích**!).

---

## 3. Tối ưu `_reconcile_with_history` & Quản lý `game_id` trong `BoardState` (`core/tracker.py:112-228`)

1. **Thêm thuộc tính `self.game_id: int = 1` vào `BoardState`:**
   - Khi `push(move)` hoặc khi `resync()` khôi phục nối tiếp thành công từ lịch sử cũ (`_reconcile_with_history` khớp): **giữ nguyên `self.game_id`** để Stockfish giữ ấm bảng băm Transposition Table (`Hash`).
   - Khi `resync()` phát hiện ván cờ mới / màn Puzzle Rush mới (không khớp lịch sử cũ): **tăng `self.game_id += 1`** để `ChessEngine` tự động phát `ucinewgame` làm sạch bảng băm cũ.
2. **Tối ưu `_reconcile_with_history(board_fen)`:**
   - Parse `target_board` 1 lần ra `target_sig` (8 bitboard), sau đó dùng `self.board.push(move)` / `self.board.pop()` trên một bản sao duy nhất để kiểm tra khớp `target_sig`, thay vì tạo 40 bản `copy(stack=True)` + 40 chuỗi `board_fen()`.

---

## 4. Loại bỏ Khởi tạo Lặp `chess.Board(fen)` Giữa Các Luồng (`core/worker.py`, `main.py`)

### Hiện trạng
Mỗi khi có nước đi mới, chuỗi `fen` được parse lại thành `chess.Board(fen)` ở 4 nơi:
1. `BoardState` (`core/tracker.py`)
2. `AppCoordinator.on_board_updated` (`main.py:71`)
3. `ChessBoardWidget.set_position` (`ui/secondary_board.py:143` + lặp thêm 40 nước tìm `last_move`)
4. `ChessEngine.analyse` (`core/engine_logic.py:45`)

### Thiết kế cập nhật
1. Tạo `@dataclass(frozen=True) class BoardSnapshot` trong `core/tracker.py`:
   ```python
   @dataclass(frozen=True)
   class BoardSnapshot:
       revision: int
       game_id: int
       fen: str
       turn: bool                      # chess.WHITE / chess.BLACK
       is_valid: bool
       last_move_uci: str | None       # Ví dụ "e2e4", hoặc None nếu vừa Resync tĩnh
       board_copy: chess.Board         # Bản copy bất biến có đầy đủ move_stack
   ```
2. Vẫn giữ signal `board_updated = pyqtSignal(int, str)` (hoặc phát kèm signal mở rộng `snapshot_updated = pyqtSignal(object)`) để **không làm gãy bất kỳ unit test nào đang lắng nghe `board_updated(revision, fen)`**!
3. Trong `AppCoordinator`:
   - Nhận `BoardSnapshot` trực tiếp: đọc ngay `snapshot.is_valid`, `snapshot.turn`, truyền `snapshot.last_move_uci` cho `SecondaryBoardUI` và truyền `snapshot.board_copy` + `snapshot.game_id` xuống `EngineWorker.submit(...)` → **0 lần parse lại `chess.Board(fen)` thừa** trên cả luồng GUI lẫn luồng Engine!

---

## 5. Kế hoạch Kiểm thử (`tests/test_tracker.py`)

1. Kiểm thử toàn diện `move_changed_bb()` trên cả 4 nhóm nước đi đặc biệt:
   - Nước đi thường & ăn quân (2 ô thay đổi).
   - Phong cấp Tốt `e7e8q`, `e7d8n` (2 ô thay đổi + phân biệt quân phong cấp).
   - Bắt Tốt qua đường `En Passant` cho cả Trắng và Đen (3 ô thay đổi).
   - Nhập thành cánh Vua `O-O` và cánh Hậu `O-O-O` cho cả Trắng và Đen (4 ô thay đổi).
2. Kiểm thử `game_id`:
   - Xác nhận `push()` và `resync()` nối tiếp 1 nước giữ nguyên `game_id`.
   - Xác nhận `resync()` sang thế cờ Puzzle hoàn toàn mới làm tăng `game_id`.
