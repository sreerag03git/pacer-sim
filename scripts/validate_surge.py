"""V2 -- Restart surge (CLPU) vs measured cold-load-pickup.

Runs the Baseline controller on the headline scenario with the fuse HELD (a 10x
fuse that never blows) so the post-restoration demand curve is not truncated by a
blow-out -- the demand is identical to the real run up to the blow; holding the
fuse only lets the full surge-and-decay be observed. Then fits the model's OWN
overshoot a and exponential decay time constant tau and compares to measured CLPU.

Base reconciliation (the key caveat): measured CLPU overshoot is relative to
pre-outage NORMAL demand, not transformer rating. a = peak/normal - 1. Here the
feeder normally runs near rating (overloaded transformer), so per-rating and
per-normal nearly coincide -- which is why a "~2x rating" surge is an a~1 overshoot.

Measured bands (source map, cited):
  overshoot a : 0.4-2.4 (peak 1.4-3.4x normal); ~2x (a~1) typical; a=2.5 "beyond measured"
                [Survey; energies-15-07675 (31 events, mean a~0.6); 1810.05734v2 (19 outages)]
  decay tau   : ~5-20 min (median 9-12)  [energies-15-07675 Table 1; Survey "~half hour to normal"]

    python scripts/validate_surge.py [--trials N]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from engine.config import Config, ControllerMode, HeatwavePreset
from engine.simulation import run_trial

OUT = Path(__file__).resolve().parents[1] / "validation"

# measured bands
A_BAND = (0.4, 2.4)
TAU_BAND = (5.0, 20.0)


def plateau_end(curve, pk_idx):
    """Last index of the flat peak plateau (controller lockstep) before decay begins."""
    pk = curve[pk_idx]
    t = pk_idx
    while t + 1 < len(curve) and curve[t + 1] >= 0.999 * pk:
        t += 1
    return t


def decay_fit2(t, y, asymptote):
    """Fit y = A + B1*exp(-(t-t0)/tau1) + B2*exp(-(t-t0)/tau2) -- a bimodal decay:
    tau1 fast (diversification), tau2 slow (thermal/reservoir catch-up). The model's
    CLPU decay is not single-exponential, so a single tau is ill-posed (it spans a
    plateau + two phases); the two constants bracket the measured single-tau."""
    from scipy.optimize import least_squares

    t0 = t[0]
    amp = max(float(y[0] - asymptote), 1e-3)

    def resid(p):
        A, B1, tau1, B2, tau2 = p
        return A + B1 * np.exp(-(t - t0) / tau1) + B2 * np.exp(-(t - t0) / tau2) - y

    sol = least_squares(resid, [asymptote, amp * 0.4, 4.0, amp * 0.6, 30.0],
                        bounds=([0.0, 0.0, 1.0, 0.0, 12.0], [np.inf, np.inf, 12.0, np.inf, 180.0]))
    A, B1, tau1, B2, tau2 = sol.x
    rms = float(np.sqrt(np.mean(resid(sol.x) ** 2)))
    return {"A": float(A), "B1": float(B1), "tau1": float(tau1), "B2": float(B2),
            "tau2": float(tau2), "rms": rms, "t0": float(t0)}


def recovery_times(curve, pk_idx, normal):
    """Fit-free descriptors: minutes from the peak to half- and 95%-recovery toward
    normal, and the effective single-tau implied by the half-recovery time."""
    peak = float(curve[pk_idx])
    span = peak - normal
    half, rec95 = normal + 0.5 * span, normal + 0.05 * span

    def first_below(level):
        idx = np.where(curve[pk_idx:] <= level)[0]
        return int(idx[0]) if len(idx) else None

    th, tr = first_below(half), first_below(rec95)
    return {"t_half_min": th, "t_rec95_min": tr,
            "tau_eff_from_half_min": (th / np.log(2) if th else None)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=40)
    args = ap.parse_args()

    # Headline physics (DEFAULT_DEMO), Baseline controller, fuse held (10x -> never blows).
    cfg = Config(mode=ControllerMode.BASELINE, use_reactance=True, model_inrush=True,
                 fuse_iec_gg=True, heatwave=HeatwavePreset.HOT, seed=7, fuse_tightness=10.0)
    r0 = cfg.outage_start          # 180
    rr = cfg.restore_minute        # 300
    T = cfg.total_minutes          # 540

    agg = np.zeros(T)
    worst = np.zeros(T)
    a_agg, a_worst, blew_any = [], [], 0
    for i in range(args.trials):
        r = run_trial(cfg, trial_index=i)
        wp = r.phase_load_pu.max(axis=1)
        agg += r.load_pu
        worst += wp
        blew_any += int(r.blew)
        # per-trial overshoot on the NORMAL base (pre-outage mean over [r0-30, r0])
        n_agg = float(r.load_pu[r0 - 30:r0].mean())
        n_wp = float(wp[r0 - 30:r0].mean())
        p_agg = float(r.load_pu[rr:rr + 60].max())
        p_wp = float(wp[rr:rr + 60].max())
        a_agg.append(p_agg / n_agg - 1.0)
        a_worst.append(p_wp / n_wp - 1.0)
    agg /= args.trials
    worst /= args.trials
    a_agg = np.array(a_agg)
    a_worst = np.array(a_worst)

    # averaged-curve normal / peak / peak-minute
    norm_agg = float(agg[r0 - 30:r0].mean())
    norm_wp = float(worst[r0 - 30:r0].mean())
    tpk_agg = rr + int(np.argmax(agg[rr:rr + 60]))
    tpk_wp = rr + int(np.argmax(worst[rr:rr + 60]))
    pk_agg = float(agg[tpk_agg])
    pk_wp = float(worst[tpk_wp])

    # decay: the curve is a plateau (controller lockstep) + bimodal relaxation, so fit
    # a double exponential from the plateau end and also report fit-free recovery times.
    pe_w, pe_a = plateau_end(worst, tpk_wp), plateau_end(agg, tpk_agg)
    win = 90
    tt = np.arange(pe_w, min(pe_w + win, T), dtype=float)
    fit_w = decay_fit2(tt, worst[pe_w:pe_w + len(tt)], norm_wp)
    rec_w = recovery_times(worst, pe_w, norm_wp)
    tt_a = np.arange(pe_a, min(pe_a + win, T), dtype=float)
    fit_a = decay_fit2(tt_a, agg[pe_a:pe_a + len(tt_a)], norm_agg)
    rec_a = recovery_times(agg, pe_a, norm_agg)

    def band(x, lo, hi):
        if x is None:
            return "n/a"
        return "in band" if lo <= x <= hi else ("above" if x > hi else "below")

    print(f"held-fuse Baseline, {args.trials} trials, blow-outs while held = {blew_any} (expect 0)\n")
    print("overshoot a = peak/normal - 1   (measured band 0.4-2.4; ~1 typical; a=2.5 beyond measured)")
    print(f"  worst-phase : normal {norm_wp:.3f}  peak {pk_wp:.3f}  a={pk_wp/norm_wp-1:.3f}  "
          f"(per-trial {a_worst.mean():.3f} +/- {a_worst.std():.3f})  -> {band(a_worst.mean(), *A_BAND)}")
    print(f"  aggregate   : normal {norm_agg:.3f}  peak {pk_agg:.3f}  a={pk_agg/norm_agg-1:.3f}  "
          f"(per-trial {a_agg.mean():.3f} +/- {a_agg.std():.3f})  -> {band(a_agg.mean(), *A_BAND)}")
    print(f"\ndecay (measured single-tau 9-12 min; survey '~half hour to normal')")
    print(f"  model decay is bimodal (not single-exponential); double-exp fit gives two constants:")
    print(f"  worst-phase : tau_fast={fit_w['tau1']:.1f}  tau_slow={fit_w['tau2']:.1f} min  rms={fit_w['rms']:.4f}  "
          f"| half-recovery {rec_w['t_half_min']} min  95% by {rec_w['t_rec95_min']} min  tau_eff~{rec_w['tau_eff_from_half_min']:.1f}")
    print(f"  aggregate   : tau_fast={fit_a['tau1']:.1f}  tau_slow={fit_a['tau2']:.1f} min  rms={fit_a['rms']:.4f}  "
          f"| half-recovery {rec_a['t_half_min']} min  95% by {rec_a['t_rec95_min']} min  tau_eff~{rec_a['tau_eff_from_half_min']:.1f}")

    # plot averaged curves + double-exp decay overlay (worst-phase)
    import plotly.graph_objects as go
    mins = np.arange(T)
    dec_w = fit_w["A"] + fit_w["B1"] * np.exp(-(tt - tt[0]) / fit_w["tau1"]) + fit_w["B2"] * np.exp(-(tt - tt[0]) / fit_w["tau2"])
    fig = go.Figure()
    fig.add_vrect(x0=r0, x1=rr, fillcolor="#C0373E", opacity=0.07, line_width=0, annotation_text="outage")
    fig.add_trace(go.Scatter(x=mins, y=worst, name="worst-phase load (held)", line=dict(color="#C0373E", width=2.2)))
    fig.add_trace(go.Scatter(x=mins, y=agg, name="aggregate load (held)", line=dict(color="#317568", width=2.2)))
    fig.add_trace(go.Scatter(x=tt, y=dec_w,
                             name=f"double-exp fit (tau_fast={fit_w['tau1']:.1f}, tau_slow={fit_w['tau2']:.1f} min)",
                             line=dict(color="#141414", width=1.2, dash="dot")))
    fig.add_hline(y=norm_wp, line=dict(color="#C0373E", width=1, dash="dash"),
                  annotation_text=f"worst normal {norm_wp:.2f}")
    fig.update_layout(title="V2 -- CLPU surge (Baseline, fuse held): model curve + bimodal decay fit",
                      xaxis_title="minute", yaxis_title="load (x rating / x per-phase rating)",
                      template="plotly_white", height=540, width=960,
                      legend=dict(orientation="h", y=1.12, x=0))
    OUT.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(OUT / "v2_surge_curve.html"), include_plotlyjs="cdn")

    report = {
        "trials": args.trials, "blew_while_held": blew_any,
        "worst_phase": {"normal": norm_wp, "peak": pk_wp, "a_curve": pk_wp / norm_wp - 1,
                        "a_pertrial_mean": float(a_worst.mean()), "a_pertrial_std": float(a_worst.std()),
                        "decay": fit_w, "recovery": rec_w},
        "aggregate": {"normal": norm_agg, "peak": pk_agg, "a_curve": pk_agg / norm_agg - 1,
                      "a_pertrial_mean": float(a_agg.mean()), "a_pertrial_std": float(a_agg.std()),
                      "decay": fit_a, "recovery": rec_a},
        "measured_a_band": A_BAND, "measured_tau_band": TAU_BAND,
    }
    (OUT / "v2_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT / 'v2_results.json'} and {OUT / 'v2_surge_curve.html'}")


if __name__ == "__main__":
    main()
