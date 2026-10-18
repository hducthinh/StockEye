# StockEye Chess AI Agent — Rules & Guidelines for AI Agents

> **File:** `AGENT.md`  
> **Target Audience:** Coding Agents, Autonomous Pair Programmers, Developers  
> **Workspace:** `STOCKEYE/`  
> **Active Branch:** `feature/chess-ai-agent`  
> **Status:** Active Standard

---

## 1. Core Principles & Philosophy

As an AI agent contributing to the **StockEye Chess AI Agent** project, you must adhere strictly to these non-negotiable principles:

1. **Verify Before Assuming:** Never assume a module, class, function, or configuration key exists. Always inspect the source code first using view/grep tools.
2. **Preserve Existing Functionality:** StockEye currently possesses a reliable, highly optimized screen-tracking and Stockfish analysis pipeline (`core/capture.py`, `core/tracker.py`, `core/worker.py`, `ui/overlay.py`, `ui/control_panel.py`). Never break, degrade, or overwrite existing behavior. Existing features must remain 100% operational in **Analysis Mode**.
3. **Modular & Swappable Design:** All chess intelligence components (Stockfish UCI, PyTorch Policy/Value Network, future ONNX models) must adhere to a common interface (`IChessEngine`). The UI and coordinator must treat engine backends interchangeably.
4. **Simplicity Over Over-Engineering:** Prefer clean, straightforward architectures (e.g., direct PyTorch ResNet, standardized 8×8 tensors, explicit queue message passing). Do not introduce unnecessary distributed systems, heavy microservices, or premature optimizations.
5. **No Hallucinated Progress:** Never mark tasks as complete in [TASKS.md](TASKS.md) or [PROGRESS.md](PROGRESS.md) unless the implementation is written, tested with unit tests, and verified.
6. **Strict Git Governance:** All development belongs strictly on `feature/chess-ai-agent`. Never commit directly to `main`, never merge to `main` autonomously, and never force-push.
7. **Resource Consciousness:** Never trigger heavy neural network training, large dataset downloads (>1 GB), or long-running benchmark suites without explicit user confirmation.

---

## 2. Coding Conventions & Standards

### 2.1. Python Environment & Versions
- **Target Python Version:** Python 3.9+ (Active development environment: Python 3.10 – 3.14 on Windows 10/11 x64).
- **Style Guide:** Follow **PEP 8** conventions.
- **Type Annotations:** Full type hinting is mandatory on all new modules and public methods (`from __future__ import annotations`, `typing.Optional`, `typing.Union`, `list[str]`, etc.).
- **Docstrings:** Use Google-style or standard concise docstrings for all classes and public functions, specifying parameters, return types, and exceptions raised.

### 2.2. Error Handling & Concurrency Safety
- **Thread Safety:** StockEye relies on multi-threaded and asynchronous workers (`PyQt5.QtCore.QThread`, `queue.Queue`, `threading.RLock`). 
  - Never access mutable state across threads without holding the corresponding lock (e.g., `_state_lock` in `core/worker.py`).
  - Worker threads must communicate with the GUI solely via PyQt signals and slots (`Qt.QueuedConnection`). Never update UI widgets directly from a background worker thread.
- **Fail-Safe Fallbacks:** 
  - In computer vision, if piece recognition confidence falls below threshold or state becomes desynchronized, emit desync signals gracefully instead of raising unhandled exceptions.
  - In mouse control, implement an immediate **Emergency Stop** (hotkey listener and boundary checks).
- **Process Cleanup:** All external subprocesses (Stockfish, background workers) must be registered with `core/process_guard.py` using Windows Job Objects (`setup_windows_job_object`) to guarantee zero orphan processes upon application shutdown or crash.

---

## 3. Architecture Rules

### 3.1. Layered Pipeline Architecture
The system must follow a clean unidirectional pipeline:

```text
[Screen Capture] (MSS)
      ↓
[Board Tracking / CV] (changed_squares + template/CNN classification)
      ↓
[Board State Reconstitution] (python-chess, legal move validation, revision tracking)
      ↓
[Engine Coordinator] (IChessEngine: StockfishEngine or NeuralEngine)
      ↓
[Agent Decision Pipeline]
   ├── Analysis Mode: [Overlay UI] (PyQt arrows & score display)
   └── Offline AI Mode: [Human Behavior Simulation] (Thinking time + Bezier mouse controller)
```

### 3.2. Subsystem Boundaries
- **`core/`**: Core platform capabilities (Screen capture, geometry, process guards, hotkeys, board tracking).
- **`engine/`**: External binaries (Stockfish) and common engine interfaces (`IChessEngine`).
- **`ai/`** (New subsystem):
  - `ai/models/`: Neural network architecture definitions (PyTorch ResNet, policy/value heads).
  - `ai/encoders/`: Board tensor encoders (8×8×N) and move encoders/decoders.
  - `ai/inference/`: Runtime inference wrapper implementing `IChessEngine`.
  - `ai/dataset/`: PGN parsing, filtering, and dataset sharding utilities.
  - `ai/training/`: Training loops, loss functions, learning rate schedulers.
- **`behavior/`** (New subsystem):
  - `behavior/thinking_time.py`: Human response time modeling (Log-Normal distribution based on position complexity).
  - `behavior/mouse_controller.py`: Humanized mouse motion (Cubic Bezier, Fitts's law, jitter, Windows `SendInput`).
  - `behavior/evaluator.py`: Action verification and recovery mechanisms.
- **`ui/`**: PyQt5 presentation layer (Control Panel, Settings, Overlay).
- **`tests/`**: Pytest test suites (Unit, Integration, Regression, Mocks).

---

## 4. Testing Requirements

1. **Test-Driven Baseline:** Before modifying existing modules or adding new features, run existing tests to verify baseline health:
   ```powershell
   python -m pytest -q
   ```
2. **Mandatory Test Coverage for New Code:** Every new class or utility must have corresponding unit tests in `tests/`:
   - Encoders (`tests/test_encoders.py`): Test round-trip encoding/decoding of boards and moves, promotion moves, castling rights.
   - Model Architecture (`tests/test_model.py`): Test tensor shapes, legal move masking, forward pass sanity.
   - Mouse Controller (`tests/test_mouse_controller.py`): Test Bezier trajectory generation, coordinate clamping, dry-run mode (without physical OS mouse events).
   - Engine Adapter (`tests/test_ai_engine.py`): Test compliance with `IChessEngine` interface.
3. **Hardware Independence:** Unit tests must never depend on a physical display, physical mouse input, or live GPU hardware. Use mocks (`unittest.mock`), headless fixtures, and CPU device fallbacks (`torch.device("cpu")`).

---

## 5. Git Workflow & Version Control

- **Branch:** Work only on `feature/chess-ai-agent`.
- **Commit Messages:** Follow Conventional Commits format:
  - `docs: update PLAN.md and ARCHITECTURE.md for Phase 1`
  - `feat(ai): implement 8x8x18 board tensor encoder`
  - `refactor(engine): introduce IChessEngine abstract base class`
  - `test(behavior): add unit tests for bezier curve generation`
- **Large Assets Handling:**
  - **NEVER** commit dataset archives (`.pgn`, `.zst`, `.h5`, `.lmdb`) to Git.
  - **NEVER** commit heavy model checkpoints (`.pt`, `.pth`, `.bin`) exceeding 50 MB to Git.
  - Checkpoints and datasets must reside in `.gitignore`-protected directories (`data/`, `models/checkpoints/`).
- **No Direct Merge:** Merging into `main` requires user verification and approval.

---

## 6. Documentation Maintenance

- When completing a phase milestone, you must update:
  1. [TASKS.md](TASKS.md): Change status from `[ ] PENDING` to `[x] DONE` only for verified, completed tasks.
  2. [PROGRESS.md](PROGRESS.md): Update current phase, completed tasks list, blockers, and next actions.
  3. [docs/ai/DECISIONS.md](docs/ai/DECISIONS.md): Record any new architectural decisions (ADRs) with rationale and tradeoffs.
- All file references in documentation must use valid relative links (e.g., `[ARCHITECTURE.md](docs/ai/ARCHITECTURE.md)`).
- All source code citations must reference real files, function names, and line numbers.

---

## 7. Operational Safety & Guardrails

- **Scope Enforcement:** This project is designed strictly for offline chess analysis, education, and offline bot practice.
- **Safety Watchdogs:** Mouse automation must include an instant emergency stop (e.g., pressing `ESC` or moving mouse to screen corner).
- **Resource Constraints:** PyTorch training and batch data processing must support configurable batch sizes and worker limits to avoid freezing the developer's PC.
