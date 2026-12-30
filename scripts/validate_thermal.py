"""V4 -- Transformer thermal surrogate vs IEC 60076-7 / IS 2026 (Part 7).

Two independent checks, both against the standard itself (no tuning):

1. Worked-example check. Drive IECThermalModel through the standard's own Annex C
   difference-equation worked step and confirm it reproduces the hand-computed
   top-oil and hot-spot values (IS 2026-7:2009 Annex C; IEC 60076-7:2005/2018).

2. Step-response check. Apply a load step at constant ambient and confirm the
   model's top-oil and hot-spot trajectories follow the standard's first-order
   exponential solution (eqs 7/9) with the model's own time constants, and that
   the final steady state equals the IEC ultimate-rise formulas.

    python scripts/validate_thermal.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from engine.thermal import IECThermalModel, IECThermalParams

OUT = Path(__file__).resolve().parents[1] / "validation"


def annex_c_check() -> dict:
    """IS 2026-7 Annex C worked step: one 3-min step from the printed steady state."""
    # Annex C difference-equation example parameters.
    p = IECThermalParams(delta_theta_or=45.0, delta_theta_hr=35.0, tau_o=150.0, tau_w=7.0,
                         R=8.0, x=0.8, y=1.3, k11=0.5, k21=2.0, k22=2.0)
    m = IECThermalModel(p)
    theta_a = 29.9  # ambient at the step (constant, per the worked example)
    # Printed initial steady state: theta_o=63.9 C, d_h1=53.2, d_h2=26.6 (-> theta_h=90.5 C).
    m._theta_o = 63.9 - theta_a   # model stores top-oil RISE over ambient
    m._theta_h1 = 53.2
    m._theta_h2 = 26.6
    m._recompute(theta_a)
    init = {"top_oil_c": m.top_oil_c, "hot_spot_c": m.hot_spot_c}

    m.step(load_pu=0.87, ambient_c=theta_a, dt_min=3.0)
    got = {"top_oil_c": m.top_oil_c, "theta_h1": m._theta_h1, "theta_h2": m._theta_h2,
           "delta_h": m._theta_h1 - m._theta_h2, "hot_spot_c": m.hot_spot_c}
    std = {"top_oil_c": 64.0, "theta_h1": 54.3, "theta_h2": 26.7, "delta_h": 27.6, "hot_spot_c": 91.6}
    err = {k: abs(got[k] - std[k]) for k in std}
    ok = max(err.values()) <= 0.1
    return {"init": init, "params": "Annex C (dor45 dhr35 to150 tw7 R8 x.8 y1.3 k11.5 k21 2 k22 2)",
            "std": std, "model": got, "abs_err": err, "max_err": max(err.values()), "pass": ok}


def step_response_check() -> dict:
    """Distribution defaults (= IEC Table E.1): step 0.75->1.5 pu at constant ambient,
    compare the model trajectory to the analytic first-order exponential solution."""
    p = IECThermalParams()  # defaults == Table E.1 distribution row
    m = IECThermalModel(p)
    theta_a = 30.0
    m.reset(theta_a)
    o0, h10 = m._theta_o, m._theta_h1          # initial rises after reset (k0=0.75)
    k = 1.5
    # IEC ultimate rises at the step load.
    o_ult = p.delta_theta_or * ((1 + p.R * k * k) / (1 + p.R)) ** p.x
    h1_ult = p.k21 * p.delta_theta_hr * k ** p.y          # k21=1 here
    n = 1500  # minutes -- > 8 * oil time constant (180 min) so the slow oil node converges
    t = np.arange(n + 1, dtype=float)
    # analytic first-order (eqs 7/9) with the model's own effective time constants
    o_an = o_ult + (o0 - o_ult) * np.exp(-t / (p.k11 * p.tau_o))
    h1_an = h1_ult + (h10 - h1_ult) * np.exp(-t / (p.k22 * p.tau_w))
    top_an = theta_a + o_an
    hs_an = theta_a + o_an + h1_an               # theta_h2 stays 0 (k21=1)

    top_model = np.empty(n + 1)
    hs_model = np.empty(n + 1)
    top_model[0], hs_model[0] = m.top_oil_c, m.hot_spot_c
    for i in range(1, n + 1):
        m.step(load_pu=k, ambient_c=theta_a, dt_min=1.0)
        top_model[i], hs_model[i] = m.top_oil_c, m.hot_spot_c

    top_err = float(np.max(np.abs(top_model - top_an)))
    hs_err = float(np.max(np.abs(hs_model - hs_an)))
    # steady-state check (last sample vs IEC ultimate)
    ss = {"top_oil_model": float(top_model[-1]), "top_oil_ult": float(theta_a + o_ult),
          "hot_spot_model": float(hs_model[-1]), "hot_spot_ult": float(theta_a + o_ult + h1_ult)}
    ss_err = max(abs(ss["top_oil_model"] - ss["top_oil_ult"]), abs(ss["hot_spot_model"] - ss["hot_spot_ult"]))
    # explicit-Euler vs continuous exponential: error is O(dt/tau); winding tau is short, so
    # a small transient gap is expected and bounded. Report it; pass if < 1.5 C.
    ok = top_err < 1.5 and hs_err < 1.5 and ss_err < 0.05
    return {"t": t, "top_model": top_model, "top_an": top_an, "hs_model": hs_model, "hs_an": hs_an,
            "top_max_err_c": top_err, "hs_max_err_c": hs_err, "steady_state": ss,
            "ss_err_c": ss_err, "pass": bool(ok)}


def main() -> None:
    ac = annex_c_check()
    print("1) IEC Annex C worked-step check")
    print(f"   model : top_oil={ac['model']['top_oil_c']:.2f}  hot_spot={ac['model']['hot_spot_c']:.2f}  "
          f"h1={ac['model']['theta_h1']:.2f}  h2={ac['model']['theta_h2']:.2f}")
    print(f"   std   : top_oil={ac['std']['top_oil_c']:.1f}  hot_spot={ac['std']['hot_spot_c']:.1f}  "
          f"h1={ac['std']['theta_h1']:.1f}  h2={ac['std']['theta_h2']:.1f}")
    print(f"   max abs err = {ac['max_err']:.3f} C  -> {'PASS' if ac['pass'] else 'FAIL'}\n")

    sr = step_response_check()
    print("2) Step-response vs analytic IEC exponential (0.75->1.5 pu, ambient 30 C)")
    print(f"   top-oil max err  = {sr['top_max_err_c']:.3f} C")
    print(f"   hot-spot max err = {sr['hs_max_err_c']:.3f} C")
    print(f"   steady state: top-oil {sr['steady_state']['top_oil_model']:.2f} vs ult "
          f"{sr['steady_state']['top_oil_ult']:.2f}; hot-spot "
          f"{sr['steady_state']['hot_spot_model']:.2f} vs ult {sr['steady_state']['hot_spot_ult']:.2f}")
    print(f"   -> {'PASS' if sr['pass'] else 'FAIL'}")

    # plot the step response (model vs analytic)
    import plotly.graph_objects as go
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=sr["t"], y=sr["hs_model"], name="hot-spot (model)",
                             line=dict(color="#C0373E", width=2.4)))
    fig.add_trace(go.Scatter(x=sr["t"], y=sr["hs_an"], name="hot-spot (IEC analytic)",
                             line=dict(color="#C0373E", width=1.2, dash="dot")))
    fig.add_trace(go.Scatter(x=sr["t"], y=sr["top_model"], name="top-oil (model)",
                             line=dict(color="#317568", width=2.4)))
    fig.add_trace(go.Scatter(x=sr["t"], y=sr["top_an"], name="top-oil (IEC analytic)",
                             line=dict(color="#317568", width=1.2, dash="dot")))
    fig.update_layout(title="V4 -- IEC 60076-7 thermal step response: model vs analytic exponential",
                      xaxis_title="minutes since step", yaxis_title="temperature (degC)",
                      template="plotly_white", height=520, width=900,
                      legend=dict(orientation="h", y=1.1, x=0))
    OUT.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(OUT / "v4_thermal_step.html"), include_plotlyjs="cdn")

    report = {"annex_c": {k: v for k, v in ac.items()},
              "step_response": {k: (v.tolist() if isinstance(v, np.ndarray) else v)
                                for k, v in sr.items()}}
    (OUT / "v4_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT / 'v4_results.json'} and {OUT / 'v4_thermal_step.html'}")


if __name__ == "__main__":
    main()
