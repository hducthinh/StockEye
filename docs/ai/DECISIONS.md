# StockEye Chess AI Agent — Architecture Decision Records (ADRs)

> **File:** `docs/ai/DECISIONS.md`  
> **Status:** Active Standard (Updated — Phase E Refinements)  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [MODEL_DESIGN.md](MODEL_DESIGN.md) | [COMPUTER_VISION.md](COMPUTER_VISION.md) | [DATASET.md](DATASET.md) | [01_STOCKFISH_1MS_ENGINE.md](../optimization/01_STOCKFISH_1MS_ENGINE.md) | [05_AI_ARCHITECTURE_REFINEMENTS.md](../optimization/05_AI_ARCHITECTURE_REFINEMENTS.md) | [PLAN.md](../../PLAN.md)

---

## 1. Overview of Architecture Decision Records

This document records the foundational architectural decisions, technical justifications, alternatives analyzed, and open decisions requiring user confirmation for the StockEye Chess AI Agent.

---

## 2. Settled Architecture Decisions

### ADR-001: Common Chess Engine Interface (`IChessEngine`)
- **Status:** **Accepted**
- **Context:** Currently, [`core/engine_logic.py:ChessEngine`](file:///d:/PERSONAL/STOCKEYE/core/engine_logic.py#L14) couples directly to Stockfish 19 UCI execution. To introduce a Neural Network agent while preserving existing Stockfish analysis, the engine backend must be decoupled.
- **Decision:** Introduce an abstract base class `IChessEngine` in `engine/interface.py`. `StockfishEngineAdapter`, `ONNXChessEngineAdapter` (primary desktop CPU runtime — see ADR-009), and `NeuralChessEngineAdapter` (PyTorch training/evaluation runtime) all implement this interface. The coordinator consumes `IChessEngine` polymorphically.
- **Alternatives Considered:**
  1. *Writing a UCI wrapper for the Neural Network:* Overly complex, high interprocess pipe overhead for Python-to-Python communication.
  2. *Hardcoding dual logic in `main.py`:* Violates open-closed principle; messy conditionals.
- **Consequences:** Clean separation of concerns; allows unit testing with mock engines.

---

### ADR-002: Neural Network Framework & Architecture Selection
- **Status:** **Accepted** *(Refined by ADR-009)*
- **Context:** The model must learn human-like 1600 Elo positional play, execute inference within $< 20\text{ ms}$, and run smoothly on consumer hardware.
- **Decision:** Train a **PyTorch ResNet-6 dual-head CNN** (6 residual blocks, 128 channels, 32-channel policy head + 4-channel value head without `Dropout`, ~1.8M parameters) and export to **ONNX** (`onnxruntime`) for lightweight desktop CPU deployment (`~3–6 ms`).
- **Alternatives Considered:**
  1. *Transformer / Vision Transformer (ViT):* Large parameter footprint, prone to overfitting on limited datasets, high CPU inference latency.
  2. *Multi-Layer Perceptron (MLP):* Lacks spatial translation invariance; fails to capture diagonal bishop/queen rays effectively.
  3. *Full AlphaZero (20–40 ResBlocks, 256 channels):* Massive over-engineering for 1600 Elo; requires datacenter GPUs to train.
- **Consequences:** Low memory footprint (~10 MB checkpoint), ultra-fast inference, easy PyTorch-to-TorchScript/ONNX export.

---

### ADR-003: Move Encoding Space (1,968 Dense Mapping)
- **Status:** **Accepted**
- **Context:** How to encode chess move predictions as neural network output logits.
- **Decision:** Adopt a compact **1,968-dimensional discrete action space** covering all geometrically possible regular moves ($1,792$) and promotion variations ($176$).
- **Alternatives Considered:**
  1. *AlphaZero 73-plane encoding ($8 \times 8 \times 73 = 4,672$):* Overly sparse, higher VRAM consumption, more complex decoding.
  2. *Raw from/to square regression:* Unviable for categorical multimodal move predictions.
- **Consequences:** Enables dense, fast softmax over legal moves via precomputed lookup tables.

---

### ADR-004: Training Data Source (Lichess Rapid 1500–1700)
- **Status:** **Accepted**
- **Context:** What dataset best yields a 1600 Elo strategic playing style?
- **Decision:** Ingest human games from the **Lichess Open Database** filtered strictly to the **1500–1700 Rapid** rating band, partitioned strictly by Game ID (80% Train, 10% Val, 10% Test).
- **Alternatives Considered:**
  1. *Grandmaster PGNs (2600+ Elo):* Model would play moves far too advanced for a 1600 player.
  2. *Stockfish Self-play:* Produces cold, purely tactical play devoid of human positional intuition.
- **Consequences:** Authentic simulation of human club-player strengths and weaknesses.

---

### ADR-005: Computer Vision Evolution Strategy
- **Status:** **Accepted** *(Accelerated by ADR-010)*
- **Context:** Balance recognition speed against visual robustness.
- **Decision:** **Preserve and optimize existing Template Matching** (`BoardCapture` + `TemplateRecognizer`) for Phases 0–5 (`~0.4 ms` idle diff, `~8–15 ms` full resync — see ADR-010). Introduce a lightweight 13-Class Square Classifier CNN in Phase 6 as a fallback when template confidence falls below $0.65$.
- **Alternatives Considered:**
  1. *Full YOLOv8 board detector:* High latency ($> 40\text{ ms}$), heavy GPU requirement, unnecessary for clean desktop web boards.
  2. *Replacing template matching immediately:* Would violate the principle of avoiding unnecessary rewrites.
- **Consequences:** Zero disruption to existing functionality while leaving an upgrade path.

---

### ADR-006: Humanized Mouse Kinematics via Cubic Bezier & Windows `SendInput`
- **Status:** **Accepted**
- **Context:** Automated moves in offline bot testing environments must look convincingly human.
- **Decision:** Generate non-linear paths via **Cubic Bezier curves with randomized orthogonal control points**, velocity profiles modulated by **Fitts's Law**, micro-jitters, and native dispatch via Windows `SendInput`.
- **Alternatives Considered:**
  1. *Direct coordinate clicks (teleportation):* Instant bot signature.
  2. *Straight line linear interpolation:* Robotic, easily flagged by basic kinematic filters.
- **Consequences:** Biological cursor trajectories with minimal CPU overhead.

---

### ADR-007: Log-Normal Thinking Time Parameterized by Complexity
- **Status:** **Accepted**
- **Context:** Realistic move pacing for a 1600 human player.
- **Decision:** Model thinking time using a **Log-Normal distribution** modulated by real-time position complexity (number of legal moves, tactical tension, material recapture status). Fast recaptures: $0.6\text{s} - 1.4\text{s}$; critical middlegames: $3.5\text{s} - 8.5\text{s}$.
- **Alternatives Considered:**
  1. *Fixed delay (e.g. exactly 2.0s):* Completely synthetic and unnatural.
  2. *Pure uniform random delay:* Fails to reflect position-dependent cognition.
- **Consequences:** Natural pacing indistinguishable from human timing.

---

### ADR-008: Elo Estimation via BayesElo Tournament Arena
- **Status:** **Accepted**
- **Context:** Verifying that the trained model actually plays at ~1600 Elo.
- **Decision:** Measure Elo experimentally through an automated offline tournament arena against calibrated baselines: Stockfish Skill Level 6 (~1500), Level 8 (~1650), and Level 10 (~1800), computed via **BayesElo**.
- **Alternatives Considered:**
  1. *Assuming Elo equals training data rating:* Scientifically invalid.
  2. *Testing against random players online:* Violates offline testing guidelines.
- **Consequences:** Objective, scientifically grounded Elo measurement.

---

### ADR-009: ONNX Runtime for Desktop Inference & Spatial Castling / Canonical Move Flipping
- **Status:** **Accepted**
- **Context:**
  1. Importing `torch` directly inside the PyQt5 desktop application adds `2–4 s` cold-start latency, `~350–500 MB` static RAM overhead, **`800 MB – 2 GB` PyInstaller `.exe` bloat** (`build_exe.bat`), and Python/ATen dispatch overhead on `batch=1` CPU inference.
  2. In the original `18×8×8` board encoding and `1,968`-move policy head:
     - Encoding castling rights as scalar plane values `{0.0, 0.5, 1.0}` made "Kingside-only (`0.5`)" mathematically indistinguishable from "Queenside-only (`0.5`)".
     - Side-to-move vertical board flipping (`board.turn == chess.BLACK`) requires strict rank-mirroring across all UCI move indices (`"e7e5" <-> "e2e4"`, `"e2e1q" <-> "e7e8q"`), while Plane 12 shifts role from turn-direction to original-color tempo indication.
     - Compressing the Value Head to a single `1×8×8` channel (`64` features) with `Dropout(p=0.2)` bottlenecked quadrant spatial features and introduced stochastic variance into MSE win-probability regression.
- **Decision:**
  1. **Primary Desktop Inference via ONNX Runtime (`onnxruntime`):** Train models in PyTorch (Phases 3–4), export production checkpoints to **ONNX (`opset=17`, with `BatchNorm2d` folded into `Conv2d`)**, and execute desktop inference via `ONNXChessEngineAdapter` (`onnxruntime.InferenceSession`, `IntraOpNumThreads=2`, `GraphOptimizationLevel.ORT_ENABLE_ALL`), keeping `NeuralChessEngineAdapter` (PyTorch) strictly for ML training and internal GPU evaluation scripts.
  2. **Spatial Castling Half-Planes (`18×8×8` Preserved):** On Plane 13 (side-to-move castling) and Plane 14 (opponent castling), fill files `a–d` (`0..3`) with `1.0` when Queenside (`O-O-O`) right holds and files `e–h` (`4..7`) with `1.0` when Kingside (`O-O`) right holds (`0.0` otherwise), documenting Plane 12 in `board_encoder.py` as an original-color opening-tempo indicator.
  3. **Mandatory UCI Move Rank-Mirroring (`canonicalize_uci`):** Enforce self-inverse rank mirroring (`mirror_square_name`: `rank -> 9 - rank`) whenever `board.turn == chess.BLACK` across training targets, legal move masks (`Section 5.1`), and decoded policy outputs in `ai/encoders/move_lut.py`.
  4. **Widened Deterministic Value Head:** Upgrade Value Head reduction from `Conv2d(128, 1, 1)` (`64` dims) to `Conv2d(128, 4, 1)` (`Flatten -> 256` -> `Linear(256, 128)` + `ReLU` -> `Linear(128, 1)` + `Tanh`) and remove `Dropout(p=0.2)`.
- **Rationale:**
  - `onnxruntime` achieves **`~3–6 ms` single-board CPU inference** (3–5× faster than PyTorch CPU `batch=1`), `< 50 ms` initialization, and a `~40 MB` binary footprint (whereas TorchScript still pulls in `> 500 MB` `libtorch` binaries).
  - Spatial half-planes disambiguate all 4 castling states (`None`, `O-O`, `O-O-O`, `Both`) without adding extra channels beyond `18×8×8` and align spatially with King/Rook coordinates under `3×3` convolutions.
  - Widening the Value Head to 4 channels costs `< 0.03 ms` while preserving pawn-structure and king-safety signals across all four board quadrants and stabilizing scalar MSE calibration.
- **Tradeoffs:**
  - Introduces an explicit PyTorch-to-ONNX export and numerical parity verification step (`np.testing.assert_allclose`) in the release workflow, and requires dedicated round-trip unit tests verifying `canonicalize_uci` symmetry for Black moves and promotions.

---

### ADR-010: Sub-5ms Vision-Tracker Pipeline & 1ms Default Stockfish UCI Configuration
- **Status:** **Accepted**
- **Context:**
  - Live profiling of the baseline pipeline identified multiple latency bottlenecks and a Windows threading hazard:
    1. `BoardCapture.changed_squares` took `~19.9 ms/frame` even on an idle board (exceeding the `16.67 ms` 60 FPS frame budget due to 128 per-frame `cv2.Canny` calls).
    2. Full 64-square `TemplateRecognizer` resyncs consumed `216–613 ms` across 36 uncached templates, while `LegalMoveResolver` cloned `chess.Board` ~40 times per move (`~1.05 ms`).
    3. Cross-thread `mss.grab()` calls during post-action verification (`BehaviorSimulator` calling `BoardCapture` while `CaptureWorker` owns `mss` on another thread) risked Windows `threading.local()` GDI Device Context exceptions or handle leaks.
    4. Stockfish thinking time was clamped to `>= 10 ms` (`>= 5 ms` UCI floor) with a `16 MB` un-scoped Hash table and `INFO_ALL` string parsing overhead.
- **Decision:**
  1. **Single-Thread `mss` Ownership & Lock-Free Verification:** Restrict `mss.grab()` exclusively to `CaptureWorker` (with `threading.Event` 0%-CPU pause, Adaptive `60 FPS` active / `20 FPS` idle cadence, and `RLock` + `GeometrySnapshot` on `BoardCapture`). `BehaviorSimulator` wakes `CaptureWorker` to `60 FPS` after `MouseUp` (`t_click_ns`) and verifies moves lock-free via `BoardTrackingWorker` `BoardSnapshot` (`revision + 1` & `last_move_uci`) or `CaptureWorker.latest_packet` (`captured_at_ns > t_click_ns`).
  2. **Sub-Millisecond Diff & Parity-Filtered Precompiled Templates:** Add 2-stage vectorized `cv2.absdiff` whole-board early-exit + `ReferenceFrameCache` (`~0.4 ms` idle, `~1.2 ms` active move), and precompile deduplicated `CompiledTemplate` records (`36 -> 24` templates) filtered by orientation-invariant square parity `(row + col) % 2` (`~8–15 ms` full 64-square resync).
  3. **`O(1)` Bitmask Move Resolution & Zero-Redundant FEN State:** Replace board-cloning move resolution with 64-bit `chess.BB_SQUARES` bitmasks (`move_changed_bb`, `~0.02 ms`), prune starting-board/history reconciliation via in-place `push`/`pop` + Zobrist `_transposition_key()` + 8-bitboard tuple signatures, and emit immutable `BoardSnapshot` (`revision`, `game_id`, `fen`, `turn`, `last_move_uci`, `board_copy`).
  4. **`1 ms` Default Stockfish UCI Configuration:** Set default `engine_time_ms = 1` (`Limit(time=0.001)`, configurable `[1, 500] ms`), configure `Hash = 64 MB`, pass `game=game_id` to keep the Transposition Table warm across sequential moves while clearing on new games/puzzles, and filter UCI output to `INFO_SCORE | INFO_PV` (`~1.7 ms` round-trip).
- **Rationale:**
  - Stockfish 19's built-in NNUE combined with a warm `64 MB` Transposition Table (`+2` to `+4` bonus plies from prior move trees) reaches Depth 5–8 within a `1 ms` search budget (`~1.7 ms` total IPC wall time), providing near-instantaneous MultiPV overlay updates while keeping `1–500 ms` user-configurable for deeper tactical analysis.
  - Vectorized NumPy/OpenCV pruning and 64-bit bitmasks deliver a `20–50×` perception/tracking speedup with zero GPU dependencies and zero cross-thread Windows GDI hazards.
- **Tradeoffs:**
  - Cold `1 ms` searches on brand-new positions (`game_id` increment) have shallower tactical horizon (Depth 5–8) than `20–50 ms` searches, balanced by warm-hash tree reuse on subsequent plies and the `[1, 500] ms` UI control range. Template deduplication (`mean BGR diff < 2.0`) optimizes uniform-color 2D themes while automatically retaining distinct templates whenever board lighting gradients `>= 2.0` exist.

---

## 3. Open Decisions Requiring User Confirmation

The following technical questions require explicit alignment before or during Phase 1:

| ID | Topic | Options | Preliminary Recommendation | Impact |
|---|---|---|---|---|
| **OPEN-01** | **Target Rating System Reference** | A) Chess.com Rapid 1600<br>B) Lichess Rapid 1600<br>C) FIDE Classical 1600 | **(Recommended) Option B: Lichess Rapid 1600.** (Lichess data is freely available with monthly open dumps. Note: Lichess 1600 corresponds approximately to Chess.com ~1450–1500 Rapid). | Determines exact Elo anchor for training filters. |
| **OPEN-02** | **Promotion Resolution Default in Auto-Play** | A) Always promote to Queen (99% optimal)<br>B) Visual modal detection + click | **(Recommended) Option A with Option B fallback.** Auto-promoting to Queen covers 99.5% of cases; modal fallback handles rare underpromotions. | Simplifies mouse automation logic. |
| **OPEN-03** | **Hardware Acceleration for Training** | A) Train locally on developer's NVIDIA GPU<br>B) Train on Google Colab / Kaggle GPU<br>C) CPU-only training (not recommended) | **(Recommended) Option A if local GPU has $\ge 6\text{ GB}$ VRAM; else Option B.** | Dictates training script packaging and dataset transfer. |
| **OPEN-04** | **Interaction Mode Default in Offline AI Mode** | A) Click source square then click target square<br>B) Drag-and-drop from source to target | **(Recommended) Option A: Click-to-Move.** Significantly more reliable across browser canvas zoom levels and less sensitive to packet drops. | Dictates primary mouse controller implementation. |
