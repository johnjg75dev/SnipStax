#!/usr/bin/env python3
"""Aggregate all run JSONs into results/summary.csv, results/tables.md
and figures/*.png.  Run after the experiment suite completes."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

BASE = Path(__file__).parent
RUNS = BASE / "results" / "runs"
FIG = BASE / "figures"
RES = BASE / "results"

SIZE_ORDER = ["small", "med", "large"]
STRAT_ORDER = ["flat", "hier", "binary"]
STRAT_LABEL = {"flat": "flat 26-way", "hier": "sequential 2-step",
               "binary": "26 binary Qs"}
STRAT_STYLE = {"flat": ("#4c72b0", "o", "-"), "hier": ("#dd8452", "s", "--"),
               "binary": ("#55a868", "^", "-.")}
STAGE_KEYS = ["stage1_group_acc", "stage2_pos_acc", "test_acc_soft_decode",
              "err_rate_group_right", "err_rate_group_wrong",
              "pct_errors_from_group"]


def load() -> pd.DataFrame:
    rows = []
    for f in sorted(RUNS.glob("*.json")):
        d = json.loads(f.read_text())
        c = d["cfg"]
        row = {
            "run": f.stem,
            "dataset": c["dataset"],
            "regime": c.get("regime", ""),
            "arch": c["arch"],
            "size": c["size"],
            "strategy": c["strategy"],
            "data_frac": c.get("data_frac", 1.0),
            "seed": c.get("seed", 0),
            "acc": d["test_acc"],
            "f1": d["test_macro_f1"],
            "ece": d["test_ece"],
            "best_val": d["best_val_acc"],
            "steps_to_95": d.get("steps_to_95pct_best"),
            "steps_run": d["steps_run"],
            "train_time_s": d["train_time_s"],
            "params": d["n_params"],
            "head_params": d["head_params"],
            "lat_b1": d["latency_ms_example_b1"],
            "lat_b64": d["latency_ms_example_b64"],
        }
        for k in STAGE_KEYS:
            row[k] = d.get(k)
        rows.append(row)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# markdown helpers
# --------------------------------------------------------------------------- #
def md_table(df: pd.DataFrame, floatfmt: str = ".3f", index_label: str = "") -> str:
    cols = list(df.columns)
    if isinstance(df.index, pd.MultiIndex):
        inames = [n if n else f"idx{i}" for i, n in enumerate(df.index.names)]
    else:
        inames = [index_label or "index"]
    lines = []
    header = inames + [str(c) for c in cols]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] * len(header)) + "|")
    for _, r in df.iterrows():
        name = r.name if isinstance(r.name, tuple) else (r.name,)
        cells = [str(i) for i in name]
        for c in cols:
            v = r[c]
            if isinstance(v, float):
                cells.append("—" if np.isnan(v) else format(v, floatfmt))
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def fmt(x, nd=3):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"{x:.{nd}f}"


# --------------------------------------------------------------------------- #
# tables
# --------------------------------------------------------------------------- #
def build_tables(df: pd.DataFrame) -> str:
    out = ["# Result tables", ""]

    # ---- 1. full sweep: accuracy by regime ----
    for regime in ("aligned", "scrambled"):
        sub = df[(df.dataset == "synthetic") & (df.regime == regime)
                 & (df.data_frac == 1.0) & (df.seed == 0)]
        piv = (sub.pivot_table(index=["arch", "size"], columns="strategy",
                               values="acc", aggfunc="mean")
               .reindex(columns=STRAT_ORDER))
        piv["best"] = piv.max(axis=1).round(3)
        out.append(f"## Test accuracy — synthetic, {regime} regime "
                   "(full data, seed 0)")
        out.append("")
        out.append(md_table(piv, index_label="arch/size"))
        out.append("")

    # ---- 2. macro-F1 sweep (aligned) for completeness ----
    sub = df[(df.dataset == "synthetic") & (df.regime == "aligned")
             & (df.data_frac == 1.0) & (df.seed == 0)]
    piv = (sub.pivot_table(index=["arch", "size"], columns="strategy",
                           values="f1", aggfunc="mean")
           .reindex(columns=STRAT_ORDER))
    out.append("## Test macro-F1 — synthetic, aligned regime")
    out.append("")
    out.append(md_table(piv, index_label="arch/size"))
    out.append("")

    # ---- 3. minimum size ----
    lines = ["| regime | arch | strategy | min size (>=95% of best) | "
             "best acc | acc @ min size |", "|---|---|---|---|---|---|"]
    for regime in ("aligned", "scrambled"):
        for arch in ("mlp", "transformer"):
            for strat in STRAT_ORDER:
                sub = df[(df.dataset == "synthetic") & (df.regime == regime)
                         & (df.arch == arch) & (df.strategy == strat)
                         & (df.data_frac == 1.0) & (df.seed == 0)]
                if sub.empty:
                    continue
                sub = sub.set_index("size").reindex(SIZE_ORDER)
                best = sub["acc"].max()
                thr = 0.95 * best
                minsize, acc_at = None, None
                for s in SIZE_ORDER:
                    if not np.isnan(sub.loc[s, "acc"]) and sub.loc[s, "acc"] >= thr:
                        minsize, acc_at = s, sub.loc[s, "acc"]
                        break
                lines.append(
                    f"| {regime} | {arch} | {STRAT_LABEL[strat]} | "
                    f"{minsize or 'none'} | {fmt(best)} | {fmt(acc_at)} |")
    out.append("## Minimum size to reach 95% of that arm's best accuracy "
               "(synthetic, full data)")
    out.append("")
    out.extend(lines)
    out.append("")

    # ---- 4. seeds: mean ± std over 3 seeds (aligned, med) ----
    sub = df[(df.dataset == "synthetic") & (df.regime == "aligned")
             & (df["size"] == "med") & (df.data_frac == 1.0)]
    if sub.seed.nunique() > 1:
        g = sub.groupby(["arch", "strategy"])["acc"].agg(["mean", "std", "count"])
        g = g.reindex(pd.MultiIndex.from_product(
            [["mlp", "transformer"], STRAT_ORDER],
            names=["arch", "strategy"]))
        g["mean±std"] = [f"{m:.3f} ± {s:.3f}" if not np.isnan(s) else f"{m:.3f}"
                         for m, s in zip(g["mean"], g["std"])]
        out.append("## Seeds: test accuracy, mean ± std over "
                   f"{int(sub.seed.nunique())} seeds (aligned, med size)")
        out.append("")
        out.append(md_table(g[["mean±std", "count"]], index_label="arch/strategy"))
        out.append("")

    # ---- 5. data fraction ----
    sub = df[(df.dataset == "synthetic") & (df.regime == "aligned")
             & (df["size"] == "med") & (df.seed == 0)]
    piv = (sub.pivot_table(index=["data_frac", "arch"], columns="strategy",
                           values="acc", aggfunc="mean")
           .reindex(columns=STRAT_ORDER))
    out.append("## Sample efficiency: test accuracy vs training fraction "
               "(aligned, med size, seed 0)")
    out.append("")
    out.append(md_table(piv, index_label="frac/arch"))
    out.append("")

    # ---- 6. real data ----
    sub = df[df.dataset == "ewt"]
    piv_acc = (sub.pivot_table(index=["arch", "size"], columns="strategy",
                               values="acc", aggfunc="mean")
               .reindex(columns=STRAT_ORDER))
    piv_f1 = (sub.pivot_table(index=["arch", "size"], columns="strategy",
                              values="f1", aggfunc="mean")
              .reindex(columns=STRAT_ORDER))
    out.append("## Real data — UD English EWT XPOS (26 tags, test acc)")
    out.append("")
    out.append(md_table(piv_acc, index_label="arch/size"))
    out.append("")
    out.append("## Real data — UD English EWT XPOS (test macro-F1)")
    out.append("")
    out.append(md_table(piv_f1, index_label="arch/size"))
    out.append("")

    # ---- 7. convergence + calibration for headline ----
    sub = df[(df.dataset == "synthetic") & (df.regime == "aligned")
             & (df["size"] == "med") & (df.seed == 0) & (df.data_frac == 1.0)]
    conv = sub[["arch", "strategy", "steps_to_95", "steps_run",
                "train_time_s", "ece"]].set_index(["arch", "strategy"])
    conv = conv.reindex(pd.MultiIndex.from_product(
        [["mlp", "transformer"], STRAT_ORDER], names=["arch", "strategy"]))
    out.append("## Convergence & calibration (aligned, med, seed 0): "
               "steps to 95% of best val / steps run / wall time s / ECE")
    out.append("")
    out.append(md_table(conv, index_label="arch/strategy"))
    out.append("")

    # ---- 8. hierarchical diagnostics ----
    sub = df[(df.dataset == "synthetic") & (df.strategy == "hier")
             & (df.data_frac == 1.0) & (df.seed == 0)]
    diag = (sub.groupby(["regime", "arch", "size"])[
        ["acc", "stage1_group_acc", "stage2_pos_acc", "test_acc_soft_decode",
         "err_rate_group_right", "err_rate_group_wrong",
         "pct_errors_from_group"]].mean())
    out.append("## Sequential-arm diagnostics (hier): hard decode acc | "
               "stage-1 group acc | stage-2 pos acc | soft decode acc | "
               "err|grp right | err|grp wrong | %errors from stage-1")
    out.append("")
    out.append(md_table(diag, index_label="regime/arch/size"))
    out.append("")

    # ---- 9. decision budget summary ----
    out.append("## Decision budget per prediction")
    out.append("")
    out.append("| strategy | questions | options per question | "
               "max options in one question | fits 10-input limit? |")
    out.append("|---|---|---|---|---|")
    out.append("| flat 26-way | 1 | 26 | 26 | no |")
    out.append("| sequential 2-step | 2 | 9 then 2–3 | 9 | yes |")
    out.append("| 26 binary questions | 26 | 2 each | 2 | yes (but 26 prompts) |")
    out.append("")

    # ---- 10. params & latency ----
    sub = df[(df.dataset == "synthetic") & (df.regime == "aligned")
             & (df.strategy == "flat") & (df.data_frac == 1.0) & (df.seed == 0)]
    pl = sub[["arch", "size", "params", "lat_b1", "lat_b64"]].set_index(
        ["arch", "size"]).reindex(
        pd.MultiIndex.from_product([["mlp", "transformer"], SIZE_ORDER],
                                   names=["arch", "size"]))
    out.append("## Model cost (flat arm; hier/binary differ by <5% of params)")
    out.append("")
    out.append(md_table(pl, index_label="arch/size"))
    out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# figures
# --------------------------------------------------------------------------- #
def fig_sweep(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11, 7.5), sharey=True)
    for r, regime in enumerate(("aligned", "scrambled")):
        for c, arch in enumerate(("mlp", "transformer")):
            ax = axes[r][c]
            sub = df[(df.dataset == "synthetic") & (df.regime == regime)
                     & (df.arch == arch) & (df.data_frac == 1.0)
                     & (df.seed == 0)]
            for strat in STRAT_ORDER:
                s = sub[sub.strategy == strat].set_index("size").reindex(SIZE_ORDER)
                c, m, ls = STRAT_STYLE[strat]
                ax.plot(range(3), s["acc"], marker=m, ls=ls, color=c,
                        label=STRAT_LABEL[strat])
            ax.axhline(1 / 26, color="gray", ls=":", lw=1, label="chance 3.8%")
            ax.set_xticks(range(3), SIZE_ORDER)
            ax.set_title(f"{regime} · {arch}")
            ax.set_ylim(0, 1.02)
            ax.grid(alpha=0.3)
            if c == 0:
                ax.set_ylabel("test accuracy")
            if r == 1:
                ax.set_xlabel("model size")
    axes[0][0].legend(fontsize=8, loc="lower right")
    fig.suptitle("Accuracy by strategy, size, architecture and regime "
                 "(synthetic, full data)", fontsize=12)
    fig.tight_layout()
    fig.savefig(FIG / "fig_sweep_acc.png", dpi=140)
    plt.close(fig)


def fig_curves(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, arch in zip(axes, ("mlp", "transformer")):
        for strat in STRAT_ORDER:
            f = RUNS / (f"synthetic_aligned_{arch}_med_{strat}_frac1_seed0.json")
            if not f.exists():
                continue
            d = json.loads(f.read_text())
            xs = [c["step"] for c in d["curve"]]
            ys = [c["val_acc"] for c in d["curve"]]
            c, m, ls = STRAT_STYLE[strat]
            ax.plot(xs, ys, marker=m, ms=3, ls=ls, color=c,
                    label=STRAT_LABEL[strat])
        ax.set_title(arch)
        ax.set_xlabel("training step")
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("validation accuracy (hard decode)")
    axes[0].legend(fontsize=8)
    fig.suptitle("Learning curves — aligned regime, med size, seed 0",
                 fontsize=12)
    fig.tight_layout()
    fig.savefig(FIG / "fig_learning_curves.png", dpi=140)
    plt.close(fig)


def fig_datafrac(df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, arch in zip(axes, ("mlp", "transformer")):
        for strat in STRAT_ORDER:
            sub = df[(df.dataset == "synthetic") & (df.regime == "aligned")
                     & (df.arch == arch) & (df["size"] == "med")
                     & (df.seed == 0)].sort_values("data_frac")
            c, m, ls = STRAT_STYLE[strat]
            ax.plot(sub["data_frac"], sub["acc"], marker=m, ms=7, ls=ls,
                    color=c, label=STRAT_LABEL[strat])
        ax.set_xscale("log")
        ax.set_title(arch)
        ax.set_xlabel("fraction of training data")
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("test accuracy")
    axes[0].legend(fontsize=8)
    fig.suptitle("Sample efficiency — aligned, med size", fontsize=12)
    fig.tight_layout()
    fig.savefig(FIG / "fig_datafrac.png", dpi=140)
    plt.close(fig)


def fig_real(df: pd.DataFrame) -> None:
    sub = df[df.dataset == "ewt"]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    groups, x = [], 0
    ticks, labels = [], []
    width = 0.25
    for arch in ("mlp", "transformer"):
        for size in SIZE_ORDER[:2]:
            for i, strat in enumerate(STRAT_ORDER):
                v = sub[(sub.arch == arch) & (sub["size"] == size)
                        & (sub.strategy == strat)]["acc"]
                if v.empty:
                    continue
                ax.bar(x + i * width, v.mean(), width,
                       color=["#4c72b0", "#55a868", "#c44e52"][i])
                if strat == STRAT_ORDER[0]:
                    ticks.append(x + width)
                    labels.append(f"{arch}\n{size}")
            x += 3
    ax.axhline(1 / 26, color="gray", ls=":", lw=1)
    ax.set_xticks(ticks, labels)
    ax.set_ylabel("test accuracy")
    ax.set_title("UD English EWT XPOS (26 tags): accuracy by strategy "
                 "(blue=flat, green=sequential, red=binary)")
    ax.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    fig.savefig(FIG / "fig_real_ewt.png", dpi=140)
    plt.close(fig)


def fig_stages(df: pd.DataFrame) -> None:
    sub = df[(df.dataset == "synthetic") & (df.strategy == "hier")
             & (df["size"] == "med") & (df.seed == 0) & (df.data_frac == 1.0)]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    keys = ["stage1_group_acc", "stage2_pos_acc", "acc",
            "test_acc_soft_decode", "err_rate_group_wrong"]
    labels = ["stage-1\n(group)", "stage-2\n(pos)", "final\n(hard)",
              "final\n(soft)", "error rate\ngroup wrong"]
    x = np.arange(len(keys))
    width = 0.35
    for i, regime in enumerate(("aligned", "scrambled")):
        vals = sub[sub.regime == regime][keys].mean().values
        ax.bar(x + (i - 0.5) * width, vals, width, label=regime)
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1.05)
    ax.legend()
    ax.set_title("Sequential arm stage diagnostics (med size, mean over archs)")
    ax.grid(alpha=0.3, axis="y")
    fig.tight_layout()
    fig.savefig(FIG / "fig_stage_diagnostics.png", dpi=140)
    plt.close(fig)


def main() -> None:
    FIG.mkdir(exist_ok=True)
    df = load()
    if df.empty:
        raise SystemExit("no run JSONs found")
    df.to_csv(RES / "summary.csv", index=False)
    (RES / "tables.md").write_text(build_tables(df))
    fig_sweep(df)
    fig_curves(df)
    fig_datafrac(df)
    fig_real(df)
    fig_stages(df)
    print(f"loaded {len(df)} runs -> results/summary.csv, results/tables.md, "
          f"5 figures in figures/")


if __name__ == "__main__":
    main()
