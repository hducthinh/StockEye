from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import chess
import chess.engine
from PIL import Image

from core.config import engine_path
from core.engine_logic import ChessEngine

ROOT_DIR = Path(__file__).resolve().parent
WEB_DIR = ROOT_DIR / "web"

_PREDICTOR_LOCK = threading.Lock()
_ENGINE_LOCK = threading.Lock()
_ENGINE: ChessEngine | None = None
_MODEL_STATE: dict[str, Any] = {
    "status": "loading",  # loading | ready | error
    "error": None,
}


def _infer_castling_rights(piece_fen: str) -> str:
    """Infer plausible castling rights from king/rook starting squares."""
    try:
        board = chess.Board(f"{piece_fen} w - - 0 1")
    except Exception:
        return "-"
    rights = []
    if board.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
        if board.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights.append("K")
        if board.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights.append("Q")
    if board.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
        if board.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights.append("k")
        if board.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights.append("q")
    return "".join(rights) if rights else "-"


def _build_full_fen(piece_fen: str, turn: str = "w", castling: str | None = None) -> str:
    turn_char = "b" if str(turn).lower().startswith("b") else "w"
    parts = piece_fen.strip().split()
    placement = parts[0] if parts else "8/8/8/8/8/8/8/8"
    if castling is None:
        castling_str = _infer_castling_rights(placement)
    else:
        cleaned = "".join(c for c in castling if c in "KQkq")
        castling_str = cleaned if cleaned else "-"
    return f"{placement} {turn_char} {castling_str} - 0 1"


def _get_engine() -> ChessEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = ChessEngine(path=engine_path(), threads=max(1, min(4, os.cpu_count() or 2)), hash_mb=128)
    return _ENGINE


def _analyse_position(fen: str, time_ms: int = 1000, multipv: int = 3) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        board = chess.Board(fen)
    except Exception as exc:
        return {"valid": False, "error": f"FEN không hợp lệ: {exc}", "moves": [], "engine_ms": 0}

    if not board.is_valid():
        return {
            "valid": False,
            "error": "Thế cờ không hợp lệ (kiểm tra lại số lượng Vua hoặc chiếu tướng không hợp lệ).",
            "moves": [],
            "engine_ms": 0,
        }

    if board.is_game_over():
        outcome = board.outcome()
        reason = outcome.termination.name if outcome else "GAME_OVER"
        return {
            "valid": True,
            "game_over": True,
            "game_over_reason": reason,
            "moves": [],
            "engine_ms": 0,
        }

    clamped_ms = max(50, min(5000, int(time_ms)))
    clamped_pv = max(1, min(5, int(multipv)))
    limit = chess.engine.Limit(time=clamped_ms / 1000.0)

    with _ENGINE_LOCK:
        engine = _get_engine()
        try:
            infos = engine.engine.analyse(
                board,
                limit,
                multipv=clamped_pv,
                info=chess.engine.INFO_BASIC | chess.engine.INFO_SCORE | chess.engine.INFO_PV,
            )
        except chess.engine.EngineTerminatedError:
            global _ENGINE
            _ENGINE = None
            engine = _get_engine()
            infos = engine.engine.analyse(
                board,
                limit,
                multipv=clamped_pv,
                info=chess.engine.INFO_BASIC | chess.engine.INFO_SCORE | chess.engine.INFO_PV,
            )

    if isinstance(infos, dict):
        infos = [infos]

    moves: list[dict[str, Any]] = []
    for entry in infos:
        pv = entry.get("pv") or []
        score_entry = entry.get("score")
        if not pv or score_entry is None:
            continue

        white_score = score_entry.white()
        if white_score.is_mate():
            mate_in = white_score.mate()
            score_text = f"M{mate_in}" if (mate_in is not None and mate_in > 0) else f"-M{abs(mate_in or 0)}"
            cp_white = 100000 if (mate_in is not None and mate_in > 0) else -100000
        else:
            cp = white_score.score(mate_score=100000) or 0
            cp_white = cp
            score_text = f"{cp / 100.0:+.2f}"

        pov_sort = score_entry.pov(board.turn).score(mate_score=100000) or 0

        # Build SAN sequence for the first 6 plies of PV
        temp_board = board.copy(stack=False)
        pv_san: list[str] = []
        for mv in pv[:6]:
            try:
                pv_san.append(temp_board.san(mv))
                temp_board.push(mv)
            except Exception:
                break

        first_move = pv[0]
        moves.append(
            {
                "uci": first_move.uci(),
                "from": chess.square_name(first_move.from_square),
                "to": chess.square_name(first_move.to_square),
                "san": pv_san[0] if pv_san else first_move.uci(),
                "score": score_text,
                "cp_white": cp_white,
                "depth": entry.get("depth", 0),
                "pv_san": pv_san,
                "_sort": pov_sort,
            }
        )

    moves.sort(key=lambda m: m["_sort"], reverse=True)
    for m in moves:
        m.pop("_sort", None)

    elapsed_ms = round((time.perf_counter() - t0) * 1000)
    return {
        "valid": True,
        "game_over": False,
        "moves": moves,
        "engine_ms": elapsed_ms,
    }


def _decode_base64_image(data_url: str) -> Image.Image:
    payload = data_url.strip()
    if "," in payload:
        payload = payload.split(",", 1)[1]
    raw = base64.b64decode(payload)
    img = Image.open(io.BytesIO(raw))
    if img.mode != "RGB":
        img = img.convert("RGB")
    return img


def _preload_model() -> None:
    try:
        from chessimg2pos import load_predictor

        with _PREDICTOR_LOCK:
            load_predictor(legality=True)
        _MODEL_STATE["status"] = "ready"
        _MODEL_STATE["error"] = None
        print("[+] Model nhận diện bàn cờ ONNX (chessimg2pos) đã sẵn sàng.")
    except Exception as exc:
        _MODEL_STATE["status"] = "error"
        _MODEL_STATE["error"] = str(exc)
        print(f"[!] Lỗi khi tải model ONNX: {exc}")


def _detect_board_from_image(
    img: Image.Image,
    turn: str = "w",
    time_ms: int = 1000,
    multipv: int = 3,
    crop_norm: list[float] | None = None,
) -> dict[str, Any]:
    from chessimg2pos import predict_fen

    orig_w, orig_h = img.size
    crop_offset_x = 0
    crop_offset_y = 0
    work_img = img

    if crop_norm and len(crop_norm) == 4:
        x1 = max(0, min(orig_w - 1, int(round(crop_norm[0] * orig_w))))
        y1 = max(0, min(orig_h - 1, int(round(crop_norm[1] * orig_h))))
        x2 = max(x1 + 16, min(orig_w, int(round(crop_norm[2] * orig_w))))
        y2 = max(y1 + 16, min(orig_h, int(round(crop_norm[3] * orig_h))))
        work_img = img.crop((x1, y1, x2, y2))
        crop_offset_x = x1
        crop_offset_y = y1

    t0 = time.perf_counter()
    with _PREDICTOR_LOCK:
        result = predict_fen(work_img, output_type="detailed", legality=True)
        _MODEL_STATE["status"] = "ready"
        _MODEL_STATE["error"] = None
    detect_ms = round((time.perf_counter() - t0) * 1000)

    piece_fen = str(result.get("fen") or "").strip()
    orientation_raw = result.get("orientation")
    # chessimg2pos orientation can be 'white'/'black' or bool/str
    if isinstance(orientation_raw, str):
        orientation = "black" if "black" in orientation_raw.lower() else "white"
    elif isinstance(orientation_raw, bool):
        orientation = "black" if orientation_raw else "white"
    else:
        orientation = "white"

    confidence = result.get("confidence")
    if confidence is not None:
        try:
            confidence = round(float(confidence), 4)
        except Exception:
            confidence = None

    corners_out: list[list[float]] | None = None
    raw_corners = result.get("board_corners")
    if raw_corners is not None:
        try:
            pts = []
            for pt in raw_corners:
                px = (float(pt[0]) + crop_offset_x) / float(orig_w)
                py = (float(pt[1]) + crop_offset_y) / float(orig_h)
                pts.append([round(px, 5), round(py, 5)])
            if len(pts) == 4:
                corners_out = pts
        except Exception:
            corners_out = None

    full_fen = _build_full_fen(piece_fen, turn=turn)
    analysis = _analyse_position(full_fen, time_ms=time_ms, multipv=multipv)

    return {
        "piece_fen": piece_fen,
        "fen": full_fen,
        "turn": "b" if str(turn).lower().startswith("b") else "w",
        "castling": full_fen.split()[2],
        "orientation": orientation,
        "confidence": confidence,
        "board_corners": corners_out,
        "image_size": [orig_w, orig_h],
        "detect_ms": detect_ms,
        **analysis,
    }


class AnalyzerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console clean
        pass

    def _send_json(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 30 * 1024 * 1024:
            raise ValueError("Kích thước dữ liệu không hợp lệ (tối đa 30 MB).")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            index_file = WEB_DIR / "index.html"
            if not index_file.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Không tìm thấy web/index.html"})
                return
            data = index_file.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "model_status": _MODEL_STATE["status"],
                    "model_error": _MODEL_STATE["error"],
                    "engine_exists": os.path.exists(engine_path()),
                },
            )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            payload = self._read_json()
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Dữ liệu gửi lên lỗi: {exc}"})
            return

        if path == "/api/detect":
            image_b64 = payload.get("image")
            if not image_b64:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Thiếu dữ liệu ảnh."})
                return
            try:
                img = _decode_base64_image(image_b64)
                res = _detect_board_from_image(
                    img=img,
                    turn=payload.get("turn", "w"),
                    time_ms=int(payload.get("time_ms", 1000)),
                    multipv=int(payload.get("multipv", 3)),
                    crop_norm=payload.get("crop"),
                )
                self._send_json(HTTPStatus.OK, res)
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Không thể nhận diện ảnh: {exc}"})
            return

        if path == "/api/analyze":
            piece_fen = payload.get("piece_fen") or payload.get("fen") or ""
            turn = payload.get("turn", "w")
            castling = payload.get("castling")
            time_ms = int(payload.get("time_ms", 1000))
            multipv = int(payload.get("multipv", 3))
            try:
                full_fen = _build_full_fen(piece_fen, turn=turn, castling=castling)
                res = _analyse_position(full_fen, time_ms=time_ms, multipv=multipv)
                res["fen"] = full_fen
                res["piece_fen"] = full_fen.split()[0]
                res["turn"] = full_fen.split()[1]
                res["castling"] = full_fen.split()[2]
                self._send_json(HTTPStatus.OK, res)
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Lỗi phân tích Stockfish: {exc}"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def main() -> None:
    parser = argparse.ArgumentParser(description="StockEye Web Image Analyzer")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"
    print(f"[*] StockEye Web Analyzer đang chạy tại: {url}")
    print("[*] Đang chuẩn bị model nhận diện bàn cờ ONNX (lần đầu có thể tải ~170MB)...")

    # Preload model in background so server responds immediately
    threading.Thread(target=_preload_model, daemon=True).start()

    server = ThreadingHTTPServer((args.host, args.port), AnalyzerHandler)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[*] Đang dừng server...")
    finally:
        server.server_close()
        with _ENGINE_LOCK:
            if _ENGINE is not None:
                _ENGINE.close()


if __name__ == "__main__":
    main()
