# StockEye Chess AI Agent — Master Tasks Checklist

> **File:** `TASKS.md`  
> **Status:** Active Tracking  
> **Active Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [PLAN.md](PLAN.md) | [PROGRESS.md](PROGRESS.md) | [AGENT.md](AGENT.md) | [docs/ai/ARCHITECTURE.md](docs/ai/ARCHITECTURE.md)

---

## Task Priority Legend
- **P0:** Critical Path (Blocks subsequent phases or architecture integrity).
- **P1:** Core Feature (Required for system completeness and functionality).
- **P2:** Enhancement / Non-blocking (Optimization, ergonomics, documentation polish).

---

## Phase 0 — Repository Audit & Technical Baseline

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P0-01` | P0 | Audit existing codebase (`core/`, `ui/`, `main.py`, config, tests) and verify reusability. | None | Complete component inventory documented with exact file paths and function citations. | [x] DONE |
| `TASK-P0-02` | P0 | Verify baseline test suite health (`python -m pytest -q`). | None | 29/29 tests pass with zero regressions. | [x] DONE |
| `TASK-P0-03` | P0 | Author `AGENT.md` defining development rules, coding standards, and safety principles. | None | Principles, git rules, testing rules, and resource constraints codified. | [x] DONE |
| `TASK-P0-04` | P0 | Author `docs/ai/ARCHITECTURE.md` specifying pipeline, subsystems, and data flows. | `TASK-P0-01` | Complete target architecture with Mermaid diagrams and subsystem definitions. | [x] DONE |
| `TASK-P0-05` | P0 | Author `docs/ai/MODEL_DESIGN.md` specifying ResNet dual-head, input/output tensors, and masking. | `TASK-P0-04` | ResNet-6 architecture, 18-channel input, 1968-move output, and loss formulation specified. | [x] DONE |
| `TASK-P0-06` | P0 | Author `docs/ai/DATASET.md` specifying Lichess ingestion, filters, sharding, and leak prevention. | `TASK-P0-05` | 1500–1700 Rapid filter, HDF5 schema, and Game ID partitioning defined. | [x] DONE |
| `TASK-P0-07` | P0 | Author `docs/ai/TRAINING.md` specifying multi-stage training, hyperparameters, and metrics. | `TASK-P0-05` | Hyperparameters, training loop, hardware requirements, and checkpoints defined. | [x] DONE |
| `TASK-P0-08` | P0 | Author `docs/ai/COMPUTER_VISION.md` specifying CV audit, template matching, and CNN fallback. | `TASK-P0-01` | Existing CV evaluated; 13-class CNN fallback and post-action verification specified. | [x] DONE |
| `TASK-P0-09` | P0 | Author `docs/ai/HUMAN_BEHAVIOR.md` specifying thinking time, Bezier curves, and safety. | `TASK-P0-04` | Log-Normal thinking model, Cubic Bezier kinematics, and `ESC` emergency stop specified. | [x] DONE |
| `TASK-P0-10` | P0 | Author `docs/ai/EVALUATION.md` specifying BayesElo arena, baselines, and quality metrics. | `TASK-P0-05` | Match protocol against Stockfish Skill Levels 6–10 and positional benchmarks defined. | [x] DONE |
| `TASK-P0-11` | P0 | Author `docs/ai/TESTING.md` specifying test hierarchy, synthetic mocks, and CI plans. | `TASK-P0-02` | Unit, integration, and end-to-end testing matrix detailed. | [x] DONE |
| `TASK-P0-12` | P0 | Author `docs/ai/DECISIONS.md` recording ADRs (001–008) and open questions. | `TASK-P0-04` | ADRs documented with tradeoffs; open questions listed for user alignment. | [x] DONE |
| `TASK-P0-13` | P0 | Author `PLAN.md`, `TASKS.md`, `PROGRESS.md`, and update `README.md`. | All P0 tasks | Master roadmap, checklist, status tracker, and updated user overview consistent. | [x] DONE |

---

## Phase 1 — Architecture Refactoring

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P1-01` | P0 | Define `engine/interface.py:IChessEngine` and `EngineResult` dataclass. | Phase 0 | Abstract base class established with `evaluate()` and `close()` signatures. | [ ] PENDING |
| `TASK-P1-02` | P0 | Refactor `core/engine_logic.py:ChessEngine` into `engine/stockfish_adapter.py`. | `TASK-P1-01` | Stockfish adapter implements `IChessEngine` without changing UCI communication. | [ ] PENDING |
| `TASK-P1-03` | P0 | Update `core/worker.py:EngineWorker` to accept generic `IChessEngine` factory. | `TASK-P1-02` | Worker delegates analysis to any `IChessEngine` backend cleanly. | [ ] PENDING |
| `TASK-P1-04` | P1 | Normalize board state representations and evaluation structures. | `TASK-P1-01` | Evaluation scores and policy distributions standardized across backends. | [ ] PENDING |
| `TASK-P1-05` | P0 | Implement `tests/test_engine_interface.py` and verify all baseline tests pass. | `TASK-P1-03` | All 29 original tests + new interface tests pass with 100% success rate. | [ ] PENDING |

---

## Phase 2 — Dataset Pipeline

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P2-01` | P0 | Implement `ai/encoders/board_encoder.py` (8×8×18 tensor encoding). | `TASK-P1-04` | Encodes all piece planes, turn, castling, en passant; tests pass. | [ ] PENDING |
| `TASK-P2-02` | P0 | Implement `ai/encoders/move_lut.py` (Bijective 1,968 UCI move mapping). | None | Bijective lookup table mapping all UCI moves and promotions in $[0, 1967]$. | [ ] PENDING |
| `TASK-P2-03` | P1 | Implement `ai/dataset/pgn_filter.py` (Lichess streaming parser & filter). | `TASK-P2-01` | Filters Rapid, 1500–1700 Elo, plies $\ge 24$ directly from `.pgn.zst`. | [ ] PENDING |
| `TASK-P2-04` | P1 | Implement `ai/dataset/sharder.py` (HDF5 shard generation & 80/10/10 split). | `TASK-P2-03` | Generates train/val/test HDF5 shards partitioned strictly by Game ID. | [ ] PENDING |
| `TASK-P2-05` | P0 | Implement `tests/test_encoders.py` and `tests/test_dataset_pipeline.py`. | `TASK-P2-04` | Validates round-trip encoding and confirms zero leakage between splits. | [ ] PENDING |

---

## Phase 3 — Supervised Training

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P3-01` | P0 | Implement `ai/models/resnet.py` (ResNet-6 Dual-Head architecture). | `TASK-P2-01` | Model instantiates on CPU/CUDA; correct output shapes for policy and value. | [ ] PENDING |
| `TASK-P3-02` | P0 | Implement `ai/inference/masking.py` (Legal move logit masking). | `TASK-P2-02` | Non-legal moves masked to $-\infty$; softmax sum over legal moves equals $1.0$. | [ ] PENDING |
| `TASK-P3-03` | P1 | Implement `ai/training/trainer.py` (Multi-task training loop with mixed precision). | `TASK-P3-01` | Supports AdamW, Cosine Annealing, mixed precision FP16, and checkpoints. | [ ] PENDING |
| `TASK-P3-04` | P1 | Implement `ai/training/evaluate.py` (Top-1, Top-3, Top-5 accuracy evaluation). | `TASK-P3-03` | Computes validation metrics against held-out test shards. | [ ] PENDING |
| `TASK-P3-05` | P0 | Execute 15-epoch supervised training run and save best checkpoint. | `TASK-P3-03` | Checkpoint saved; validation Top-1 accuracy $\ge 38\%$, Top-3 $\ge 65\%$. | [ ] PENDING |

---

## Phase 4 — Positional Fine-Tuning

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P4-01` | P1 | Implement `ai/dataset/positional_filter.py` (Strategic middlegame extraction). | `TASK-P2-04` | Extracts ~1M positions focusing on pawn structures and quiet maneuvers. | [ ] PENDING |
| `TASK-P4-02` | P1 | Implement `ai/training/fine_tune.py` with low-level layer freezing. | `TASK-P4-01` | Freezes ResBlocks 1–2; applies auxiliary positional loss ($c_3 = 0.05$). | [ ] PENDING |
| `TASK-P4-03` | P1 | Implement `ai/evaluation/positional_metrics.py` (Positional style auditor). | None | Measures pawn structure retention, center control, and king safety markers. | [ ] PENDING |
| `TASK-P4-04` | P0 | Execute fine-tuning and export `models/checkpoints/resnet_pft_1600_final.pt`. | `TASK-P4-02` | Positional metrics improve ($\ge 70\%$ pawn retention) with no accuracy loss. | [ ] PENDING |

---

## Phase 5 — Offline Chess Arena & Elo Estimation

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P5-01` | P0 | Implement `ai/inference/neural_adapter.py:NeuralChessEngineAdapter`. | `TASK-P3-01` | Wraps PyTorch model under `IChessEngine` with temperature sampling. | [ ] PENDING |
| `TASK-P5-02` | P1 | Implement `ai/evaluation/arena.py` (Automated engine tournament runner). | `TASK-P5-01` | Runs automated matches over 8-ply balanced opening suite; logs PGN. | [ ] PENDING |
| `TASK-P5-03` | P0 | Execute tournament matches vs Stockfish Skill Levels 6, 8, and 10. | `TASK-P5-02` | 200+ games per tier executed with alternating colors. | [ ] PENDING |
| `TASK-P5-04` | P0 | Calculate BayesElo rating and verify $1550 \le \text{Elo} \le 1650$. | `TASK-P5-03` | BayesElo report generated; rating certified within target window. | [ ] PENDING |

---

## Phase 6 — Computer Vision Integration

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P6-01` | P1 | Enhance `core/capture.py:TemplateRecognizer` with confidence scoring. | `TASK-P0-01` | Reports minimum confidence and ambiguous square lists explicitly. | [ ] PENDING |
| `TASK-P6-02` | P2 | Implement `ai/vision/square_cnn.py` (13-Class CNN square classifier). | None | Lightweight classifier providing fallback when template confidence $< 0.65$. | [ ] PENDING |
| `TASK-P6-03` | P1 | Integrate post-action visual verification into `core/worker.py`. | `TASK-P6-01` | Verifies destination square occupied after mouse move; signals retry if not. | [ ] PENDING |
| `TASK-P6-04` | P0 | Implement `tests/test_vision_pipeline.py` and benchmark latency. | `TASK-P6-03` | Recognition accuracy $\ge 99.8\%$; full resync P95 $\le 250\text{ ms}$. | [ ] PENDING |

---

## Phase 7 — Human Behavior & Mouse Control

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P7-01` | P0 | Implement `behavior/thinking_time.py` (Complexity-based Log-Normal model). | `TASK-P5-01` | Fast delay for recaptures ($0.6\text{s}-1.4\text{s}$); extended delay for middlegames. | [ ] PENDING |
| `TASK-P7-02` | P0 | Implement `behavior/mouse_controller.py` (Cubic Bezier & Fitts's Law). | None | Generates biological curves with bell-shaped velocity, jitter, and overshoot. | [ ] PENDING |
| `TASK-P7-03` | P0 | Implement Windows `SendInput` dispatcher with dry-run toggle. | `TASK-P7-02` | Native click-to-move and drag-and-drop dispatching in authorized offline tests. | [ ] PENDING |
| `TASK-P7-04` | P0 | Implement `behavior/watchdog.py` (Emergency Stop on `ESC` & bbox clamping). | `TASK-P7-03` | Pressing `ESC` halts mouse thread within $\le 50\text{ ms}$; coords clamped to bbox. | [ ] PENDING |
| `TASK-P7-05` | P0 | Implement `tests/test_mouse_bezier.py` and `tests/test_mouse_dryrun.py`. | `TASK-P7-04` | Unit tests verify trajectory math, coordinate safety, and emergency stop. | [ ] PENDING |

---

## Phase 8 — Reinforcement Learning / Self-Play (Optional)

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P8-01` | P2 | Implement self-play data generator with policy smoothing. | `TASK-P5-01` | Generates self-play games for specific opening/endgame weaknesses. | [ ] PENDING |
| `TASK-P8-02` | P2 | Implement RL fine-tuning with KL-penalty anchored to Stage 2 model. | `TASK-P8-01` | Prevents strength inflation beyond 1650 Elo while patching blindspots. | [ ] PENDING |
| `TASK-P8-03` | P2 | Re-evaluate in arena to verify Elo stability. | `TASK-P8-02` | Confirms Elo remains within $[1550, 1650]$ without drift. | [ ] PENDING |

---

## Phase 9 — Desktop GUI Integration

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P9-01` | P0 | Update `ui/control_panel.py` with Mode Selector (`Analysis` vs `Offline AI`). | `TASK-P7-03` | UI lets user switch seamlessly between Stockfish Overlay and AI Agent. | [ ] PENDING |
| `TASK-P9-02` | P1 | Add Agent Telemetry Widget to Control Panel (Thinking time, Eval, Move). | `TASK-P9-01` | Displays real-time cognitive metrics during autonomous play. | [ ] PENDING |
| `TASK-P9-03` | P0 | Update `main.py:AppCoordinator` to drive the autonomous agent loop. | `TASK-P9-01` | Coordinates perception -> NN evaluation -> thinking delay -> mouse dispatch. | [ ] PENDING |
| `TASK-P9-04` | P1 | Update `core/config.py` to schema version 3 with AI Agent settings. | `TASK-P9-01` | Automatically migrates old config; stores model path and behavior settings. | [ ] PENDING |
| `TASK-P9-05` | P0 | Add Global Hotkey `Key 8` / `ESC` for Emergency Stop in `core/hotkey.py`. | `TASK-P9-03` | Global hotkey instantly suspends agent motor actions from anywhere in OS. | [ ] PENDING |

---

## Phase 10 — Final Evaluation & Release

| Task ID | Pri | Description | Dependencies | Acceptance Criteria | Status |
|---|---|---|---|---|:---:|
| `TASK-P10-01` | P0 | Run full Pytest regression suite across all components. | All Phases | 100% test pass rate across legacy and new test suites. | [ ] PENDING |
| `TASK-P10-02` | P0 | Execute 100-game continuous offline match audit in bot environment. | `TASK-P10-01` | Zero crashes, zero desync deadlocks, mouse action success $\ge 99.5\%$. | [ ] PENDING |
| `TASK-P10-03` | P1 | Verify process safety and zero orphan subprocesses on app close. | `TASK-P10-02` | Windows Job Object cleans up all subprocesses upon exit. | [ ] PENDING |
| `TASK-P10-04` | P1 | Finalize `README.md`, update setup instructions, and clean docs. | `TASK-P10-02` | Clear user guide for running both Analysis Mode and Offline AI Mode. | [ ] PENDING |
| `TASK-P10-05` | P0 | Tag Release Candidate `v2.0.0-rc1` on `feature/chess-ai-agent`. | `TASK-P10-04` | Clean git status, ready for review. | [ ] PENDING |
