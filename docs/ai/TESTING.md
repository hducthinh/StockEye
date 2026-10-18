# StockEye Chess AI Agent — Testing & Quality Assurance Plan

> **File:** `docs/ai/TESTING.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [EVALUATION.md](EVALUATION.md) | [TESTING.md](TESTING.md) | [DECISIONS.md](DECISIONS.md)

---

## 1. Testing Philosophy & Test Pyramid

Reliability is paramount. StockEye coordinates real-time video capture, native Windows mouse dispatch, multi-threaded worker queues, and PyTorch inference. The testing strategy enforces a strict test pyramid:

```text
                  / \
                 /   \      Offline End-to-End Tests (Full pipeline with synthetic screen/dry-run mouse)
                / E2E \
               /-------\
              /         \   Integration Tests (Worker queues, IChessEngine adapters, Coordinator)
             /   INT     \
            /-------------\
           /               \  Unit Tests (Encoders, ResNet forward pass, Bezier curves, FEN parsing)
          /      UNIT       \
         /-------------------\
```

---

## 2. Test Suites Decomposition

### 2.1. Existing Baseline Tests (Regression Guarantee)
Before any code changes are introduced, all 29 existing tests must pass:
```powershell
python -m pytest -q
# Target: 29 passed in tests/
```
- [`tests/test_capture.py`](file:///d:/PERSONAL/STOCKEYE/tests/test_capture.py): Square centers, orientation inference, template recognition.
- [`tests/test_config.py`](file:///d:/PERSONAL/STOCKEYE/tests/test_config.py): Config loading, validation, and migration.
- [`tests/test_control_panel.py`](file:///d:/PERSONAL/STOCKEYE/tests/test_control_panel.py): UI events and state synchronization.
- [`tests/test_engine_worker.py`](file:///d:/PERSONAL/STOCKEYE/tests/test_engine_worker.py): Asynchronous Stockfish queue and revision filtering.
- [`tests/test_hotkey.py`](file:///d:/PERSONAL/STOCKEYE/tests/test_hotkey.py): Global hotkey listener logic.
- [`tests/test_tracker.py`](file:///d:/PERSONAL/STOCKEYE/tests/test_tracker.py): Legal move resolution, castling, promotion, history reconciliation.

### 2.2. New Unit Test Suites (Phases 1–7)

| Test File | Target Module | Scope & Key Test Cases |
|---|---|---|
| `tests/test_engine_interface.py` | `engine/interface.py` | Verify `IChessEngine` compliance across `StockfishEngineAdapter` and dummy neural engines. |
| `tests/test_encoders.py` | `ai/encoders/board_encoder.py` | Test 8×8×18 tensor encoding for starting board, black-turn inversion, castling rights, and en passant squares. |
| `tests/test_move_lut.py` | `ai/encoders/move_lut.py` | Test bijective mapping between UCI move strings (e2e4, a7a8q) and indices $[0, 1967]$. |
| `tests/test_model_forward.py` | `ai/models/resnet.py` | Verify tensor input/output shapes, parameter counts, and deterministic outputs on CPU. |
| `tests/test_legal_masking.py` | `ai/inference/masking.py` | Test that illegal move logits are masked to $-\infty$ and that softmax sum over legal moves equals $1.000$. |
| `tests/test_thinking_time.py` | `behavior/thinking_time.py` | Test that obvious recaptures yield fast delay (<1.5s) and tactical positions yield extended delay. |
| `tests/test_mouse_bezier.py` | `behavior/mouse_controller.py` | Test that generated curves start at $\mathbf{P}_0$, end at $\mathbf{P}_3$, stay within bbox bounds, and follow bell-shaped velocity. |
| `tests/test_mouse_dryrun.py` | `behavior/mouse_controller.py` | Test click and drag sequences in dry-run mode without issuing OS API calls. |

---

## 3. Integration & Hardware-Independent End-to-End Tests

### 3.1. Synthetic Screen Feed (No Physical Display Needed)
To test the entire perception-to-action pipeline on headless CI runners:
- A `MockCapture` fixture generates synthetic 800×800 BGR board images rendered by `python-chess.svg` / OpenCV.
- Moves are simulated sequentially; the agent observes the synthesized frame, predicts a move, dispatches a dry-run mouse action, and validates state progression.

### 3.2. Error Recovery & Edge Case Tests
1. **Move Rejection Recovery:** Simulate a failed mouse click (board state unchanged after 500 ms) and verify that the agent re-evaluates or schedules a resync without infinite looping.
2. **Emergency Stop Test:** Dispatch an ongoing mouse trajectory; emit an emergency stop signal; verify that the motor loop halts within $\le 50\text{ ms}$.
3. **Desync Handling:** Inject an unrecognizable board frame (e.g., solid black or user window obstruction) and confirm that overlay clears and status updates gracefully.

---

## 4. Test Execution & CI Automation

```powershell
# Run full fast unit test suite
python -m pytest -q

# Run specific AI subsystem tests
python -m pytest tests/test_encoders.py tests/test_model_forward.py -v

# Run with coverage report
python -m pytest --cov=core --cov=ai --cov=behavior tests/
```
