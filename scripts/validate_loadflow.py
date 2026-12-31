"""V9 -- four-wire load-flow kernel benchmark vs pandapower (independent solver).

The engine's load flow (engine/loadflow.py: solve_feeder) is a backward-forward
sweep on a radial 4-wire feeder where each phase carries its own series self-
impedance z_s and a shared neutral carries -(Ia+Ib+Ic) through z_n, with the home
line-to-neutral voltage = phase-conductor potential - neutral potential. There are
no Carson mutuals between conductors.

That model is algebraically IDENTICAL to a 3-phase line with sequence impedances
  Z1 = Z2 = z_s,   Z0 = z_s + 3*z_n
(equivalently phase-frame self = z_s + z_n, mutual = z_n): zero-sequence current
returns through the neutral and sees the extra 3*z_n, positive/negative sequence
sum to zero in the neutral and see only z_s. So an independent sequence-based
solver (pandapower's runpp_3ph) set up with that mapping should reproduce the
engine's per-node voltages to solver tolerance -- a real cross-check of the sweep
implementation, not an approximation.

This benchmarks the engine's ACTUAL feeder: it extracts the real per-segment
impedances, source impedance and phase layout from a FeederModel instance (the
same objects the simulator solves every minute) and feeds them, unchanged, to
both solvers. Pure validation; the engine is not modified.

    python scripts/validate_loadflow.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from engine.grid import FeederModel

OUT = Path(__file__).resolve().parents[1] / "validation"
SQRT3 = np.sqrt(3.0)


def _build_feeder(n_homes: int, seed: int) -> FeederModel:
    rng = np.random.default_rng(seed)
    home_phase = np.arange(n_homes) % 3           # round-robin A/B/C
    return FeederModel(home_phase, v_ln=240.0, power_factor=0.95, rng=rng,
                       use_reactance=True, nameplate_kva=160.0)


def _engine_solve(fm: FeederModel, load_kw: np.ndarray):
    """Run the engine's own solver; return per-home |V| (route order) + diagnostics."""
    from engine.loadflow import solve_feeder
    tan_phi = fm._tan_phi
    p0 = load_kw[fm._route_order] * 1000.0        # W, route order
    sol = solve_feeder(fm._route_phase, fm._z_seg, fm._z_seg, fm._z_src, fm._z_src,
                       p0, p0 * tan_phi, fm._np_route, fm._nq_route, fm._v_ln_eff)
    return np.abs(sol.v_home), abs(sol.i_neutral_src), sol.vuf_pct, sol.converged


def _pandapower_solve(fm: FeederModel, load_kw: np.ndarray):
    """Same feeder, independent solver. Returns per-home |V_LN| in route order."""
    import pandapower as pp
    v_ln = fm._v_ln_eff
    vn_kv = v_ln * SQRT3 / 1000.0                 # L-L nominal
    z_seg = np.asarray(fm._z_seg, dtype=complex)  # route order; z_n == z_s here
    z_src = complex(fm._z_src)
    route_phase = np.asarray(fm._route_phase, dtype=int)
    p0 = load_kw[fm._route_order] * 1000.0
    q0 = p0 * fm._tan_phi
    n = route_phase.size

    net = pp.create_empty_network()
    slack = pp.create_bus(net, vn_kv=vn_kv, name="src")
    head = pp.create_bus(net, vn_kv=vn_kv, name="head")
    nodes = [pp.create_bus(net, vn_kv=vn_kv, name=f"n{k}") for k in range(n)]
    # Ideal balanced grounded-wye source (engine's Vsrc behind z_src): make the
    # ext_grid stiff, then represent z_src as an explicit series line so it carries
    # the phase/neutral current exactly as the engine's common source impedance does.
    pp.create_ext_grid(net, slack, vm_pu=1.0, va_degree=0.0, s_sc_max_mva=1e6,
                       rx_max=0.1, r0x0_max=0.1, x0x_max=1.0)

    def _line(frm, to, z_s, z_n):
        z1, z0 = z_s, z_s + 3.0 * z_n             # the exact sequence mapping
        pp.create_line_from_parameters(net, frm, to, length_km=1.0,
                                       r_ohm_per_km=z1.real, x_ohm_per_km=z1.imag,
                                       c_nf_per_km=0.0, max_i_ka=10.0,
                                       r0_ohm_per_km=z0.real, x0_ohm_per_km=z0.imag,
                                       c0_nf_per_km=0.0)

    _line(slack, head, z_src, z_src)              # common source impedance
    for k in range(n):
        frm = head if k == 0 else nodes[k - 1]
        _line(frm, nodes[k], z_seg[k], z_seg[k])
        cols = [0.0, 0.0, 0.0]
        qcols = [0.0, 0.0, 0.0]
        cols[route_phase[k]] = p0[k] / 1e6        # MW on this home's phase
        qcols[route_phase[k]] = q0[k] / 1e6
        pp.create_asymmetric_load(net, nodes[k], p_a_mw=cols[0], p_b_mw=cols[1],
                                  p_c_mw=cols[2], q_a_mvar=qcols[0], q_b_mvar=qcols[1],
                                  q_c_mvar=qcols[2], type="wye")

    pp.runpp_3ph(net)
    r = net.res_bus_3ph
    vm_pu_phase = np.vstack([r.vm_a_pu.values, r.vm_b_pu.values, r.vm_c_pu.values])  # (3, nbus)
    v_ln_phase = vm_pu_phase * (vn_kv / SQRT3) * 1000.0
    node_bus = np.asarray(nodes, dtype=int)
    v_home = v_ln_phase[route_phase, node_bus]    # each home's own phase at its bus
    return v_home, bool(net["converged"])


def _scenario(name: str, fm: FeederModel, load_kw: np.ndarray):
    v_eng, i_n, vuf, conv_e = _engine_solve(fm, load_kw)
    v_pp, conv_p = _pandapower_solve(fm, load_kw)
    dev = np.abs(v_eng - v_pp)
    summary = {"scenario": name, "n_homes": int(load_kw.size),
               "engine_converged": bool(conv_e), "pandapower_converged": bool(conv_p),
               "v_min_engine": round(float(v_eng.min()), 3),
               "v_min_pandapower": round(float(v_pp.min()), 3),
               "neutral_current_a": round(float(i_n), 2), "vuf_pct": round(float(vuf), 3),
               "max_abs_dev_v": round(float(dev.max()), 4),
               "mean_abs_dev_v": round(float(dev.mean()), 4),
               "max_dev_pct": round(float((dev / v_eng).max() * 100), 4)}
    return summary, v_eng, v_pp


def main() -> None:
    n = 60
    fm = _build_feeder(n, seed=3)
    rng = np.random.default_rng(42)

    # Balanced normal: equal load on every home -> neutral ~0, VUF ~0.
    bal = np.full(n, 2.5)
    # Unbalanced restart surge: phase A homes draw hard (CLPU inrush), C light.
    # Drives a deep sag with a large neutral current -- the regime Rule 4 senses --
    # while staying below constant-power voltage collapse so both solvers converge.
    unb = np.where(fm.home_phase == 0, 4.0, np.where(fm.home_phase == 2, 1.0, 2.5))
    # Random heterogeneous load across the whole feeder.
    het = rng.uniform(0.5, 7.0, n)

    s_bal, _, _ = _scenario("balanced normal (2.5 kW/home)", fm, bal)
    s_unb, ve_unb, vp_unb = _scenario("unbalanced A-heavy restart", fm, unb)
    s_het, _, _ = _scenario("random heterogeneous", fm, het)
    results = [s_bal, s_unb, s_het]

    hdr = f"{'scenario':<30}{'Vmin eng':>10}{'Vmin pp':>10}{'In (A)':>9}{'VUF%':>8}{'max dev':>10}{'mean dev':>10}"
    print(hdr)
    for r in results:
        print(f"{r['scenario']:<30}{r['v_min_engine']:>10.2f}{r['v_min_pandapower']:>10.2f}"
              f"{r['neutral_current_a']:>9.1f}{r['vuf_pct']:>8.2f}{r['max_abs_dev_v']:>9.4f}V{r['mean_abs_dev_v']:>9.4f}V")

    # Per-node profile of the unbalanced restart (route order = near->far), for the
    # in-app overlay: engine and pandapower on the same axes.
    z_up = np.abs(fm._z_cum_upstream[fm._route_order])
    profile = {"label": "unbalanced A-heavy restart",
               "upstream_ohm": [round(float(z), 4) for z in z_up],
               "phase": [int(p) for p in fm._route_phase],
               "v_engine": [round(float(v), 2) for v in ve_unb],
               "v_pandapower": [round(float(v), 2) for v in vp_unb]}

    report = {"reference": "pandapower runpp_3ph (independent sequence-frame solver)",
              "mapping": "engine 4-wire (phase self z_s + shared neutral z_n) == 3-ph line Z1=z_s, Z0=z_s+3*z_n",
              "feeder": "engine FeederModel (use_reactance), real per-segment impedances",
              "v_ln": 240.0, "scenarios": results, "profile": profile}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "v9_loadflow.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT / 'v9_loadflow.json'}")

    worst = max(r["max_abs_dev_v"] for r in results)
    assert all(r["engine_converged"] and r["pandapower_converged"] for r in results), "a solver did not converge"
    assert worst < 0.5, f"engine vs pandapower disagree by {worst} V -- investigate the model match"
    print(f"self-check passed: worst-node agreement {worst:.4f} V across all scenarios.")


if __name__ == "__main__":
    main()
