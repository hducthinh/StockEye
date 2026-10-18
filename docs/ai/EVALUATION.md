# StockEye Chess AI Agent — Evaluation Framework & Benchmarks

> **File:** `docs/ai/EVALUATION.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [MODEL_DESIGN.md](MODEL_DESIGN.md) | [TRAINING.md](TRAINING.md) | [DECISIONS.md](DECISIONS.md)

---

## 1. Evaluation Philosophy

In accordance with project principles, **Elo cannot be assumed from the training dataset rating**. A model trained on 1600 Elo games might play at 1300 Elo (due to ungrounded tactical errors) or 1900 Elo (by distilling the optimal moves of the collective group). 

Therefore, model strength and behavioral authenticity must be **empirically measured** using standardized offline match protocols, statistical rating engines (BayesElo), and multi-dimensional behavioral benchmarks.

---

## 2. Match Protocol & Elo Estimation

### 2.1. Offline Match Arena Protocol
- **Format:** Automated engine-vs-engine matches running over standard UCI pipes.
- **Opponent Suite (Baselines):**
  1. **Stockfish 19 Skill Level 6:** Configured with `UCI_LimitStrength=true`, `UCI_Elo=1500`.
  2. **Stockfish 19 Skill Level 8:** Configured with `UCI_LimitStrength=true`, `UCI_Elo=1650`.
  3. **Stockfish 19 Skill Level 10:** Configured with `UCI_LimitStrength=true`, `UCI_Elo=1800`.
  4. **Maia Chess 1600 (Optional Reference):** Public LCZero-based human behavioral model trained on Lichess 1600.
- **Game Pool:** 200 games per opponent tier (100 as White, 100 as Black).
- **Opening Diversity:** Games initiate from a balanced 8-ply opening book (e.g., standard 2-move opening suite) to avoid repeated playouts.
- **Time Controls:** Equivalent to Rapid: 10 minutes + 0 second increment per side.
- **Draw Conditions:** Standard 3-fold repetition, 50-move rule, or material adjudication.

### 2.2. Statistical Rating Calculation
Results are aggregated into a PGN tournament file and processed through **BayesElo**:

$$\text{Elo}_{\text{Agent}} = \text{BayesElo}(\mathcal{D}_{\text{tournament}}, \text{prior}=1600, \text{anchors}=\{\text{SF\_L8}: 1650\})$$

- **Target Acceptance Criterion:** $\text{Elo}_{\text{Agent}} \in [1550, 1650]$ with $95\%$ confidence interval half-width $\le 45\text{ Elo}$.

---

## 3. Model Accuracy & Chess Quality Metrics

Evaluated on the held-out **Test Set** (20,000 games, ~800,000 positions from distinct game IDs):

| Metric | Target Window | Measurement Method | Rationale |
|---|---|---|---|
| **Top-1 Move Accuracy** | $38\% - 44\%$ | Exact match with test set move | Matches the empirical move prediction ceiling of 1600-rated human players. |
| **Top-3 Move Accuracy** | $65\% - 72\%$ | Target move present in top 3 logits | Reflects reasonable human candidate move generation. |
| **Top-5 Move Accuracy** | $78\% - 85\%$ | Target move present in top 5 logits | Verifies broad positional plausibility. |
| **Value Loss (MSE)** | $\le 0.18$ | $(v_{\text{pred}} - z_{\text{outcome}})^2$ | Confirms accurate assessment of winning/losing chances. |
| **Average Centipawn Loss (ACPL)** | $45 - 65\text{ cp}$ | Evaluated by Stockfish 19 at depth 18 | Grandmasters exhibit 15–25 ACPL; 1600 Elo players typically average 50–65 ACPL. |
| **Blunder Rate** | $4\% - 8\%$ | Moves losing $> 200\text{ cp}$ in a single ply | 1600 players blunder occasionally, but not every turn. |

---

## 4. Positional Style Metrics

To verify that the agent plays a strategic and positional brand of chess rather than unguided tactical skirmishes, games are audited for positional markers:

```text
[Match PGNs] ---> [Positional Auditor]
                         |
                         +---> Pawn Structure Stability (% of solid pawn chains kept intact)
                         +---> Center Control Frequency (Occupying or attacking e4, d4, e5, d5)
                         +---> Piece Outpost Utilization (Knights settled on outposts)
                         +---> King Safety Metric (Retaining castled pawn shield through move 25)
```

- **Target Positional Thresholds:**
  - Pawn Structure Stability: $\ge 70\%$ of games maintain pawn chain coherence through move 20.
  - Center Occupation: $\ge 60\%$ control index on central squares ($d4, e4, d5, e5$).
  - Castling Timeliness: King castled by move 15 in $\ge 85\%$ of standard open/semi-open games.

---

## 5. System & Interaction Performance Metrics

| Subsystem | Metric | Acceptance Target |
|---|---|---|
| **Computer Vision** | 64-Square Scan Accuracy | $\ge 99.8\%$ on calibrated board |
| | Full-Board FEN Resync Latency | P95 $\le 250\text{ ms}$ |
| | Frame Difference Latency | P95 $\le 10\text{ ms}$ |
| **Neural Inference** | Model Forward Pass Latency | GPU: $\le 15\text{ ms}$ \| CPU: $\le 50\text{ ms}$ |
| **Mouse Controller** | Move Execution Success Rate | $\ge 99.5\%$ on authorized offline boards |
| | Physical Interaction Duration | $450\text{ ms} - 1,200\text{ ms}$ per move |
| | Emergency Abort Response Time | $\le 50\text{ ms}$ upon `ESC` key press |
| **Process Safety** | Residual Stockfish or Python Handles | Exactly $0$ lingering processes on exit |
