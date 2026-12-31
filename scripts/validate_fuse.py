"""V3 -- Fuse model vs the IEC 60269 gG time-current envelope.

Drives the model's fuse at a constant over-current at several multiples of rated
current In and records the modelled pre-arcing (melt) time, then compares to the
gG reference: the representative gG envelope the surrogate is fitted to
(engine.fuse.IEC_GG_GATES, in the sustained-overload region ~1.8-3x In) and the
well-known gG points at the high-current end (blows 2-5 s at 5x In, 0.1-0.2 s at
10x In; 1.6x In melts within the 1 h conventional time, 1.25x In does not).

Honest by construction: a first-order thermal element cannot reproduce the steep
high-current end of a real gG curve. The engine says so (engine/fuse.py header)
and handles motor-start energy separately as an I2t impulse. This script measures
exactly where the surrogate matches gG and where it diverges -- it does not tune.

    python scripts/validate_fuse.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from engine.fuse import IEC_GG_GATES, FuseBank, _model_melt_min, fit_gg_params

OUT = Path(__file__).resolve().parents[1] / "validation"

# gG reference points/bands as (multiple, low_s, high_s, kind, source).
# Bands from the Siemens 3NA30 size-0 gG curve (manual 10/2015, p.47), +-10% current
# tolerance; conventional points from IEC 60269-1. "ds" = datasheet band, "std" = conv.
GG_REF = [
    (1.25, 3600.0, np.inf, "std", "IEC 60269 gG: 1.25x In non-fusing (Inf) -> no melt within conv. time"),
    (1.6, 0.0, 3600.0, "std", "IEC 60269 gG: 1.6x In fusing (If) -> melts within conv. time (<=1 h)"),
    (2.0, 150.0, 600.0, "ds", "Siemens 3NA30 gG curve (mean ~250 s)"),
    (3.0, 15.0, 40.0, "ds", "Siemens 3NA30 gG curve (mean ~30 s)"),
    (5.0, 2.0, 5.0, "ds", "Siemens 3NA30 gG curve (mean ~3 s)"),
    (10.0, 0.1, 0.3, "ds", "Siemens 3NA30 gG curve (mean ~0.2 s)"),
]


def modelled_time_s(ratio: float, p) -> float:
    """Model's pre-arcing time (s) from cold at sustained I = ratio*In."""
    t_min = _model_melt_min(np.array([ratio]), p.tau_min, p.melting_factor)[0]
    return float(t_min) * 60.0


def step_integrated_time_s(ratio: float, p, In: float = 100.0, dt_min: float = 0.02) -> float:
    """Blow time (s) by actually running FuseBank.step() at a constant over-current,
    to confirm the minute-stepped integrator matches the closed form."""
    fuse = FuseBank(In, params=p)
    fuse.reset(np.zeros(3))  # cold start
    i_amps = np.full(3, ratio * In)
    for k in range(int(6 * 3600 / (dt_min * 60)) + 1):  # cap at 6 h
        fuse.step(i_amps, minute=k, dt_min=dt_min)
        if fuse.any_blown():
            return (k + 1) * dt_min * 60.0
    return float("inf")


def main() -> None:
    p = fit_gg_params()
    print(f"fitted gG surrogate: tau_min={p.tau_min:.3f} min, melting_factor={p.melting_factor:.4f}")
    print(f"(melts above {p.melting_factor:.3f}x In; In below that never melts)\n")

    rows = []
    print(f"{'mult':>5} {'model_s':>10} {'step_s':>10} {'gG ref':>22} {'verdict':>14}")
    for mult, lo, hi, kind, src in GG_REF:
        tm = modelled_time_s(mult, p)
        ts = step_integrated_time_s(mult, p) if mult <= 3.0 else float("nan")  # step check in the slow region
        if kind == "fit":
            ref = f"{lo:.0f} s (gate)"
            ok = abs(np.log(max(tm, 1e-9)) - np.log(lo)) < np.log(1.25)  # within 25%
            verdict = "match" if ok else "OFF"
        elif np.isinf(hi):
            ref = f">{lo:.0f} s"
            ok = tm >= lo
            verdict = "match" if ok else "melts too fast"
        else:
            ref = f"{lo:g}-{hi:g} s"
            ok = lo <= tm <= hi
            verdict = "in band" if ok else ("too slow" if tm > hi else "too fast")
        tm_disp = f"{tm:.2f}" if np.isfinite(tm) else "inf"
        ts_disp = f"{ts:.2f}" if np.isfinite(ts) else ("inf" if mult <= 3.0 else "-")
        print(f"{mult:>5.2f} {tm_disp:>10} {ts_disp:>10} {ref:>22} {verdict:>14}")
        rows.append({"mult": mult, "model_s": tm, "step_s": ts, "ref_lo": lo, "ref_hi": hi,
                     "kind": kind, "verdict": verdict, "source": src})

    # time-current curve for plotting (model) + reference points
    ratios = np.geomspace(p.melting_factor * 1.01, 12.0, 200)
    curve_s = _model_melt_min(ratios, p.tau_min, p.melting_factor) * 60.0

    import plotly.graph_objects as go
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=ratios, y=curve_s, mode="lines", name="model surrogate",
                             line=dict(color="#3B6D11", width=2.4)))
    fit_m = [g[0] for g in IEC_GG_GATES]
    fit_s = [g[1] for g in IEC_GG_GATES]
    fig.add_trace(go.Scatter(x=fit_m, y=fit_s, mode="markers", name="gG envelope (fit gates)",
                             marker=dict(color="#317568", size=10, symbol="diamond")))
    band = [(m, lo, hi) for m, lo, hi, k, s in GG_REF if k == "std" and np.isfinite(hi) and hi < 3600]
    for m, lo, hi in band:
        fig.add_trace(go.Scatter(x=[m, m], y=[lo, hi], mode="lines+markers", showlegend=False,
                                 line=dict(color="#C0373E", width=4)))
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="lines", name="IEC gG std band (5x,10x)",
                             line=dict(color="#C0373E", width=4)))
    fig.update_xaxes(type="log", title="current (multiple of rated In)",
                     tickvals=[1.25, 1.5, 2, 3, 5, 10], ticktext=["1.25", "1.5", "2", "3", "5", "10"])
    fig.update_yaxes(type="log", title="pre-arcing time (s)")
    fig.update_layout(title="V3 -- fuse surrogate vs IEC 60269 gG envelope",
                      template="plotly_white", height=560, width=900,
                      legend=dict(orientation="h", y=1.08, x=0))
    OUT.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(OUT / "v3_fuse_curve.html"), include_plotlyjs="cdn")
    import json
    (OUT / "v3_results.json").write_text(json.dumps(
        {"tau_min": p.tau_min, "melting_factor": p.melting_factor, "rows": rows}, indent=2,
        default=lambda o: None if o == float("inf") else o), encoding="utf-8")
    print(f"\nwrote {OUT / 'v3_results.json'} and {OUT / 'v3_fuse_curve.html'}")


if __name__ == "__main__":
    main()
