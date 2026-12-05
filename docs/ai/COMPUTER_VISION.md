# StockEye Chess AI Agent — Computer Vision & State Reconstruction

> **File:** `docs/ai/COMPUTER_VISION.md`  
> **Status:** Approved Baseline (Updated — Sub-5ms Vision & Tracker Pipeline)  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [MODEL_DESIGN.md](MODEL_DESIGN.md) | [HUMAN_BEHAVIOR.md](HUMAN_BEHAVIOR.md) | [TESTING.md](TESTING.md) | [DECISIONS.md](DECISIONS.md) | [02_VISION_CAPTURE_PIPELINE.md](../optimization/02_VISION_CAPTURE_PIPELINE.md) | [03_TRACKER_BITMASK_STATE.md](../optimization/03_TRACKER_BITMASK_STATE.md) | [05_AI_ARCHITECTURE_REFINEMENTS.md](../optimization/05_AI_ARCHITECTURE_REFINEMENTS.md)

---

## 1. Current Computer Vision Audit

StockEye implements an ultra-low-latency, template-driven Computer Vision and bitmask tracking pipeline optimized for sub-5ms incremental desktop responsiveness:

```text
[CaptureWorker: Exclusive MSS Grab] (Adaptive 60/20 FPS, 0%-CPU Event Pause, RLock GeometrySnapshot)
        |
        +---> [changed_squares] (2-Stage Vectorized absdiff + ReferenceFrameCache)
        |           | (~0.4 ms idle early-exit / ~1.2 ms active 2-4 square move)
        |           v
        |     [LegalMoveResolver] (O(1) 64-bit Bitmask move_changed_bb: ~0.02 ms) ---> State.push()
        |
        `---> [Full 64-Square Scan] (TemplateRecognizer: ~8-15 ms)
                    | (Triggers only at Startup, Manual Resync, or >4 square changes)
                    v
              [classify_square_details] (24 Deduplicated CompiledTemplates + (row+col)%2 Parity Filter)
                    |
                    v
              [BoardState.resync] (Zobrist + 8-Bitboard Signature Reconciliation -> BoardSnapshot)
```

### 1.1. Core Strengths & Optimizations in Existing Code
- **Single-Thread `mss` Ownership & Thread-Safe Geometry:** `CaptureWorker` exclusively owns `mss.grab()` on a single thread (preventing Windows GDI `threading.local()` handle leaks), sleeps at `0%` CPU via `threading.Event` when paused, and scales dynamically between `60 FPS` (active) and `20 FPS` (idle > 2.5s). [`BoardCapture`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L30) protects `bbox`, `sq_width`, `sq_height`, and `orientation` under a `threading.RLock` using immutable `GeometrySnapshot` records.
- **2-Stage Vectorized Frame Differencing + `ReferenceFrameCache` (`~0.4 ms` idle / `~1.2 ms` active move):** [`BoardCapture.changed_squares`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L87) eliminates redundant per-frame Canny edge recomputation:
  1. *Stage 0 (Whole-Board Early Exit):* Computes a single vectorized `full_diff = cv2.absdiff(reference, current)`; if `int(full_diff.max()) <= pixel_threshold`, returns `[]` immediately in **`~0.4 ms`** (down from `~19.9 ms`).
  2. *Stage 1 & 2 (Bitwise Channel Mask & Cached Reference Edges):* Slices `full_diff` across precomputed 16%-margin inner cells, evaluates `(d0 > T) | (d1 > T) | (d2 > T)` without 3D `np.max` reduction overhead, skips `cv2.Canny` on unchanged cells, and lazily caches static reference Canny edges in `ReferenceFrameCache` so `cv2.Canny` runs only on the 2–4 changed `after` squares (**`~1.2 ms`**, scored via $0.35 \cdot \text{pixel\_ratio} + 0.65 \cdot \text{edge\_ratio}$).
- **`CompiledTemplate` Deduplication & Orientation-Invariant Square-Parity Filtering (`~8–15 ms` full resync):** [`TemplateRecognizer`](file:///d:/PERSONAL/STOCKEYE/core/capture.py#L121) deduplicates identical piece/square-color templates at `reload()` (`mean BGR diff < 2.0`, shrinking **`36 -> 24` templates**) and precompiles `CompiledTemplate` records (`active_mask`, `tpl_active_f32`, `tpl_mean_lum`, `edges_bool`, `dilated_bool`, `edge_count`). During 64-square scans, candidate Canny edges and `float32` features are computed once per square (reusing occupancy Canny edges), and because `(row + col) % 2` is an **orientation-invariant** determinant of light vs. dark square color (`a8` and `h1` are both light; `h8` and `a1` are both dark), each square compares against only `12` parity-matched templates instead of `36` — cutting 32-piece 64-square resync latency from `216–613 ms` to **`~8–15 ms`**.
- **`O(1)` 64-Bit Bitmask Move Resolution (`~0.02 ms`):** [`LegalMoveResolver.resolve`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L29) converts observed square names once into a 64-bit integer mask and matches against `move_changed_bb(board, move)` (`chess.BB_SQUARES` bitwise ORs for 2-square moves/promotions, 3-square en passant, and 4-square castling) with **zero `board.copy()` allocations** (~50× faster than the `1.05 ms` board-cloning baseline), mathematically guaranteeing that visual artifacts cannot induce illegal states.
- **Orientation Inference:** `TemplateRecognizer._infer_orientation` determines whether White or Black is at the bottom of the screen by comparing piece and king centroids with high statistical confidence.

### 1.2. Identified Vulnerabilities & Edge Cases
1. **Piece Animation Transients:** When a piece is in mid-flight animation, frame differencing can detect 3–6 blurred squares simultaneously, triggering unnecessary full-board resyncs.
2. **Cursor Hover & Highlight Rings:** Chess.com highlights the previously moved square in yellow and marks valid destination squares with grey dots on click, altering square appearance and edge profiles.
3. **Information Asymmetry (Image vs FEN):** A single static screenshot contains piece placements, but **cannot reliably determine:**
   - En passant legality (requires knowing the immediately preceding move).
   - Castling rights (whether a king or rook has moved and returned).
   - Fifty-move counter and halfmove clock.

---

## 2. Technical Evaluation of Vision Options

| Criteria | Option 1: Precompiled Template Matching (Current) | Option 2: 13-Class Square CNN | Option 3: End-to-End YOLO Board Detector |
|---|---|---|---|
| **Inference Latency** | **`~0.4 ms` idle / `~1.2 ms` move / `~8 - 15 ms` resync (CPU)** | $12 - 25\text{ ms}$ (CPU/GPU) | $35 - 75\text{ ms}$ (GPU mandatory) |
| **Move Resolution** | **`~0.02 ms` (`O(1)` 64-bit bitmask)** | `~0.02 ms` (shares `LegalMoveResolver`) | `~0.02 ms` (shares `LegalMoveResolver`) |
| **Theme Generalization** | Low (Requires pre-calibrated templates) | **High (Robust to themes & shadows)** | Very High (Any 2D/3D board) |
| **Setup Simplicity** | Fast (30s auto-setup run) | Pre-trained weights (~5 MB) | Large weights (~25 MB), heavier training |
| **Resource Footprint** | Negligible (NumPy + OpenCV, 24 `CompiledTemplate`s) | Minimal (ONNX / MobileNetV3-Small) | Significant (YOLOv8 backbone) |
| **Decision** | **Retained as Primary (Phase 0–5)** | **Selected as Robust Fallback (Phase 6)** | **Rejected (Over-engineering)** |

**Architectural Decisions (ADR-005 & ADR-010):**
Retain the vectorized `ReferenceFrameCache` + parity-filtered `CompiledTemplate` pipeline as the primary perception mechanism for calibrated environments (`~0.4 ms` idle differencing, `~8–15 ms` full 64-square resync, `~0.02 ms` bitmask move resolution). Introduce the lightweight 13-Class CNN square classifier in Phase 6 as an automatic fallback when template confidence falls below $0.65$.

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
1. **Move History Continuity & `game_id` Preservation:** When a full-board resync occurs, `BoardState._reconcile_with_history` extracts an 8-bitboard signature `(occupied_W, occupied_B, pawns, knights, bishops, rooks, queens, kings)` once and tests single legal successor moves via in-place `push`/`pop`. If a match is found, the move is committed onto the existing stack while **preserving `self.game_id`**, keeping Stockfish's `64 MB` Transposition Table warm.
2. **Zobrist-Pruned New Game Detection:** [`reconcile_from_starting_board`](file:///d:/PERSONAL/STOCKEYE/core/tracker.py#L76) runs an in-place depth-4 search (`push`/`pop`) pruned by Zobrist transposition keys (`board._transposition_key()`) and 8-bitboard tuple comparison (copying `chess.Board` only once on exact match). If a new game or puzzle is detected (not continuous with prior history), `self.game_id` increments (`+= 1`) so UCI engines cleanly reset stale hash entries.
3. **Static Fallback with Conservative Castling:** If tracking starts mid-game (>4 plies from standard start), castling rights are conservatively granted if and only if kings and rooks are situated on their initial home squares (`e1/a1/h1` and `e8/a8/h8`).
4. **Zero-Redundant FEN Propagation (`BoardSnapshot`):** Every state transition emits an immutable `BoardSnapshot(revision, game_id, fen, turn, is_valid, last_move_uci, board_copy)` alongside `board_updated(revision, fen)`, eliminating repeated `chess.Board(fen)` parsing across UI and engine threads.

---

## 4. Thread-Safe Post-Action Visual Verification

In autonomous AI play, the agent must verify that its simulated mouse click executed the intended move **without violating Windows `mss` thread-local GDI handle ownership** (`CaptureWorker` is the sole caller of `mss.grab()`):

```text
[Mouse Action Dispatched: e2 -> e4 (MouseUp)]
               |
               v
 [Record t_click_ns = time.perf_counter_ns()]
 [Wake CaptureWorker -> Boost immediately to 60 FPS]
               |
               v
      (Wait 250 - 300 ms; ZERO cross-thread mss.grab() calls)
               |
               v
 [Inspect BoardTrackingWorker BoardSnapshot / CaptureWorker.latest_packet]
   - Did BoardSnapshot advance to revision + 1 with last_move_uci == "e2e4"?
   - Or in latest_packet (captured_at_ns > t_click_ns): is e2 empty & e4 = White Pawn?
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
