#!/usr/bin/env python3
"""Training + evaluation for a single experiment run.

One run = (dataset, regime, arch, size, strategy, data_frac, seed).
Everything needed to reproduce the run is echoed into the results JSON.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

torch.set_num_threads(2)

from models import (N_GROUPS, N_LETTERS, build_model, build_optimizer,
                    compute_loss, count_params, decode, letter_probs)

BASE = Path(__file__).parent
SYN_DIR = BASE / "datasets" / "synthetic"
EWT_DIR = BASE / "datasets" / "ewt"

MAX_STEPS = 3500
EVAL_EVERY = 100
PATIENCE = 8
BATCH = 64


# --------------------------------------------------------------------------- #
# Seeding & data
# --------------------------------------------------------------------------- #
def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def get_data(cfg: dict) -> dict:
    if cfg["dataset"] == "synthetic":
        path = SYN_DIR / f"{cfg['regime']}_s0.npz"
        if not path.exists():
            import synthetic_data
            synthetic_data.generate(SYN_DIR)
        z = np.load(path)
        meta = json.loads((SYN_DIR / f"{cfg['regime']}_s0.meta.json").read_text())
        data = {
            "ids": {"train": z["train_ids"], "val": z["val_ids"], "test": z["test_ids"]},
            "letter": {"train": z["train_letter"], "val": z["val_letter"],
                       "test": z["test_letter"]},
            "group": {"train": z["train_group"], "val": z["val_group"],
                      "test": z["test_group"]},
            "pos": {"train": z["train_pos"], "val": z["val_pos"],
                    "test": z["test_pos"]},
            "vocab": meta["vocab"],
        }
    else:  # ewt
        z = np.load(EWT_DIR / "ewt.npz")
        meta = json.loads((EWT_DIR / "ewt.meta.json").read_text())
        data = {
            "ids": {"train": z["train_ids"], "val": z["val_ids"], "test": z["test_ids"]},
            "letter": {"train": z["train_letter"], "val": z["val_letter"],
                       "test": z["test_letter"]},
            "group": {"train": z["train_group"], "val": z["val_group"],
                      "test": z["test_group"]},
            "pos": {"train": z["train_pos"], "val": z["val_pos"],
                    "test": z["test_pos"]},
            "vocab": meta["vocab"],
            "tags": meta["tags"],
        }
    return data


def subsample_train(data: dict, frac: float, seed: int) -> dict:
    if frac >= 1.0:
        return data
    rng = np.random.default_rng(seed + 991)
    n = data["ids"]["train"].shape[0]
    keep = np.sort(rng.choice(n, max(1, int(n * frac)), replace=False))
    out = dict(data)                      # keep vocab / tags etc.
    for key in ("ids", "letter", "group", "pos"):
        out[key] = dict(data[key])
        out[key]["train"] = data[key]["train"][keep]
    return out


# --------------------------------------------------------------------------- #
# Evaluation
# --------------------------------------------------------------------------- #
def _macro_f1(y_true: np.ndarray, y_pred: np.ndarray, k: int = N_LETTERS) -> float:
    f1s = []
    for c in range(k):
        tp = int(((y_pred == c) & (y_true == c)).sum())
        fp = int(((y_pred == c) & (y_true != c)).sum())
        fn = int(((y_pred != c) & (y_true == c)).sum())
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if (prec + rec) else 0.0)
    return float(np.mean(f1s))


def _ece(conf: np.ndarray, correct: np.ndarray, n_bins: int = 10) -> float:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        m = (conf >= edges[i]) & (conf < edges[i + 1] if i < n_bins - 1
                                 else conf <= edges[i + 1])
        if m.sum() == 0:
            continue
        ece += m.mean() * abs(correct[m].mean() - conf[m].mean())
    return float(ece)


@torch.no_grad()
def iterate_batches(ids, letters, groups, positions, batch=256):
    n = ids.shape[0]
    for s in range(0, n, batch):
        e = min(n, s + batch)
        yield {
            "ids": torch.from_numpy(ids[s:e].astype(np.int64)),
            "letter": torch.from_numpy(letters[s:e].astype(np.int64)),
            "group": torch.from_numpy(groups[s:e].astype(np.int64)),
            "pos": torch.from_numpy(positions[s:e].astype(np.int64)),
        }


@torch.no_grad()
def predict_split(model, data, split: str) -> dict:
    """Return per-example predictions + probs for a split."""
    ids = data["ids"][split]
    letters = data["letter"][split]
    groups = data["group"][split]
    positions = data["pos"][split]
    all_pred, all_soft, all_g, all_p, all_conf = [], [], [], [], []
    model.eval()
    for batch in iterate_batches(ids, letters, groups, positions):
        logits = model(batch["ids"])
        pred = decode(logits, model.strategy, hard=True)
        probs = letter_probs(logits, model.strategy)
        all_pred.append(pred.numpy())
        all_soft.append(probs.max(-1).values.numpy())
        if model.strategy == "hier":
            g = logits["group"].argmax(-1)
            p = logits["pos"].clone()
            p[g == 8, 2] = float("-inf")
            all_g.append(g.numpy())
            all_p.append(p.argmax(-1).numpy())
    out = {
        "pred": np.concatenate(all_pred),
        "conf": np.concatenate(all_soft),
        "letter": letters,
    }
    if all_g:
        out["g_pred"] = np.concatenate(all_g)
        out["p_pred"] = np.concatenate(all_p)
        out["group_true"] = groups
        out["pos_true"] = positions
    return out


def accuracy(pred: np.ndarray, y: np.ndarray) -> float:
    return float((pred == y).mean())


def train_and_eval(cfg: dict) -> dict:
    seed = cfg.get("seed", 0)
    set_seed(seed)

    data = get_data(cfg)
    data = subsample_train(data, cfg.get("data_frac", 1.0), seed)
    vocab = data["vocab"]
    cfg = dict(cfg)
    cfg.setdefault("max_len", 24 if cfg["dataset"] == "synthetic" else 32)

    model = build_model(cfg, vocab_size=len(vocab))
    opt = build_optimizer(model, cfg)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 50.0))

    rng = np.random.default_rng(seed)
    n_train = data["ids"]["train"].shape[0]
    train_ids = data["ids"]["train"]
    train_letter = data["letter"]["train"]
    train_group = data["group"]["train"]
    train_pos = data["pos"]["train"]

    def fetch(idx: np.ndarray) -> dict:
        return {
            "ids": torch.from_numpy(train_ids[idx].astype(np.int64)),
            "letter": torch.from_numpy(train_letter[idx].astype(np.int64)),
            "group": torch.from_numpy(train_group[idx].astype(np.int64)),
            "pos": torch.from_numpy(train_pos[idx].astype(np.int64)),
        }

    best_val, best_state, bad_evals = -1.0, None, 0
    curve, running_loss, n_in_interval = [], 0.0, 0
    steps_run = 0
    t0 = time.time()

    for step in range(1, MAX_STEPS + 1):
        model.train()
        idx = rng.choice(n_train, size=BATCH, replace=True)
        batch = fetch(idx)
        logits = model(batch["ids"])
        loss = compute_loss(logits, batch, model.strategy)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        running_loss += float(loss.item())
        n_in_interval += 1
        steps_run = step

        if step % EVAL_EVERY == 0 or step == MAX_STEPS:
            val = predict_split(model, data, "val")
            val_acc = accuracy(val["pred"], val["letter"])
            curve.append({
                "step": step,
                "train_loss": running_loss / max(1, n_in_interval),
                "val_acc": round(val_acc, 4),
            })
            running_loss, n_in_interval = 0.0, 0
            if val_acc > best_val + 1e-4:
                best_val, bad_evals = val_acc, 0
                best_state = {k: v.detach().clone()
                              for k, v in model.state_dict().items()}
            else:
                bad_evals += 1
                if bad_evals >= PATIENCE:
                    break

    train_time = time.time() - t0
    if best_state is not None:
        model.load_state_dict(best_state)

    # ---- test evaluation -------------------------------------------------- #
    test = predict_split(model, data, "test")
    y = test["letter"]
    pred = test["pred"]
    acc_hard = accuracy(pred, y)
    macro_f1 = _macro_f1(y, pred)
    ece = _ece(test["conf"], (pred == y).astype(np.float64))

    metrics = {
        "cfg": cfg,
        "test_acc": round(acc_hard, 4),
        "test_macro_f1": round(macro_f1, 4),
        "test_ece": round(ece, 4),
        "mean_conf": round(float(test["conf"].mean()), 4),
        "best_val_acc": round(best_val, 4),
        "curve": curve,
        "steps_run": steps_run,
        "train_time_s": round(train_time, 1),
        "steps_to_95pct_best": next(
            (c["step"] for c in curve if c["val_acc"] >= 0.95 * best_val), None),
        "chance": round(1 / 26, 4),
    }

    total, head = count_params(model)
    metrics["n_params"] = total
    metrics["head_params"] = head

    # ---- strategy-specific diagnostics ------------------------------------ #
    if model.strategy == "hier":
        g_ok = test["g_pred"] == test["group_true"]
        p_ok = test["p_pred"] == test["pos_true"]
        final_ok = pred == y
        soft_pred = None
        # soft (hierarchical-softmax) decoding diagnostic
        soft_probs = []
        model.eval()
        with torch.no_grad():
            for batch in iterate_batches(
                    data["ids"]["test"], data["letter"]["test"],
                    data["group"]["test"], data["pos"]["test"]):
                logits = model(batch["ids"])
                soft_pred = decode(logits, "hier", hard=False).numpy()
                soft_probs.append(soft_pred)
        soft_pred = np.concatenate(soft_probs)
        metrics.update({
            "stage1_group_acc": round(accuracy(test["g_pred"],
                                               test["group_true"]), 4),
            "stage2_pos_acc": round(accuracy(test["p_pred"],
                                             test["pos_true"]), 4),
            "test_acc_soft_decode": round(accuracy(soft_pred, y), 4),
            "err_rate_group_right": round(
                float((~final_ok[g_ok]).mean()) if g_ok.any() else float("nan"), 4),
            "err_rate_group_wrong": round(
                float((~final_ok[~g_ok]).mean()) if (~g_ok).any() else float("nan"), 4),
            "pct_errors_from_group": round(
                float((~g_ok & ~final_ok).sum() / max(1, (~final_ok).sum())), 4),
            "options_per_question": [9, "2..3"],
            "n_questions": 2,
        })
    elif model.strategy == "flat":
        metrics.update({"options_per_question": [26], "n_questions": 1})
    else:
        metrics.update({"options_per_question": [2] * 26, "n_questions": 26})

    # ---- crude latency probe ---------------------------------------------- #
    with torch.no_grad():
        x1 = torch.from_numpy(data["ids"]["test"][:1].astype(np.int64))
        x64 = torch.from_numpy(data["ids"]["test"][:BATCH].astype(np.int64))
        reps1, reps64 = 200, 30
        t = time.time()
        for _ in range(reps1):
            model(x1)
        ms1 = (time.time() - t) / reps1 * 1000
        t = time.time()
        for _ in range(reps64):
            model(x64)
        ms64 = (time.time() - t) / reps64 / BATCH * 1000
    metrics["latency_ms_example_b1"] = round(ms1, 4)
    metrics["latency_ms_example_b64"] = round(ms64, 4)

    return metrics


def run_id(cfg: dict) -> str:
    parts = [cfg["dataset"]]
    if cfg["dataset"] == "synthetic":
        parts.append(cfg["regime"])
    parts += [cfg["arch"], cfg["size"], cfg["strategy"],
              f"frac{cfg.get('data_frac', 1.0):g}", f"seed{cfg.get('seed', 0)}"]
    return "_".join(parts)
