# StockEye Chess AI Agent — Human Behavior Simulation & Motor Control

> **File:** `docs/ai/HUMAN_BEHAVIOR.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [ARCHITECTURE.md](ARCHITECTURE.md) | [MODEL_DESIGN.md](MODEL_DESIGN.md) | [COMPUTER_VISION.md](COMPUTER_VISION.md) | [EVALUATION.md](EVALUATION.md) | [DECISIONS.md](DECISIONS.md)

---

## 1. Objectives & Behavioral Realism

When operating in **Offline AI Mode** against chess bots, the agent must exhibit authentic human physical and cognitive dynamics:
1. **Realistic Thinking Delay:** Humans never play moves at fixed robotic intervals (e.g., exactly 1.0s every turn). Thinking duration must reflect position complexity, tactical tension, time controls, and psychological factors.
2. **Organic Mouse Kinematics:** Cursor trajectories must follow smooth, non-linear biological paths with natural acceleration, deceleration, micro-jitters, and overshoots consistent with **Fitts's Law**.
3. **Plausible 1600 Elo Playing Style:** The agent should favor strategic harmony, sound pawn structures, and active pieces, while displaying realistic human variance rather than engine-perfect calculation.
4. **Absolute Physical Safety:** Provide fail-safe emergency stop hooks (e.g., `ESC` key, cursor flick) to instantly abort motor automation.

---

## 2. Thinking-Time Modeling

Human reaction times in chess are heavily skewed right and conform well to a **Log-Normal distribution**:

$$\Delta t \sim \text{LogNormal}(\mu, \sigma^2)$$

```text
       Frequency ^
                 |         *
                 |       *   *
                 |      *     *
                 |     *       *
                 |    *         *
                 |   *            *
                 |  *               *
                 | *                  * * * * *
                 +-----------------------------------> Thinking Time (seconds)
                  0   1   2   3   4   5   6   7   8
```

### 2.1. Dynamic Complexity Function
The base mean $\mu$ is modulated by dynamic board features:

$$\mu(B) = \mu_0 + w_1 \cdot \text{Tension}(B) + w_2 \cdot \log(N_{\text{legal}}) + w_3 \cdot |\Delta V|$$

1. **Obvious / Recapture Moves:** If the opponent captured our piece on the last move and a single obvious recapture exists ($|\mathcal{M}_{\text{legal}}| \le 2$ or recapture restores material balance):
   - $\Delta t \in [0.6\text{s}, 1.4\text{s}]$ (Fast human reaction).
2. **Book / Opening Phase (Plies 1–10):**
   - Familiar opening territory: $\Delta t \in [1.0\text{s}, 2.5\text{s}]$.
3. **Complex Middlegame (High Tactical Tension):**
   - Multiple pieces under attack, or evaluation shifts significantly: $\Delta t \in [3.5\text{s}, 8.5\text{s}]$.
4. **Simple Endgames (Sparse Board):**
   - Pure king & pawn or simple winning conversions: $\Delta t \in [1.2\text{s}, 3.0\text{s}]$.

### 2.2. Human Hesitation & Blunder Pause
In approximately $8\%$ of middlegame positions, an artificial "hesitation" factor is introduced (an additional $1.5\text{s} - 3.0\text{s}$ pause), simulating a human verifying tactical lines before committing.

---

## 3. Humanized Mouse Kinematics

Automated mouse movements that move along straight lines at constant velocity or teleport instantly are immediately detectable as synthetic bots. StockEye implements a continuous, biological trajectory generator.

```text
     (x_start, y_start) [Source Square Center]
            \
             \    P1 (Randomized Bezier Control Point)
              \   .
               \ .
                *----------------*
                                 . \
                                  . \  P2 (Secondary Control Point)
                                     \
                                      (x_end, y_end) [Target Square Center]
```

### 3.1. Cubic Bezier Path Generation
For moving from source coordinate $\mathbf{P}_0 = (x_0, y_0)$ to target $\mathbf{P}_3 = (x_3, y_3)$:

$$\mathbf{B}(t) = (1-t)^3 \mathbf{P}_0 + 3(1-t)^2 t \mathbf{P}_1 + 3(1-t) t^2 \mathbf{P}_2 + t^3 \mathbf{P}_3, \quad t \in [0, 1]$$

- Control points $\mathbf{P}_1$ and $\mathbf{P}_2$ are generated with orthogonal deviations proportional to the euclidean distance $D = \|\mathbf{P}_3 - \mathbf{P}_0\|$:
  $$\mathbf{P}_1 = \mathbf{P}_0 + \frac{1}{3}(\mathbf{P}_3 - \mathbf{P}_0) + \mathbf{v}_{\perp} \cdot \text{Uniform}(-0.25 D, +0.25 D)$$
  $$\mathbf{P}_2 = \mathbf{P}_0 + \frac{2}{3}(\mathbf{P}_3 - \mathbf{P}_0) + \mathbf{v}_{\perp} \cdot \text{Uniform}(-0.20 D, +0.20 D)$$

### 3.2. Minimum Jerk Velocity Profile (Fitts's Law)
Humans optimize motor control to minimize the time-integral of squared jerk (derivative of acceleration). The progress parameter $t(\tau)$ for normalized time $\tau \in [0, 1]$ is parameterized as:

$$t(\tau) = 10 \tau^3 - 15 \tau^4 + 6 \tau^5$$

This yields an organic bell-shaped velocity curve: zero velocity at start, peak velocity near midpoint, and smooth deceleration approaching target.

### 3.3. Target Jitter & Overshoot
- **Micro-Jitter:** Gaussian noise ($\sigma \approx 1.2\text{ pixels}$) is injected into intermediate trajectory points.
- **Off-Center Landing:** The cursor lands within a circular radius of $r \le 0.25 \times \text{sq\_width}$ around the square center, reflecting human clicking imperfection.
- **Overshoot & Correction:** In $15\%$ of moves, the cursor slightly overshoots the target square border by 3–8 pixels before correcting back to the square interior.

---

## 4. Execution via Windows Native API

Mouse actions are dispatched using the native Windows **`SendInput`** API via `ctypes` (`win32`):

```python
import ctypes
from ctypes import wintypes

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong)
    ]
```

### 4.1. Supported Interaction Modes
1. **Click-to-Move (Primary):**
   - Smoothly move cursor to `square_center(from_sq)`.
   - Send `MOUSEEVENTF_LEFTDOWN` -> pause 40–90 ms -> `MOUSEEVENTF_LEFTUP`.
   - Smoothly move cursor to `square_center(to_sq)`.
   - Send `MOUSEEVENTF_LEFTDOWN` -> pause 40–90 ms -> `MOUSEEVENTF_LEFTUP`.
2. **Drag-and-Drop (Secondary):**
   - Move to `from_sq` -> `MOUSEEVENTF_LEFTDOWN`.
   - Interpolate trajectory while holding left button down.
   - Release at `to_sq` -> `MOUSEEVENTF_LEFTUP`.
3. **Pawn Promotion Modal Handling:**
   - If move is a promotion (e.g., `e7e8q`), the promotion selection modal pops up.
   - The controller calculates the Queen sub-square offset and issues a follow-up click.

---

## 5. Safety Watchdogs & Emergency Disengage

To guarantee user safety and prevent uncontrollable mouse movements:

1. **Global Emergency Hotkey:** Pressing `ESC` or `Key 8` triggers an instant abort signal via `core/hotkey.py`, immediately stopping the mouse worker thread.
2. **Corner Flick Fail-Safe:** If the physical user vigorously jerks the physical mouse towards any screen corner (e.g., within 10 pixels of $(0, 0)$), the controller detects external physical override and instantly disables automation.
3. **Bbox Clamping:** All generated coordinates are strictly clamped within the calibrated board bounding box (`capture.bbox`). Coordinates can never stray outside the chessboard window.
