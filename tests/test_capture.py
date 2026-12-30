from pathlib import Path
import cv2
import numpy as np

from core.capture import BoardCapture, TemplateRecognizer


def paint_piece(image, row, col, color=(240, 240, 240)):
    size = image.shape[0] // 8
    center = (col * size + size // 2, row * size + size // 2)
    cv2.circle(image, center, size // 4, color, -1)
    cv2.circle(image, center, size // 4, (20, 20, 20), 3)


def test_detects_two_changed_squares_white_orientation():
    capture = BoardCapture({"left": 0, "top": 0, "width": 800, "height": 800}, "white")
    before = np.full((800, 800, 3), 100, dtype=np.uint8)
    after = before.copy()
    paint_piece(before, 6, 4)
    paint_piece(after, 4, 4)
    assert set(capture.changed_squares(before, after)) == {"e2", "e4"}


def test_square_center_black_orientation():
    capture = BoardCapture({"left": -800, "top": 100, "width": 800, "height": 800}, "black")
    assert capture.square_center("h1") == (-750.0, 150.0)
    assert capture.square_center("a8") == (-50.0, 850.0)


def test_orientation_is_inferred_from_piece_centroids():
    white_at_bottom = [
        (7, 4, "K"), (6, 0, "P"), (6, 7, "P"),
        (0, 4, "k"), (1, 0, "p"), (1, 7, "p"),
    ]
    black_at_bottom = [
        (0, 4, "K"), (1, 0, "P"), (1, 7, "P"),
        (7, 4, "k"), (6, 0, "p"), (6, 7, "p"),
    ]
    assert TemplateRecognizer._infer_orientation(white_at_bottom) == "white"
    assert TemplateRecognizer._infer_orientation(black_at_bottom) == "black"


def test_orientation_puzzle_endgame_and_pawn_rules():
    # Scenario: White attacking near Black back rank (Queen on row 1, King on row 2),
    # but Black has pawn structure on rows 3,4 and King on row 1.
    # Old algorithm failed here, new algorithm succeeds.
    endgame_pieces = [
        (2, 4, "K"), (1, 3, "Q"),
        (1, 5, "k"), (3, 2, "p"), (4, 3, "p"), (5, 6, "r"),
    ]
    assert TemplateRecognizer._infer_orientation(endgame_pieces, "white") == "white"

    # Bad pawn rank rule: pawn on row 0 or 7 is illegal on that back rank
    # White King on 7, Black King on 0, pawn on row 6 belongs to White
    pawn_home = [
        (7, 4, "K"), (0, 4, "k"), (6, 4, "P"),
    ]
    assert TemplateRecognizer._infer_orientation(pawn_home) == "white"


def test_template_recognizer_starting_board_recognition():
    import glob
    rec = TemplateRecognizer(threshold=0.65, ambiguity_margin=0.01)
    assert rec.ready

    # Verify each piece template self-classifies correctly
    for f in rec.directory.glob("*.png"):
        if "empty" in f.name:
            continue
        img = cv2.imread(str(f))
        piece_type, score, amb = rec.classify_square(img)
        expected = Path(f).name.lower()[:2]
        assert piece_type == expected
        assert score >= 0.90
        assert amb is False


def test_template_recognizer_preset_switch():
    rec = TemplateRecognizer(preset="standard")
    assert rec.preset == "standard"
    assert rec.ready
    assert "standard" in str(rec.directory).lower()

    rec.set_preset("puzzle")
    assert rec.preset == "puzzle"
    assert rec.ready
    assert "puzzle" in str(rec.directory).lower()


def _legacy_changed_squares(
    capture: BoardCapture,
    reference: np.ndarray,
    current: np.ndarray,
    pixel_threshold: int = 35,
    score_threshold: float = 0.08,
) -> list[str]:
    if reference.shape != current.shape:
        return []
    changed: list[tuple[str, float]] = []
    for row in range(8):
        for col in range(8):
            x1 = round(col * capture.sq_width)
            x2 = round((col + 1) * capture.sq_width)
            y1 = round(row * capture.sq_height)
            y2 = round((row + 1) * capture.sq_height)
            mx = max(1, round((x2 - x1) * 0.16))
            my = max(1, round((y2 - y1) * 0.16))
            before = reference[y1 + my:y2 - my, x1 + mx:x2 - mx]
            after = current[y1 + my:y2 - my, x1 + mx:x2 - mx]
            if before.size == 0 or after.size == 0:
                continue
            delta = np.max(cv2.absdiff(before, after), axis=2)
            pixel_ratio = float(np.count_nonzero(delta > pixel_threshold)) / delta.size
            edge_a = cv2.Canny(cv2.cvtColor(before, cv2.COLOR_BGR2GRAY), 50, 140)
            edge_b = cv2.Canny(cv2.cvtColor(after, cv2.COLOR_BGR2GRAY), 50, 140)
            edge_ratio = float(np.count_nonzero(cv2.bitwise_xor(edge_a, edge_b))) / edge_a.size
            score = 0.35 * pixel_ratio + 0.65 * edge_ratio
            if score >= score_threshold:
                changed.append((capture.square_name(row, col), score))
    changed.sort(key=lambda item: item[1], reverse=True)
    return [name for name, _ in changed]


def _build_synthetic_starting_board(preset: str = "standard", orientation: str = "white") -> np.ndarray:
    import chess
    from core.capture import PIECE_TO_FEN

    rec = TemplateRecognizer(preset=preset)
    d = rec.directory
    empty_l = cv2.resize(cv2.imread(str(d / "empty_light.png")), (91, 91))
    empty_d = cv2.resize(cv2.imread(str(d / "empty_dark.png")), (91, 91))

    by_sym_parity: dict[tuple[str, int], np.ndarray] = {}
    for p in sorted(d.glob("*.png")):
        if "empty" in p.name:
            continue
        parts = p.stem.lower().split("_")
        pt = parts[0]
        if pt in PIECE_TO_FEN and len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
            par = (int(parts[1]) + int(parts[2])) % 2
            by_sym_parity.setdefault(
                (PIECE_TO_FEN[pt], par),
                cv2.resize(cv2.imread(str(p)), (91, 91)),
            )

    start_board = chess.Board()
    white_board = np.zeros((728, 728, 3), dtype=np.uint8)
    for r in range(8):
        for c in range(8):
            par = (r + c) % 2
            piece = start_board.piece_at(chess.square(c, 7 - r))
            if piece is not None:
                cell = by_sym_parity.get((piece.symbol(), par))
                if cell is None:
                    cell = by_sym_parity[(piece.symbol(), 1 - par)]
            else:
                cell = empty_l if par == 0 else empty_d
            white_board[r * 91:(r + 1) * 91, c * 91:(c + 1) * 91] = cell

    if orientation == "white":
        return white_board
    black_board = np.zeros_like(white_board)
    for r in range(8):
        for c in range(8):
            black_board[r * 91:(r + 1) * 91, c * 91:(c + 1) * 91] = white_board[
                (7 - r) * 91:(8 - r) * 91,
                (7 - c) * 91:(8 - c) * 91,
            ]
    return black_board


def test_geometry_snapshot_and_thread_safe_methods():
    import threading
    from core.capture import GeometrySnapshot

    capture = BoardCapture({"left": 10, "top": 20, "width": 728, "height": 728}, "white")
    assert isinstance(capture._lock, type(threading.RLock()))

    snap = capture.geometry_snapshot()
    assert snap == GeometrySnapshot(
        left=10,
        top=20,
        width=728,
        height=728,
        sq_width=91.0,
        sq_height=91.0,
        orientation="white",
    )

    capture.set_orientation("black")
    assert capture.orientation == "black"
    assert capture.geometry_snapshot().orientation == "black"
    assert capture.square_name(0, 0) == "h1"

    errors: list[Exception] = []

    def writer():
        try:
            for i in range(100):
                orient = "black" if i % 2 else "white"
                capture.set_geometry(
                    {"left": i, "top": i * 2, "width": 800, "height": 800},
                    orient,
                )
                capture.set_orientation(orient)
        except Exception as exc:
            errors.append(exc)

    def reader():
        try:
            for _ in range(100):
                s = capture.geometry_snapshot()
                assert s.orientation in {"white", "black"}
                cx, cy = capture.square_center("e4")
                assert isinstance(cx, float) and isinstance(cy, float)
                assert len(capture.square_name(3, 4)) == 2
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_changed_squares_equivalence_and_lazy_reference_cache():
    capture = BoardCapture({"left": 0, "top": 0, "width": 728, "height": 728}, "white")
    before = _build_synthetic_starting_board("standard", "white")

    # 1. Idle frame equivalence
    idle = before.copy()
    assert capture.changed_squares(before, idle) == []

    # 2. Normal 2-square move (e2 -> e4)
    after_move = before.copy()
    after_move[6 * 91:7 * 91, 4 * 91:5 * 91] = before[4 * 91:5 * 91, 4 * 91:5 * 91]
    after_move[4 * 91:5 * 91, 4 * 91:5 * 91] = before[6 * 91:7 * 91, 4 * 91:5 * 91]
    ref_cache = capture.build_reference_cache(before)
    assert all(edge is None for edge in ref_cache.cell_edges)

    fast_res = capture.changed_squares(before, after_move, ref_cache=ref_cache)
    legacy_res = _legacy_changed_squares(capture, before, after_move)
    assert fast_res == legacy_res
    assert set(fast_res) == {"e2", "e4"}
    # Only the 2 changed cells computed reference Canny edges lazily
    computed_indices = [idx for idx, e in enumerate(ref_cache.cell_edges) if e is not None]
    assert computed_indices == [4 * 8 + 4, 6 * 8 + 4]

    # 3. 4-square castling-like change in black orientation (auto-cache path)
    capture.set_orientation("black")
    after_castle = before.copy()
    paint_piece(after_castle, 7, 0, (40, 40, 220))
    paint_piece(after_castle, 7, 1, (220, 40, 40))
    paint_piece(after_castle, 7, 2, (40, 220, 40))
    paint_piece(after_castle, 7, 3, (220, 220, 40))
    assert capture.changed_squares(before, after_castle) == _legacy_changed_squares(
        capture, before, after_castle
    )


def test_changed_squares_idle_speed_under_2ms():
    import time

    capture = BoardCapture({"left": 0, "top": 0, "width": 728, "height": 728}, "white")
    before = _build_synthetic_starting_board("standard", "white")
    current = before.copy()
    ref_cache = capture.build_reference_cache(before)

    for _ in range(5):
        capture.changed_squares(before, current, ref_cache=ref_cache)

    iterations = 100
    started = time.perf_counter()
    for _ in range(iterations):
        res = capture.changed_squares(before, current, ref_cache=ref_cache)
    avg_ms = (time.perf_counter() - started) * 1000.0 / iterations
    assert res == []
    assert avg_ms < 2.0, f"Idle changed_squares too slow: {avg_ms:.3f} ms"


def test_compiled_templates_parity_and_recognize_board_auto_speed():
    import time
    import chess
    from core.capture import CompiledTemplate

    rec = TemplateRecognizer(preset="standard", threshold=0.62, ambiguity_margin=0.01)
    assert rec.ready
    assert len(rec.compiled_templates) == 24
    assert all(isinstance(ct, CompiledTemplate) for ct in rec.compiled_templates)
    assert all(ct.square_parity in (0, 1) for ct in rec.compiled_templates)

    white_img = _build_synthetic_starting_board("standard", "white")
    black_img = _build_synthetic_starting_board("standard", "black")

    res_w = rec.recognize_board_auto(white_img, "white")
    assert res_w.board_fen == chess.STARTING_BOARD_FEN
    assert res_w.orientation == "white"
    assert res_w.unknown_squares == ()

    res_b = rec.recognize_board_auto(black_img, "white")
    assert res_b.board_fen == chess.STARTING_BOARD_FEN
    assert res_b.orientation == "black"
    assert res_b.unknown_squares == ()

    # Warmup + benchmark 32-piece 728x728 board recognition (< 25 ms SLA)
    for _ in range(3):
        rec.recognize_board_auto(white_img, "white")

    runs = 20
    started = time.perf_counter()
    for _ in range(runs):
        out = rec.recognize_board_auto(white_img, "white")
    avg_ms = (time.perf_counter() - started) * 1000.0 / runs
    assert out.board_fen == chess.STARTING_BOARD_FEN
    assert avg_ms < 25.0, f"recognize_board_auto too slow: {avg_ms:.2f} ms"


def test_ensure_royal_templates_handles_black_calibration_and_parity_fallback(tmp_path):
    import shutil
    from core.capture import ensure_royal_templates

    src_dir = TemplateRecognizer(preset="puzzle").directory
    # Copy only Black-at-bottom royal filenames + standard pieces into tmp_path
    black_dir = tmp_path / "black_cal"
    black_dir.mkdir()
    for p in src_dir.glob("*.png"):
        name = p.name.lower()
        if name in {"bk_0_3.png", "bq_0_4.png", "wk_7_3.png", "wq_7_4.png"}:
            continue
        if name == "bk_0_4.png":
            shutil.copy2(p, black_dir / "bk_7_3.png")
        elif name == "bq_0_3.png":
            shutil.copy2(p, black_dir / "bq_7_4.png")
        elif name == "wk_7_4.png":
            shutil.copy2(p, black_dir / "wk_0_3.png")
        elif name == "wq_7_3.png":
            shutil.copy2(p, black_dir / "wq_0_4.png")
        else:
            shutil.copy2(p, black_dir / p.name)

    ensure_royal_templates(black_dir)
    for expected in ("bk_7_4.png", "bq_7_3.png", "wk_0_4.png", "wq_0_3.png"):
        assert (black_dir / expected).exists()

    rec = TemplateRecognizer(directory=black_dir, threshold=0.62, ambiguity_margin=0.01)
    assert len(rec.compiled_templates) == 24
    for parity in (0, 1):
        assert len({ct.piece_type for ct in rec._compiled_by_parity[parity]}) == 12

    # Even without empty_light/empty_dark, parity fallback must still keep all 12 piece types
    no_empty_dir = tmp_path / "no_empty"
    no_empty_dir.mkdir()
    for p in black_dir.glob("*.png"):
        if p.name.lower() in {"empty_light.png", "empty_dark.png", "bk_7_4.png", "bq_7_3.png", "wk_0_4.png", "wq_0_3.png"}:
            continue
        shutil.copy2(p, no_empty_dir / p.name)
    rec_fallback = TemplateRecognizer(directory=no_empty_dir, threshold=0.62, ambiguity_margin=0.01)
    for parity in (0, 1):
        assert len({ct.piece_type for ct in rec_fallback._compiled_by_parity[parity]}) == 12
