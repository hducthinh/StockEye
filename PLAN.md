# StockEye Chess AI Agent — Master Implementation Plan (Phases 0–10)

> **File:** `PLAN.md`  
> **Status:** Active Roadmap  
> **Active Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [TASKS.md](TASKS.md) | [PROGRESS.md](PROGRESS.md) | [AGENT.md](AGENT.md) | [docs/ai/ARCHITECTURE.md](docs/ai/ARCHITECTURE.md) | [docs/ai/MODEL_DESIGN.md](docs/ai/MODEL_DESIGN.md) | [docs/ai/DATASET.md](docs/ai/DATASET.md) | [docs/ai/TRAINING.md](docs/ai/TRAINING.md) | [docs/ai/COMPUTER_VISION.md](docs/ai/COMPUTER_VISION.md) | [docs/ai/HUMAN_BEHAVIOR.md](docs/ai/HUMAN_BEHAVIOR.md) | [docs/ai/EVALUATION.md](docs/ai/EVALUATION.md) | [docs/ai/TESTING.md](docs/ai/TESTING.md) | [docs/ai/DECISIONS.md](docs/ai/DECISIONS.md)

---

## 1. Project Vision & Milestone Roadmap

StockEye is transitioning from a real-time board-tracking and analysis overlay into an autonomous, humanized **Chess AI Agent**. The agent observes desktop boards via Computer Vision, evaluates moves using a custom-trained **ResNet Policy/Value Network** calibrated to **~1600 Elo** positional play, simulates natural human thinking delays, and executes moves via smooth Bezier mouse trajectories in authorized offline practice environments.

```text
                                 MASTER MILESTONE TIMELINE
========================================================================================
[Phase 0] Audit & Architecture Spec        ===> [Phase 1] Architecture Refactoring
                 |                                             |
                 v                                             v
[Phase 2] Dataset Ingestion & Sharding     ===> [Phase 3] Supervised Learning (SL)
                 |                                             |
                 v                                             v
[Phase 4] Positional Fine-Tuning (PFT)     ===> [Phase 5] Offline Match Arena (Elo Est.)
                 |                                             |
                 v                                             v
[Phase 6] Computer Vision Integration      ===> [Phase 7] Human Behavior & Mouse Control
                 |                                             |
                 v                                             v
[Phase 8] Optional RL (Self-Play)          ===> [Phase 9] Desktop GUI Integration
                                                               |
                                                               v
                                                 [Phase 10] Final Audit & Release
```

---

## 2. Phase-by-Phase Execution Plan

---

### Phase 0 — Repository Audit & Technical Baseline (Current)
- **Objective:** Exhaustively audit the existing StockEye repository, map reusability of existing modules, produce complete technical documentation, and establish a rock-solid baseline without writing feature code.
- **Scope:** Read all files, verify existing test suite, design target architecture, author technical specifications in `docs/ai/`, create roadmap and tracking files. No source code modifications.
- **Tasks:**
  - Audit all core files: [`core/capture.py`](file:///d:/PERSONAL/STOCKEYE/core/capture.py), [`core/tracker.py`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py), [`core/engine_logic.py`](file:///d:/PERSONAL/STOCKEYE/core/engine_logic.py), [`core/worker.py`](file:///d:/PERSONAL/STOCKEYE/core/worker.py), [`ui/control_panel.py`](file:///d:/PERSONAL/STOCKEYE/ui/control_panel.py), [`ui/overlay.py`](file:///d:/PERSONAL/STOCKEYE/ui/overlay.py).
  - Execute baseline unit tests (`python -m pytest -q` -> 29 tests passing).
  - Author full technical suite: `ARCHITECTURE.md`, `MODEL_DESIGN.md`, `DATASET.md`, `TRAINING.md`, `COMPUTER_VISION.md`, `HUMAN_BEHAVIOR.md`, `EVALUATION.md`, `TESTING.md`, `DECISIONS.md`.
  - Author project steering docs: `AGENT.md`, `PLAN.md`, `TASKS.md`, `PROGRESS.md`, `README.md`.
- **Dependencies:** None.
- **Deliverables:** Complete documentation suite, verified baseline test pass, architectural decision log.
- **Acceptance Criteria:** All required markdown documents created; cross-linked with relative paths; zero existing code deleted or broken; 29/29 baseline tests pass.
- **Risks & Mitigation:** Risk of missing edge cases in existing tracker. *Mitigation:* Deep-dive inspection of `BoardState.resync` and `changed_squares`.
- **Definition of Done (DoD):** All documentation files authored and verified; open decisions highlighted for user confirmation; working tree clean on `feature/chess-ai-agent`.

---

### Phase 1 — Architecture Refactoring
- **Objective:** Decouple engine logic from hardcoded Stockfish UCI calls by introducing the `IChessEngine` abstract interface and restructuring state models for multi-backend support.
- **Scope:** Create `engine/interface.py`, wrap Stockfish as `StockfishEngineAdapter`, update `EngineWorker` to accept any `IChessEngine` factory, ensure 100% backward compatibility for Analysis Mode.
- **Tasks:**
  - Implement `engine/interface.py:IChessEngine` and `EngineResult` dataclass.
  - Refactor `core/engine_logic.py:ChessEngine` into `engine/stockfish_adapter.py:StockfishEngineAdapter` implementing `IChessEngine`.
  - Update `core/worker.py:EngineWorker` to operate over `IChessEngine`.
  - Normalize board state metadata to support evaluation scores and policy distribution outputs.
  - Implement unit test suite `tests/test_engine_interface.py`.
- **Dependencies:** Phase 0 completion.
- **Deliverables:** `IChessEngine` interface, updated engine worker, test suite.
- **Acceptance Criteria:** All 29 existing tests pass without regressions; new engine interface tests pass.
- **Risks & Mitigation:** Breaking revision-filtering logic in `EngineWorker`. *Mitigation:* Maintain exact `revision` parameter in `EngineResult`.
- **Definition of Done (DoD):** Clean refactor committed with unit test verification.

---

### Phase 2 — Dataset Pipeline
- **Objective:** Build an automated, streaming PGN ingestion and preprocessing pipeline to generate HDF5 training datasets from Lichess Rapid games.
- **Scope:** Download scripts, streaming zstandard decompressor, PGN parser with strict filtering (Rapid, 1500–1700 Elo, plies $\ge 24$), 8×8×18 board encoder, 1,968 move target encoder, 80/10/10 partition by Game ID.
- **Tasks:**
  - Implement `ai/encoders/board_encoder.py` (8×8×18 float tensor generation with perspective flipping).
  - Implement `ai/encoders/move_lut.py` (Bijective mapping between UCI move strings and $[0, 1967]$ indices).
  - Implement `ai/dataset/pgn_filter.py` (Streaming Lichess parser and validator).
  - Implement `ai/dataset/sharder.py` (HDF5 shard creator with `boards`, `moves`, `values`, `game_ids`).
  - Unit tests for encoders and sharding in `tests/test_encoders.py`.
- **Dependencies:** Phase 1 completion.
- **Deliverables:** Encoder modules, dataset pipeline scripts, validated sample dataset shard.
- **Acceptance Criteria:** Encoders pass round-trip tests; zero overlap between train/val/test game IDs; sample 5,000 games processed without errors.
- **Risks & Mitigation:** High disk usage from uncompressed PGNs. *Mitigation:* Stream directly from `.pgn.zst` without writing raw PGN to disk.
- **Definition of Done (DoD):** Dataset pipeline validated on sample data with unit test coverage.

---

### Phase 3 — Supervised Training
- **Objective:** Implement the PyTorch ResNet-6 dual-head neural network and train the baseline model on the 1500–1700 Elo dataset.
- **Scope:** `ai/models/resnet.py`, training loop with mixed precision (`torch.cuda.amp`), AdamW optimizer, Cosine Annealing scheduler, checkpoint management, validation metrics.
- **Tasks:**
  - Implement `ai/models/resnet.py:ResNetChessNet` (Initial Conv, 6 ResBlocks, Policy Head, Value Head).
  - Implement `ai/inference/masking.py:legal_move_masking` (Mask invalid logits to $-\infty$).
  - Implement `ai/training/trainer.py` (Multi-task loss: Cross-Entropy + MSE + L2 regularization).
  - Implement validation evaluation script (`ai/training/evaluate.py`: Top-1, Top-3, Top-5 move accuracy).
  - Execute supervised training run (15 epochs).
- **Dependencies:** Phase 2 completion.
- **Deliverables:** Model code, training scripts, best model checkpoint `models/checkpoints/resnet_sl_1600_best.pt`, training metrics log.
- **Acceptance Criteria:** Model Top-1 validation accuracy $\ge 38\%$; Top-3 accuracy $\ge 65\%$; Value MSE $\le 0.18$.
- **Risks & Mitigation:** GPU VRAM exhaustion. *Mitigation:* Mixed precision FP16 and configurable batch sizes (512 / 1024).
- **Definition of Done (DoD):** Checkpoint saved with documented metrics meeting targets.

---

### Phase 4 — Positional Fine-Tuning
- **Objective:** Fine-tune the supervised model on curated strategic and positional positions to refine piece harmony, pawn structure preservation, and endgame transition.
- **Scope:** Filter positional subset (~1M positions from moves 15–35 with equal material and quiet pawn moves), fine-tune with frozen low-level layers, evaluate positional markers.
- **Tasks:**
  - Extract positional training subset via `ai/dataset/positional_filter.py`.
  - Implement fine-tuning loop in `ai/training/fine_tune.py` (lower learning rate $10^{-4}$, freeze ResBlocks 1–2).
  - Implement positional style auditor in `ai/evaluation/positional_metrics.py`.
  - Produce candidate checkpoint `models/checkpoints/resnet_pft_1600_final.pt`.
- **Dependencies:** Phase 3 completion.
- **Deliverables:** Fine-tuned checkpoint, positional comparison report vs baseline SL model.
- **Acceptance Criteria:** Positional metrics improve ($\ge 70\%$ pawn structure integrity) with $< 1\%$ drop in overall move accuracy.
- **Risks & Mitigation:** Overfitting on narrow positional subset. *Mitigation:* Auxiliary loss retaining general value prediction; early stopping.
- **Definition of Done (DoD):** Positional checkpoint verified and benchmarked.

---

### Phase 5 — Offline Chess Arena & Elo Estimation
- **Objective:** Rigorously measure the empirical Elo rating of the neural network model in an automated offline tournament arena.
- **Scope:** Build match runner connecting model against Stockfish 19 at Skill Levels 6, 8, and 10; execute 200+ games per tier; compute BayesElo rating.
- **Tasks:**
  - Implement `ai/evaluation/arena.py` (Head-to-head match runner over UCI/direct API).
  - Implement `ai/inference/neural_adapter.py:NeuralChessEngineAdapter` implementing `IChessEngine`.
  - Configure opening suite (balanced 8-ply book).
  - Run tournament matches and output tournament PGN.
  - Calculate statistical rating via BayesElo.
- **Dependencies:** Phase 4 completion.
- **Deliverables:** Tournament PGN, BayesElo rating report with confidence intervals.
- **Acceptance Criteria:** Measured Elo falls within target window: $1550 \le \text{Elo} \le 1650$ ($95\%$ CI).
- **Risks & Mitigation:** Model plays too strongly (e.g. 1850) or too weakly (<1450). *Mitigation:* Adjust temperature parameter $T \in [0.6, 1.0]$ to tune effective strength.
- **Definition of Done (DoD):** Elo certified through empirical arena tournament.

---

### Phase 6 — Computer Vision Integration
- **Objective:** Enhance the perception system to provide rock-solid board recognition, confidence scoring, and seamless visual verification.
- **Scope:** Enhance `TemplateRecognizer` with confidence metrics; implement 13-class CNN square classifier as automatic fallback; integrate post-action visual verification into capture pipeline.
- **Tasks:**
  - Enhance `core/capture.py:TemplateRecognizer` to report per-square confidence and ambiguity margins.
  - Implement `ai/vision/square_cnn.py` (Lightweight 13-class classifier) for low-confidence fallback.
  - Implement post-action verification hook in `core/worker.py:BoardTrackingWorker`.
  - Benchmark CV accuracy and latency across multiple desktop board scales.
- **Dependencies:** Phase 1 completion (Can run in parallel with Phases 3–5).
- **Deliverables:** Enhanced vision pipeline, CNN fallback module, vision test suite.
- **Acceptance Criteria:** 64-square recognition accuracy $\ge 99.8\%$; latency P95 $\le 250\text{ ms}$; zero false moves detected during animations.
- **Risks & Mitigation:** High CPU usage from running CNN on all 64 squares every frame. *Mitigation:* Only run CNN when template confidence falls below $0.65$.
- **Definition of Done (DoD):** Vision enhancements tested on varied board scales with passing tests.

---

### Phase 7 — Human Behavior & Mouse Control
- **Objective:** Simulate human motor and cognitive behavior via dynamic thinking delays, natural Bezier mouse trajectories, native Windows dispatch, and safety watchdogs.
- **Scope:** `behavior/thinking_time.py`, `behavior/mouse_controller.py`, `behavior/watchdog.py`, emergency stop listener (`ESC` key).
- **Tasks:**
  - Implement `behavior/thinking_time.py` (Log-Normal distribution based on position complexity).
  - Implement `behavior/mouse_controller.py` (Cubic Bezier path generator, Fitts's law velocity curve, micro-jitter, overshoot).
  - Implement Windows `SendInput` dispatcher with dry-run toggle for testing.
  - Implement `behavior/watchdog.py` (Emergency stop on `ESC`, cursor flick detection, bbox clamping).
  - Unit tests for trajectory math and coordinate bounds in `tests/test_mouse_bezier.py`.
- **Dependencies:** Phase 5 and Phase 6 completion.
- **Deliverables:** Behavioral simulation package, mouse controller, safety watchdogs, test suite.
- **Acceptance Criteria:** Trajectories are smooth, non-linear, and bounded within board bbox; emergency stop halts movement within $\le 50\text{ ms}$; dry-run tests pass.
- **Risks & Mitigation:** Errant mouse clicks outside the chessboard. *Mitigation:* Strict clamping of coordinates to `capture.bbox`; fail-safe corner flick abort.
- **Definition of Done (DoD):** Controller fully verified in dry-run mode and offline practice environment.

---

### Phase 8 — Reinforcement Learning / Self-Play (Optional)
- **Objective:** (Optional extension) Fine-tune specific tactical blindspots or endgame conversions via constrained self-play while strictly preventing Elo inflation beyond 1600.
- **Scope:** Self-play loop with KL-divergence penalty anchored to the Phase 4 human model; evaluate strength drift.
- **Tasks:**
  - Implement self-play generator with policy target smoothing.
  - Implement KL-penalty loss against Stage 2 policy priors.
  - Run controlled fine-tuning.
  - Re-evaluate in arena to ensure Elo remains within $[1550, 1650]$.
- **Dependencies:** Phase 5 and Phase 7 completion.
- **Deliverables:** Self-play module, calibrated checkpoint (if beneficial).
- **Acceptance Criteria:** Model patches specific tactical blindspots without exceeding 1650 Elo.
- **Risks & Mitigation:** AlphaZero-style superhuman drift. *Mitigation:* Hard KL-divergence anchor to human 1600 dataset.
- **Definition of Done (DoD):** Evaluated and committed if performance criteria met, or skipped if Phase 4 model suffices.

---

### Phase 9 — Desktop GUI Integration
- **Objective:** Integrate the AI Agent seamlessly into the existing StockEye desktop application, providing a clean toggle between **Analysis Mode** and **Offline AI Mode**.
- **Scope:** Update `ui/control_panel.py`, extend `main.py:AppCoordinator`, implement AI Agent settings (Thinking Time multiplier, Playing Style, Model selector, Emergency Stop button), AI debug telemetry on overlay.
- **Tasks:**
  - Update `ui/control_panel.py` with Mode Selector (`"Analysis"` vs `"Offline AI"`).
  - Add Agent Telemetry Widget (Predicted Thinking Time, Current Value evaluation, Selected Move).
  - Update `main.py:AppCoordinator` to dispatch actions to `behavior/` when in Offline AI Mode.
  - Update `core/config.py` schema (Version 3) with backward-compatible defaults.
  - Add Global Hotkey `Key 8` / `ESC` for Agent Emergency Stop in `core/hotkey.py`.
- **Dependencies:** Phase 7 completion.
- **Deliverables:** Updated GUI, updated coordinator, end-to-end integration tests.
- **Acceptance Criteria:** Switching modes works instantly without restarting; Analysis Mode remains 100% identical to baseline; Offline AI Mode executes full perception-cognition-action loop smoothly.
- **Risks & Mitigation:** UI freezes during thinking delay or mouse dispatch. *Mitigation:* Behavioral delay and mouse execution run strictly in dedicated background worker threads.
- **Definition of Done (DoD):** Full desktop application operates stably in both modes.

---

### Phase 10 — Final Evaluation & Release
- **Objective:** Execute exhaustive regression tests, verify Elo certification, benchmark end-to-end reliability, finalize user documentation, and prepare release candidate.
- **Scope:** Full test suite execution, 100-game continuous offline match audit, zero lingering process verification, documentation polishing, release tagging.
- **Tasks:**
  - Run full Pytest regression suite across all components.
  - Execute 100-game continuous end-to-end match session in offline bot environment.
  - Profile system resource usage (CPU $< 15\%$, RAM $< 1.5\text{ GB}$, VRAM $< 1.0\text{ GB}$).
  - Verify zero orphan processes upon exit (`core/process_guard.py`).
  - Finalize `README.md` and user manual.
  - Tag release candidate `v2.0.0-rc1` on `feature/chess-ai-agent`.
- **Dependencies:** All prior phases.
- **Deliverables:** Certified model checkpoints, full test report, finalized release candidate.
- **Acceptance Criteria:** Zero regressions; Elo verified at $1600 \pm 50$; mouse action reliability $\ge 99.5\%$; 100% documentation coverage.
- **Definition of Done (DoD):** Ready for user demonstration and merge review.

---

## 3. Risk Management Matrix

| Risk ID | Risk Description | Severity | Probability | Mitigation Strategy |
|---|---|---|---|---|
| **RSK-01** | **Elo Drift:** Neural network plays significantly above or below the 1600 target. | High | Medium | Calibrate softmax temperature $T \in [0.6, 1.0]$; truncate blunder floor; validate against Stockfish Skill Levels 6–10 in Phase 5 before GUI integration. |
| **RSK-02** | **Tactical Blindspots:** Pure supervised learning might occasionally miss 1-ply queen hangs. | High | Medium | Implement blunder floor truncation ($p_i \ge 0.02$) and 1-ply tactical sanity check before move execution. |
| **RSK-03** | **Mouse Control Glitches:** Simulated clicks fail to register in browser canvas or click incorrect squares. | Critical | Low | Derive coordinates directly from verified `capture.square_center`; implement post-action visual verification and retry mechanism. |
| **RSK-04** | **Data Leakage in Training:** Memorization of specific game outcomes inflating test scores. | High | Low | Enforce strict partitioning by Game ID (80% / 10% / 10%) before position extraction. |
| **RSK-05** | **UI Responsiveness:** Model inference or thinking delays blocking PyQt GUI thread. | Medium | Low | All AI inference and motor execution isolated in dedicated worker threads communicating strictly via PyQt signals. |
| **RSK-06** | **Process Leaks:** Subprocesses or background threads remaining active after window close. | Medium | Very Low | Enforce Windows Job Object attachment via `core/process_guard.py:init_process_guard()`. |
