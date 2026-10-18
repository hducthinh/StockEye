# StockEye Chess AI Agent — Training Methodology & Execution

> **File:** `docs/ai/TRAINING.md`  
> **Status:** Approved Baseline  
> **Target Branch:** `feature/chess-ai-agent`  
> **Related Documents:** [MODEL_DESIGN.md](MODEL_DESIGN.md) | [DATASET.md](DATASET.md) | [EVALUATION.md](EVALUATION.md) | [DECISIONS.md](DECISIONS.md)

---

## 1. Multi-Stage Training Strategy

Training the StockEye Chess AI Agent follows a structured progressive curriculum to guarantee human-like 1600 Elo play without falling into the extremes of chaotic beginner blunders or superhuman tactical calculation.

```text
+-----------------------------------------------------------------------------+
| Stage 1: Supervised Learning (SL) Baseline                                  |
| Dataset: 200,000 Lichess Rapid games (1500-1700 Elo)                        |
| Objective: Master basic legal chess, opening principles, human move priors  |
+-----------------------------------------------------------------------------+
                                       |
                                       v
+-----------------------------------------------------------------------------+
| Stage 2: Positional Fine-Tuning (PFT)                                       |
| Dataset: Curated strategic middlegames & quiet positions                    |
| Objective: Elevate piece harmonization, pawn structure, reduce cheap traps |
+-----------------------------------------------------------------------------+
                                       |
                                       v
+-----------------------------------------------------------------------------+
| Stage 3: Temperature & Policy Calibration                                   |
| Tuning: Softmax temperature T in [0.6, 0.9], blunder floor filtering        |
| Objective: Match empirical ~1600 match strength against reference bots      |
+-----------------------------------------------------------------------------+
                                       |
                                       v (Optional)
+-----------------------------------------------------------------------------+
| Stage 4: Self-Play with Strength Anchoring (RL)                             |
| Regularization: KL-divergence penalty against Stage 2 human baseline        |
| Objective: Patch specific opening/endgame blindspots without Elo inflation  |
+-----------------------------------------------------------------------------+
```

---

## 2. Stage 1: Supervised Learning (SL)

### 2.1. Hyperparameters

| Hyperparameter | Value | Description & Rationale |
|---|---|---|
| **Base Architecture** | ResNet-6 (128 channels) | ~1.8M parameters. Fast training, low overfitting risk. |
| **Optimizer** | `torch.optim.AdamW` | Weight decay decoupled from gradient updates. |
| **Base Learning Rate ($\eta_0$)** | $1.0 \times 10^{-3}$ | Maximum learning rate after warmup. |
| **Min Learning Rate ($\eta_{\min}$)** | $1.0 \times 10^{-5}$ | Terminal rate at the end of the cosine schedule. |
| **LR Scheduler** | `CosineAnnealingWarmRestarts` | Warmup for 1 epoch, followed by cosine decay across 15 epochs. |
| **Weight Decay** | $1.0 \times 10^{-4}$ | Prevents weight explosion in dense layers. |
| **Batch Size** | $1,024$ (or $512$ on 6GB VRAM) | Maximizes GPU tensor core throughput. |
| **Gradient Clipping** | $\text{max\_norm} = 1.0$ | Prevents instability caused by sudden loss spikes. |
| **Precision** | Mixed Precision (`torch.cuda.amp.autocast`) | FP16 forward pass, FP32 weight updates. Halves VRAM usage. |
| **Total Epochs** | $15$ epochs | Early stopping if validation loss stagnates for 3 epochs. |

### 2.2. Training Loop Structure

```python
for epoch in range(num_epochs):
    model.train()
    for batch in train_loader:
        boards = batch["boards"].to(device, non_blocking=True)       # (B, 18, 8, 8)
        target_moves = batch["moves"].to(device, non_blocking=True)   # (B,)
        target_values = batch["values"].to(device, non_blocking=True) # (B, 1)

        optimizer.zero_grad(set_to_none=True)
        with torch.cuda.amp.autocast():
            policy_logits, value_pred = model(boards)
            loss_policy = F.cross_entropy(policy_logits, target_moves)
            loss_value = F.mse_loss(value_pred, target_values)
            loss = loss_policy + 0.5 * loss_value

        scaler.scale(loss).backward()
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
        scaler.step(optimizer)
        scaler.update()

    # Validation Phase
    model.eval()
    val_loss, val_acc_top1, val_acc_top3 = evaluate(model, val_loader)
    scheduler.step()
```

---

## 3. Stage 2: Positional Fine-Tuning (PFT)

In Stage 2, the model is refined on the strategic subset (pawn structure retention, piece maneuvering, quiet middlegames):
- **Frozen Layers:** Freeze initial convolution and first 2 residual blocks (retaining low-level visual edge/geometry representations).
- **Active Layers:** Residual blocks 3–6, Policy Head, and Value Head remain trainable.
- **Learning Rate:** Reduced to $\eta = 1.0 \times 10^{-4}$ with linear decay over 5 epochs.
- **Auxiliary Positional Loss:** Incorporates penalties for destroying pawn chains or leaving central squares uncontested.

---

## 4. Hardware Requirements & Training Budget

| Setup | Hardware | VRAM | Batch Size | Estimated Time (15 Epochs) |
|---|---|---|---|---|
| **Recommended** | NVIDIA RTX 4070 / 3080 | 10–12 GB | 1,024 | ~2.5 to 3.5 hours |
| **Standard Laptop** | NVIDIA RTX 3060 / 4060 Mobile | 6–8 GB | 512 | ~4.5 to 6.0 hours |
| **Minimum GPU** | NVIDIA GTX 1660 Ti / RTX 2060 | 6 GB | 256 | ~8.0 hours |
| **CPU Fallback** | Intel Core i7 / AMD Ryzen 7 (16 threads) | 32 GB RAM | 64 | ~48 hours (Training on CPU is strongly discouraged) |

---

## 5. Experiment Tracking & Checkpointing

### 5.1. Logged Metrics
All training runs report metrics to **TensorBoard** (`runs/`):
- `Loss/Train/Total`, `Loss/Train/Policy`, `Loss/Train/Value`
- `Loss/Val/Total`, `Loss/Val/Policy`, `Loss/Val/Value`
- `Accuracy/Val/Top1_Move` (Expected target: $38\% - 44\%$ on human 1600 test set)
- `Accuracy/Val/Top3_Move` (Expected target: $65\% - 72\%$)
- `Accuracy/Val/Top5_Move` (Expected target: $78\% - 85\%$)
- `Learning_Rate`

### 5.2. Checkpoint Retention Policy
Checkpoints are written to `models/checkpoints/`:
- `checkpoint_epoch_{N}.pt`: Saved every 2 epochs.
- `checkpoint_best_val_loss.pt`: Updated whenever validation loss reaches a new minimum.
- `checkpoint_best_top1_acc.pt`: Updated whenever validation Top-1 accuracy reaches a new maximum.
- Checkpoint payload contains: `epoch`, `model_state_dict`, `optimizer_state_dict`, `scaler_state_dict`, `val_metrics`, and `config_dict`.

---

## 6. Reproducibility & Determinism

To ensure reproducible experimental results:
```python
def seed_everything(seed: int = 42) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
```
All training configuration parameters (dataset path, seed, model parameters, batch size) are serialized alongside checkpoints in `metadata.json`.
