from __future__ import annotations

import glob
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import mss
import numpy as np
import chess

from core.config import templates_dir


PIECE_TO_FEN = {
    "wk": "K", "wq": "Q", "wr": "R", "wb": "B", "wn": "N", "wp": "P",
    "bk": "k", "bq": "q", "br": "r", "bb": "b", "bn": "n", "bp": "p",
}


def ensure_royal_templates(target_dir: Path) -> None:
    """Tự động tạo mẫu đối lập cho 4 quân Vua/Hậu nếu thiếu trong thư mục templates."""
    empty_l_path = target_dir / "empty_light.png"
    empty_d_path = target_dir / "empty_dark.png"
    if not empty_l_path.exists() or not empty_d_path.exists():
        return
    empty_l = cv2.imread(str(empty_l_path))
    empty_d = cv2.imread(str(empty_d_path))
    if empty_l is None or empty_d is None:
        return

    def _synth_opp(src_name: str, src_bg: np.ndarray, dst_bg: np.ndarray, dst_name: str) -> None:
        src_path = target_dir / src_name
        dst_path = target_dir / dst_name
        if not src_path.exists() or dst_path.exists():
            return
        src_img = cv2.imread(str(src_path))
        if src_img is None:
            return
        h_p, w_p = src_img.shape[:2]
        s_bg = cv2.resize(src_bg, (w_p, h_p))
        d_bg = cv2.resize(dst_bg, (w_p, h_p))
        diff_max = np.max(cv2.absdiff(src_img, s_bg), axis=2)
        mask = (diff_max > 18).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        res = d_bg.copy()
        res[mask > 0] = src_img[mask > 0]
        cv2.imwrite(str(dst_path), res)

    _synth_opp("bk_0_4.png", empty_l, empty_d, "bk_0_3.png")
    _synth_opp("bq_0_3.png", empty_d, empty_l, "bq_0_4.png")
    _synth_opp("wk_7_4.png", empty_d, empty_l, "wk_7_3.png")
    _synth_opp("wq_7_3.png", empty_l, empty_d, "wq_7_4.png")


@dataclass(frozen=True)
class RecognitionResult:
    board_fen: str | None
    min_confidence: float
    unknown_squares: tuple[str, ...]
    error: str | None = None
    orientation: str | None = None
    ambiguous_options: tuple[tuple[str, tuple[str, ...]], ...] = ()


class BoardCapture:
    """Owns ROI geometry. Screen handles are opened by the capture thread."""

    def __init__(self, bbox: dict | None = None, orientation: str = "white"):
        self.bbox = bbox
        self.orientation = orientation
        self.sq_width = (bbox["width"] / 8.0) if bbox else 0.0
        self.sq_height = (bbox["height"] / 8.0) if bbox else 0.0
        self._sct = None
        self._lock = threading.Lock()

    def set_geometry(self, bbox: dict, orientation: str | None = None) -> None:
        self.bbox = dict(bbox)
        self.sq_width = self.bbox["width"] / 8.0
        self.sq_height = self.bbox["height"] / 8.0
        if orientation in {"white", "black"}:
            self.orientation = orientation

    def open(self) -> None:
        if self._sct is None:
            sct_class = getattr(mss, "MSS", mss.mss)
            self._sct = sct_class()

    def close(self) -> None:
        if self._sct is not None:
            try:
                self._sct.close()
            finally:
                self._sct = None

    def get_board_image(self) -> np.ndarray:
        if not self.bbox:
            raise ValueError("Chưa cấu hình vùng bàn cờ")
        self.open()
        with self._lock:
            raw = np.asarray(self._sct.grab(self.bbox))
        return cv2.cvtColor(raw, cv2.COLOR_BGRA2BGR)

    def square_name(self, row: int, col: int) -> str:
        if self.orientation == "black":
            return f"{chr(ord('h') - col)}{row + 1}"
        return f"{chr(ord('a') + col)}{8 - row}"

    def square_center(self, square: str) -> tuple[float, float]:
        if not self.bbox:
            raise ValueError("Chưa cấu hình vùng bàn cờ")
        if self.orientation == "black":
            col = ord("h") - ord(square[0])
            row = int(square[1]) - 1
        else:
            col = ord(square[0]) - ord("a")
            row = 8 - int(square[1])
        return (
            self.bbox["left"] + (col + 0.5) * self.sq_width,
            self.bbox["top"] + (row + 0.5) * self.sq_height,
        )

    def changed_squares(
        self,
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
                x1 = round(col * self.sq_width)
                x2 = round((col + 1) * self.sq_width)
                y1 = round(row * self.sq_height)
                y2 = round((row + 1) * self.sq_height)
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
                    changed.append((self.square_name(row, col), score))
        changed.sort(key=lambda item: item[1], reverse=True)
        return [name for name, _ in changed]


class TemplateRecognizer:
    """Fixed-theme recognizer with templates cached and normalized in memory."""

    def __init__(
        self,
        directory: Path | None = None,
        threshold: float = 0.62,
        ambiguity_margin: float = 0.01,
        canonical_size: int = 64,
        preset: str = "standard",
    ):
        self.preset = preset
        self.directory = Path(directory or templates_dir(preset))
        self.threshold = threshold
        self.ambiguity_margin = ambiguity_margin
        self.canonical_size = canonical_size
        self.templates: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
        self.reload()

    def set_preset(self, preset: str) -> None:
        self.preset = preset
        self.directory = Path(templates_dir(preset))
        self.reload()

    def reload(self) -> None:
        self.templates.clear()
        target_dir = self.directory
        if not any(target_dir.glob("*.png")):
            target_dir = templates_dir("standard")
        ensure_royal_templates(target_dir)
        for path_str in glob.glob(str(target_dir / "*.png")):
            piece_type = Path(path_str).name.lower()[:2]
            if piece_type not in PIECE_TO_FEN:
                continue
            image = cv2.imread(path_str, cv2.IMREAD_COLOR)
            if image is None or image.size == 0:
                continue
            image = self._normalized_square(image)
            lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
            corners = np.concatenate((lab[:6, :6].reshape(-1, 3), lab[:6, -6:].reshape(-1, 3)))
            background = np.median(corners, axis=0)
            distance = np.linalg.norm(lab.astype(np.float32) - background.astype(np.float32), axis=2)
            mask = (distance > 16).astype(np.uint8) * 255
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
            if cv2.countNonZero(mask) < self.canonical_size * self.canonical_size * 0.05:
                mask[:] = 255
            self.templates.setdefault(piece_type, []).append((image, mask))

    @property
    def ready(self) -> bool:
        return all(piece in self.templates for piece in PIECE_TO_FEN)

    def _normalized_square(self, square: np.ndarray) -> np.ndarray:
        height, width = square.shape[:2]
        pad_x = round(width * 0.15)
        pad_y = round(height * 0.15)
        crop = square[pad_y:height - pad_y, pad_x:width - pad_x]
        return cv2.resize(crop, (self.canonical_size, self.canonical_size), interpolation=cv2.INTER_AREA)

    @staticmethod
    def _masked_similarity(candidate: np.ndarray, template: np.ndarray, mask: np.ndarray) -> float:
        active = mask > 0
        if not np.any(active):
            return 0.0
        cand_act = candidate.astype(np.float32)[active]
        tpl_act = template.astype(np.float32)[active]
        color_distance = np.abs(cand_act - tpl_act)
        color_score = 1.0 - float(np.mean(color_distance)) / 255.0

        lum_diff = abs(float(np.mean(cand_act)) - float(np.mean(tpl_act)))
        if lum_diff > 45.0:
            color_score = max(0.0, color_score - (lum_diff - 45.0) / 100.0)

        candidate_edges = cv2.Canny(cv2.cvtColor(candidate, cv2.COLOR_BGR2GRAY), 50, 140)
        template_edges = cv2.Canny(cv2.cvtColor(template, cv2.COLOR_BGR2GRAY), 50, 140)

        k = np.ones((3, 3), np.uint8)
        c_dil = cv2.dilate(candidate_edges, k)
        t_dil = cv2.dilate(template_edges, k)

        c_cnt = np.count_nonzero(candidate_edges)
        t_cnt = np.count_nonzero(template_edges)
        if c_cnt > 0 and t_cnt > 0:
            c_in_t = np.count_nonzero((candidate_edges > 0) & (t_dil > 0)) / c_cnt
            t_in_c = np.count_nonzero((template_edges > 0) & (c_dil > 0)) / t_cnt
            edge_score = 0.5 * (c_in_t + t_in_c)
        else:
            edge_score = 0.0

        return 0.6 * color_score + 0.4 * edge_score

    def classify_square(self, square: np.ndarray) -> tuple[str | None, float, bool]:
        piece_type, conf, amb, _ = self.classify_square_details(square)
        return piece_type, conf, amb

    def classify_square_details(
        self, square: np.ndarray
    ) -> tuple[str | None, float, bool, list[tuple[str, float]]]:
        candidate = self._normalized_square(square)
        edges = cv2.Canny(cv2.cvtColor(candidate, cv2.COLOR_BGR2GRAY), 50, 140)
        edge_ratio = float(cv2.countNonZero(edges)) / edges.size
        # The calibrated Neo theme has flat empty squares; every piece template is
        # comfortably above 7% edge coverage, so this separates occupancy first.
        if edge_ratio < 0.035:
            return None, 1.0, False, []

        scores: list[tuple[str, float]] = []
        for piece_type, variants in self.templates.items():
            best = max(self._masked_similarity(candidate, tpl, mask) for tpl, mask in variants)
            scores.append((piece_type, best))
        scores.sort(key=lambda item: item[1], reverse=True)
        if not scores or scores[0][1] < self.threshold:
            return None, float(scores[0][1]) if scores else 0.0, False, []

        ambiguous = bool(len(scores) > 1 and scores[0][1] - scores[1][1] < self.ambiguity_margin)
        top_score = scores[0][1]
        cand_margin = max(0.045, self.ambiguity_margin * 4.0)
        close_cands = [
            (pt, sc) for pt, sc in scores
            if sc >= self.threshold and (top_score - sc) <= cand_margin
        ]
        return scores[0][0], float(top_score), ambiguous, close_cands

    def _scan_screen(
        self, image: np.ndarray
    ) -> tuple[
        list[tuple[int, int, str]],
        list[float],
        list[tuple[int, int]],
        dict[tuple[int, int], list[tuple[str, float]]],
    ]:
        if not self.ready:
            return [], [], [], {}
        height, width = image.shape[:2]
        pieces: list[tuple[int, int, str]] = []
        confidences: list[float] = []
        unknown_cells: list[tuple[int, int]] = []
        ambiguous_candidates: dict[tuple[int, int], list[tuple[str, float]]] = {}
        for row in range(8):
            for col in range(8):
                x1, x2 = round(col * width / 8), round((col + 1) * width / 8)
                y1, y2 = round(row * height / 8), round((row + 1) * height / 8)
                piece_type, confidence, ambiguous, close_cands = self.classify_square_details(
                    image[y1:y2, x1:x2]
                )
                if piece_type:
                    pieces.append((row, col, PIECE_TO_FEN[piece_type]))
                    confidences.append(confidence)
                if ambiguous:
                    unknown_cells.append((row, col))
                if len(close_cands) > 1 or ambiguous:
                    ambiguous_candidates[(row, col)] = close_cands
        return pieces, confidences, unknown_cells, ambiguous_candidates

    @staticmethod
    def _infer_orientation(pieces: list[tuple[int, int, str]], current_orientation: str = "white") -> str:
        if not pieces:
            return current_orientation

        white_pieces = [(r, c, p) for r, c, p in pieces if p.isupper()]
        black_pieces = [(r, c, p) for r, c, p in pieces if p.islower()]
        if not white_pieces or not black_pieces:
            return current_orientation

        # 1. Kiểm tra tính hợp lệ về mặt luật cờ vua cho cả 2 hướng
        def test_validity(test_orient: str) -> tuple[bool, bool]:
            """Trả về (is_valid, has_pawns_on_backrank)"""
            grid = [["" for _ in range(8)] for _ in range(8)]
            for r, c, p in pieces:
                ar = 7 - r if test_orient == "black" else r
                ac = 7 - c if test_orient == "black" else c
                grid[ar][ac] = p

            # Quân Tốt không bao giờ được phép nằm ở hàng 1 và hàng 8 (Back rank)
            has_bad_pawn = any(p.lower() == "p" for p in grid[0]) or any(p.lower() == "p" for p in grid[7])
            if has_bad_pawn:
                return False, True

            rows = []
            for r in grid:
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
            fen = "/".join(rows)

            for t in ("w", "b"):
                try:
                    b = chess.Board(f"{fen} {t} - - 0 1")
                    if b.is_valid():
                        return True, False
                except Exception:
                    pass
            return False, False

        valid_w, bad_pawn_w = test_validity("white")
        valid_b, bad_pawn_b = test_validity("black")

        # Nếu một hướng có Tốt ở hàng 1/8 và hướng kia không có:
        if bad_pawn_w and not bad_pawn_b:
            return "black"
        if bad_pawn_b and not bad_pawn_w:
            return "white"

        # Nếu một hướng hợp lệ còn hướng kia bất hợp lệ theo luật cờ:
        if valid_w and not valid_b:
            return "white"
        if valid_b and not valid_w:
            return "black"

        # 2. Heuristic điểm cấu trúc Tốt (Pawns chỉ đi tiến, không đi lùi)
        score = 0.0
        for r, c, p in pieces:
            if p == "P":
                if r == 6: score += 3.5      # Hàng 2 xuất phát của Trắng
                elif r == 5: score += 2.0
                elif r == 1: score -= 3.5    # Quá sát hàng xuất phát của Đen
                elif r == 2: score -= 2.0
            elif p == "p":
                if r == 1: score += 3.5      # Hàng 7 xuất phát của Đen
                elif r == 2: score += 2.0
                elif r == 6: score -= 3.5    # Quá sát hàng xuất phát của Trắng
                elif r == 5: score -= 2.0
            elif p == "K":
                if r >= 6: score += 2.0
                elif r <= 1: score -= 2.0
            elif p == "k":
                if r <= 1: score += 2.0
                elif r >= 6: score -= 2.0

        # 3. Trọng tâm các quân (Centroid)
        white_rows = [r for r, _, _ in white_pieces]
        black_rows = [r for r, _, _ in black_pieces]
        score += (float(np.mean(white_rows)) - float(np.mean(black_rows))) * 1.5

        if score > 0.8:
            return "white"
        elif score < -0.8:
            return "black"

        # Nếu điểm số gần bằng nhau / không chắc chắn -> Giữ nguyên hướng hiện tại
        return current_orientation

    @staticmethod
    def _encode_scan(
        pieces: list[tuple[int, int, str]],
        unknown_cells: list[tuple[int, int]],
        orientation: str,
        ambiguous_candidates: dict[tuple[int, int], list[tuple[str, float]]] | None = None,
    ) -> tuple[str, tuple[str, ...], tuple[tuple[str, tuple[str, ...]], ...]]:
        board = [["" for _ in range(8)] for _ in range(8)]
        unknown = []
        for row, col, piece in pieces:
            actual_row = 7 - row if orientation == "black" else row
            actual_col = 7 - col if orientation == "black" else col
            board[actual_row][actual_col] = piece
        for row, col in unknown_cells:
            actual_row = 7 - row if orientation == "black" else row
            actual_col = 7 - col if orientation == "black" else col
            unknown.append(chr(ord("a") + actual_col) + str(8 - actual_row))

        ambiguous_options: list[tuple[str, tuple[str, ...]]] = []
        if ambiguous_candidates:
            for (row, col), cands in ambiguous_candidates.items():
                actual_row = 7 - row if orientation == "black" else row
                actual_col = 7 - col if orientation == "black" else col
                sq_name = chr(ord("a") + actual_col) + str(8 - actual_row)
                symbols: list[str] = []
                for pt, _ in cands:
                    fen_sym = PIECE_TO_FEN.get(pt)
                    if fen_sym and fen_sym not in symbols:
                        symbols.append(fen_sym)
                if symbols:
                    ambiguous_options.append((sq_name, tuple(symbols)))

        rows = []
        for row in board:
            encoded, empty = "", 0
            for piece in row:
                if not piece:
                    empty += 1
                else:
                    if empty:
                        encoded += str(empty)
                        empty = 0
                    encoded += piece
            if empty:
                encoded += str(empty)
            rows.append(encoded)
        return "/".join(rows), tuple(unknown), tuple(ambiguous_options)

    def recognize_board(self, image: np.ndarray, orientation: str) -> RecognitionResult:
        if not self.ready:
            return RecognitionResult(None, 0.0, (), "Thiếu template quân cờ", orientation)
        pieces, confidences, unknown_cells, amb_cands = self._scan_screen(image)
        board_fen, unknown, amb_opts = self._encode_scan(pieces, unknown_cells, orientation, amb_cands)
        return RecognitionResult(
            board_fen, min(confidences) if confidences else 0.0,
            unknown, None, orientation, amb_opts,
        )

    def recognize_board_auto(self, image: np.ndarray, current_orientation: str = "white") -> RecognitionResult:
        if not self.ready:
            return RecognitionResult(None, 0.0, (), "Thiếu template quân cờ", None)
        pieces, confidences, unknown_cells, amb_cands = self._scan_screen(image)
        orientation = self._infer_orientation(pieces, current_orientation)
        if orientation is None:
            orientation = current_orientation or "white"
        board_fen, unknown, amb_opts = self._encode_scan(pieces, unknown_cells, orientation, amb_cands)
        return RecognitionResult(
            board_fen, min(confidences) if confidences else 0.0,
            unknown, None, orientation, amb_opts,
        )

