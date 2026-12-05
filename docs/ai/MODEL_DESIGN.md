# StockEye Chess AI Agent — Neural Network & Model Design

> **File:** `docs/ai/MODEL_DESIGN.md`  
> **Status:** Approved Baseline (Updated — Phase E Refinements)  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [DATASET.md](DATASET.md) | [TRAINING.md](TRAINING.md) | [EVALUATION.md](EVALUATION.md) | [DECISIONS.md](DECISIONS.md) | [05_AI_ARCHITECTURE_REFINEMENTS.md](../optimization/05_AI_ARCHITECTURE_REFINEMENTS.md)

---

## 1. Design Objectives

1. **Target Elo Simulation:** Accurately simulate a human player rated approximately **1600 Elo** (Lichess/Chess.com Rapid).
2. **Playing Style:** Positional and strategic chess. Rather than maximizing raw tactical depth (like pure Stockfish), the model learns typical human master and club-player positional concepts (piece harmonization, pawn structure preservation, king safety, open file exploitation).
3. **Inference Latency Budget:** $\le 20\text{ ms}$ on a modern consumer GPU (e.g., RTX 3060/4060) and $\le 60\text{ ms}$ on modern CPU — achieved in **$\sim 3\text{--}6\text{ ms}$ on Desktop CPU** via **ONNX Runtime (`onnxruntime`, `IntraOpNumThreads=2`, `ORT_ENABLE_ALL`)**, fitting effortlessly inside the human thinking-time loop without UI stalls.
4. **Standalone Capability:** The Neural Network must select legal, strategic moves autonomously during inference without calling external Stockfish evaluations.

---

## 2. Model Architecture: ResNet-6 Dual-Head

The model utilizes a deep residual convolutional neural network (ResNet) inspired by AlphaZero and LCZero, scaled appropriately to balance strategic representational power with ultra-low inference latency and low VRAM footprint.

```text
                                 [Input Tensor: (B, 18, 8, 8)]
                                               |
                                               v
                                [Initial Conv Block: 3x3, 128]
                                  (Conv2d -> BatchNorm -> ReLU)
                                               |
                                               v
                                   [Residual Block 1 (128)]
                                               |
                                   [Residual Block 2 (128)]
                                               |
                                   [Residual Block 3 (128)]
                                               |
                                   [Residual Block 4 (128)]
                                               |
                                   [Residual Block 5 (128)]
                                               |
                                   [Residual Block 6 (128)]
                                               |
                         +---------------------+---------------------+
                         |                                           |
                         v                                           v
                   [Policy Head]                               [Value Head]
            Conv2d 1x1, 32 channels                     Conv2d 1x1, 4 channels
             BatchNorm2d + ReLU                          BatchNorm2d + ReLU
             Flatten -> (B, 2048)                        Flatten -> (B, 256)
            Linear(2048 -> 1968)                         Linear(256 -> 128) + ReLU
            [Policy Logits: 1968]                        Linear(128 -> 1) + Tanh
                     |                                           |
         + Legal Move Masking                                    v
                     v                                    [Value: [-1, 1]]
           [Softmax Probabilities]
```

### 2.1. Layer Specifications

1. **Initial Convolutional Block:**
   - Input channels: $18$
   - Output channels: $128$
   - Kernel size: $3 \times 3$, stride: $1$, padding: $1$
   - Normalization: `BatchNorm2d(128)`
   - Activation: `ReLU(inplace=True)`

2. **Residual Tower (6 Residual Blocks):**
   - Each residual block consists of:
     - `Conv2d(128, 128, kernel_size=3, padding=1, bias=False)`
     - `BatchNorm2d(128)`
     - `ReLU(inplace=True)`
     - `Conv2d(128, 128, kernel_size=3, padding=1, bias=False)`
     - `BatchNorm2d(128)`
     - Skip Connection: Residual addition `x + identity`
     - `ReLU(inplace=True)`
   - Total channels per block: $128$ (providing 1.8M total parameters, ideal for fast inference and overfitting prevention on 200,000 games).

3. **Policy Head (Move Probabilities):**
   - Dimension reduction: `Conv2d(128, 32, kernel_size=1, bias=False)` + `BatchNorm2d(32)` + `ReLU()`
   - Flatten to feature vector: $32 \times 8 \times 8 = 2,048$ dimensions.
   - Fully Connected Output: `Linear(2048, 1968)`
   - Raw output: Logits over the 1,968 discrete move space.

4. **Value Head (Position Evaluation):**
   - Dimension reduction: `Conv2d(128, 4, kernel_size=1, bias=False)` + `BatchNorm2d(4)` + `ReLU()` (widened from 1 channel to 4 channels at `< 0.03 ms` extra cost, preventing spatial bottlenecking and preserving pawn-structure and king-safety features across all four quadrants).
   - Flatten to feature vector: $4 \times 8 \times 8 = 256$ dimensions (`Flatten -> (B, 256)`).
   - Hidden Layer: `Linear(256, 128)` + `ReLU()` (**no `Dropout`** — `Dropout(p=0.2)` is intentionally omitted from the Value Head to guarantee deterministic scalar regression and accurate MSE win-probability calibration).
   - Output Layer: `Linear(128, 1)` + `Tanh()`
   - Output range: $[-1.0, 1.0]$, representing expected game outcome from the perspective of the side to move ($+1$ = win, $0$ = draw, $-1$ = loss).

---

## 3. Input Representation: 8×8×18 Tensor

The board state is canonically oriented from the **side-to-move's perspective** (`ai/encoders/board_encoder.py`) and encoded into a structured tensor $\mathbf{X} \in \mathbb{R}^{18 \times 8 \times 8}$. The spatial dimensions map directly to chessboard files ($a$ to $h$, index $0$ to $7$) and canonical ranks ($1$ to $8$, index $0$ to $7$, where rank index $0$ is always the active player's back rank).

| Channel Index | Plane Description | Value Range | Rationale |
|---|---|---|---|
| **0 – 5** | Side-to-Move Pieces: `P`, `N`, `B`, `R`, `Q`, `K` | $\{0.0, 1.0\}$ | Binary occupancy for the active player's pieces (canonically rank-flipped if Black). |
| **6 – 11** | Opponent Pieces: `p`, `n`, `b`, `r`, `q`, `k` | $\{0.0, 1.0\}$ | Binary occupancy for the opponent's pieces (canonically rank-flipped if Black). |
| **12** | Original Active Color (Tempo Indicator) | $\{1.0\}$ if White, $\{0.0\}$ if Black | Under side-to-move canonicalization, spatial orientation is already symmetric; Plane 12 breaks symmetry only to inform the network of original color / White's slight first-move opening initiative. |
| **13** | Side-to-Move Spatial Castling Rights | $\{0.0, 1.0\}$ | **Spatial half-planes:** `files 0..3` (`a–d`) = $1.0$ if Queenside (`O-O-O`) right holds; `files 4..7` (`e–h`) = $1.0$ if Kingside (`O-O`) right holds ($0.0$ otherwise). Unambiguously separates all 4 states (`None`, `O-O`, `O-O-O`, `Both`) while aligning spatially with King/Rook coordinates under `3×3` convolutions. |
| **14** | Opponent Spatial Castling Rights | $\{0.0, 1.0\}$ | Symmetrical spatial half-plane encoding for the opponent: `files 0..3` (`a–d`) = $1.0$ for Queenside (`O-O-O`); `files 4..7` (`e–h`) = $1.0$ for Kingside (`O-O`). |
| **15** | En Passant Target Square | $\{0.0, 1.0\}$ | $1.0$ only on the exact canonical file/rank open for en passant capture (rank-mirrored when Black to move). |
| **16** | Fifty-Move Clock | $[0.0, 1.0]$ | Normalized: $\text{halfmove\_clock} / 100.0$. |
| **17** | Game Progression / Ply Count | $[0.0, 1.0]$ | Normalized: $\min(1.0, \text{fullmove\_number} / 80.0)$. |

### 3.1. Perspective Invariance & Mandatory UCI Move Canonicalization
To maximize data efficiency, inputs are canonically oriented from the **side to move's perspective**:
- When `board.turn == chess.BLACK`, the board is flipped vertically (ranks $1 \leftrightarrow 8$, files $a\text{--}h$ unchanged), piece colors are swapped (Black pieces $\rightarrow$ Planes 0–5, White pieces $\rightarrow$ Planes 6–11), spatial castling rights swap between Planes 13 and 14 (keeping files `0..3` = Queenside and `4..7` = Kingside intact), and the en passant target square rank is mirrored.
- **Mandatory UCI Move Rank-Mirroring (`canonicalize_uci`):** Because the input tensor flips ranks vertically on Black's turn, **every UCI move interacting with the policy head when `board.turn == chess.BLACK` MUST undergo vertical rank-mirroring** in `ai/encoders/move_lut.py`:
  ```python
  def mirror_square_name(sq: str) -> str:
      return f"{sq[0]}{9 - int(sq[1])}"

  def canonicalize_uci(uci: str, turn: chess.Color) -> str:
      if turn == chess.WHITE:
          return uci
      # Self-inverse involution on Black's turn: e.g., "e7e5" <-> "e2e4", "e2e1q" <-> "e7e8q"
      promo = uci[4:] if len(uci) > 4 else ""
      return mirror_square_name(uci[:2]) + mirror_square_name(uci[2:4]) + promo
  ```
- This self-inverse transformation applies strictly across **all three stages** whenever `board.turn == chess.BLACK`:
  1. **Training Targets:** Human PGN ground-truth UCI moves are mapped via `canonicalize_uci(uci, board.turn)` before indexing `[0, 1967]`.
  2. **Legal Move Masks:** Every `move.uci()` in `board.legal_moves` is transformed via `canonicalize_uci(move.uci(), board.turn)` to populate $\mathcal{M}_{\text{legal}}$.
  3. **Policy Decoding:** After sampling a move index from `[0, 1967]` and looking up its canonical UCI string, `canonicalize_uci(canonical_uci, board.turn)` is applied again to restore real board coordinates (`"e2e4" -> "e7e5"`, `"e7e8q" -> "e2e1q"`).
- **Note on Plane 12 (`board_encoder.py` docstring requirement):** Under side-to-move canonicalization, Plane 12 (`1.0` for White, `0.0` for Black) no longer dictates move directionality; instead, it serves strictly as an original-color indicator capturing subtle opening-tempo differences between White and Black.

---

## 4. Move Encoding Space: 1,968 Move Action Mapping

### 4.1. Evaluation of Move Encoding Options

| Encoding Scheme | Space Size | Pros | Cons | Decision |
|---|---|---|---|---|
| **AlphaZero 73 Planes** | $8 \times 8 \times 73 = 4,672$ | Natural conv2d spatial output. | Extremely sparse; 60% of moves are impossible; larger memory footprint. | Rejected for 1600 Elo model. |
| **Flattened Square-to-Square + Promotion** | **1,968 moves** | Minimal compact space; exactly covers all standard UCI moves; fast dense softmax. | Output is 1D vector rather than 2D spatial feature map. | **Selected (ADR-003).** |
| **Coordinate Direct Regression** | 4 continuous values | Simple output. | Ill-conditioned for multi-modal moves; cannot mask illegal moves. | Rejected. |

### 4.2. Compact 1,968 Move Space Definition
Any standard chess move can be uniquely identified by:
1. **Regular moves ($64 \times 64 = 4,096$ possible square pairs, but only 1,792 geometrically valid moves on an 8×8 board):**
   - Queen-like rays (horizontal, vertical, diagonal): at most 27 moves per square.
   - Knight jumps: at most 8 moves per square.
   - Total geometrically possible non-promotion moves: $1,792$.
2. **Promotions:**
   - From 7th rank to 8th rank (and 2nd to 1st): 8 files $\times$ 3 directions (straight, capture left, capture right) $\times$ 4 promotion pieces (`q`, `r`, `b`, `n`) $\times$ 2 colors.
   - Total promotion moves: $176$.
3. **Total Valid UCI Move Index: $1,792 + 176 = 1,968$.**
- An internal bidirectional lookup table (`ai/encoders/move_lut.py`) maps every valid UCI string (e.g., `"e2e4"`, `"e7e8q"`) to an integer index in $[0, 1967]$ in $\mathcal{O}(1)$ time.
- **Canonical Lookup Contract:** All index lookups (`encode_move`) and reverse lookups (`decode_move`) operate in **canonical side-to-move coordinates** by applying `canonicalize_uci(uci, board.turn)` whenever `board.turn == chess.BLACK` (`"e7e5" <-> "e2e4"`, `"e2e1q" <-> "e7e8q"`). Consequently, active-player pawn promotions always map onto canonical 7th-to-8th rank promotion indices during training, masking, and inference, while the 1,968 table retains all `2->1` entries for complete bidirectional UCI coverage.

---

## 5. Legal Move Masking & Selection Engine

Raw logits $\mathbf{z} \in \mathbb{R}^{1968}$ from the policy head include moves that may be illegal in the current position (e.g., moving through pieces, moving into check).

### 5.1. Masking Formulation
Let $\mathcal{M}_{\text{legal}} = \{ \text{LUT}[\text{canonicalize\_uci}(m.\text{uci}(), \text{board.turn})] \mid m \in \text{board.legal\_moves} \} \subset \{0, \dots, 1967\}$ be the set of canonical move indices corresponding to legal moves generated by `python-chess`. The masked logits $\mathbf{z}'$ are computed as:

$$z'_i = \begin{cases} z_i & \text{if } i \in \mathcal{M}_{\text{legal}} \\ -\infty & \text{if } i \notin \mathcal{M}_{\text{legal}} \end{cases}$$

The legal move probability distribution $\mathbf{p} \in \Delta^{|\mathcal{M}_{\text{legal}}|}$ is obtained via temperature-scaled softmax:

$$p_i = \frac{\exp(z'_i / T)}{\sum_{j \in \mathcal{M}_{\text{legal}}} \exp(z'_j / T)}$$

### 5.2. Temperature & Sampling Strategy

```text
                                [Legal Softmax Probabilities]
                                              |
                   +--------------------------+--------------------------+
                   |                                                     |
             (Competitive Mode)                                   (Human-Like Mode)
             Temperature T = 0.5                                   Temperature T = 0.85
                   |                                                     |
             Top-1 Greedy Move                                     Categorical Sampling
         (Consistent & Strongest)                           (Natural Variation, ~1600 Elo)
```

- **Competitive/Analysis Mode:** $T = 0.5$ or Greedy ($\text{argmax}$).
- **Human-Simulation Mode (Target 1600 Elo):** $T = 0.85$. Categorical sampling ensures that the agent does not play identically in every game, exhibiting realistic human repertoire diversity without playing random blunders.
- **Blunder Floor Filter:** Moves with $p_i < 0.02$ are truncated before sampling to eliminate game-losing catastrophic drops.

---

## 6. Loss Functions & Optimization

The multi-task loss function combines policy cross-entropy, value mean squared error, and weight regularization:

$$\mathcal{L}(\theta) = \mathcal{L}_{\text{policy}} + c_1 \mathcal{L}_{\text{value}} + c_2 \|\theta\|_2^2 + c_3 \mathcal{L}_{\text{pos}}$$

Where:
1. **Policy Loss (Cross-Entropy):**
   $$\mathcal{L}_{\text{policy}} = -\sum_{i=1}^{1968} y_{\text{move}, i} \log p_i$$
   where $\mathbf{y}_{\text{move}}$ is the one-hot target human move.
2. **Value Loss (Mean Squared Error):**
   $$\mathcal{L}_{\text{value}} = (v_{\text{pred}} - z_{\text{game}})^2$$
   where $z_{\text{game}} \in \{+1.0\ (\text{win}), 0.0\ (\text{draw}), -1.0\ (\text{loss})\}$.
3. **Weight Regularization:** $c_2 = 10^{-4}$ (L2 weight decay via AdamW).
4. **Positional Auxiliary Objective ($\mathcal{L}_{\text{pos}}$):**
   Auxiliary head predicting board material imbalance and center control score to enforce positional learning in early epochs ($c_3 = 0.05$).
5. **Loss Balancing:** $c_1 = 0.5$ (value loss is scaled to prevent dominating early policy learning).

---

## 7. Model Versioning, Export & Desktop Runtime Lifecycle

```text
models/
├── checkpoints/
│   ├── resnet_sl_1600_epoch10.pt       # PyTorch supervised learning checkpoint
│   ├── resnet_sl_1600_best.pt          # Best validation loss PyTorch checkpoint
│   └── resnet_pft_1600_final.pt        # Positional fine-tuned PyTorch checkpoint
├── exports/
│   ├── model_1600.onnx                 # Primary Desktop Runtime model (ONNX opset=17, BN folded)
│   └── model_1600.torchscript.pt       # Optional C++ / offline research export
└── metadata.json                       # Checkpoint hash, training hyperparameters, Elo benchmark
```

### 7.1. Primary Desktop Inference Strategy: ONNX Runtime (`onnxruntime`)
To avoid bundling `torch` inside the PyQt5 desktop application (which would add `2–4 s` startup latency, `~350–500 MB` static RAM, and **`800 MB – 2 GB` PyInstaller `.exe` bundle bloat** via `build_exe.bat`):
1. **Training (Phases 3–4):** Executed in **PyTorch** using GPU/mixed-precision pipelines.
2. **Model Export:** Production checkpoints are exported to **ONNX (`opset=17`)** in `eval()` mode with `BatchNorm2d` layers folded directly into preceding `Conv2d` weights and verified via `np.testing.assert_allclose` against PyTorch outputs.
3. **Primary Desktop CPU Adapter (`ai/inference/onnx_adapter.py` — `ONNXChessEngineAdapter`):**
   - Uses **`onnxruntime.InferenceSession`** configured with `IntraOpNumThreads = 2` and `GraphOptimizationLevel.ORT_ENABLE_ALL`.
   - Achieves **`~3 – 6 ms` single-position (`1×18×8×8`) CPU inference** (3–5× faster than PyTorch CPU `batch=1`), `< 50 ms` cold-start initialization, and only `~40 MB` packaged binary footprint.
4. **PyTorch Fallback (`NeuralChessEngineAdapter`):** Retained strictly for ML training, fine-tuning, and internal GPU batch evaluation scripts.
