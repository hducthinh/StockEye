# StockEye Chess AI Agent — Computer Vision & State Reconstruction

> **File:** `docs/ai/COMPUTER_VISION.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [MODEL_DESIGN.md](MODEL_DESIGN.md) | [HUMAN_BEHAVIOR.md](HUMAN_BEHAVIOR.md) | [TESTING.md](TESTING.md) | [DECISIONS.md](DECISIONS.md)

---

## 1. Current Computer Vision Audit

StockEye currently implements a high-performance, template-driven Computer Vision pipeline optimized for sub-100ms desktop responsiveness:

```text
[MSS Screen Grab] (core/capture.py:BoardCapture)
        |
        +---> [changed_squares] (Fast Frame Differencing: 2-4 squares)
        |           |
        |           v
        |     [LegalMoveResolver] (core/tracker.py) ---> Matches legal chess moves
        |
        `---> [Full 64-Square Scan] (core/capture.py:TemplateRecognizer)
                    | (Triggers only at Startup, Manual Resync, or >4 square changes)
                    v
              [classify_square] (LAB distance + Canny edge correlation)
                    |
                    v
              [BoardState.resync] (History reconciliation & starting-board search)
```

### 1.1. Core Strengths in Existing Code
- **Ultra-low latency differencing:** [`BoardCapture.changed_squares`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L87) isolates moved squares by evaluating a composite score of pixel delta ($35\%$) and Canny edge XOR ($65\%$). In normal play, this consumes $< 8\text{ ms}$, completely avoiding 64-square classification on every frame.
- **Rule-guided move resolution:** [`LegalMoveResolver.resolve`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L29) matches observed square deltas against `board.legal_moves`. This mathematically guarantees that visual artifacts cannot induce illegal game states.
- **Orientation inference:** [`TemplateRecognizer._infer_orientation`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L250) determines whether White or Black is at the bottom of the screen by comparing piece and king centroids with high statistical confidence.

### 1.2. Identified Vulnerabilities & Edge Cases
1. **Piece Animation Transients:** When a piece is in mid-flight animation, frame differencing can detect 3–6 blurred squares simultaneously, triggering unnecessary full-board resyncs.
2. **Cursor Hover & Highlight Rings:** Chess.com highlights the previously moved square in yellow and marks valid destination squares with grey dots on click, altering square appearance and edge profiles.
3. **Information Asymmetry (Image vs FEN):** A single static screenshot contains piece placements, but **cannot reliably determine:**
   - En passant legality (requires knowing the immediately preceding move).
   - Castling rights (whether a king or rook has moved and returned).
   - Fifty-move counter and halfmove clock.

---

## 2. Technical Evaluation of Vision Options

| Criteria | Option 1: Enhanced Template Matching (Current) | Option 2: 13-Class Square CNN | Option 3: End-to-End YOLO Board Detector |
|---|---|---|---|
| **Inference Latency** | **$4 - 15\text{ ms}$ (CPU)** | $12 - 25\text{ ms}$ (CPU/GPU) | $35 - 75\text{ ms}$ (GPU mandatory) |
| **Theme Generalization** | Low (Requires pre-calibrated templates) | **High (Robust to themes & shadows)** | Very High (Any 2D/3D board) |
| **Setup Simplicity** | Fast (30s auto-setup run) | Pre-trained weights (~5 MB) | Large weights (~25 MB), heavier training |
| **Resource Footprint** | Negligible (NumPy + OpenCV) | Minimal (PyTorch MobileNetV3-Small) | Significant (YOLOv8 backbone) |
| **Decision** | **Retained as Primary (Phase 0–5)** | **Selected as Robust Fallback (Phase 6)** | **Rejected (Over-engineering)** |

**Architectural Decision (ADR-005):**
Retain the current ultra-efficient Template Matching pipeline as the primary perception mechanism for calibrated environments (yielding sub-15ms latency). Introduce the lightweight 13-Class CNN square classifier in Phase 6 as an automatic fallback when template confidence falls below $0.65$.

---

## 3. Full FEN Reconstruction & Temporal State Tracking

To bridge the gap between static image recognition and full FEN validity, StockEye adopts a **Stateful Temporal Tracker**:

```mermaid
graph TD
    IMG[Screen Image] --> REC[64-Square Piece Classification]
    REC --> FEN_PLACEMENT[Board Piece Map: e.g. rnbqkbnr/...]

    subgraph State Reconciliation
        FEN_PLACEMENT --> REC_HIST{Matches Last State + 1 Move?}
        REC_HIST -- Yes --> COMMIT_MOVE[Replay Move: Keep Castling, En Passant, Clocks]
        REC_HIST -- No --> START_SEARCH{Search from Starting Board <= 4 Plies?}
        START_SEARCH -- Yes --> RECONSTRUCT_START[Reconstruct Move Stack & Castling]
        START_SEARCH -- No --> STATIC_HEURISTIC[Infer Castling from Unmoved King/Rooks]
    end

    COMMIT_MOVE --> ACTIVE_STATE[Authoritative BoardState]
    RECONSTRUCT_START --> ACTIVE_STATE
    STATIC_HEURISTIC --> ACTIVE_STATE
```

### 3.1. Rules for State Transition Integrity
1. **Move History Continuity:** When a full-board resync occurs, `BoardState._reconcile_with_history` checks if the detected piece placement matches any single legal successor state from the prior `chess.Board`. If a match is found, the move is pushed onto the existing stack, preserving all castling and en passant history.
2. **New Game Detection:** [`reconcile_from_starting_board`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L76) runs a depth-4 BFS from standard starting FEN. If the opponent moved 1.e4 or 1.d4 before the user initiated tracking, the history is backfilled correctly.
3. **Static Fallback with Conservative Castling:** If tracking starts mid-game, castling rights are conservatively granted if and only if kings and rooks are situated on their initial home squares (`e1/a1/h1` and `e8/a8/h8`).

---

## 4. Post-Action Visual Verification

In autonomous AI play, the agent must verify that its simulated mouse click successfully executed the intended move on screen:

```text
[Mouse Action Dispatched: e2 -> e4]
               |
               v
      (Wait 250 - 350 ms)
               |
               v
    [Grab Verification Frame]
               |
               v
   [Check Source & Target Squares]
     - Is e2 now empty?
     - Is e4 occupied by White Pawn?
               |
       +-------+-------+
       |               |
     (YES)            (NO)
       v               v
 [Success]       [Retry / Abort Strategy]
                   1. Check if promotion modal appeared (e.g. Queen select).
                   2. Retry mouse click once with slight offset.
                   3. If still unconfirmed after 1.5s -> Disengage & signal Resync.
```
