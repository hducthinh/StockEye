# StockEye Chess AI Agent — Dataset Pipeline & Engineering

> **File:** `docs/ai/DATASET.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [MODEL_DESIGN.md](MODEL_DESIGN.md) | [TRAINING.md](TRAINING.md) | [EVALUATION.md](EVALUATION.md) | [DECISIONS.md](DECISIONS.md)

---

## 1. Overview & Data Philosophy

To emulate a genuine human player at approximately **1600 Elo** with strategic and positional instincts, training data must reflect actual human play within that exact rating band rather than synthetic engine evaluations or grandmaster games:
- Training on Grandmaster (2600+ Elo) games causes the model to play moves too subtle and difficult for a 1600 to conceive or follow up on.
- Training on pure Stockfish self-play produces cold, highly tactical, inhuman play incompatible with our goal.
- **Target Selection:** Human games from the **Lichess Open Database** where both players possess ratings within the **1500–1700 Rapid** bracket.

---

## 2. Dataset Ingestion & Sources

### 2.1. Primary Source
- **Origin:** Official Lichess Monthly Game Dumps: `https://database.lichess.org/`
- **Format:** Zstandard-compressed PGN archives (`lichess_db_standard_rated_YYYY-MM.pgn.zst`).
- **Initial Target Scope:** 150,000 to 250,000 clean games, generating approximately **6,000,000 to 10,000,000 board-move position pairs**.

### 2.2. Filtering Criteria

Every candidate game parsed from the PGN stream must satisfy all of the following rules:

| Filter Rule | Criterion | Rationale |
|---|---|---|
| **Variant** | `Event` contains `"Standard"` (Standard Chess only) | Excludes Chess960, Crazyhouse, Atomic, Antichess. |
| **Time Control** | `Event` contains `"Rapid"` OR `TimeControl` $\in \{$`600+0`, `900+10`, `600+5`$\}$ | Blitz and bullet games exhibit erratic blunders; classical games have too small a pool. Rapid reflects deliberate positional thought. |
| **Player Rating** | White Elo $\in [1500, 1700]$ AND Black Elo $\in [1500, 1700]$ | Ensures both sides contribute authentic ~1600-level moves. Games with wide rating gaps (e.g., 2000 vs 1500) are discarded. |
| **Game Length** | Total plies $\ge 24$ (at least 12 full moves) | Eliminates aborted games, opening traps, and premature rage-quits. |
| **Game Termination** | `Termination` is `"Normal"` or `"Time forfeit"` | Eliminates `"Rules infraction"` (bot bans) and `"Abandoned"`. |
| **Evaluated Quality** | Discard plies where clock time was $< 3\text{ seconds}$ | Ignores frantic premoves in time scrambles. |

---

## 3. Preprocessing & Storage Pipeline

Processing tens of gigabytes of raw PGN text into GPU-ready training batches is accomplished via a streaming, multi-threaded pipeline:

```text
[lichess_YYYY-MM.pgn.zst]
           |
           v (Streaming zstandard decompressor - no disk uncompression)
[PGN Game Parser] (python-chess.pgn streaming reader)
           |
           v (Filter: Rapid, 1500-1700 Elo, plies >= 24)
[Valid Games Pool]
           |
           +-------------------------+-------------------------+
           | (80% Game IDs)          | (10% Game IDs)          | (10% Game IDs)
           v                         v                         v
     [Train Shards]            [Val Shards]              [Test Shards]
           |                         |                         |
           v                         v                         v
[Position Extractor]       [Position Extractor]      [Position Extractor]
  - For each ply:            - For each ply:           - For each ply:
    1. Board -> Tensor (8x8x18 float16)
    2. Move -> Target Index [0, 1967]
    3. Outcome -> Target Float {-1.0, 0.0, +1.0}
           |                         |                         |
           v                         v                         v
    [train_001.h5]             [val_001.h5]              [test_001.h5]
    [train_002.h5] ...
```

### 3.1. Binary Storage Format: HDF5 Shards
Rather than saving millions of loose files or loading raw PGNs on the fly during training, positions are stored in indexed **HDF5 (`.h5`)** shards containing 100,000 positions per file:
- **`boards`**: Dataset of shape `(N, 18, 8, 8)` with `dtype=uint8` (or `float16`), compressed via gzip/lzf.
- **`move_labels`**: Dataset of shape `(N,)` with `dtype=int16` (index in $[0, 1967]$).
- **`game_outcomes`**: Dataset of shape `(N,)` with `dtype=float32` (win = $1.0$, draw = $0.0$, loss = $-1.0$ relative to side to move).
- **`game_ids`**: Dataset of shape `(N,)` containing source game identifiers for lineage and auditing.

---

## 4. Train / Validation / Test Splitting & Leakage Prevention

### 4.1. The Data Leakage Trap in Chess
In chess datasets, multiple positions from the same game are highly correlated due to incremental move transitions. If positions are randomly shuffled before splitting:
- Positions from the **same game** would appear in both Train and Test sets.
- The network would appear to achieve high test accuracy simply by memorizing specific game sequences rather than generalizing strategic principles.

### 4.2. Partitioning Strategy
- **Partitioning Unit:** Split is performed strictly by **`game_id`** (or PGN game index) before any position extraction:
  - **Training Set (80%):** ~160,000 games (~6.4M positions). Used exclusively for gradient updates.
  - **Validation Set (10%):** ~20,000 games (~800k positions). Used for learning rate scheduling, hyperparameter tuning, and early stopping.
  - **Test Set (10%):** ~20,000 games (~800k positions). Strictly held out for final benchmark evaluation (Top-1/Top-3 move prediction accuracy).

---

## 5. Positional Subset Extraction (Phase 4 Fine-Tuning)

For Phase 4 (Positional Fine-Tuning), a specialized subset is filtered from the master dataset:
1. **Pawn Structure Focus:** Positions in moves 15–35 where no piece has been captured in the last 4 plies (quiet, maneuvering middlegames).
2. **Material Parity:** Positions with equal material ($\pm 1$ pawn) where tactical volatility is low.
3. **Strategic Milestones:**
   - Moves establishing outpost knights (e.g., $N$ on $d5$ or $e5$).
   - Moves seizing open files with rooks ($R$ to $c, d, e$ files).
   - Prophylactic king moves ($Kh1$, $Kh8$, $h3$, $a3$).
- This subset (~30,000 games, ~1M positions) provides the target domain for refining the agent's positional style without tactical degradation.

---

## 6. Data Integrity & Verification Checklist

- [ ] Checksum verification on downloaded `.pgn.zst` archives.
- [ ] Round-trip verification: Verify that decoding sample encoded tensors back to FEN produces identical legal board states.
- [ ] Distribution check: Confirm that White vs Black winning distribution matches expected Lichess statistics (~49% White, ~46% Black, ~5% Draw at 1600 Rapid).
- [ ] Zero overlap guarantee: Automated assertion test confirming $\text{GameIDs}(\text{Train}) \cap \text{GameIDs}(\text{Val}) \cap \text{GameIDs}(\text{Test}) = \emptyset$.
