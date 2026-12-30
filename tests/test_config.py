import json

import chess
import chess.engine

from core.config import DEFAULT_CONFIG, SCHEMA_VERSION, load_config, save_config
from core.engine_logic import ChessEngine


def test_default_engine_time_ms_is_1000(tmp_path):
    assert DEFAULT_CONFIG["engine_time_ms"] == 1000
    assert DEFAULT_CONFIG["auto_move"] is False
    missing_path = tmp_path / "non_existent_config.json"
    cfg = load_config(missing_path)
    assert cfg["engine_time_ms"] == 1000
    assert cfg["auto_move"] is False


def test_legacy_config_is_migrated(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "bbox": {"left": 10, "top": 20, "width": 640, "height": 640},
        "player_color": "black",
        "force_side": "white",
        "time_limit": 0.1,
        "threads": 2,
        "engine_disguise_name": "chrome.exe",
    }), encoding="utf-8")
    config = load_config(path)
    assert config["schema_version"] == SCHEMA_VERSION
    assert config["board_orientation"] == "black"
    assert config["selected_side"] == "white"
    assert config["engine_time_ms"] == 100
    assert "engine_disguise_name" not in config


def test_legacy_config_missing_time_defaults_to_1000ms(tmp_path):
    path = tmp_path / "legacy_no_time.json"
    path.write_text(json.dumps({
        "player_color": "white",
        "threads": 1,
    }), encoding="utf-8")
    config = load_config(path)
    assert config["engine_time_ms"] == 1000


def test_save_is_validated_and_round_trips(tmp_path):
    path = tmp_path / "config.json"
    saved = save_config({"engine_time_ms": 1, "multipv": 99}, path)
    assert saved["engine_time_ms"] == 1
    assert saved["multipv"] == 4
    assert load_config(path) == saved

    clamped_low = save_config({"engine_time_ms": 0}, path)
    assert clamped_low["engine_time_ms"] == 1
    assert load_config(path)["engine_time_ms"] == 1

    clamped_high = save_config({"engine_time_ms": 9999}, path)
    assert clamped_high["engine_time_ms"] == 5000
    assert load_config(path)["engine_time_ms"] == 5000


def test_board_presets_migrated_and_validated(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "bbox": {"left": 100, "top": 200, "width": 500, "height": 500},
    }), encoding="utf-8")
    cfg = load_config(path)
    assert cfg["active_preset"] == "standard"
    assert cfg["board_presets"]["standard"]["bbox"] == {"left": 100, "top": 200, "width": 500, "height": 500}
    assert cfg["board_presets"]["puzzle"]["bbox"] is None
    assert cfg["bbox"] == {"left": 100, "top": 200, "width": 500, "height": 500}

    # Save with puzzle preset active
    cfg["board_presets"]["puzzle"]["bbox"] = {"left": 400, "top": 150, "width": 450, "height": 450}
    cfg["active_preset"] = "puzzle"
    saved = save_config(cfg, path)
    assert saved["active_preset"] == "puzzle"
    assert saved["bbox"] == {"left": 400, "top": 150, "width": 450, "height": 450}


def test_chess_engine_limit_uses_1000ms_and_hash_config():
    recorded_configs = []
    recorded_analyse = []

    class MockSimpleEngine:
        def configure(self, options):
            recorded_configs.append(dict(options))

        def analyse(self, board, limit, *, multipv=1, game=None, info=None):
            recorded_analyse.append({
                "board": board,
                "limit": limit,
                "multipv": multipv,
                "game": game,
                "info": info,
            })
            return [{
                "pv": [chess.Move.from_uci("e2e4")],
                "score": chess.engine.PovScore(chess.engine.Cp(25), chess.WHITE),
            }]

        def quit(self):
            pass

    engine = ChessEngine.__new__(ChessEngine)
    engine.engine = MockSimpleEngine()
    engine.pid = None
    engine.hash_mb = 64
    engine.configure(threads=2, hash_mb=64)
    assert recorded_configs[-1] == {"Threads": 2, "Hash": 64}

    engine.configure(threads=1, hash_mb=4)
    assert recorded_configs[-1] == {"Threads": 1, "Hash": 16}

    moves = engine.analyse(chess.STARTING_FEN)
    assert moves == [{"move": "e2e4", "score": "+0.25"}]
    assert recorded_analyse[-1]["limit"] == chess.engine.Limit(time=1.0)
    assert recorded_analyse[-1]["multipv"] == 3
    assert recorded_analyse[-1]["game"] == 0
    assert recorded_analyse[-1]["info"] == (chess.engine.INFO_SCORE | chess.engine.INFO_PV)

    # Verify direct board object avoids parsing FEN and passes game_id
    custom_board = chess.Board()
    custom_board.push_uci("e2e4")
    moves_with_board = engine.analyse("invalid-fen-ignored", multipv=2, time_ms=0, board=custom_board, game_id=42)
    assert moves_with_board == [{"move": "e2e4", "score": "+0.25"}]
    assert recorded_analyse[-1]["board"] is custom_board
    assert recorded_analyse[-1]["limit"] == chess.engine.Limit(time=0.001)
    assert recorded_analyse[-1]["multipv"] == 2
    assert recorded_analyse[-1]["game"] == 42


def test_chess_engine_mock_fallbacks():
    configured = []

    class LegacyMockEngine:
        def configure(self, options):
            if "Hash" in options:
                raise chess.engine.EngineError("Unsupported option: Hash")
            configured.append(dict(options))

        def analyse(self, board, limit, multipv=1):
            return {
                "pv": [chess.Move.from_uci("d2d4")],
                "score": chess.engine.PovScore(chess.engine.Cp(15), chess.WHITE),
            }

    engine = ChessEngine.__new__(ChessEngine)
    engine.engine = LegacyMockEngine()
    engine.pid = None
    engine.configure(threads=3, hash_mb=64)
    assert configured == [{"Threads": 3}]

    moves = engine.analyse(chess.STARTING_FEN, multipv=1, time_ms=1)
    assert moves == [{"move": "d2d4", "score": "+0.15"}]


def test_chess_engine_retries_once_on_cold_game_id_tt_clear_abort():
    calls = []

    class ColdGameAbortMockEngine:
        def configure(self, options):
            pass

        def analyse(self, board, limit, *, multipv=1, game=None, info=None):
            calls.append((game, multipv))
            if len(calls) == 1:
                # Simulate Stockfish 19 aborting at seldepth=0 during 64MB TT clear on ucinewgame
                return [{
                    "pv": [chess.Move.from_uci("a2a3")],
                    "score": chess.engine.PovScore(chess.engine.Cp(0), board.turn),
                }]
            return [
                {
                    "pv": [chess.Move.from_uci("h5f7")],
                    "score": chess.engine.PovScore(chess.engine.Mate(1), chess.WHITE),
                },
                {
                    "pv": [chess.Move.from_uci("d2d3")],
                    "score": chess.engine.PovScore(chess.engine.Cp(-40), chess.WHITE),
                },
                {
                    "pv": [chess.Move.from_uci("g1f3")],
                    "score": chess.engine.PovScore(chess.engine.Cp(-55), chess.WHITE),
                },
            ]

    board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
    engine = ChessEngine.__new__(ChessEngine)
    engine.engine = ColdGameAbortMockEngine()
    engine.pid = None
    engine._last_game_id = None

    moves = engine.analyse(board.fen(), multipv=3, time_ms=1, board=board, game_id=1)
    assert calls == [(1, 3), (1, 3)]
    assert len(moves) == 3
    assert moves[0] == {"move": "h5f7", "score": "M1"}
