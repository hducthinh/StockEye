# StockEye Chess AI Agent — System Architecture Specification

> **File:** `docs/ai/ARCHITECTURE.md`  
> **Status:** Approved Baseline (Updated — Phase E Refinements)  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [MODEL_DESIGN.md](MODEL_DESIGN.md) | [DATASET.md](DATASET.md) | [TRAINING.md](TRAINING.md) | [COMPUTER_VISION.md](COMPUTER_VISION.md) | [HUMAN_BEHAVIOR.md](HUMAN_BEHAVIOR.md) | [EVALUATION.md](EVALUATION.md) | [TESTING.md](TESTING.md) | [DECISIONS.md](DECISIONS.md) | [05_AI_ARCHITECTURE_REFINEMENTS.md](../optimization/05_AI_ARCHITECTURE_REFINEMENTS.md) | [PLAN.md](../../PLAN.md) | [TASKS.md](../../TASKS.md) | [PROGRESS.md](../../PROGRESS.md)

---

## 1. Executive Summary

StockEye is evolving from a passive desktop chess assistant (real-time screen capture, OpenCV-based board tracking, Stockfish 19 UCI analysis, and transparent PyQt overlay) into an autonomous **Chess AI Agent**. The upgraded system possesses an end-to-end cognitive loop:
1. **Perceive:** Real-time visual observation of 2D chessboards via low-latency screen capture and robust board/piece recognition.
2. **Understand:** Transactional reconstruction of legal board state (`python-chess`) with full move history, turn enforcement, castling rights, and en passant validation.
3. **Decide:** Strategic move evaluation using a custom-trained **ResNet Policy/Value Neural Network** calibrated to simulate a ~1600 Elo human player with a positional/strategic playing style (trained on human games, not pure engine evaluation).
4. **Act:** Natural human interaction simulation, executing physical moves via humanized Bezier mouse trajectories and click/drag operations in offline bot practice environments.
5. **Verify:** Post-action visual feedback and state re-verification to guarantee moves were registered on screen, with automated error recovery.

---

## 2. Current Architecture Audit (StockEye Baseline)

### 2.1. Current Component Inventory

| Component | File Path | Primary Responsibilities | Existing State & Reusability |
|---|---|---|---|
| **BoardCapture** | [`core/capture.py:30`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L30) | Thread-safe ROI geometry (`RLock` + `GeometrySnapshot`), desktop capture via `mss` (owned exclusively by `CaptureWorker`), square screen centers (`square_center`), 2-stage vectorized `changed_squares` + `ReferenceFrameCache`. | **100% Reusable.** Ultra-fast (`~0.4 ms` idle diff, `~1.2 ms` active move diff). Coordinate methods map directly to mouse targeting. |
| **TemplateRecognizer** | [`core/capture.py:121`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L121) | Precompiled template matching (`CompiledTemplate`, deduplicated `36 -> 24` templates) with orientation-invariant `(row + col) % 2` square-parity filtering (`~8–15 ms` full 64-square resync). | **Reusable with Fallback.** Sub-15ms resyncs for calibrated themes. Needs confidence scoring enhancement and CNN fallback for novel themes. |
| **BoardState** | [`core/tracker.py:111`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L111) | Transactional owner of `chess.Board` & `game_id`, emits immutable `BoardSnapshot` (`revision`, `game_id`, `fen`, `turn`, `last_move_uci`, `board_copy`), Zobrist-pruned `reconcile_from_starting_board`. | **100% Reusable.** Eliminates redundant `chess.Board(fen)` parsing and serves as the authoritative state model for AI move generation. |
| **LegalMoveResolver** | [`core/tracker.py:29`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L29) | Resolves observed changed squares via `O(1)` 64-bit bitmask (`move_changed_bb`, `~0.02 ms`) for normal/capture (2 bits), en passant (3 bits), and castling (4 bits) against `board.legal_moves`. | **100% Reusable.** Zero-copy move resolution that filters visual noise and guarantees valid chess state transitions. |
| **ChessEngine** | [`core/engine_logic.py:14`](file:///d:/PERSONAL/STOCKEYE/core/engine_logic.py#L14) | UCI adapter for Stockfish 19 (`Limit(time=0.001)` **`1 ms` default**, configurable `1–500 ms`), **`64 MB` Hash** with `game_id` warm Transposition Table, and `INFO_SCORE \| INFO_PV` filtering (`~1.7 ms` round-trip). | **Reusable as Baseline.** Abstracted behind `IChessEngine` (`StockfishEngineAdapter`) alongside `ONNXChessEngineAdapter` / `NeuralChessEngineAdapter`. |
| **CaptureWorker** | [`core/worker.py:40`](file:///d:/PERSONAL/STOCKEYE/core/worker.py#L40) | Dedicated `QThread` with **Single-Thread `mss.grab()` Ownership**, `threading.Event` 0%-CPU pause, Adaptive FPS (`60 FPS` active / `20 FPS` idle), and atomic `latest_packet` (`captured_at_ns`). | **100% Reusable.** Prevents Windows GDI thread-local handle leaks and enables lock-free post-click verification. |
| **BoardTrackingWorker** | [`core/worker.py:75`](file:///d:/PERSONAL/STOCKEYE/core/worker.py#L75) | `QThread` consuming frames, maintaining `ReferenceFrameCache`, running bitmask `LegalMoveResolver`, scheduling resyncs on >4 square changes, and emitting `snapshot_updated` / `board_updated`. | **Reusable.** `BoardSnapshot` stream drives both the AI Agent turn trigger and lock-free post-action move verification. |
| **EngineWorker** | [`core/worker.py:253`](file:///d:/PERSONAL/STOCKEYE/core/worker.py#L253) | `QThread` handling asynchronous engine requests (`1 ms` default for Stockfish), forwarding `board_copy` & `game_id`, and discarding outdated revisions (`_latest_revision`). | **Refactor Target.** Generalize to delegate polymorphically to any `IChessEngine` backend (`ONNXChessEngineAdapter` or `StockfishEngineAdapter`). |
| **ProcessGuard** | [`core/process_guard.py:10`](file:///d:/PERSONAL/STOCKEYE/core/process_guard.py#L10) | Windows Job Object (`AssignProcessToJobObject`) with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` to terminate engine subprocesses. | **100% Reusable.** Critical safety utility preventing zombie processes. |
| **GlobalHotkeyListener** | [`core/hotkey.py:20`](file:///d:/PERSONAL/STOCKEYE/core/hotkey.py#L20) | Background `QThread` listening for Windows virtual keys (3=Resync, 4=Pause, 5/6=Presets, 7=Hide/Show). | **100% Reusable.** Will be extended with Key 8 / ESC for Agent Emergency Stop. |
| **ControlPanelUI** | [`ui/control_panel.py:14`](file:///d:/PERSONAL/STOCKEYE/ui/control_panel.py#L14) | PyQt5 GUI for settings, preset selection, side orientation, Stockfish time (`1–500 ms`, default `1 ms`), 300ms debounced config I/O. | **Reusable Base.** Will be extended with "Analysis Mode" vs "Offline AI Mode" toggle and Agent dashboard. |
| **OverlayUI** | [`ui/overlay.py:9`](file:///d:/PERSONAL/STOCKEYE/ui/overlay.py#L9) | `bbox`-scoped (`OVERLAY_MARGIN = 48`), transparent, click-through overlay (`SetWindowDisplayAffinity(hwnd, 0x11)` capture exclusion) with cached Qt pens/fonts. | **100% Reusable.** Displays engine arrows in Analysis Mode, and agent target intentions in AI Debug Mode. |
| **AppCoordinator & main** | [`main.py:43`](file:///d:/PERSONAL/STOCKEYE/main.py#L43) | Central PyQt signal/slot orchestrator wiring workers, state updates, settings changes, and application lifecycle. | **Reusable.** Coordinator will be refactored to support dual-mode switching (Analysis vs Autonomous Agent). |

---

## 3. Target End-to-End Pipeline

The target StockEye Chess AI Agent operates according to the following synchronous/asynchronous perception-cognition-action pipeline:

```text
+---------------------------------------------------------------------------------------------------+
|                                      SCREEN OBSERVATION                                           |
|  [Desktop Display] ---> (MSS Screen Grab) ---> [BGR Image Frame]                                   |
+---------------------------------------------------------------------------------------------------+
                                                   |
                                                   v
+---------------------------------------------------------------------------------------------------+
|                                    PERCEPTION SUBSYSTEM                                           |
|  [Frame Differencing] (2-4 squares) / [Full 64-Square Scan] (Resync)                              |
|                          |                                                                        |
|                          v                                                                        |
|  [Piece Classification] (TemplateRecognizer / CNN 13-Class Fallback)                             |
|                          |                                                                        |
|                          v                                                                        |
|  [BoardState Reconstitution] (python-chess BoardState.push / resync transactional verification)   |
+---------------------------------------------------------------------------------------------------+
                                                   |
                                                   v
+---------------------------------------------------------------------------------------------------+
|                                  COGNITION & DECISION SUBSYSTEM                                   |
|  Is it Agent's Turn?                                                                              |
|         |-- NO  --> Wait for next state change / opponent move                                    |
|         `-- YES -->                                                                               |
|               1. [Board Tensor Encoder] (Canonical 8x8x18 tensor + spatial castling half-planes)  |
|               2. [ONNX Runtime ResNet-6] (Primary CPU inference ~3-6ms; PyTorch for ML training)  |
|               3. [Canonical Legal Mask] (Mirror UCI ranks on Black turn; mask illegal to -inf)    |
|               4. [Move Selection Engine] (Temperature sampling T=0.7-1.0, positional heuristic)   |
|               5. [Uncanonicalize Move]  (Restore real board UCI, e.g., "e2e4" or "e7e5")          |
+---------------------------------------------------------------------------------------------------+
                                                   |
                                                   v
+---------------------------------------------------------------------------------------------------+
|                                HUMAN BEHAVIOR & MOTOR SIMULATION                                  |
|  1. [Thinking-Time Model] (Log-Normal delay based on position complexity: 1.2s - 8.5s)            |
|  2. [Mouse Trajectory Engine] (Cubic Bezier curve with randomized control points, micro-jitters)  |
|  3. [Coordinate Mapper] (square_center(from_sq) -> square_center(to_sq))                          |
|  4. [Physical Execution] (Windows SendInput: Move -> MouseDown -> Drag/Interpolate -> MouseUp)   |
|  5. [Promotion Interaction] (Sub-coordinate click if promotion modal appears)                     |
+---------------------------------------------------------------------------------------------------+
                                                   |
                                                   v
+---------------------------------------------------------------------------------------------------+
|                                      FEEDBACK & VERIFICATION                                      |
|  1. [Wake CaptureWorker] (Boost to 60 FPS; CaptureWorker exclusively owns mss.grab() on Thread A) |
|  2. [Lock-Free Verification] (Confirm via BoardSnapshot rev+1 or latest_packet > t_click_ns)      |
|  3. [Recovery Handler] (If move unconfirmed within timeout -> retry or request resync)            |
+---------------------------------------------------------------------------------------------------+
```

---

## 4. Subsystem Decomposition & Architectural Specifications

The target architecture is cleanly partitioned into six decoupled subsystems:

```mermaid
graph TD
    subgraph Subsystem A: Perception
        SC[MSS Screen Capture] --> BD[Board Differencing]
        BD --> PR[Piece Recognition]
        PR --> BSR[Board State Reconstitution]
    end

    subgraph Subsystem B: Chess Intelligence
        BSR --> BE[Canonical Board Encoder 8x8x18]
        BE --> NN[ONNX Runtime ResNet-6 Policy/Value Net]
        NN --> LMM[Canonical Legal Move Masking]
        LMM --> MS[Move Selector & UCI Unmirroring]
    end

    subgraph Subsystem C: Human Behavior
        MS --> TTM[Thinking Time Model]
        TTM --> MTE[Bezier Mouse Engine]
        MTE --> MC[Windows SendInput Controller]
    end

    subgraph Subsystem D: Training Pipeline
        LDB[(Lichess PGN Database)] --> DPF[Dataset Preprocessing & Filter]
        DPF --> SLT[PyTorch Supervised Trainer]
        SLT --> PFT[Positional Fine-Tuning]
        PFT --> CHK[PyTorch Checkpoints & ONNX Export]
        CHK -.-> NN
    end

    subgraph Subsystem E: Evaluation Arena
        CHK --> OMA[Offline Match Arena]
        SF["Stockfish 19 Baseline (1ms Default, 64MB Hash)"] --> OMA
        OMA --> ELO[Elo Estimation & Style Benchmark]
    end

    subgraph Subsystem F: Desktop Application
        CP[Control Panel UI] --> AC[AppCoordinator]
        AC --> SC
        AC --> Subsystem_B
        AC --> Subsystem_C
        AC --> OV[Overlay UI]
    end
```

---

### Subsystem A: Perception System
- **Module:** `core/capture.py`, `core/tracker.py`, `core/worker.py`, `ai/vision/`
- **Responsibilities:**
  - **Single-Thread `mss` Handle Ownership:** Windows `mss.mss()` stores GDI Device Contexts (`srcdc`, `memdc`) inside `threading.local()`. Calling `mss.grab()` across threads throws exceptions or leaks GDI handles. Consequently, **`CaptureWorker` is the sole thread permitted to invoke `mss.grab()`**. It runs with Adaptive FPS (`60 FPS` active / `20 FPS` after `2.5 s` idle, `0%` CPU `threading.Event` sleep when paused), exposes `notify_activity()` / `wake_up()` to boost immediately back to `60 FPS`, and maintains an atomic reference `latest_packet: FramePacket | None` tagged with monotonic `captured_at_ns`.
  - **Thread-Safe Spatial Mapping:** `BoardCapture` guards `bbox`, `sq_width`, `sq_height`, and `orientation` with `threading.RLock` + `GeometrySnapshot` for safe cross-thread queries via `square_center(square: str) -> tuple[float, float]` and `square_name(x: float, y: float) -> str | None`.
  - **Sub-Millisecond Incremental Change Detection:** `BoardCapture.changed_squares` uses a 2-stage vectorized `cv2.absdiff` early-exit (`~0.4 ms` on idle boards) + `ReferenceFrameCache` (lazy per-square Canny edge cache, `~1.2 ms` on active moves).
  - **Piece Classification:** Primary via precompiled `TemplateRecognizer` (`CompiledTemplate` deduplicating `36 -> 24` templates + orientation-invariant `(row + col) % 2` square-parity filtering, `~8–15 ms` full 64-square resync). Fallback via lightweight 13-class CNN square classifier (`PieceClassifierCNN`) when confidence < 0.65.
  - **Bitmask Move Resolution & State Reconciliation:** `LegalMoveResolver` resolves legal moves in `O(1)` via 64-bit `chess.BB_SQUARES` bitmasks (`move_changed_bb`, `~0.02 ms`). `BoardState` maintains exact `chess.Board` with move stack, `game_id` continuity, Zobrist-pruned starting-board search, and emits immutable `BoardSnapshot` payloads (`revision`, `game_id`, `fen`, `turn`, `last_move_uci`, `board_copy`).

### Subsystem B: Chess Intelligence System
- **Module:** `engine/interface.py`, `ai/models/`, `ai/encoders/`, `ai/inference/`
- **Responsibilities:**
  - **Common Engine Interface:** All backends inherit from `IChessEngine`:
    ```python
    class IChessEngine(abc.ABC):
        @abc.abstractmethod
        def evaluate(self, board: chess.Board, time_limit_ms: int = 1) -> EngineResult:
            """Produce recommended moves, policy distribution, and position value."""
            pass
        @abc.abstractmethod
        def close(self) -> None:
            pass
    ```
  - **`StockfishEngineAdapter`:** Wraps `core/engine_logic.py:ChessEngine` configured with a **`1 ms` (`0.001s`) default thinking time** (`Limit(time=0.001)`, configurable `1–500 ms`), **`64 MB` Hash**, **`game_id`-scoped warm Transposition Table** (preserving search trees across sequential moves and issuing `ucinewgame` only when `game_id` increments on a new game/puzzle), and `INFO_SCORE | INFO_PV` minimal UCI parsing (`~1.7 ms` IPC round-trip at Depth 5–8 via Stockfish 19 NNUE).
  - **`ONNXChessEngineAdapter` (Primary Desktop Runtime) & `NeuralChessEngineAdapter` (PyTorch ML Runtime):**
    - Models are trained in **PyTorch** (Phases 3–4) and exported to **ONNX (`opset=17`, with `BatchNorm2d` folded into `Conv2d`)**.
    - On desktop CPU (`ai/inference/onnx_adapter.py`), `ONNXChessEngineAdapter` executes `onnxruntime.InferenceSession` (`IntraOpNumThreads=2`, `GraphOptimizationLevel.ORT_ENABLE_ALL`), delivering **`~3–6 ms` single-board CPU inference** with `< 50 ms` startup and `~40 MB` footprint (eliminating `800 MB – 2 GB` PyTorch PyInstaller bloat).
    - `NeuralChessEngineAdapter` (PyTorch) is retained for GPU training pipelines and internal ML evaluation scripts.
  - **Canonical Board Encoding (`(B, 18, 8, 8)` float tensor):** Canonically oriented from the **side-to-move's perspective** (ranks flipped `1 ↔ 8` and colors swapped when `board.turn == chess.BLACK`):
    - Planes 0–5: Side-to-move pieces (`P, N, B, R, Q, K`).
    - Planes 6–11: Opponent pieces (`p, n, b, r, q, k`).
    - Plane 12: Original active turn color (`1.0` if White to move, `0.0` if Black to move — acts as a first-move tempo / color-asymmetry indicator under side-to-move canonicalization).
    - **Plane 13: Side-to-move spatial castling rights** — files `a–d` (`0..3`) filled with `1.0` for Queenside (`O-O-O`) right; files `e–h` (`4..7`) filled with `1.0` for Kingside (`O-O`) right (`0.0` otherwise).
    - **Plane 14: Opponent spatial castling rights** — files `a–d` (`0..3`) = `1.0` for Queenside (`O-O-O`); files `e–h` (`4..7`) = `1.0` for Kingside (`O-O`) (`0.0` otherwise).
    - Plane 15: En passant target square presence (canonically rank-mirrored on Black's turn).
    - Plane 16: Halfmove clock normalized (`/ 100.0`).
    - Plane 17: Fullmove number normalized (`min(1.0, fullmove_number / 80.0)`).
  - **Canonical Move Encoding & Legal Masking:** Policy vector of size `1,968` (`ai/encoders/move_lut.py`). Whenever `board.turn == chess.BLACK`, UCI moves are rank-mirrored via `canonicalize_uci` (`"e7e5" <-> "e2e4"`, `"e2e1q" <-> "e7e8q"`) across training targets, legal move masks (`-inf` / `-1e9` before softmax), and final move decoding.
  - **Selection Strategy:** Temperature-scaled categorical sampling ($T \in [0.6, 0.9]$) to provide natural human-like variation while avoiding blunders.

### Subsystem C: Human Behavior Simulation
- **Module:** `behavior/`
- **Responsibilities:**
  - **Thinking Time Prediction (`behavior/thinking_time.py`):**
    - Human response time modeled via Log-Normal distribution $\text{LogNormal}(\mu, \sigma^2)$.
    - Modulated by board complexity:
      $$C(B) = w_1 \cdot N_{\text{legal}} + w_2 \cdot \text{Tension} + w_3 \cdot |\Delta V|$$
    - Quick moves for obvious recaptures (0.6s – 1.5s); extended thought for critical branches (3.5s – 9.0s).
  - **Humanized Mouse Controller (`behavior/mouse_controller.py`):**
    - Generation of smooth Cubic Bezier curves between start and target square centers.
    - Velocity profile following Fitts's Law (slow start, rapid transit, deceleration near destination).
    - Organic micro-jitter and overshoot simulation (slight random offset around target center with correction).
    - Native execution via Windows `SendInput` API (bypassing synthetic mouse flags that trigger anti-bot heuristics).
    - Modes: Click-Source-Then-Click-Target (default) and Drag-and-Drop.
  - **Safety & Thread-Safe Post-Move Verification (`behavior/watchdog.py`):**
    - Emergency Stop: Immediate listener on `ESC` or mouse movement into screen corners (fail-safe).
    - **Lock-Free Post-Move Verification (No Cross-Thread `mss.grab()`):** To avoid Windows `mss` thread-local GDI handle errors/leaks, `BehaviorSimulator` never calls `capture.get_board_image()` directly. Immediately after `MouseUp`, it records `t_click_ns = time.perf_counter_ns()`, invokes `capture_worker.notify_activity()` / `wake_up()` to ensure `60 FPS` capture, waits `250–300 ms`, and confirms move registration via `BoardTrackingWorker`'s `snapshot_updated` (`BoardSnapshot` advancing to `revision + 1` with `last_move_uci == expected_move`) or by inspecting `capture_worker.latest_packet` where `packet.captured_at_ns > t_click_ns`; retries once or triggers resync if unconfirmed.

### Subsystem D: Training System
- **Module:** `ai/training/`, `ai/dataset/`
- **Responsibilities:**
  - Automated streaming ingestion of monthly Lichess PGN archives (`https://database.lichess.org/`).
  - Filtering criteria: Time control = Rapid (10+0, 15+10), Player Elo = [1500, 1700], Plies >= 20, Game Termination = Normal/Time (no variants, no engine flags).
  - Sharding into HDF5/LMDB binary datasets partitioned strictly by Game ID (80% Train, 10% Validation, 10% Test) to prevent data leakage.
  - PyTorch training loop: Combined Policy Cross-Entropy and Value MSE loss.
  - Positional fine-tuning module with auxiliary objectives (pawn structure retention, center control valuation).

### Subsystem E: Evaluation System
- **Module:** `ai/evaluation/`
- **Responsibilities:**
  - Head-to-head match runner between Neural Agent, Stockfish (Skill Levels 6–10), and Maia Chess 1600.
  - Statistical Elo calculation using BayesElo / Glicko-2 with confidence intervals.
  - Accuracy benchmarks: Top-1, Top-3, Top-5 move match rates vs human master & 1600 Elo test sets.
  - Centipawn Loss Analysis (ACPL) and Blunder Rate estimation using reference Stockfish 19.

### Subsystem F: Desktop Application
- **Module:** `main.py`, `ui/control_panel.py`, `ui/overlay.py`
- **Responsibilities:**
  - Dual Mode Support:
    - **Analysis Mode (Legacy):** Visual arrow overlay powered by Stockfish (preserves 100% existing functionality).
    - **Offline AI Mode (New):** Autonomous agent loop with behavioral delay and mouse execution in authorized offline/bot practice environments.
  - Interactive UI additions: Mode selector, Agent Status panel (Current Think Time, Selected Move Confidence, Win Prob Value), Emergency Abort button.

---

## 5. Architectural Data Flow & Sequence Diagrams

### 5.1. Runtime Execution Flow (Offline AI Mode)

```mermaid
sequenceDiagram
    autonumber
    actor User as User / Screen
    participant Capture as CaptureWorker (core/worker.py)
    participant Tracker as BoardTrackingWorker (core/worker.py)
    participant Coord as AppCoordinator (main.py)
    participant Engine as ONNXChessEngineAdapter (ai/inference)
    participant Behavior as BehaviorSimulator (behavior/)
    participant Mouse as MouseController (behavior/)
    participant Overlay as OverlayUI (ui/overlay.py)

    User->>Capture: Render updated board on screen
    Note over Capture: Exclusive owner of mss.grab() (GDI thread-safe)
    Capture->>Tracker: FramePacket(frame_id, image, captured_at_ns)
    Tracker->>Tracker: Vectorized changed_squares + ReferenceFrameCache
    Tracker->>Tracker: Bitmask LegalMoveResolver.resolve() -> State.push()
    Tracker->>Coord: snapshot_updated(BoardSnapshot: rev, game_id, fen, board_copy)
    
    Note over Coord: Is it Agent's turn?
    Coord->>Engine: evaluate(snapshot.board_copy)
    Engine->>Engine: Encode canonical 8x8x18 tensor (spatial castling half-planes)
    Engine->>Engine: ONNX Runtime Forward Pass (~3-6ms CPU, Policy & 4-ch Value)
    Engine->>Engine: Canonical Legal Masking, Sampling & UCI Unmirroring
    Engine-->>Coord: EngineResult(move, value, policy_distribution)
    
    Coord->>Behavior: plan_action(move, expected_revision=rev+1, complexity)
    Behavior->>Behavior: Calculate thinking delay (Log-Normal: e.g. 2.4s)
    Coord->>Overlay: update_status("Thinking... 2.4s", value)
    
    Note over Behavior: Sleep for thinking delay
    Behavior->>Mouse: execute_move(from_sq, to_sq)
    Mouse->>Mouse: Generate Cubic Bezier Trajectory
    Mouse->>User: Windows SendInput (Smooth mouse move & MouseUp)
    
    Mouse-->>Behavior: action_dispatched (record t_click_ns = perf_counter_ns())
    Behavior->>Capture: notify_activity() / wake_up() -> Boost immediately to 60 FPS
    Note over Behavior,Tracker: Wait ~250 ms (Zero cross-thread mss.grab() calls)
    Capture->>Tracker: Post-click FramePacket (captured_at_ns > t_click_ns)
    Tracker-->>Behavior: snapshot_updated(BoardSnapshot: rev+1, last_move_uci) / latest_packet
    Behavior->>Behavior: Confirm rev+1 & last_move_uci (or packet.captured_at_ns > t_click_ns)
    Behavior-->>Coord: action_verified(success=True)
    Coord->>Overlay: clear_moves() / show_last_action()
```

---

## 6. Migration & Backward Compatibility Strategy

To maintain strict adherence to project principles, the codebase evolution follows a zero-regression strategy:

1. **Phase 1 Isolation:** The introduction of `IChessEngine` abstracts Stockfish out of `EngineWorker` without altering UCI communication logic or timing. Existing tests in `tests/test_engine_worker.py` must pass with zero modifications.
2. **Configuration Schema Evolution:** `config.json` schema version increments from `2` to `3`. Backward-compatible migration in `core/config.py:_migrate()` ensures existing user coordinates and presets load seamlessly with default values for Stockfish (`engine_time_ms=1`, valid range `[1, 500] ms`) and new AI settings (`mode="analysis"`, `ai_model="model_1600.onnx"`, `behavior_humanize=true`).
3. **Opt-in Autonomy:** The mouse controller and autonomous loop are strictly disabled by default. The tool boots in `Analysis Mode` until explicitly switched by the user via UI or configuration.
4. **Lightweight Desktop Portability via ONNX Runtime:** Desktop builds execute neural inference via `onnxruntime` (`IntraOpNumThreads=2`, `ORT_ENABLE_ALL`, `~3–6 ms` on CPU) without requiring CUDA or bundling `torch` (`> 1 GB`), while ML training and offline arena scripts retain full PyTorch GPU/CPU support.
