"""V5 -- Real-home load calibration/validation (the feasible variant).

A true >=200-home 1-min real-profile SWAP is not possible from the supplied data
(no dataset has >=200 distinct homes at <=1-min with per-home series). Following
the honest recommendation, this instead:

  1. CALIBRATES the model's per-home load scale against real Telangana SPDCL
     domestic billing (3 months, ~16k area aggregates): per-home energy (kWh/mo)
     and sanctioned load (kW).
  2. Places the model's evening draw in a real diurnal-shape CONTEXT (All-India
     national load curve) -- not a per-home fit (national shape != residential).

The restoration TRANSIENT itself is validated in V2 against 50+ measured CLPU
events; I-BLEND raw time-series is not on disk (only its descriptor PDF), so no
direct I-BLEND transient overlay is done here. No model constant is changed.

Run isolated (untrusted CSVs are read-only, passed as a path arg):
    python -I scripts/validate_realhome.py [--downloads DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

from engine.config import Config, ControllerMode, HeatwavePreset
from engine.devices import build_devices
from engine.simulation import run_trial

OUT = Path(__file__).resolve().parents[1] / "validation"
SPDCL_FILES = [
    ("Sep 2026", "TG-SPDCL_consumption_detail_domestic_09_2026.csv"),
    ("Oct 2026", "TG-SPDCL_consumption_detail_domestic_10_2026.csv"),
    ("Nov 2026", "TG-SPDCL_consumption_detail_domestic_11_2026.csv"),
]
ALL_INDIA = "All India Load Profile Data.csv"


def load_spdcl(downloads: Path) -> dict:
    """Pool SPDCL domestic billing -> per-home kWh/month and sanctioned kW."""
    months = []
    all_e, all_l = [], []  # area-level per-home values, weighted later
    tot_u = tot_l = tot_s = 0.0
    for name, fn in SPDCL_FILES:
        df = pd.read_csv(downloads / fn)
        df = df[df["catdesc"].astype(str).str.upper() == "DOMESTIC"].copy()
        for c in ("totservices", "units", "load"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["totservices", "units", "load"])
        df = df[df["totservices"] > 0]
        u, ld, s = df["units"].sum(), df["load"].sum(), df["totservices"].sum()
        tot_u += u; tot_l += ld; tot_s += s
        e_home = (df["units"] / df["totservices"]).to_numpy()   # kWh/mo per home, per area
        l_home = (df["load"] / df["totservices"]).to_numpy()    # sanctioned kW per home, per area
        all_e.append(e_home)
        all_l.append(l_home)
        months.append({"month": name, "areas": int(len(df)), "services": int(s),
                       "kwh_per_home": float(u / s), "kw_per_home": float(ld / s)})
    e_area = np.concatenate(all_e)
    l_area = np.concatenate(all_l)
    return {
        "months": months,
        "pooled_kwh_per_home": float(tot_u / tot_s),
        "pooled_kw_per_home": float(tot_l / tot_s),
        "total_services": int(tot_s),
        "kwh_per_home_pctl": {p: float(np.percentile(e_area, p)) for p in (10, 50, 90)},
        "kw_per_home_pctl": {p: float(np.percentile(l_area, p)) for p in (10, 50, 90)},
    }


def load_all_india(downloads: Path) -> dict:
    df = pd.read_csv(downloads / ALL_INDIA)
    df.columns = [c.strip() for c in df.columns]
    t = pd.to_numeric(df["Time"], errors="coerce").to_numpy()
    load = pd.to_numeric(df["Load_conv"], errors="coerce").to_numpy()
    ok = np.isfinite(t) & np.isfinite(load)
    t, load = t[ok], load[ok]
    norm = load / load.max()
    evening = (t >= 18) & (t <= 22)
    return {"t_h": t.tolist(), "norm": norm.tolist(),
            "load_factor_mean_over_peak": float(load.mean() / load.max()),
            "evening_peak_over_mean": float(load[evening].mean() / load.mean())}


def model_scale() -> dict:
    cfg = Config(mode=ControllerMode.BASELINE, use_reactance=True, model_inrush=True,
                 fuse_iec_gg=True, heatwave=HeatwavePreset.HOT, seed=7)
    H = cfg.homes
    # per-home installed capacity, averaged over a few device draws (ownership is random)
    inst = []
    for s in range(5):
        dev = build_devices(cfg, np.random.default_rng(s))
        inst.append((float(dev.rated_kw.sum()) + float(dev.home_base_kw.sum())) / H)
    installed = float(np.mean(inst))
    # pre-outage evening real draw per home
    r = run_trial(cfg, trial_index=0)
    normal_pu = float(r.load_pu[150:180].mean())
    evening_kw = normal_pu * cfg.nameplate_kva * cfg.power_factor / H
    return {"homes": H, "nameplate_kva": cfg.nameplate_kva,
            "installed_kw_per_home": installed, "pre_outage_pu": normal_pu,
            "evening_kw_per_home": float(evening_kw),
            "transformer_pu_pre_outage": normal_pu}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--downloads", default="C:/Users/hp/Downloads")
    args = ap.parse_args()
    dl = Path(args.downloads)

    spdcl = load_spdcl(dl)
    ai = load_all_india(dl)
    m = model_scale()

    kwh_24h_avg = spdcl["pooled_kwh_per_home"] / (30 * 24)  # kW, SPDCL 24h-average
    print("=== V5 real-home calibration ===")
    print(f"SPDCL domestic (3 months, {spdcl['total_services']:,} services pooled):")
    for mo in spdcl["months"]:
        print(f"  {mo['month']}: {mo['kwh_per_home']:.0f} kWh/mo/home, {mo['kw_per_home']:.2f} kW sanctioned/home ({mo['areas']} areas)")
    print(f"  pooled: {spdcl['pooled_kwh_per_home']:.0f} kWh/mo/home (= {kwh_24h_avg:.3f} kW 24h-avg), "
          f"{spdcl['pooled_kw_per_home']:.2f} kW sanctioned/home")
    print(f"  per-home sanctioned kW p10/50/90: {spdcl['kw_per_home_pctl'][10]:.2f}/{spdcl['kw_per_home_pctl'][50]:.2f}/{spdcl['kw_per_home_pctl'][90]:.2f}")
    print(f"\nModel ({m['homes']} homes / {m['nameplate_kva']:.0f} kVA, 42 C heatwave):")
    print(f"  installed capacity:   {m['installed_kw_per_home']:.2f} kW/home")
    print(f"  evening real draw:    {m['evening_kw_per_home']:.3f} kW/home (pre-outage pu {m['pre_outage_pu']:.3f})")
    print(f"\nAll-India national curve: load factor {ai['load_factor_mean_over_peak']:.2f}, "
          f"evening-peak/mean {ai['evening_peak_over_mean']:.2f} (national shape, context only)")

    inst_ok = m["installed_kw_per_home"] <= spdcl["pooled_kw_per_home"]
    draw_in = kwh_24h_avg <= m["evening_kw_per_home"] <= spdcl["pooled_kw_per_home"]
    print("\nVerdict:")
    print(f"  installed {m['installed_kw_per_home']:.2f} kW/home {'<=' if inst_ok else '>'} SPDCL sanctioned "
          f"{spdcl['pooled_kw_per_home']:.2f} kW -> {'conservative' if inst_ok else 'ABOVE sanctioned'}")
    print(f"  evening draw {m['evening_kw_per_home']:.2f} kW/home sits {'between' if draw_in else 'outside'} the SPDCL "
          f"24h-avg ({kwh_24h_avg:.2f}) and sanctioned ({spdcl['pooled_kw_per_home']:.2f}) -- "
          f"a 42 C heatwave evening above the Sep-Nov billing average, as expected.")

    # plot: load anchors + national diurnal shape
    from plotly.subplots import make_subplots
    import plotly.graph_objects as go
    fig = make_subplots(rows=1, cols=2, column_widths=[0.42, 0.58],
                        subplot_titles=("Per-home load: model vs real SPDCL", "Real national diurnal shape (context)"))
    anchors = [("SPDCL sanctioned", spdcl["pooled_kw_per_home"], "#C0373E"),
               ("Model installed", m["installed_kw_per_home"], "#3B6D11"),
               ("Model evening draw (42 C)", m["evening_kw_per_home"], "#EF9F27"),
               ("SPDCL 24h-avg (Sep-Nov)", kwh_24h_avg, "#5DCAA5")]
    fig.add_trace(go.Bar(x=[a[0] for a in anchors], y=[a[1] for a in anchors],
                         marker_color=[a[2] for a in anchors], showlegend=False,
                         text=[f"{a[1]:.2f}" for a in anchors], textposition="outside"), row=1, col=1)
    fig.update_yaxes(title="kW / home", row=1, col=1)
    t = np.array(ai["t_h"]); norm = np.array(ai["norm"])
    fig.add_vrect(x0=18, x1=22, fillcolor="#C0373E", opacity=0.08, line_width=0, row=1, col=2)
    fig.add_trace(go.Scatter(x=t, y=norm, mode="lines", line=dict(color="#317568", width=2.2),
                             name="All-India (normalised)", showlegend=False), row=1, col=2)
    fig.update_xaxes(title="hour of day", row=1, col=2)
    fig.update_yaxes(title="load (fraction of peak)", row=1, col=2)
    fig.update_layout(title="V5 -- per-home load calibration vs SPDCL + national diurnal context",
                      template="plotly_white", height=460, width=980)
    OUT.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(OUT / "v5_calibration.html"), include_plotlyjs="cdn")

    report = {"spdcl": spdcl, "all_india": ai, "model": m,
              "spdcl_24h_avg_kw_per_home": kwh_24h_avg,
              "verdict": {"installed_conservative": bool(inst_ok),
                          "evening_between_avg_and_sanctioned": bool(draw_in)}}
    (OUT / "v5_results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT / 'v5_results.json'} and {OUT / 'v5_calibration.html'}")


if __name__ == "__main__":
    main()
