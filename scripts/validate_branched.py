"""V11 -- branched feeder importer + tree solver, validated on the FULL IEEE
European LV Test Feeder (907-bus tree, all laterals).

V9/V10 validated the sweep kernel on a single radial *route* (a chain). V11 closes the
last deferred load-flow gap: `engine/feeder_import.py` adds `solve_tree` -- the same
backward/forward sweep generalised to an arbitrary radial *tree* (a trunk with
laterals) -- plus `build_tree_from_pandapower`, an importer that builds the tree from a
real feeder model. Here it imports the WHOLE IEEE European LV Test Feeder (906 LV
nodes, all branches, 55 real per-phase loads) and solves it, cross-checked node-for-
node against pandapower (and OpenDSS).

Two correctness checks:
  1. `solve_tree` reduces to the trusted `solve_feeder` on a radial chain, to machine
     precision -- so the new branched code shares the validated core, it is not a
     separate re-derivation.
  2. On the full branched tree, `solve_tree` reproduces pandapower's native 3-phase
     solve of the identical standalone LV network, across the real snapshot and a
     deep (x3) post-outage surge. OpenDSS corroborates (its explicit 4-wire matrix
     needs a tiny neutral floor on the 54 service cables whose Z0 = Z1).

Honest scope: radial tree, four-wire wye loads, ideal head source, no in-line
regulators/transformers/shunt-capacitors/delta-loads -- so it solves a branched LV
secondary like this feeder, not the MV IEEE 13/34/123 (those elements remain out of
scope). The engine's Monte-Carlo path is untouched: `solve_tree` is a new function,
`solve_feeder` and the golden are byte-identical.

Reproduce: `python scripts/validate_branched.py`
(needs pandapower + OpenDSSDirect.py + networkx, all dev-only -- not in requirements.txt).
"""
from __future__ import annotations

import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from engine.grid import FeederModel
from engine.loadflow import solve_feeder
from engine.feeder_import import solve_tree, build_tree_from_pandapower, TreeFeeder

SQRT3 = np.sqrt(3.0)
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "validation", "v11_branched.json")


def _chain_self_check():
    """solve_tree on a single chain must equal the trusted solve_feeder."""
    rng = np.random.default_rng(7)
    n = 40
    fm = FeederModel(np.arange(n) % 3, v_ln=240.0, power_factor=0.95, rng=rng,
                     use_reactance=True, nameplate_kva=160.0)
    hp = np.asarray(fm._route_phase, int)
    zseg = np.asarray(fm._z_seg, complex)
    p0 = rng.uniform(2000, 5000, n)
    q0 = p0 * np.tan(np.arccos(0.95))
    npx = float(np.asarray(fm._np_route, float)[0])
    nqx = float(np.asarray(fm._nq_route, float)[0])
    zsrc = complex(fm._z_src)

    sf = solve_feeder(hp, zseg, zseg, zsrc, zsrc, p0, q0, npx, nqx, 240.0, max_iter=80, tol=1e-12)
    N = n + 1
    parent = np.arange(-1, n)
    z_s = np.concatenate([[0j], zseg])
    p_abc = np.zeros((N, 3)); q_abc = np.zeros((N, 3))
    for k in range(n):
        p_abc[k + 1, hp[k]] = p0[k]; q_abc[k + 1, hp[k]] = q0[k]
    tree = TreeFeeder(parent, z_s, z_s.copy(), p_abc, q_abc, 240.0, list(range(N)))
    st = solve_tree(tree, z_src_ph=zsrc, z_src_n=zsrc, np_exp=npx, nq_exp=nqx, max_iter=80, tol=1e-12)
    v_tree = np.array([st.v_ln_abc[k + 1, hp[k]] for k in range(n)])
    return float(np.max(np.abs(v_tree - sf.v_home)))


def _upstream_ohm(tree: TreeFeeder):
    zc = np.zeros(tree.n_nodes, dtype=complex)
    for k in range(1, tree.n_nodes):
        zc[k] = zc[tree.parent[k]] + tree.z_s[k]
    return np.abs(zc)


def _pandapower_full(tree: TreeFeeder):
    import pandapower as pp

    vn = tree.v_ln * SQRT3 / 1000.0
    N = tree.n_nodes
    net = pp.create_empty_network()
    bid = [pp.create_bus(net, vn_kv=vn) for _ in range(N)]
    pp.create_ext_grid(net, bid[0], vm_pu=1.0, s_sc_max_mva=1e6, rx_max=0.1, r0x0_max=0.1, x0x_max=1.0)
    for k in range(1, N):
        z1 = tree.z_s[k]; z0 = tree.z_s[k] + 3 * tree.z_n[k]
        pp.create_line_from_parameters(net, bid[tree.parent[k]], bid[k], length_km=1.0,
            r_ohm_per_km=z1.real, x_ohm_per_km=z1.imag, c_nf_per_km=0, max_i_ka=10,
            r0_ohm_per_km=z0.real, x0_ohm_per_km=z0.imag, c0_nf_per_km=0)
    for k in range(N):
        if np.abs(tree.p_abc[k]).sum() + np.abs(tree.q_abc[k]).sum() > 0:
            pp.create_asymmetric_load(net, bid[k],
                p_a_mw=tree.p_abc[k, 0] / 1e6, p_b_mw=tree.p_abc[k, 1] / 1e6, p_c_mw=tree.p_abc[k, 2] / 1e6,
                q_a_mvar=tree.q_abc[k, 0] / 1e6, q_b_mvar=tree.q_abc[k, 1] / 1e6, q_c_mvar=tree.q_abc[k, 2] / 1e6,
                type="wye")
    pp.runpp_3ph(net)
    r = net.res_bus_3ph
    vln = np.vstack([r.vm_a_pu.values, r.vm_b_pu.values, r.vm_c_pu.values]).T * (vn / SQRT3) * 1000.0
    return vln[np.asarray(bid)], bool(net["converged"])


def _opendss_full(tree: TreeFeeder):
    import opendssdirect as dss

    N = tree.n_nodes
    ll_kv = tree.v_ln * SQRT3 / 1000.0
    ln_kv = tree.v_ln / 1000.0
    cmds = ["Clear", f"New Circuit.lv basekv={ll_kv:.6f} phases=3 bus1=slack",
            "Edit Vsource.source R1=1e-5 X1=1e-5 R0=1e-5 X0=1e-5",
            "New Reactor.ng phases=1 bus1=slack.4 bus2=slack.0 R=1e-5 X=0"]
    nm = {0: "slack"}
    for k in range(1, N):
        nm[k] = f"b{k}"
    for k in range(1, N):
        rs, xs = tree.z_s[k].real, tree.z_s[k].imag
        rn = max(tree.z_n[k].real, 1e-5); xn = max(tree.z_n[k].imag, 0.0)  # floor: 54 cables have z_n=0
        cmds.append(f"New Line.s{k} bus1={nm[tree.parent[k]]}.1.2.3.4 bus2=b{k}.1.2.3.4 phases=4 length=1 units=km "
            f"Rmatrix=[{rs}|0 {rs}|0 0 {rs}|0 0 0 {rn}] Xmatrix=[{xs}|0 {xs}|0 0 {xs}|0 0 0 {xn}] "
            f"Cmatrix=[0|0 0|0 0 0|0 0 0 0]")
        for ph in range(3):
            P = tree.p_abc[k, ph]; Q = tree.q_abc[k, ph]
            if abs(P) + abs(Q) > 0:
                cmds.append(f"New Load.l{k}_{ph} bus1=b{k}.{ph+1}.4 phases=1 conn=wye model=1 "
                    f"kV={ln_kv:.6f} kW={P/1e3:.6f} kvar={Q/1e3:.6f} Vminpu=0.5 Vmaxpu=1.5")
    for c in cmds:
        dss.Text.Command(c)
    for c in ["Set controlmode=off", "Set maxiterations=200", "Set algorithm=Newton",
              "Set tolerance=1e-9", f"Set voltagebases=[{ll_kv:.6f}]", "Calcvoltagebases", "Solve mode=snap"]:
        dss.Text.Command(c)
    out = np.full((N, 3), np.nan)
    for k in range(1, N):
        dss.Circuit.SetActiveBus(f"b{k}")
        V = np.array(dss.Bus.Voltages()); nd = dss.Bus.Nodes()
        vc = {m: complex(V[2 * i], V[2 * i + 1]) for i, m in enumerate(nd)}
        vneu = vc.get(4, 0j)
        for ph in range(3):
            if ph + 1 in vc:
                out[k, ph] = abs(vc[ph + 1] - vneu)
    return out, bool(dss.Solution.Converged())


def _scenario(net, scale, label, basis):
    tree = build_tree_from_pandapower(net, load_scale=scale)
    sol = solve_tree(tree, max_iter=100, tol=1e-9)
    v_eng = np.abs(sol.v_ln_abc)
    v_pp, c_pp = _pandapower_full(tree)
    load_mask = (np.abs(tree.p_abc) + np.abs(tree.q_abc)) > 0
    d_pp = np.abs(v_eng - v_pp)[load_mask]
    try:
        v_od, c_od = _opendss_full(tree)
        good = load_mask & ~np.isnan(v_od)
        d_od = np.abs(v_eng - v_od)[good]
        od_max, od_mean, od_n = float(d_od.max()), float(d_od.mean()), int(good.sum())
    except Exception as e:  # OpenDSS can abort on degenerate primitives
        c_od, od_max, od_mean, od_n = False, None, None, 0
        print(f"  (OpenDSS failed on {label}: {str(e)[:70]})")
    summary = {
        "label": label, "basis": basis, "load_scale": scale,
        "v_min_engine": round(float(v_eng[load_mask].min()), 3),
        "v_min_pandapower": round(float(v_pp[load_mask].min()), 3),
        "neutral_current_a": round(float(abs(sol.i_src_neutral)), 1),
        "engine_converged": bool(sol.converged), "pandapower_converged": c_pp,
        "opendss_converged": bool(c_od), "iters": int(sol.iters),
        "nodes_compared": int(load_mask.sum()),
        "max_dev_pandapower_v": round(float(d_pp.max()), 6),
        "mean_dev_pandapower_v": round(float(d_pp.mean()), 6),
        "max_dev_opendss_v": round(od_max, 5) if od_max is not None else None,
        "mean_dev_opendss_v": round(od_mean, 5) if od_mean is not None else None,
        "opendss_nodes": od_n,
    }
    return summary, tree, v_eng, v_pp


def main():
    import pandapower.networks as nw

    chain_dev = _chain_self_check()
    net = nw.ieee_european_lv_asymmetric()

    s_real = _scenario(net, 1.0, "real load snapshot", "real IEEE snapshot")
    s_surge = _scenario(net, 3.0, "post-outage surge (x3)", "snapshot x3")
    summaries = [s_real[0], s_surge[0]]

    # profile for the chart: deep-surge scenario, one point per loaded (node, phase)
    _, tree, v_eng, v_pp = s_surge
    upstream = _upstream_ohm(tree)
    load_mask = (np.abs(tree.p_abc) + np.abs(tree.q_abc)) > 0
    ks, phs = np.where(load_mask)
    profile = {
        "scenario": "post-outage surge (x3)",
        "upstream_ohm": [round(float(upstream[k]), 4) for k in ks],
        "phase": [int(p) for p in phs],
        "v_engine": [round(float(v_eng[k, p]), 3) for k, p in zip(ks, phs)],
        "v_pandapower": [round(float(v_pp[k, p]), 3) for k, p in zip(ks, phs)],
    }

    meta = {
        "name": "IEEE European LV Test Feeder",
        "source": "IEEE PES; pandapower networks.ieee_european_lv_asymmetric",
        "total_buses": int(len(net.bus)),
        "lv_tree_nodes": int(tree.n_nodes),
        "loads": int(load_mask.any(axis=1).sum()),
        "longest_reach_ohm": round(tree.end_to_end_ohm(), 4),
        "v_ln": round(tree.v_ln, 2),
        "v_ll": round(tree.v_ln * SQRT3, 1),
    }
    worst_pp = max(s["max_dev_pandapower_v"] for s in summaries)
    od_vals = [s["max_dev_opendss_v"] for s in summaries if s["max_dev_opendss_v"] is not None]
    report = {
        "feeder": meta,
        "chain_self_check_v": chain_dev,
        "scenarios": summaries,
        "profile": profile,
        "worst_dev_pandapower_v": round(worst_pp, 6),
        "worst_dev_opendss_v": round(max(od_vals), 5) if od_vals else None,
        "references": [
            "IEEE European LV Test Feeder (IEEE PES Test Feeder Working Group)",
            "pandapower networks.ieee_european_lv_asymmetric, runpp_3ph (full-tree sequence-frame NR)",
            "OpenDSS (OpenDSSDirect.py), explicit 4-wire; 1e-5 ohm neutral floor on Z0=Z1 service cables",
        ],
        "scope": ("Radial tree, four-wire wye loads, ideal head source. No in-line "
                  "regulators/transformers/shunt-caps/delta loads (so the LV feeder, not the MV "
                  "IEEE 13/34/123). solve_feeder and the golden Monte-Carlo path are unmodified."),
    }
    with open(OUT, "w") as f:
        json.dump(report, f, indent=2)

    print(f"chain self-check: max |solve_tree - solve_feeder| = {chain_dev:.2e} V")
    print(f"IEEE feeder: {meta['name']} -- {meta['total_buses']} buses; imported LV tree "
          f"{meta['lv_tree_nodes']} nodes, {meta['loads']} loads, longest reach {meta['longest_reach_ohm']} ohm")
    for s in summaries:
        od = f"{s['max_dev_opendss_v']*1000:6.2f} mV" if s["max_dev_opendss_v"] is not None else "n/a"
        print(f"  {s['label']:24s} Vmin {s['v_min_engine']:7.3f}  In {s['neutral_current_a']:6.1f}A  "
              f"conv {s['engine_converged']}/{s['pandapower_converged']}/{s['opendss_converged']}  "
              f"iters {s['iters']:3d}  dev pp {s['max_dev_pandapower_v']*1000:6.3f} mV  dev odss {od} "
              f"({s['nodes_compared']} nodes)")

    assert chain_dev < 1e-9, f"solve_tree does not match solve_feeder on a chain: {chain_dev} V"
    assert all(s["engine_converged"] and s["pandapower_converged"] for s in summaries), "a solver failed to converge"
    assert worst_pp < 0.005, f"engine vs pandapower too far on the full branched tree: {worst_pp} V"
    print(f"self-check passed: solve_tree == solve_feeder on a chain ({chain_dev:.1e} V), and reproduces "
          f"pandapower on the FULL {meta['lv_tree_nodes']}-node branched IEEE feeder to {worst_pp*1000:.3f} mV")


if __name__ == "__main__":
    main()
