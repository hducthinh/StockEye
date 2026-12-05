from __future__ import annotations

import itertools
from dataclasses import dataclass

import chess
import numpy as np

from core.capture import PIECE_TO_FEN, RecognitionResult, TemplateRecognizer


@dataclass(frozen=True)
class MoveResolution:
    move: chess.Move | None
    candidates: tuple[chess.Move, ...]
    reason: str | None = None


@dataclass(frozen=True)
class BoardSnapshot:
    revision: int
    game_id: int
    fen: str
    turn: bool
    is_valid: bool
    last_move_uci: str | None
    board_copy: chess.Board


def move_changed_bb(board: chess.Board, move: chess.Move) -> int:
    """Return 64-bit bitmask of visually changed squares for `move` on `board` in O(1)."""
    from_bb = chess.BB_SQUARES[move.from_square]
    mask = from_bb | chess.BB_SQUARES[move.to_square]

    if board.ep_square == move.to_square and (from_bb & board.pawns) and board.is_en_passant(move):
        ep_captured_sq = chess.square(
            chess.square_file(move.to_square),
            chess.square_rank(move.from_square),
        )
        mask |= chess.BB_SQUARES[ep_captured_sq]
    elif (from_bb & board.kings) and board.castling_rights and board.is_castling(move):
        rank = chess.square_rank(move.from_square)
        if board.is_kingside_castling(move):
            rook_from = chess.square(7, rank)
            rook_to = chess.square(5, rank)
        else:
            rook_from = chess.square(0, rank)
            rook_to = chess.square(3, rank)
        mask |= chess.BB_SQUARES[rook_from] | chess.BB_SQUARES[rook_to]

    return mask


def changed_squares_for_move(board: chess.Board, move: chess.Move) -> frozenset[str]:
    bb = move_changed_bb(board, move)
    return frozenset(chess.square_name(sq) for sq in chess.scan_reversed(bb))


class LegalMoveResolver:
    def resolve(
        self,
        board: chess.Board,
        changed_squares: list[str] | set[str] | frozenset[str] | tuple[str, ...],
        destination_image: np.ndarray | None = None,
        recognizer: TemplateRecognizer | None = None,
    ) -> MoveResolution:
        observed_bb = 0
        for sq_name in changed_squares:
            try:
                observed_bb |= chess.BB_SQUARES[chess.parse_square(sq_name)]
            except ValueError:
                return MoveResolution(None, (), f"Tên ô không hợp lệ: {sq_name}")

        if observed_bb == 0:
            return MoveResolution(None, (), "Không có nước hợp lệ khớp các ô thay đổi")

        candidates = tuple(
            move for move in board.legal_moves
            if move_changed_bb(board, move) == observed_bb
        )
        if not candidates:
            return MoveResolution(None, (), "Không có nước hợp lệ khớp các ô thay đổi")
        if len(candidates) == 1:
            return MoveResolution(candidates[0], candidates)

        if all(move.promotion for move in candidates):
            selected = self._resolve_promotion(candidates, destination_image, recognizer)
            return MoveResolution(selected, candidates, None if selected else "Không xác định được quân phong cấp")
        return MoveResolution(None, candidates, "Có nhiều nước hợp lệ cùng khớp")

    @staticmethod
    def _resolve_promotion(
        candidates: tuple[chess.Move, ...],
        destination_image: np.ndarray | None,
        recognizer: TemplateRecognizer | None,
    ) -> chess.Move | None:
        if destination_image is not None and recognizer is not None:
            piece_type, _, ambiguous = recognizer.classify_square(destination_image)
            if piece_type and not ambiguous:
                fen_symbol = PIECE_TO_FEN[piece_type].lower()
                promotion_type = {
                    "q": chess.QUEEN, "r": chess.ROOK,
                    "b": chess.BISHOP, "n": chess.KNIGHT,
                }.get(fen_symbol)
                if promotion_type:
                    for move in candidates:
                        if move.promotion == promotion_type:
                            return move
        for move in candidates:
            if move.promotion == chess.QUEEN:
                return move
        return None


def _board_piece_signature(board: chess.Board) -> tuple[int, int, int, int, int, int, int, int]:
    return (
        board.occupied_co[chess.WHITE],
        board.occupied_co[chess.BLACK],
        board.pawns,
        board.knights,
        board.bishops,
        board.rooks,
        board.queens,
        board.kings,
    )


def reconcile_from_starting_board(target_board_fen: str, max_depth: int = 4) -> chess.Board | None:
    start = chess.Board()
    try:
        target_board = chess.Board(f"{target_board_fen} w - - 0 1")
    except ValueError:
        return None

    start_sig = _board_piece_signature(start)
    target_sig = _board_piece_signature(target_board)
    if start_sig == target_sig:
        return start

    diff_bb = 0
    for s_bb, t_bb in zip(start_sig, target_sig):
        diff_bb |= s_bb ^ t_bb
    if chess.popcount(diff_bb) > max_depth * 2:
        return None

    best_remaining_depth: dict[tuple, int] = {}

    def search(b: chess.Board, remaining: int) -> chess.Board | None:
        if remaining <= 0:
            return b.copy(stack=True) if _board_piece_signature(b) == target_sig else None

        state_key = b._transposition_key()
        if best_remaining_depth.get(state_key, -1) >= remaining:
            return None
        best_remaining_depth[state_key] = remaining

        for m in b.legal_moves:
            if (chess.BB_SQUARES[m.from_square] | chess.BB_SQUARES[m.to_square]) & diff_bb:
                b.push(m)
                if _board_piece_signature(b) == target_sig:
                    result = b.copy(stack=True)
                    b.pop()
                    return result
                if remaining > 1:
                    found = search(b, remaining - 1)
                    if found is not None:
                        b.pop()
                        return found
                b.pop()
        return None

    for d in range(1, max_depth + 1):
        found = search(start, d)
        if found is not None:
            return found
    return None


class BoardState:
    """Transactional owner of python-chess state, revision, and game_id."""

    def __init__(self, selected_side: str = "white"):
        self.board = chess.Board()
        self.revision = 0
        self.game_id: int = 1
        self.selected_side = selected_side
        self.synced = False

    def push(self, move: chess.Move) -> int:
        if move not in self.board.legal_moves:
            raise ValueError(f"Nước đi không hợp lệ: {move.uci()}")
        self.board.push(move)
        self.revision += 1
        self.synced = True
        return self.revision

    def snapshot(self, last_move_uci: str | None = None) -> BoardSnapshot:
        board_copy = self.board.copy(stack=True)
        if last_move_uci is None and board_copy.move_stack:
            last_move_uci = board_copy.peek().uci()
        return BoardSnapshot(
            revision=self.revision,
            game_id=self.game_id,
            fen=board_copy.fen(),
            turn=board_copy.turn,
            is_valid=board_copy.is_valid(),
            last_move_uci=last_move_uci,
            board_copy=board_copy,
        )

    def resync(self, recognition: RecognitionResult) -> tuple[bool, str]:
        if recognition.error:
            return False, recognition.error
        if not recognition.board_fen:
            return False, "Không nhận diện được bố cục quân"
        msg_detail = ""
        candidate = self._reconcile_with_history(recognition.board_fen)
        used_history = candidate is not None
        if candidate is None:
            from_start = reconcile_from_starting_board(recognition.board_fen, max_depth=4)
            if from_start is not None:
                candidate = from_start
                if len(candidate.move_stack) == 0:
                    msg_detail = " (Ván mới: xuất phát)"
                else:
                    msg_detail = f" (Ván mới: đã đi {len(candidate.move_stack)} nước)"

        if candidate is None:
            turn = "w" if self.selected_side == "white" else "b"
            for test_turn in ("w", "b"):
                try:
                    tb = chess.Board(f"{recognition.board_fen} {test_turn} - - 0 1")
                    if tb.is_valid() and tb.is_check():
                        turn = test_turn
                        break
                except ValueError:
                    pass

            castling = ""
            try:
                tb = chess.Board(f"{recognition.board_fen} w - - 0 1")
                if tb.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
                    if tb.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
                        castling += "K"
                    if tb.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
                        castling += "Q"
                if tb.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
                    if tb.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
                        castling += "k"
                    if tb.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
                        castling += "q"
            except Exception:
                pass
            if not castling:
                castling = "-"

            try:
                candidate = chess.Board(f"{recognition.board_fen} {turn} {castling} - 0 1")
            except ValueError:
                candidate = None

            if candidate is not None and not candidate.is_valid():
                alt_turn = "b" if turn == "w" else "w"
                try:
                    alt_candidate = chess.Board(f"{recognition.board_fen} {alt_turn} {castling} - 0 1")
                    if alt_candidate.is_valid():
                        candidate = alt_candidate
                except ValueError:
                    pass

        # If candidate is None or invalid, resolve using ambiguous options
        if candidate is None or not candidate.is_valid():
            if recognition.ambiguous_options:
                resolved = self._resolve_ambiguous_board(
                    recognition.board_fen,
                    recognition.ambiguous_options,
                    self.selected_side,
                )
                if resolved is not None:
                    candidate = resolved
                    used_history = False
                    msg_detail += " (Tự sửa ô chưa chắc chắn)"

        # If still invalid, try missing king recovery
        if candidate is not None and not candidate.is_valid():
            recovered = self._recover_missing_king(candidate)
            if recovered is not None:
                candidate = recovered
                used_history = False
                msg_detail += " (Khôi phục quân Vua)"

        if candidate is None or not candidate.is_valid():
            if recognition.unknown_squares:
                return False, "Ô chưa chắc chắn: " + ", ".join(recognition.unknown_squares)
            status_code = candidate.status() if candidate is not None else "Không xác định"
            return False, f"Bàn cờ không hợp lệ (status={status_code})"

        if not used_history:
            self.game_id += 1
        self.board = candidate
        self.revision += 1
        self.synced = True
        return True, "Đồng bộ thành công" + msg_detail

    def _reconcile_with_history(self, board_fen: str) -> chess.Board | None:
        try:
            target_board = chess.Board(f"{board_fen} w - - 0 1")
        except ValueError:
            return None
        target_sig = _board_piece_signature(target_board)
        if _board_piece_signature(self.board) == target_sig:
            return self.board.copy(stack=True)

        probe = self.board.copy(stack=True)
        matched_move: chess.Move | None = None
        for move in probe.legal_moves:
            probe.push(move)
            is_match = _board_piece_signature(probe) == target_sig
            probe.pop()
            if is_match:
                if matched_move is not None:
                    return None
                matched_move = move

        if matched_move is not None:
            probe.push(matched_move)
            return probe
        return None

    @staticmethod
    def _resolve_ambiguous_board(
        board_fen: str,
        ambiguous_options: tuple[tuple[str, tuple[str, ...]], ...],
        selected_side: str = "white",
    ) -> chess.Board | None:
        if not board_fen or not ambiguous_options:
            return None

        grid: list[list[str]] = []
        for row_str in board_fen.split("/"):
            row: list[str] = []
            for ch in row_str:
                if ch.isdigit():
                    row.extend([""] * int(ch))
                else:
                    row.append(ch)
            grid.append(row)

        sq_map: dict[str, list[str]] = {}
        for sq, opts in ambiguous_options:
            if len(sq) != 2:
                continue
            file_idx = ord(sq[0]) - ord("a")
            rank_idx = 8 - int(sq[1])
            if not (0 <= file_idx < 8 and 0 <= rank_idx < 8):
                continue
            curr = grid[rank_idx][file_idx]
            unique_opts: list[str] = []
            for p in (*opts, curr):
                if p and p not in unique_opts:
                    unique_opts.append(p)
            if len(unique_opts) > 1:
                sq_map[sq] = unique_opts

        if not sq_map:
            return None

        items = list(sq_map.items())[:4]
        sq_keys = [k for k, _ in items]
        option_lists = [v[:3] for _, v in items]

        candidates: list[tuple[chess.Board, int]] = []
        preferred_turn = "w" if selected_side == "white" else "b"
        other_turn = "b" if preferred_turn == "w" else "w"

        for combo in itertools.product(*option_lists):
            test_grid = [r[:] for r in grid]
            match_score = 0
            for idx, (sq, piece) in enumerate(zip(sq_keys, combo)):
                file_idx = ord(sq[0]) - ord("a")
                rank_idx = 8 - int(sq[1])
                test_grid[rank_idx][file_idx] = piece
                opts = option_lists[idx]
                if piece in opts:
                    match_score += (len(opts) - opts.index(piece))

            rows: list[str] = []
            for r in test_grid:
                encoded, empty = "", 0
                for p in r:
                    if not p:
                        empty += 1
                    else:
                        if empty:
                            encoded += str(empty)
                            empty = 0
                        encoded += p
                if empty:
                    encoded += str(empty)
                rows.append(encoded)
            test_fen = "/".join(rows)

            castling = ""
            if test_grid[7][4] == "K" and test_grid[7][7] == "R":
                castling += "K"
            if test_grid[7][4] == "K" and test_grid[7][0] == "R":
                castling += "Q"
            if test_grid[0][4] == "k" and test_grid[0][7] == "r":
                castling += "k"
            if test_grid[0][4] == "k" and test_grid[0][0] == "r":
                castling += "q"
            if not castling:
                castling = "-"

            for turn in (preferred_turn, other_turn):
                try:
                    tb = chess.Board(f"{test_fen} {turn} {castling} - 0 1")
                    if tb.is_valid():
                        score = match_score
                        if tb.legal_moves.count() > 0:
                            score += 20
                        if tb.is_check():
                            score += 5
                        candidates.append((tb, score))
                        break
                except ValueError:
                    pass

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[0][0]

    @staticmethod
    def _recover_missing_king(board: chess.Board) -> chess.Board | None:
        status = board.status()
        missing_white = bool(status & chess.Status.NO_WHITE_KING)
        missing_black = bool(status & chess.Status.NO_BLACK_KING)
        if not missing_white and not missing_black:
            return None

        current = board
        for side, is_missing in ((chess.WHITE, missing_white), (chess.BLACK, missing_black)):
            if not is_missing:
                continue
            king_piece = chess.Piece(chess.KING, side)
            non_pawn_squares = [
                sq for sq in chess.SQUARES
                if current.piece_at(sq) and current.piece_at(sq).color == side and current.piece_at(sq).piece_type != chess.PAWN
            ]
            found = None
            for sq in non_pawn_squares:
                test_b = current.copy()
                test_b.set_piece_at(sq, king_piece)
                if test_b.is_valid():
                    found = test_b
                    break
            if found is None:
                return None
            current = found

        return current if current.is_valid() else None



def square_crop(image: np.ndarray, square: str, orientation: str) -> np.ndarray:
    file_index = ord(square[0]) - ord("a")
    rank = int(square[1])
    if orientation == "black":
        col = 7 - file_index
        row = rank - 1
    else:
        col = file_index
        row = 8 - rank
    height, width = image.shape[:2]
    x1, x2 = round(col * width / 8), round((col + 1) * width / 8)
    y1, y2 = round(row * height / 8), round((row + 1) * height / 8)
    return image[y1:y2, x1:x2]
