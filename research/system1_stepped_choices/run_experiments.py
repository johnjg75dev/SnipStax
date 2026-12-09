#!/usr/bin/env python3
"""Run experiment suites and write one JSON per run into results/runs/.

Suites
------
sweep    : synthetic {aligned, scrambled} x {mlp, transformer} x
           {small, med, large} x {flat, hier, binary}          (36 runs)
real     : UD English EWT x {mlp, transformer} x {small, med} x
           {flat, hier, binary}                                 (12 runs)
seeds    : extra seeds (1, 2) for the headline medium configs     (12 runs)
datafrac : 10% training data, headline medium configs              (6 runs)

Usage:  python run_experiments.py --suite sweep [--force] [--max N]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from train_lib import run_id, train_and_eval

BASE = Path(__file__).parent
RUNS = BASE / "results" / "runs"

STRATEGIES = ["flat", "hier", "binary"]
ARCHS = ["mlp", "transformer"]
SIZES = ["small", "med", "large"]


def _cfg(**kw) -> dict:
    cfg = {
        "dataset": "synthetic", "regime": "aligned", "arch": "mlp",
        "size": "small", "strategy": "flat", "data_frac": 1.0, "seed": 0,
    }
    cfg.update(kw)
    return cfg


def suites() -> dict[str, list[dict]]:
    sweep = [
        _cfg(regime=r, arch=a, size=s, strategy=t)
        for r in ("aligned", "scrambled")
        for a in ARCHS for s in SIZES for t in STRATEGIES
    ]
    real = [
        _cfg(dataset="ewt", arch=a, size=s, strategy=t)
        for a in ARCHS for s in ("small", "med") for t in STRATEGIES
    ]
    seeds = [
        _cfg(regime="aligned", arch=a, size="med", strategy=t, seed=sd)
        for a in ARCHS for t in STRATEGIES for sd in (1, 2)
    ]
    datafrac = [
        _cfg(regime="aligned", arch=a, size="med", strategy=t, data_frac=frac)
        for a in ARCHS for t in STRATEGIES for frac in (0.1, 0.02)
    ]
    return {"sweep": sweep, "real": real, "seeds": seeds,
            "datafrac": datafrac, "all": sweep + real + seeds + datafrac}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="all",
                    choices=list(suites().keys()))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--max", type=int, default=None,
                    help="cap number of runs (debugging)")
    ap.add_argument("--filter", default=None,
                    help="substring filter on run id")
    args = ap.parse_args()

    RUNS.mkdir(parents=True, exist_ok=True)
    cfgs = suites()[args.suite]
    if args.filter:
        cfgs = [c for c in cfgs if args.filter in run_id(c)]
    if args.max:
        cfgs = cfgs[:args.max]

    n_done = n_skip = 0
    for i, cfg in enumerate(cfgs, 1):
        rid = run_id(cfg)
        out = RUNS / f"{rid}.json"
        if out.exists() and not args.force:
            n_skip += 1
            continue
        print(f"[{i}/{len(cfgs)}] {rid} ...", flush=True)
        metrics = train_and_eval(cfg)
        out.write_text(json.dumps(metrics, indent=2))
        n_done += 1
        extra = ""
        if "stage1_group_acc" in metrics:
            extra = (f" g={metrics['stage1_group_acc']}"
                     f" p={metrics['stage2_pos_acc']}"
                     f" soft={metrics['test_acc_soft_decode']}")
        print(f"    acc={metrics['test_acc']:.4f}"
              f" val={metrics['best_val_acc']:.4f}"
              f" f1={metrics['test_macro_f1']:.4f}"
              f" steps={metrics['steps_run']}"
              f" t={metrics['train_time_s']}s"
              f" params={metrics['n_params']}{extra}", flush=True)

    print(f"done: {n_done} new, {n_skip} skipped (suite={args.suite})")
    sys.exit(0)


if __name__ == "__main__":
    main()
