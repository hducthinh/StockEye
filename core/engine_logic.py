import logging
import os
import subprocess
import sys

import chess
import chess.engine

from core.config import engine_path
from core.process_guard import register_engine_pid, unregister_engine_pid

# Ẩn các cảnh báo dòng trống vô hại từ Stockfish (Unexpected engine output: '')
logging.getLogger("chess.engine").setLevel(logging.ERROR)


class ChessEngine:
    """Single-thread-owned UCI adapter. It does not own application board state."""

    def __init__(
        self,
        path: str | os.PathLike | None = None,
        threads: int = 1,
        hash_mb: int = 64,
    ):
        self.path = str(path or engine_path())
        if not os.path.exists(self.path):
            raise FileNotFoundError(f"Không tìm thấy Stockfish: {self.path}")
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0
            kwargs["startupinfo"] = startupinfo
        self.engine = chess.engine.SimpleEngine.popen_uci(self.path, **kwargs)
        self.pid = None
        try:
            process = self.engine.transport.get_extra_info("subprocess")
            self.pid = getattr(process, "pid", None)
            register_engine_pid(self.pid)
        except Exception:
            self.pid = None
        self._last_game_id = None
        self.hash_mb = max(16, int(hash_mb))
        self.configure(threads, self.hash_mb)

    def configure(self, threads: int, hash_mb: int | None = None) -> None:
        target_threads = max(1, int(threads))
        if hash_mb is not None:
            self.hash_mb = max(16, int(hash_mb))
        target_hash = max(16, int(getattr(self, "hash_mb", 64)))
        try:
            self.engine.configure({"Threads": target_threads, "Hash": target_hash})
        except chess.engine.EngineTerminatedError:
            raise
        except Exception:
            self.engine.configure({"Threads": target_threads})

    def analyse(
        self,
        fen: str,
        multipv: int = 3,
        time_ms: int = 1000,
        board: chess.Board | None = None,
        game_id: int = 0,
    ) -> list[dict]:
        if board is None:
            try:
                board = chess.Board(fen)
            except Exception:
                return []
        if not board.is_valid() or board.is_game_over() or not any(board.legal_moves):
            return []
        limit = chess.engine.Limit(time=max(0.001, int(time_ms) / 1000.0))
        clamped_multipv = max(1, min(4, int(multipv)))
        is_new_game = getattr(self, "_last_game_id", None) != game_id

        def _query():
            try:
                return self.engine.analyse(
                    board,
                    limit,
                    multipv=clamped_multipv,
                    game=game_id,
                    info=chess.engine.INFO_SCORE | chess.engine.INFO_PV,
                )
            except TypeError:
                return self.engine.analyse(
                    board,
                    limit,
                    multipv=clamped_multipv,
                )

        try:
            info = _query()
            self._last_game_id = game_id
            if isinstance(info, dict):
                info = [info]
            if (
                len(info) == 1
                and len(info[0].get("pv") or ()) == 1
                and info[0].get("score") is not None
                and info[0]["score"].relative == chess.engine.Cp(0)
                and (
                    is_new_game
                    or len(info) < min(clamped_multipv, board.legal_moves.count())
                )
            ):
                info = _query()
                if isinstance(info, dict):
                    info = [info]
        except (chess.engine.EngineTerminatedError, chess.engine.EngineError):
            raise
        except Exception:
            return []
        moves = []
        for entry in info:
            pv = entry.get("pv") or []
            score_entry = entry.get("score")
            if not pv or score_entry is None:
                continue
            score_obj = score_entry.white()
            if score_obj.is_mate():
                score = f"M{score_obj.mate()}"
            else:
                centipawns = score_obj.score(mate_score=100000)
                value = (centipawns or 0) / 100.0
                score = f"{value:+.2f}"
            pov = score_entry.pov(board.turn).score(mate_score=100000) or 0
            moves.append({"move": pv[0].uci(), "score": score, "sort": pov})
        moves.sort(key=lambda item: item["sort"], reverse=True)
        for item in moves:
            item.pop("sort", None)
        return moves

    def close(self) -> None:
        if not getattr(self, "engine", None):
            return
        try:
            self.engine.quit()
        except Exception:
            try:
                self.engine.close()
            except Exception:
                pass
        unregister_engine_pid(self.pid)
        self.engine = None
