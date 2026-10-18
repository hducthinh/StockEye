# StockEye Chess AI Agent — Architecture Decision Records (ADRs)

> **File:** `docs/ai/DECISIONS.md`  
> **Status:** Active Standard  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [MODEL_DESIGN.md](MODEL_DESIGN.md) | [DATASET.md](DATASET.md) | [PLAN.md](../../PLAN.md)

---

## 1. Overview of Architecture Decision Records

This document records the foundational architectural decisions, technical justifications, alternatives analyzed, and open decisions requiring user confirmation for the StockEye Chess AI Agent.

---

## 2. Settled Architecture Decisions

### ADR-001: Common Chess Engine Interface (`IChessEngine`)
- **Status:** **Accepted**
- **Context:** Currently, [`core/engine_logic.py:ChessEngine`](file:///d:/PERSONAL/STOCKEYE/core/engine_logic.py#L14) couples directly to Stockfish 19 UCI execution. To introduce a Neural Network agent while preserving existing Stockfish analysis, the engine backend must be decoupled.
- **Decision:** Introduce an abstract base class `IChessEngine` in `engine/interface.py`. Both `StockfishEngineAdapter` and `NeuralChessEngineAdapter` implement this interface. The coordinator consumes `IChessEngine` polymorphically.
- **Alternatives Considered:**
  1. *Writing a UCI wrapper for the Neural Network:* Overly complex, high interprocess pipe overhead for Python-to-Python communication.
  2. *Hardcoding dual logic in `main.py`:* Violates open-closed principle; messy conditionals.
- **Consequences:** Clean separation of concerns; allows unit testing with mock engines.

---

### ADR-002: Neural Network Framework & Architecture Selection
- **Status:** **Accepted**
- **Context:** The model must learn human-like 1600 Elo positional play, execute inference within $< 20\text{ ms}$, and run smoothly on consumer hardware.
- **Decision:** Implement a **PyTorch ResNet-6 dual-head CNN** (6 residual blocks, 128 channels, policy head + value head, ~1.8M parameters).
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
- **Status:** **Accepted**
- **Context:** Balance recognition speed against visual robustness.
- **Decision:** **Preserve and optimize existing Template Matching** (`BoardCapture` + `TemplateRecognizer`) for Phases 0–5 ($< 15\text{ ms}$ latency). Introduce a lightweight 13-Class Square Classifier CNN in Phase 6 as a fallback when template confidence falls below $0.65$.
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

## 3. Open Decisions Requiring User Confirmation

The following technical questions require explicit alignment before or during Phase 1:

| ID | Topic | Options | Preliminary Recommendation | Impact |
|---|---|---|---|---|
| **OPEN-01** | **Target Rating System Reference** | A) Chess.com Rapid 1600<br>B) Lichess Rapid 1600<br>C) FIDE Classical 1600 | **(Recommended) Option B: Lichess Rapid 1600.** (Lichess data is freely available with monthly open dumps. Note: Lichess 1600 corresponds approximately to Chess.com ~1450–1500 Rapid). | Determines exact Elo anchor for training filters. |
| **OPEN-02** | **Promotion Resolution Default in Auto-Play** | A) Always promote to Queen (99% optimal)<br>B) Visual modal detection + click | **(Recommended) Option A with Option B fallback.** Auto-promoting to Queen covers 99.5% of cases; modal fallback handles rare underpromotions. | Simplifies mouse automation logic. |
| **OPEN-03** | **Hardware Acceleration for Training** | A) Train locally on developer's NVIDIA GPU<br>B) Train on Google Colab / Kaggle GPU<br>C) CPU-only training (not recommended) | **(Recommended) Option A if local GPU has $\ge 6\text{ GB}$ VRAM; else Option B.** | Dictates training script packaging and dataset transfer. |
| **OPEN-04** | **Interaction Mode Default in Offline AI Mode** | A) Click source square then click target square<br>B) Drag-and-drop from source to target | **(Recommended) Option A: Click-to-Move.** Significantly more reliable across browser canvas zoom levels and less sensitive to packet drops. | Dictates primary mouse controller implementation. |
