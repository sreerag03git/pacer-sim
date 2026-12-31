"""V1 -- Statistical hardening of the headline blow-out rates.

Re-runs the committed headline scenario (engine.precompute.DEFAULT_DEMO) across
many independent seeds at high trial count, pools the results, and reports the
pooled rate, its exact (Clopper-Pearson) 95% interval, and the spread across
seeds -- plus a convergence trace (rate + interval vs cumulative trials) to show
the estimate has flattened.

Honest emergent numbers: nothing here is tuned to a target. Whatever the pooled
rate is, that is what we report.

    python scripts/validate_statistics.py            # full: 10 seeds x 1000 trials
    python scripts/validate_statistics.py --quick    # smoke: 2 seeds x 20 trials
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root -> import engine

import numpy as np

from engine.config import ControllerMode
from engine.precompute import DEFAULT_DEMO
from engine.simulation import run_trial
from engine.stats import clopper_pearson

SEEDS = [7, 8, 9, 10, 11, 12, 13, 14, 15, 16]  # 7 is the committed headline seed
TRIALS = 1000
MODES = [ControllerMode.BASELINE, ControllerMode.PACER, ControllerMode.PACER_BEACON]
COLOR = {"baseline": "#C0373E", "pacer": "#3B6D11", "pacer_beacon": "#317568"}
LABEL = {"baseline": "Baseline", "pacer": "PACER only", "pacer_beacon": "PACER + Beacon"}
OUT = Path(__file__).resolve().parents[1] / "validation"


def _run_one(task: tuple[int, str, int]) -> tuple[int, str, int, bool, float]:
    """Worker: one trial of one mode at one (seed, trial_index). Process-safe --
    the engine seeds each trial from SeedSequence([seed, trial_index, 0])."""
    seed, mode_value, i = task
    cfg = replace(DEFAULT_DEMO, seed=seed).with_mode(ControllerMode(mode_value))
    r = run_trial(cfg, trial_index=i)
    return seed, mode_value, i, bool(r.blew), float(r.peak_pu)


def _convergence(seq: np.ndarray) -> dict:
    """Running rate + exact 95% interval vs cumulative trial count, sampled at a
    set of n (dense early, where it moves; sparse later) to keep the file small."""
    cum = np.cumsum(seq)
    n_total = len(seq)
    dense = min(200, n_total)
    idx = np.unique(np.concatenate([
        np.arange(1, dense + 1),
        np.linspace(dense, n_total, 300).astype(int),
    ]))
    rate, lo, hi = [], [], []
    for nn in idx:
        k = int(cum[nn - 1])
        ci = clopper_pearson(k, int(nn))
        rate.append(k / nn)
        lo.append(ci.low)
        hi.append(ci.high)
    return {"n": idx.tolist(), "rate": rate, "ci_low": lo, "ci_high": hi}


def _figure(report: dict):
    import plotly.graph_objects as go  # parent-only; keep the spawned workers lean
    fig = go.Figure()
    for mv in ("baseline", "pacer", "pacer_beacon"):
        c = report["modes"][mv]["convergence"]
        n = c["n"]
        col = COLOR[mv]
        fig.add_trace(go.Scatter(
            x=n + n[::-1], y=[h * 100 for h in c["ci_high"]] + [lo * 100 for lo in c["ci_low"]][::-1],
            fill="toself", fillcolor=col, opacity=0.12, line=dict(width=0),
            hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(
            x=n, y=[r * 100 for r in c["rate"]], mode="lines", name=LABEL[mv],
            line=dict(color=col, width=2.2)))
    fig.add_hline(y=1.0, line=dict(color="#8A8A8A", width=1, dash="dot"),
                  annotation_text="1% claim threshold", annotation_position="top right")
    fig.update_xaxes(type="log", title="cumulative trials (pooled across seeds)")
    fig.update_yaxes(title="fuse blow-out rate (%)", rangemode="tozero")
    fig.update_layout(
        title=f"V1 convergence -- headline scenario, {len(report['seeds'])} seeds "
              f"x {report['trials_per_seed']} trials, exact 95% interval",
        template="plotly_white", height=560, width=960,
        legend=dict(orientation="h", y=1.08, x=0))
    return fig


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # flush progress as it runs (background task)
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="2 seeds x 20 trials smoke test")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()
    seeds = SEEDS[:2] if args.quick else SEEDS
    trials = 20 if args.quick else TRIALS

    tasks = [(s, m.value, i) for s in seeds for m in MODES for i in range(trials)]
    print(f"V1: {len(seeds)} seeds x {trials} trials x {len(MODES)} modes "
          f"= {len(tasks)} trial-runs, {args.workers} workers")
    t0 = time.time()
    rows: list[tuple] = []
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for n, out in enumerate(ex.map(_run_one, tasks, chunksize=8), 1):
            rows.append(out)
            if n % 2000 == 0:
                print(f"  {n}/{len(tasks)}  ({(time.time() - t0) / 60:.1f} min)")
    dt = time.time() - t0
    print(f"compute done in {dt / 60:.1f} min")

    blew = {m.value: {s: np.zeros(trials, dtype=bool) for s in seeds} for m in MODES}
    peak = {m.value: {s: np.zeros(trials) for s in seeds} for m in MODES}
    for seed, mv, i, b, pk in rows:
        blew[mv][seed][i] = b
        peak[mv][seed][i] = pk

    report = {
        "scenario": "DEFAULT_DEMO (four-wire load flow + inrush + IEC 60269 gG, "
                    "200 homes / 160 kVA / 42 C / 120-min outage)",
        "scenario_key": list(DEFAULT_DEMO.key()),
        "seeds": seeds, "trials_per_seed": trials, "pooled_n_per_mode": trials * len(seeds),
        "runtime_min": round(dt / 60, 2), "modes": {},
    }
    for m in MODES:
        mv = m.value
        per_seed_counts = [int(blew[mv][s].sum()) for s in seeds]
        per_seed_rates = [c / trials for c in per_seed_counts]
        pooled_k = sum(per_seed_counts)
        pooled_n = trials * len(seeds)
        ci = clopper_pearson(pooled_k, pooled_n)
        seq = np.concatenate([blew[mv][s] for s in seeds])
        report["modes"][mv] = {
            "label": LABEL[mv],
            "pooled_blowouts": pooled_k, "pooled_n": pooled_n,
            "pooled_rate": pooled_k / pooled_n,
            "ci95_low": ci.low, "ci95_high": ci.high,
            "per_seed_blowouts": per_seed_counts,
            "per_seed_rates": per_seed_rates,
            "seed_rate_min": min(per_seed_rates), "seed_rate_max": max(per_seed_rates),
            "seed_rate_mean": float(np.mean(per_seed_rates)),
            "seed_rate_std": float(np.std(per_seed_rates)),
            "mean_peak_pu": float(np.mean([peak[mv][s].mean() for s in seeds])),
            "convergence": _convergence(seq),
        }

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "v1_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    _figure(report).write_html(str(OUT / "v1_convergence.html"), include_plotlyjs="cdn")

    print("\n=== V1 pooled results ===")
    for mv in ("baseline", "pacer", "pacer_beacon"):
        r = report["modes"][mv]
        print(f"{r['label']:16s} {r['pooled_blowouts']:6d}/{r['pooled_n']}  "
              f"rate {r['pooled_rate'] * 100:7.3f}%  "
              f"95% CI [{r['ci95_low'] * 100:.3f}%, {r['ci95_high'] * 100:.3f}%]  "
              f"seed spread [{r['seed_rate_min'] * 100:.2f}%, {r['seed_rate_max'] * 100:.2f}%]")
    print(f"\nwrote {OUT / 'v1_results.json'} and {OUT / 'v1_convergence.html'}")


if __name__ == "__main__":
    main()
