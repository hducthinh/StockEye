# StockEye Chess AI Agent — System Architecture Specification

> **File:** `docs/ai/ARCHITECTURE.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [MODEL_DESIGN.md](MODEL_DESIGN.md) | [DATASET.md](DATASET.md) | [TRAINING.md](TRAINING.md) | [COMPUTER_VISION.md](COMPUTER_VISION.md) | [HUMAN_BEHAVIOR.md](HUMAN_BEHAVIOR.md) | [EVALUATION.md](EVALUATION.md) | [TESTING.md](TESTING.md) | [DECISIONS.md](DECISIONS.md) | [PLAN.md](../../PLAN.md) | [TASKS.md](../../TASKS.md) | [PROGRESS.md](../../PROGRESS.md)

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
| **BoardCapture** | [`core/capture.py:30`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L30) | Owns ROI geometry (`bbox`), captures desktop via `mss`, calculates square screen centers (`square_center`), computes pixel/edge diffs (`changed_squares`). | **100% Reusable.** Fast (<5 ms capture). Coordinate transformation methods map directly to mouse controller targeting. |
| **TemplateRecognizer** | [`core/capture.py:121`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L121) | Template matching on 64 squares using normalized LAB color distance + Canny edge correlation (`_masked_similarity`, `classify_square`, `recognize_board_auto`). | **Reusable with Fallback.** Fast for calibrated themes (Neo/Green). Needs confidence scoring enhancement and CNN fallback for novel themes. |
| **BoardState** | [`core/tracker.py:111`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L111) | Transactional owner of `chess.Board`, manages incremental revisions, reconciles state with historical moves (`_reconcile_with_history`) and starting board (`reconcile_from_starting_board`). | **100% Reusable.** Guarantees board state integrity. Will serve as the authoritative state model for AI move generation. |
| **LegalMoveResolver** | [`core/tracker.py:29`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L29) | Resolves changed square subsets (2 squares for normal/captures, 3 for en passant, 4 for castling) against `board.legal_moves`. | **100% Reusable.** Filters visual noise and guarantees only valid chess moves transition the state. |
| **ChessEngine** | [`core/engine_logic.py:14`](file:///d:/PERSONAL/STOCKEYE/core/engine_logic.py#L14) | UCI adapter for Stockfish 19 via `chess.engine.SimpleEngine.popen_uci`, manages threads, multi-PV analysis, centipawn/mate score parsing. | **Reusable as Baseline.** Must be abstracted behind a generic `IChessEngine` interface to allow plugging in Neural Network engines. |
| **CaptureWorker** | [`core/worker.py:40`](file:///d:/PERSONAL/STOCKEYE/core/worker.py#L40) | Dedicated `QThread` capturing screen frames at 60 FPS into a size-1 queue with latency profiling. | **100% Reusable.** Provides decoupled, zero-copy frame pipeline. |
| **BoardTrackingWorker** | [`core/worker.py:75`](file:///d:/PERSONAL/STOCKEYE/core/worker.py#L75) | `QThread` consuming frames, executing frame differencing, triggering `LegalMoveResolver`, scheduling resyncs on >4 square changes. | **Reusable.** Signal dispatching will be extended to notify the AI Agent loop when player turns arrive. |
| **EngineWorker** | [`core/worker.py:253`](file:///d:/PERSONAL/STOCKEYE/core/worker.py#L253) | `QThread` handling asynchronous Stockfish requests, discarding outdated revisions (`_latest_revision`). | **Refactor Target.** Generalize into an engine worker that delegates to any `IChessEngine` backend (Stockfish or Neural Net). |
| **ProcessGuard** | [`core/process_guard.py:10`](file:///d:/PERSONAL/STOCKEYE/core/process_guard.py#L10) | Windows Job Object (`AssignProcessToJobObject`) with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` to terminate engine subprocesses. | **100% Reusable.** Critical safety utility preventing zombie processes. |
| **GlobalHotkeyListener** | [`core/hotkey.py:20`](file:///d:/PERSONAL/STOCKEYE/core/hotkey.py#L20) | Background `QThread` listening for Windows virtual keys (3=Resync, 4=Pause, 5/6=Presets, 7=Hide/Show). | **100% Reusable.** Will be extended with Key 8 / ESC for Agent Emergency Stop. |
| **ControlPanelUI** | [`ui/control_panel.py:14`](file:///d:/PERSONAL/STOCKEYE/ui/control_panel.py#L14) | PyQt5 GUI for settings, preset selection, side orientation, engine time limit, status display. | **Reusable Base.** Will be extended with "Analysis Mode" vs "Offline AI Mode" toggle and Agent dashboard. |
| **OverlayUI** | [`ui/overlay.py:9`](file:///d:/PERSONAL/STOCKEYE/ui/overlay.py#L9) | Transparent, click-through overlay (`SetWindowDisplayAffinity(hwnd, 0x11)` for screen capture exclusion). | **100% Reusable.** Displays engine arrows in Analysis Mode, and agent target intentions in AI Debug Mode. |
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
|               1. [Board Tensor Encoder] (8x8x18 float tensor: piece planes, side, castling, ep)   |
|               2. [Neural Policy/Value Net] (ResNet-6 Trunk, 128 channels)                         |
|               3. [Legal Move Masking] (Mask illegal move logits to -inf)                          |
|               4. [Move Selection Engine] (Temperature sampling T=0.7-1.0, positional heuristic)   |
|               5. Selected Move: UCI format (e.g., "e2e4", "e7e8q")                                |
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
|  1. [Post-Action Visual Check] (Confirm from_sq cleared and to_sq occupied via screen grab)        |
|  2. [Action Verification] (State updated successfully -> Log move, ACPL, thinking time)          |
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
        BSR --> BE[Board Tensor Encoder]
        BE --> NN[PyTorch ResNet Policy/Value Net]
        NN --> LMM[Legal Move Masking]
        LMM --> MS[Move Selector]
    end

    subgraph Subsystem C: Human Behavior
        MS --> TTM[Thinking Time Model]
        TTM --> MTE[Bezier Mouse Engine]
        MTE --> MC[Windows SendInput Controller]
    end

    subgraph Subsystem D: Training Pipeline
        LDB[(Lichess PGN Database)] --> DPF[Dataset Preprocessing & Filter]
        DPF --> SLT[Supervised Learning Trainer]
        SLT --> PFT[Positional Fine-Tuning]
        PFT --> CHK[Model Checkpoints]
        CHK -.-> NN
    end

    subgraph Subsystem E: Evaluation Arena
        CHK --> OMA[Offline Match Arena]
        SF[Stockfish Baseline] --> OMA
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
- **Module:** `core/capture.py`, `core/tracker.py`, `ai/vision/`
- **Responsibilities:**
  - Screen grab at 30–60 FPS using `BoardCapture` (`mss`).
  - Spatial mapping: `square_center(square: str) -> tuple[float, float]` and `square_bbox(square: str) -> tuple[int, int, int, int]`.
  - Incremental change detection via `changed_squares` (Canny edge + absolute pixel delta).
  - Piece classification: Primary via calibrated `TemplateRecognizer` (LAB color difference + edge mask). Fallback via lightweight 13-class CNN square classifier (`PieceClassifierCNN`) when confidence < 0.65.
  - State reconciliation: `BoardState` maintains exact `chess.Board` with move stack, revision counters, turn orientation, and starting board search.

### Subsystem B: Chess Intelligence System
- **Module:** `ai/models/`, `ai/encoders/`, `ai/inference/`
- **Responsibilities:**
  - Common Engine Interface: All backends inherit from `IChessEngine`:
    ```python
    class IChessEngine(abc.ABC):
        @abc.abstractmethod
        def evaluate(self, board: chess.Board, time_limit_ms: int = 100) -> EngineResult:
            """Produce recommended moves, policy distribution, and position value."""
            pass
        @abc.abstractmethod
        def close(self) -> None:
            pass
    ```
  - `StockfishEngineAdapter`: Wraps current `core/engine_logic.py:ChessEngine` for baseline analysis and evaluation.
  - `NeuralChessEngineAdapter`: Implements `IChessEngine` running the trained PyTorch policy/value network.
  - Board Encoding: Transforms `chess.Board` into `(B, 18, 8, 8)` float tensor:
    - Planes 0–5: White pieces (P, N, B, R, Q, K).
    - Planes 6–11: Black pieces (p, n, b, r, q, k).
    - Plane 12: Active turn color (all 1s for White, all 0s for Black).
    - Plane 13: White castling rights (kingside = 0.5, queenside = 1.0, both = 1.0).
    - Plane 14: Black castling rights.
    - Plane 15: En passant target square presence.
    - Plane 16: Halfmove clock normalized (/ 100.0).
    - Plane 17: Fullmove number normalized (/ 100.0).
  - Output Encoding: Policy vector of size 1,968 (all possible square-to-square UCI moves + underpromotions).
  - Legal Move Mask: Zero-out (or set to `-1e9`) non-legal moves before softmax.
  - Selection Strategy: Temperature-scaled categorical sampling ($T \in [0.6, 0.9]$) to provide natural human-like variation while avoiding blunders.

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
  - **Safety & Verification (`behavior/watchdog.py`):**
    - Emergency Stop: Immediate listener on `ESC` or mouse movement into screen corners (fail-safe).
    - Post-Move Verification: Screen grab 300 ms after mouse release to verify target square updated; retry or notify if failed.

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
    participant Engine as NeuralChessEngine (ai/inference)
    participant Behavior as BehaviorSimulator (behavior/)
    participant Mouse as MouseController (behavior/)
    participant Overlay as OverlayUI (ui/overlay.py)

    User->>Capture: Render updated board on screen
    Capture->>Tracker: FramePacket(frame_id, image)
    Tracker->>Tracker: Detect changed squares (2-4 squares)
    Tracker->>Tracker: LegalMoveResolver.resolve() -> State.push()
    Tracker->>Coord: board_updated(revision, fen)
    
    Note over Coord: Is it Agent's turn?
    Coord->>Engine: evaluate(board, time_limit)
    Engine->>Engine: Encode board (8x8x18 tensor)
    Engine->>Engine: ResNet Forward Pass (Policy & Value)
    Engine->>Engine: Legal Move Masking & Categorical Sampling
    Engine-->>Coord: EngineResult(move, value, policy_distribution)
    
    Coord->>Behavior: plan_action(move, board_complexity)
    Behavior->>Behavior: Calculate thinking delay (Log-Normal: e.g. 2.4s)
    Coord->>Overlay: update_status("Thinking... 2.4s", value)
    
    Note over Behavior: Sleep for thinking delay
    Behavior->>Mouse: execute_move(from_sq, to_sq)
    Mouse->>Mouse: Generate Cubic Bezier Trajectory
    Mouse->>User: Windows SendInput (Smooth mouse move & clicks)
    
    Mouse-->>Behavior: action_dispatched
    Behavior->>Capture: Request immediate verification frame
    Capture-->>Behavior: FramePacket
    Behavior->>Behavior: Verify target square changed
    Behavior-->>Coord: action_verified(success=True)
    Coord->>Overlay: clear_moves() / show_last_action()
```

---

## 6. Migration & Backward Compatibility Strategy

To maintain strict adherence to project principles, the codebase evolution follows a zero-regression strategy:

1. **Phase 1 Isolation:** The introduction of `IChessEngine` abstracts Stockfish out of `EngineWorker` without altering UCI communication logic or timing. Existing tests in `tests/test_engine_worker.py` must pass with zero modifications.
2. **Configuration Schema Evolution:** `config.json` schema version increments from `2` to `3`. Backward-compatible migration in `core/config.py:_migrate()` ensures existing user coordinates and presets load seamlessly with default values for new AI settings (`mode="analysis"`, `ai_model="resnet_1600_v1.pt"`, `behavior_humanize=true`).
3. **Opt-in Autonomy:** The mouse controller and autonomous loop are strictly disabled by default. The tool boots in `Analysis Mode` until explicitly switched by the user via UI or configuration.
4. **Hardware Portability:** All AI modules gracefully fall back to CPU inference if CUDA is not available, allowing seamless execution on any developer machine.
