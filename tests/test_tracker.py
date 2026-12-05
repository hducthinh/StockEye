import chess

from core.capture import RecognitionResult
from core.tracker import BoardState, LegalMoveResolver, changed_squares_for_move


def resolve(fen, squares):
    board = chess.Board(fen)
    return LegalMoveResolver().resolve(board, squares).move


def test_normal_move_changes_two_squares():
    board = chess.Board()
    move = chess.Move.from_uci("e2e4")
    assert changed_squares_for_move(board, move) == {"e2", "e4"}
    assert resolve(board.fen(), {"e2", "e4"}) == move


def test_capture_changes_two_squares():
    board = chess.Board("7k/8/8/3p4/4P3/8/8/7K w - - 0 1")
    move = chess.Move.from_uci("e4d5")
    assert changed_squares_for_move(board, move) == {"e4", "d5"}
    assert resolve(board.fen(), {"e4", "d5"}) == move


def test_en_passant_changes_three_squares():
    board = chess.Board("7k/8/8/3pP3/8/8/8/7K w - d6 0 1")
    move = chess.Move.from_uci("e5d6")
    assert changed_squares_for_move(board, move) == {"e5", "d5", "d6"}
    assert resolve(board.fen(), {"e5", "d5", "d6"}) == move


def test_castling_changes_four_squares():
    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    move = chess.Move.from_uci("e1g1")
    assert changed_squares_for_move(board, move) == {"e1", "f1", "g1", "h1"}
    assert resolve(board.fen(), {"e1", "f1", "g1", "h1"}) == move


def test_promotion_defaults_to_queen_when_image_is_unavailable():
    board = chess.Board("7k/P7/8/8/8/8/8/7K w - - 0 1")
    result = LegalMoveResolver().resolve(board, {"a7", "a8"})
    assert result.move == chess.Move.from_uci("a7a8q")
    assert len(result.candidates) == 4


def test_unmatched_change_is_rejected():
    result = LegalMoveResolver().resolve(chess.Board(), {"e2", "e5"})
    assert result.move is None


def test_resync_is_transactional_for_invalid_board():
    state = BoardState("white")
    old_fen = state.board.fen()
    ok, _ = state.resync(RecognitionResult("8/8/8/8/8/8/8/8", 0.9, ()))
    assert not ok
    assert state.board.fen() == old_fen


def test_resync_replays_one_move_and_preserves_metadata():
    state = BoardState("white")
    after = chess.Board()
    after.push_uci("e2e4")
    ok, _ = state.resync(RecognitionResult(after.board_fen(), 0.9, ()))
    assert ok
    assert state.board.peek() == chess.Move.from_uci("e2e4")
    assert state.board.turn == chess.BLACK
    assert state.board.has_kingside_castling_rights(chess.WHITE)


def test_resync_starting_position_creates_fresh_game():
    state = BoardState("black")
    # Simulate an endgame from previous game
    state.board = chess.Board("7k/8/8/8/8/8/8/7K b - - 0 50")
    ok, msg = state.resync(RecognitionResult(chess.STARTING_BOARD_FEN, 0.95, ()))
    assert ok
    assert "Ván mới: xuất phát" in msg
    assert state.board.turn == chess.WHITE
    assert state.board.has_kingside_castling_rights(chess.WHITE)
    assert state.board.has_queenside_castling_rights(chess.WHITE)
    assert state.board.has_kingside_castling_rights(chess.BLACK)
    assert state.board.has_queenside_castling_rights(chess.BLACK)
    assert len(state.board.move_stack) == 0


def test_resync_opening_moves_reconstructs_history_and_castling():
    state = BoardState("white")
    # Simulate an endgame from previous game
    state.board = chess.Board("7k/8/8/8/8/8/8/7K b - - 0 50")

    # Opponent already played 1. e4 before resync
    board_after_e4 = chess.Board()
    board_after_e4.push_uci("e2e4")

    ok, msg = state.resync(RecognitionResult(board_after_e4.board_fen(), 0.95, ()))
    assert ok
    assert "Ván mới: đã đi 1 nước" in msg
    assert state.board.turn == chess.BLACK
    assert state.board.peek() == chess.Move.from_uci("e2e4")
    assert state.board.has_kingside_castling_rights(chess.WHITE)
    assert state.board.has_kingside_castling_rights(chess.BLACK)


def test_resync_opening_multi_moves_reconstructs_turn_and_castling():
    state = BoardState("white")
    # 4 plies: 1. e4 e5 2. Nf3 Nc6
    board_4_plies = chess.Board()
    for uci in ["e2e4", "e7e5", "g1f3", "b8c6"]:
        board_4_plies.push_uci(uci)

    ok, msg = state.resync(RecognitionResult(board_4_plies.board_fen(), 0.95, ()))
    assert ok
    assert "Ván mới: đã đi 4 nước" in msg
    assert state.board.turn == chess.WHITE
    assert state.board.has_kingside_castling_rights(chess.WHITE)
    assert state.board.has_kingside_castling_rights(chess.BLACK)


def test_resync_resolves_ambiguous_squares():
    state = BoardState("white")
    # Base FEN has b on g8 and b on h8 (Black king is missing because of ambiguity)
    fen_amb = "r5bb/b1p2p1p/p2p3B/4p3/1p5r/8/1P1Q1PPK/R4R2"
    rec = RecognitionResult(
        fen_amb,
        0.70,
        ("g8", "h8"),
        None,
        "white",
        (("g8", ("r", "b")), ("h8", ("k", "b", "q"))),
    )
    ok, msg = state.resync(rec)
    assert ok
    assert "Tự sửa ô chưa chắc chắn" in msg
    assert state.board.is_valid()
    assert state.board.piece_at(chess.G8) == chess.Piece(chess.ROOK, chess.BLACK)
    assert state.board.piece_at(chess.H8) == chess.Piece(chess.KING, chess.BLACK)
    assert state.board.turn == chess.WHITE
    assert [m.uci() for m in state.board.legal_moves] == ["h2g1"]


def test_resync_recovers_missing_king():
    state = BoardState("white")
    # Missing black king, no ambiguous options provided
    fen_no_king = "r5rb/b1p2p1p/p2p3B/4p3/1p5r/8/1P1Q1PPK/R4R2"
    rec = RecognitionResult(
        fen_no_king,
        0.70,
        ("h8",),
        None,
        "white",
        (),
    )
    ok, msg = state.resync(rec)
    assert ok
    assert state.board.is_valid()
    assert state.board.king(chess.BLACK) is not None


def test_worker_flip_orientation():
    import queue
    from core.capture import BoardCapture
    from core.worker import BoardTrackingWorker

    capture = BoardCapture({"left": 0, "top": 0, "width": 400, "height": 400}, "white")
    config = {
        "board_orientation": "white",
        "selected_side": "white",
        "lock_orientation": False,
        "recognition_threshold": 0.65,
        "recognition_margin": 0.01,
        "active_preset": "standard",
        "pixel_diff_threshold": 35,
        "square_change_threshold": 0.08,
    }
    worker = BoardTrackingWorker(capture, queue.Queue(), config)

    assert worker.capture.orientation == "white"
    assert worker.state.selected_side == "white"
    assert worker.config["lock_orientation"] is False

    new_side = worker.flip_orientation()
    assert new_side == "black"
    assert worker.capture.orientation == "black"
    assert worker.state.selected_side == "black"
    assert worker.config["lock_orientation"] is True
    assert worker.config["board_orientation"] == "black"

    new_side2 = worker.flip_orientation()
    assert new_side2 == "white"
    assert worker.capture.orientation == "white"
    assert worker.state.selected_side == "white"
    assert worker.config["lock_orientation"] is True


def _legacy_changed_squares_for_move(board: chess.Board, move: chess.Move) -> frozenset[str]:
    after = board.copy(stack=False)
    after.push(move)
    return frozenset(
        chess.square_name(sq)
        for sq in chess.SQUARES
        if board.piece_at(sq) != after.piece_at(sq)
    )


def test_move_changed_bb_special_moves_and_kiwipete_equivalence():
    from core.tracker import move_changed_bb

    # 1. Black En Passant (3 bits)
    ep_black = chess.Board("7k/8/8/8/3pP3/8/8/7K b - e3 0 1")
    mv_ep_b = chess.Move.from_uci("d4e3")
    assert chess.popcount(move_changed_bb(ep_black, mv_ep_b)) == 3
    assert changed_squares_for_move(ep_black, mv_ep_b) == {"d4", "e4", "e3"}
    assert resolve(ep_black.fen(), {"d4", "e4", "e3"}) == mv_ep_b

    # 2. White & Black Queenside and Kingside Castling (4 bits each)
    castle_w = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    mv_wq = chess.Move.from_uci("e1c1")
    assert chess.popcount(move_changed_bb(castle_w, mv_wq)) == 4
    assert changed_squares_for_move(castle_w, mv_wq) == {"a1", "c1", "d1", "e1"}
    assert resolve(castle_w.fen(), {"a1", "c1", "d1", "e1"}) == mv_wq

    castle_b = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1")
    for uci, expected in (
        ("e8g8", {"e8", "f8", "g8", "h8"}),
        ("e8c8", {"a8", "c8", "d8", "e8"}),
    ):
        mv = chess.Move.from_uci(uci)
        assert chess.popcount(move_changed_bb(castle_b, mv)) == 4
        assert changed_squares_for_move(castle_b, mv) == expected
        assert resolve(castle_b.fen(), expected) == mv

    # 3. Capture promotion + underpromotion resolution with recognizer stub
    promo_board = chess.Board("3r3k/4P3/8/8/8/8/8/7K w - - 0 1")
    for promo_uci in ("e7e8q", "e7e8n", "e7d8q", "e7d8n"):
        mv_p = chess.Move.from_uci(promo_uci)
        assert chess.popcount(move_changed_bb(promo_board, mv_p)) == 2
        assert changed_squares_for_move(promo_board, mv_p) == _legacy_changed_squares_for_move(
            promo_board, mv_p
        )

    class _StubKnightRecognizer:
        def classify_square(self, _img):
            return "wn", 0.99, False

    import numpy as np
    underpromo = LegalMoveResolver().resolve(
        promo_board,
        {"e7", "d8"},
        destination_image=np.zeros((64, 64, 3), dtype=np.uint8),
        recognizer=_StubKnightRecognizer(),
    )
    assert underpromo.move == chess.Move.from_uci("e7d8n")

    # 4. Exhaustive equivalence across all legal moves on KiwiPete tactical position
    kiwipete = chess.Board(
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    )
    for mv in kiwipete.legal_moves:
        assert changed_squares_for_move(kiwipete, mv) == _legacy_changed_squares_for_move(
            kiwipete, mv
        )

    # 5. Invalid square name rejected gracefully
    bad = LegalMoveResolver().resolve(chess.Board(), ["e2", "z9"])
    assert bad.move is None
    assert bad.reason is not None


def test_reconcile_from_starting_board_zobrist_pruning():
    import time
    from core.tracker import reconcile_from_starting_board

    # Transposition-rich 4-ply opening (1. Nf3 Nc6 2. e4 e5)
    target = chess.Board()
    for uci in ("g1f3", "b8c6", "e2e4", "e7e5"):
        target.push_uci(uci)

    reconciled = reconcile_from_starting_board(target.board_fen(), max_depth=4)
    assert reconciled is not None
    assert reconciled.board_fen() == target.board_fen()
    assert reconciled.turn == chess.WHITE
    assert len(reconciled.move_stack) == 4
    assert reconciled.has_kingside_castling_rights(chess.WHITE)
    assert reconciled.has_queenside_castling_rights(chess.BLACK)

    # Unreachable position with <= 8 changed squares vs starting board (kings swapped)
    impossible = chess.Board()
    impossible.set_piece_at(chess.E1, chess.Piece(chess.QUEEN, chess.WHITE))
    impossible.set_piece_at(chess.D1, chess.Piece(chess.KING, chess.WHITE))
    t0 = time.perf_counter()
    none_res = reconcile_from_starting_board(impossible.board_fen(), max_depth=4)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert none_res is None
    assert elapsed_ms < 100.0


def test_board_state_game_id_and_snapshot():
    from core.tracker import BoardSnapshot

    state = BoardState("white")
    assert state.game_id == 1

    snap0 = state.snapshot()
    assert isinstance(snap0, BoardSnapshot)
    assert snap0.revision == 0
    assert snap0.game_id == 1
    assert snap0.turn == chess.WHITE
    assert snap0.is_valid is True
    assert snap0.last_move_uci is None
    assert snap0.fen == state.board.fen()

    # 1. push() preserves game_id and populates last_move_uci
    rev1 = state.push(chess.Move.from_uci("e2e4"))
    assert rev1 == 1
    assert state.game_id == 1
    snap1 = state.snapshot()
    assert snap1.revision == 1
    assert snap1.game_id == 1
    assert snap1.turn == chess.BLACK
    assert snap1.last_move_uci == "e2e4"
    # Mutating board_copy does not mutate internal BoardState.board
    snap1.board_copy.push_uci("e7e5")
    assert state.board.turn == chess.BLACK

    # 2. 1-move forward history resync preserves game_id
    after_e5 = state.board.copy(stack=True)
    after_e5.push_uci("e7e5")
    ok, _ = state.resync(RecognitionResult(after_e5.board_fen(), 0.95, ()))
    assert ok
    assert state.game_id == 1
    assert state.snapshot().last_move_uci == "e7e5"

    # 3. Failed resync leaves game_id and revision untouched
    prev_rev = state.revision
    ok_bad, _ = state.resync(RecognitionResult("8/8/8/8/8/8/8/8", 0.95, ()))
    assert not ok_bad
    assert state.game_id == 1
    assert state.revision == prev_rev

    # 4. Resync to unrelated puzzle position increments game_id
    puzzle_fen = "7k/5Q2/6K1/8/8/8/8/8"
    ok_puz, _ = state.resync(RecognitionResult(puzzle_fen, 0.95, ()))
    assert ok_puz
    assert state.game_id == 2
    snap_puz = state.snapshot()
    assert snap_puz.game_id == 2
    assert snap_puz.last_move_uci is None

    # 5. Resync back to starting position (new game) increments game_id again
    ok_new, _ = state.resync(RecognitionResult(chess.STARTING_BOARD_FEN, 0.95, ()))
    assert ok_new
    assert state.game_id == 3


