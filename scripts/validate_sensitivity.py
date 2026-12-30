"""V6 -- Global (Sobol) sensitivity of the Baseline restart fuse-stress.

The impact tornado on the Credibility page is a one-at-a-time (OAT) view: it moves
each input alone and misses interactions. This is the GLOBAL complement -- a Sobol
variance decomposition (SALib) over the physical inputs, reporting which actually
drive the Baseline worst-phase fuse-stress: the peak phase current as a multiple
of the fuse rating (worst_phase_peak_pu / fuse_tightness), i.e. the x-value on the
fuse time-current curve that decides whether the restart blows the fuse.

Reports first-order (S1) and total (ST) indices with 95% CIs. No engine constant
is changed; SALib is a dev-only dependency -- the app just reads the JSON.

    python scripts/validate_sensitivity.py [--n 256] [--reps 3] [--workers 16]
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from SALib.analyze import sobol as sobol_analyze
from SALib.sample import sobol as sobol_sample

OUT = Path(__file__).resolve().parents[1] / "validation"

# Inputs + bounds (min/max of the app's SWEEP_RANGES), the physical drivers of
# the restart surge and the fuse rating.
NAMES = ["ambient_peak_c", "fuse_tightness", "ac_penetration", "outage_minutes",
         "nameplate_kva", "vulnerable_fraction"]
LABELS = {"ambient_peak_c": "ambient peak (C)", "fuse_tightness": "fuse tightness",
          "ac_penetration": "AC penetration", "outage_minutes": "outage length",
          "nameplate_kva": "transformer kVA", "vulnerable_fraction": "vulnerable share"}
BOUNDS = [[34.0, 46.0], [0.80, 1.30], [0.20, 1.00], [30.0, 240.0], [120.0, 240.0], [0.00, 0.30]]


def _stress_task(args):
    """Mean Baseline fuse-stress (peak phase current / fuse rating) for one input
    vector, averaged over a few device draws to damp per-trial ownership noise."""
    vec, reps = args
    from engine.config import Config, ControllerMode
    from engine.simulation import run_trial
    amb, ft, ac, outg, kva, vuln = vec
    cfg = Config(mode=ControllerMode.BASELINE, use_reactance=True, model_inrush=True,
                 fuse_iec_gg=True, seed=7, ambient_peak_c=float(amb), fuse_tightness=float(ft),
                 ac_penetration=float(ac), outage_minutes=int(round(outg)),
                 nameplate_kva=float(kva), vulnerable_fraction=float(vuln))
    vals = [float(run_trial(cfg, trial_index=k).phase_load_pu.max()) / float(ft) for k in range(reps)]
    return float(np.mean(vals))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=256, help="Saltelli base sample (power of 2)")
    ap.add_argument("--reps", type=int, default=3, help="device draws averaged per sample")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()

    problem = {"num_vars": len(NAMES), "names": NAMES, "bounds": BOUNDS}
    X = sobol_sample.sample(problem, args.n, calc_second_order=False, seed=7)
    tasks = [(tuple(row), args.reps) for row in X]
    print(f"Sobol: {len(X)} samples x {args.reps} reps = {len(X)*args.reps} Baseline trials "
          f"over {len(NAMES)} inputs ({args.workers} workers)...")
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        Y = np.array(list(ex.map(_stress_task, tasks, chunksize=8)))

    Si = sobol_analyze.analyze(problem, Y, calc_second_order=False, print_to_console=False)
    order = np.argsort(Si["ST"])[::-1]
    print(f"\nBaseline fuse-stress over the envelope: mean {Y.mean():.2f}x, "
          f"range {Y.min():.2f}-{Y.max():.2f}x fuse rating (blows above ~1.5-2x)\n")
    print(f"{'input':<20}{'S1':>8}{'ST':>8}{'ST 95% CI':>12}")
    for i in order:
        print(f"{LABELS[NAMES[i]]:<20}{Si['S1'][i]:>8.3f}{Si['ST'][i]:>8.3f}{Si['ST_conf'][i]:>12.3f}")

    report = {
        "n_base": args.n, "reps": args.reps, "n_samples": int(len(X)),
        "output": "Baseline worst-phase fuse-stress (peak phase current / fuse rating)",
        "stress_mean": float(Y.mean()), "stress_min": float(Y.min()), "stress_max": float(Y.max()),
        "inputs": [
            {"name": NAMES[i], "label": LABELS[NAMES[i]],
             "S1": float(Si["S1"][i]), "S1_conf": float(Si["S1_conf"][i]),
             "ST": float(Si["ST"][i]), "ST_conf": float(Si["ST_conf"][i])}
            for i in order
        ],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "v6_sensitivity.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT / 'v6_sensitivity.json'}")


if __name__ == "__main__":
    main()
