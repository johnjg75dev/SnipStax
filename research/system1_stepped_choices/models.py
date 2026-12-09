#!/usr/bin/env python3
"""Encoders + answer-selection strategy heads.

All strategies share the *same* encoder; only the output head and the
decoding rule differ.  Three strategies are implemented:

* ``flat``    - one question with 26 options (A-Z), single 26-way softmax.
* ``hier``    - sequential two-step choice with <=10 inputs per question:
                Q1 picks the alphabetical group (9 options: A-C, D-F, ...,
                Y-Z), Q2 picks the letter within that group (<=3 options).
                Training: CE(group) + CE(position).  Decoding:
                  * hard: argmax group, then argmax position  (the user's
                    sequential protocol - the second question is asked given
                    the first selection)
                  * soft: P(letter) = P(group) * P(position)  (hierarchical
                    softmax decoding; reported as a diagnostic)
* ``binary``  - 26 independent yes/no questions, one per letter
                (26 sigmoid outputs trained with BCE), answer = argmax.
"""

from __future__ import annotations

import math

import torch
import torch.nn as nn
import torch.nn.functional as F

N_LETTERS = 26
N_GROUPS = 9
GROUP_SIZES = [3] * 8 + [2]   # A-C ... Y-Z


# --------------------------------------------------------------------------- #
# Encoders
# --------------------------------------------------------------------------- #
class MLPEncoder(nn.Module):
    """Bag-of-words encoder: mean-pooled embeddings + 2 hidden layers."""

    def __init__(self, vocab_size: int, d_model: int, hidden: int, pad_id: int = 0):
        super().__init__()
        self.emb = nn.Embedding(vocab_size, d_model, padding_idx=pad_id)
        self.fc1 = nn.Linear(d_model, hidden)
        self.fc2 = nn.Linear(hidden, hidden)
        self.out_dim = hidden
        self.pad_id = pad_id

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        mask = (x != self.pad_id).unsqueeze(-1).float()
        h = (self.emb(x) * mask).sum(1) / mask.sum(1).clamp(min=1.0)
        h = F.gelu(self.fc1(h))
        h = F.gelu(self.fc2(h))
        return h


class TransformerEncoder(nn.Module):
    """Small pre-norm bidirectional transformer with mean pooling."""

    def __init__(
        self,
        vocab_size: int,
        d_model: int,
        n_layers: int,
        n_heads: int,
        ffn_dim: int,
        max_len: int = 64,
        pad_id: int = 0,
        dropout: float = 0.0,
    ):
        super().__init__()
        self.emb = nn.Embedding(vocab_size, d_model, padding_idx=pad_id)
        self.pos = nn.Embedding(max_len, d_model)
        self.layers = nn.ModuleList()
        for _ in range(n_layers):
            self.layers.append(
                nn.ModuleDict({
                    "ln1": nn.LayerNorm(d_model),
                    "attn": nn.MultiheadAttention(
                        d_model, n_heads, dropout=dropout, batch_first=True),
                    "ln2": nn.LayerNorm(d_model),
                    "ff": nn.Sequential(
                        nn.Linear(d_model, ffn_dim),
                        nn.GELU(),
                        nn.Dropout(dropout),
                        nn.Linear(ffn_dim, d_model),
                    ),
                })
            )
        self.ln_f = nn.LayerNorm(d_model)
        self.out_dim = d_model
        self.pad_id = pad_id
        self.max_len = max_len

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, t = x.shape
        pos_ids = torch.arange(t, device=x.device).clamp(max=self.max_len - 1)
        h = self.emb(x) + self.pos(pos_ids)[None, :, :]
        key_padding = x == self.pad_id
        for layer in self.layers:
            a, _ = layer["attn"](layer["ln1"](h), layer["ln1"](h), layer["ln1"](h),
                                 key_padding_mask=key_padding, need_weights=False)
            h = h + a
            h = h + layer["ff"](layer["ln2"](h))
        h = self.ln_f(h)
        mask = (~key_padding).unsqueeze(-1).float()
        return (h * mask).sum(1) / mask.sum(1).clamp(min=1.0)


# --------------------------------------------------------------------------- #
# Strategy model = encoder + head
# --------------------------------------------------------------------------- #
class StrategyModel(nn.Module):
    def __init__(self, encoder: nn.Module, strategy: str):
        super().__init__()
        assert strategy in ("flat", "hier", "binary")
        self.encoder = encoder
        self.strategy = strategy
        f = encoder.out_dim
        if strategy in ("flat", "binary"):
            self.head = nn.Linear(f, N_LETTERS)
        else:  # hier
            self.head_g = nn.Linear(f, N_GROUPS)
            self.head_p = nn.Linear(f, 3)

    def forward(self, x: torch.Tensor) -> dict[str, torch.Tensor]:
        feats = self.encoder(x)
        if self.strategy == "hier":
            return {"group": self.head_g(feats), "pos": self.head_p(feats)}
        return {"letter": self.head(feats)}


def count_params(model: nn.Module) -> tuple[int, int]:
    """(total params, head-only params)."""
    head_ids = set()
    for name, _ in model.named_parameters():
        if name.startswith("head"):
            head_ids.add(name)
    total = sum(p.numel() for p in model.parameters())
    head = sum(p.numel() for n, p in model.named_parameters() if n in head_ids)
    return total, head


def build_model(cfg: dict, vocab_size: int, pad_id: int = 0) -> StrategyModel:
    arch, size = cfg["arch"], cfg["size"]
    if arch == "mlp":
        dims = {"small": (64, 256), "med": (128, 512), "large": (256, 1024)}
        d, h = dims[size]
        enc = MLPEncoder(vocab_size, d, h, pad_id=pad_id)
    else:  # transformer
        dims = {
            "small": (64, 2, 2, 256),
            "med": (128, 3, 4, 512),
            "large": (192, 4, 6, 768),
        }
        d, L, nh, ffn = dims[size]
        enc = TransformerEncoder(vocab_size, d, L, nh, ffn,
                                 max_len=cfg.get("max_len", 64), pad_id=pad_id)
    return StrategyModel(enc, cfg["strategy"])


# --------------------------------------------------------------------------- #
# Loss
# --------------------------------------------------------------------------- #
def compute_loss(
    logits: dict[str, torch.Tensor],
    batch: dict[str, torch.Tensor],
    strategy: str,
) -> torch.Tensor:
    if strategy == "flat":
        return F.cross_entropy(logits["letter"], batch["letter"])
    if strategy == "hier":
        return (F.cross_entropy(logits["group"], batch["group"])
                + F.cross_entropy(logits["pos"], batch["pos"]))
    # binary: 26 independent yes/no questions
    target = F.one_hot(batch["letter"], N_LETTERS).float()
    return F.binary_cross_entropy_with_logits(logits["letter"], target)


# --------------------------------------------------------------------------- #
# Decoding
# --------------------------------------------------------------------------- #
@torch.no_grad()
def decode(logits: dict[str, torch.Tensor], strategy: str,
           hard: bool = True) -> torch.Tensor:
    """Return predicted letter indices (B,)."""
    if strategy == "flat":
        return logits["letter"].argmax(-1)
    if strategy == "binary":
        # argmax sigmoid == argmax logit (monotone); 26 yes/no questions
        return logits["letter"].argmax(-1)
    g_logits, p_logits = logits["group"], logits["pos"]
    if hard:
        g = g_logits.argmax(-1)
        p = p_logits.clone()
        # group 8 is Y-Z (only 2 letters): mask the invalid 3rd option
        p[g == 8, 2] = float("-inf")
        p = p.argmax(-1)
        return 3 * g + p
    # soft: P(letter) = P(group) * P(position)  (hierarchical softmax)
    pg = F.softmax(g_logits, -1)                       # (B, 9)
    pp = F.softmax(p_logits, -1)                       # (B, 3)
    joint = pg.unsqueeze(2) * pp.unsqueeze(1)          # (B, 9, 3) -> 27 cells
    joint = joint.reshape(-1, 27)[:, :N_LETTERS]       # drop invalid Y-Z+1 cell
    return joint.argmax(-1)


@torch.no_grad()
def letter_probs(logits: dict[str, torch.Tensor], strategy: str) -> torch.Tensor:
    """Normalized distribution over the 26 letters (for ECE / confidence)."""
    if strategy == "flat":
        return F.softmax(logits["letter"], -1)
    if strategy == "binary":
        s = torch.sigmoid(logits["letter"])
        return s / s.sum(-1, keepdim=True).clamp(min=1e-12)
    pg = F.softmax(logits["group"], -1)
    pp = F.softmax(logits["pos"], -1)
    joint = (pg.unsqueeze(2) * pp.unsqueeze(1)).reshape(-1, 27)[:, :N_LETTERS]
    return joint / joint.sum(-1, keepdim=True).clamp(min=1e-12)


def build_optimizer(model: nn.Module, cfg: dict) -> torch.optim.Optimizer:
    lr = 3e-3 if cfg["arch"] == "mlp" else 1e-3
    return torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
