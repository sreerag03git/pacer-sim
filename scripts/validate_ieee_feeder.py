"""V10 -- benchmark the four-wire load-flow kernel on the IEEE European LV Test
Feeder (IEEE PES), using the feeder's REAL published cable impedances and its real
per-phase load snapshot.

V9 benchmarked the sweep kernel on the engine's own synthetic feeder. V10 repeats
the three-solver cross-check on authentic IEEE data: pandapower bundles the IEEE
European LV Test Feeder (`ieee_european_lv_asymmetric`) -- a 907-bus, 4-wire,
unbalanced LV network at 416 V L-L / 240 V L-N, the engine's exact domain. The
engine solves one *radial route*, so it cannot run the full branched 907-bus tree;
the honest, faithful check is to extract the feeder's most heavily loaded radial
path (head -> leaf) with its real cable impedances and solve THAT identically in
all three solvers.

Each IEEE cable is published as sequence impedances r1/x1/r0/x0 per km. The engine's
model maps exactly:  z_s = Z1 = (r1 + j*x1)*len,  z_n = (Z0 - Z1)/3 =
((r0-r1) + j*(x0-x1))/3 * len   (so Z0_model = z_s + 3*z_n = Z0, Z1_model = z_s = Z1).

Three scenarios on the real-cable path:
  A  real snapshot        -- the feeder's actual per-phase loads that lie on the path
  B  post-outage restart  -- every node a home, balanced phases, 3 kW @ pf 0.95
  C  restart A-heavy       -- phase A 4.5 kW, B/C 2 kW: deep sag + high neutral current

Reproduce: `python scripts/validate_ieee_feeder.py`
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

from engine.loadflow import solve_feeder

SQRT3 = np.sqrt(3.0)
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "validation", "v10_ieee.json")


def _load_ieee_path():
    """Load the IEEE European LV Test Feeder and extract its most heavily loaded
    radial path. Returns (meta, nodes, z_s, z_n, load_on_path)."""
    import networkx as nx
    import pandapower.networks as nw

    net = nw.ieee_european_lv_asymmetric()
    head = int(net.trafo.lv_bus.iloc[0])
    v_ll = float(net.bus.vn_kv.loc[head]) * 1000.0
    v_ln = v_ll / SQRT3

    g = nx.Graph()
    for _, L in net.line.iterrows():
        g.add_edge(int(L.from_bus), int(L.to_bus), idx=int(L.name))

    load_by_bus = {}
    for _, Ld in net.asymmetric_load.iterrows():
        pabc = np.array([Ld.p_a_mw, Ld.p_b_mw, Ld.p_c_mw]) * 1e6
        qabc = np.array([Ld.q_a_mvar, Ld.q_b_mvar, Ld.q_c_mvar]) * 1e6
        ph = int(np.argmax(np.abs(pabc)))
        load_by_bus[int(Ld.bus)] = (ph, float(pabc[ph]), float(qabc[ph]))

    leaves = [n for n in g.nodes if g.degree(n) == 1 and n != head]
    paths = {lf: nx.shortest_path(g, head, lf) for lf in leaves}
    path_load = lambda p: sum(load_by_bus.get(b, (0, 0.0, 0.0))[1] for b in p)
    path = paths[max(paths, key=lambda lf: path_load(paths[lf]))]

    def seg_z(a, b):
        row = net.line.loc[g[a][b]["idx"]]
        Lkm = row.length_km
        z1 = complex(row.r_ohm_per_km, row.x_ohm_per_km) * Lkm
        z0 = complex(row.r0_ohm_per_km, row.x0_ohm_per_km) * Lkm
        return z1, (z0 - z1) / 3.0

    nodes = path[1:]
    n = len(nodes)
    z_s = np.empty(n, complex)
    z_n = np.empty(n, complex)
    for k, b in enumerate(nodes):
        z_s[k], z_n[k] = seg_z(path[k], b)

    load_on_path = {k: load_by_bus[b] for k, b in enumerate(nodes) if b in load_by_bus}
    meta = {
        "name": "IEEE European LV Test Feeder",
        "source": "IEEE PES; pandapower networks.ieee_european_lv_asymmetric",
        "total_buses": int(len(net.bus)),
        "total_loads": int(len(load_by_bus)),
        "feeder_load_kw": round(sum(v[1] for v in load_by_bus.values()) / 1e3, 2),
        "path_buses": int(len(path)),
        "path_homes": int(n),
        "path_real_load_kw": round(path_load(path) / 1e3, 2),
        "v_ln": round(v_ln, 2),
        "v_ll": round(v_ll, 1),
        "end_to_end_ohm": round(abs(z_s.sum()), 4),
    }
    return meta, nodes, z_s, z_n, load_on_path, v_ln, v_ll


def _engine_solve(z_s, z_n, hp, p0, q0, v_ln):
    sol = solve_feeder(hp, z_s, z_n, 0j, 0j, p0, q0, 0.0, 0.0, v_ln)
    return np.abs(sol.v_home), abs(sol.i_neutral_src), float(sol.vuf_pct), bool(sol.converged)


def _pandapower_solve(z_s, z_n, hp, p0, q0, v_ll):
    import pandapower as pp

    vn = v_ll / 1000.0
    n = z_s.size
    net = pp.create_empty_network()
    head = pp.create_bus(net, vn_kv=vn)
    pb = [pp.create_bus(net, vn_kv=vn) for _ in range(n)]
    pp.create_ext_grid(net, head, vm_pu=1.0, s_sc_max_mva=1e6, rx_max=0.1,
                       r0x0_max=0.1, x0x_max=1.0)
    for k in range(n):
        frm = head if k == 0 else pb[k - 1]
        z1, z0 = z_s[k], z_s[k] + 3 * z_n[k]
        pp.create_line_from_parameters(net, frm, pb[k], length_km=1.0,
            r_ohm_per_km=z1.real, x_ohm_per_km=z1.imag, c_nf_per_km=0, max_i_ka=10,
            r0_ohm_per_km=z0.real, x0_ohm_per_km=z0.imag, c0_nf_per_km=0)
        if p0[k] != 0:
            P = [0.0, 0.0, 0.0]; Q = [0.0, 0.0, 0.0]
            P[hp[k]] = p0[k] / 1e6; Q[hp[k]] = q0[k] / 1e6
            pp.create_asymmetric_load(net, pb[k], p_a_mw=P[0], p_b_mw=P[1], p_c_mw=P[2],
                q_a_mvar=Q[0], q_b_mvar=Q[1], q_c_mvar=Q[2], type="wye")
    pp.runpp_3ph(net)
    r = net.res_bus_3ph
    v_ln_phase = np.vstack([r.vm_a_pu.values, r.vm_b_pu.values, r.vm_c_pu.values]) * (vn / SQRT3) * 1000.0
    return v_ln_phase[hp, np.asarray(pb)], bool(net["converged"])


def _opendss_solve(z_s, z_n, hp, p0, q0, v_ln, v_ll):
    import opendssdirect as dss

    n = z_s.size
    ln_kv, ll_kv = v_ln / 1000.0, v_ll / 1000.0
    cmds = ["Clear", f"New Circuit.ieee basekv={ll_kv:.6f} phases=3 bus1=slack",
            "Edit Vsource.source R1=1e-5 X1=1e-5 R0=1e-5 X0=1e-5",
            "New Reactor.ng phases=1 bus1=slack.4 bus2=slack.0 R=1e-5 X=0"]
    for k in range(n):
        prev = "slack" if k == 0 else f"nb{k-1}"
        rs, xs, rn, xn = z_s[k].real, z_s[k].imag, z_n[k].real, z_n[k].imag
        cmds.append(f"New Line.s{k} bus1={prev}.1.2.3.4 bus2=nb{k}.1.2.3.4 phases=4 length=1 units=km "
            f"Rmatrix=[{rs}|0 {rs}|0 0 {rs}|0 0 0 {rn}] Xmatrix=[{xs}|0 {xs}|0 0 {xs}|0 0 0 {xn}] "
            f"Cmatrix=[0|0 0|0 0 0|0 0 0 0]")
        if p0[k] != 0:
            cmds.append(f"New Load.l{k} bus1=nb{k}.{hp[k]+1}.4 phases=1 conn=wye model=1 "
                f"kV={ln_kv:.6f} kW={p0[k]/1e3:.6f} kvar={q0[k]/1e3:.6f} Vminpu=0.6 Vmaxpu=1.4")
    for c in cmds:
        dss.Text.Command(c)
    for c in ["Set controlmode=off", "Set maxiterations=100", "Set algorithm=Newton",
              "Set tolerance=1e-9", f"Set voltagebases=[{ll_kv:.6f}]", "Calcvoltagebases",
              "Solve mode=snap"]:
        dss.Text.Command(c)
    out = np.empty(n)
    for k in range(n):
        dss.Circuit.SetActiveBus(f"nb{k}")
        V = np.array(dss.Bus.Voltages())
        nd = dss.Bus.Nodes()
        vc = {m: complex(V[2 * i], V[2 * i + 1]) for i, m in enumerate(nd)}
        out[k] = abs(vc[hp[k] + 1] - vc.get(4, 0j))
    return out, bool(dss.Solution.Converged())


def _scenario(label, basis, z_s, z_n, hp, p0, q0, v_ln, v_ll):
    v_eng, i_n, vuf, c_eng = _engine_solve(z_s, z_n, hp, p0, q0, v_ln)
    v_pp, c_pp = _pandapower_solve(z_s, z_n, hp, p0, q0, v_ll)
    v_od, c_od = _opendss_solve(z_s, z_n, hp, p0, q0, v_ln, v_ll)
    d_pp, d_od = np.abs(v_eng - v_pp), np.abs(v_eng - v_od)
    summary = {
        "label": label, "basis": basis,
        "v_min_engine": round(float(v_eng.min()), 3),
        "v_min_pandapower": round(float(v_pp.min()), 3),
        "v_min_opendss": round(float(v_od.min()), 3),
        "neutral_current_a": round(float(i_n), 1),
        "vuf_pct": round(vuf, 2),
        "engine_converged": c_eng, "pandapower_converged": c_pp, "opendss_converged": c_od,
        "max_dev_pandapower_v": round(float(d_pp.max()), 5),
        "mean_dev_pandapower_v": round(float(d_pp.mean()), 5),
        "max_dev_opendss_v": round(float(d_od.max()), 5),
        "mean_dev_opendss_v": round(float(d_od.mean()), 5),
    }
    return summary, v_eng, v_pp, v_od


def main():
    meta, nodes, z_s, z_n, load_on_path, v_ln, v_ll = _load_ieee_path()
    n = z_s.size

    # A: real snapshot loads that lie on the path
    hpA = np.zeros(n, int); pA = np.zeros(n); qA = np.zeros(n)
    for k, (ph, p, q) in load_on_path.items():
        hpA[k], pA[k], qA[k] = ph, p, q
    # B: post-outage restart, every node a home, balanced phases, 3 kW @ pf 0.95
    tan_phi = np.tan(np.arccos(0.95))
    hpB = np.arange(n) % 3; pB = np.full(n, 3000.0); qB = pB * tan_phi
    # C: restart A-heavy -> deep sag + high neutral current (Rule-4 regime)
    hpC = np.arange(n) % 3; pC = np.where(hpC == 0, 4500.0, 2000.0); qC = pC * tan_phi

    scen = [
        _scenario("real load snapshot", "real IEEE snapshot", z_s, z_n, hpA, pA, qA, v_ln, v_ll),
        _scenario("post-outage restart (balanced)", "modeled restart", z_s, z_n, hpB, pB, qB, v_ln, v_ll),
        _scenario("post-outage restart (A-heavy)", "modeled restart", z_s, z_n, hpC, pC, qC, v_ln, v_ll),
    ]
    summaries = [s[0] for s in scen]

    # no-load exactness check (all three must sit exactly at v_ln)
    z0 = np.zeros(n)
    v_e0, _, _, _ = _engine_solve(z_s, z_n, np.zeros(n, int), z0, z0, v_ln)
    v_p0, _ = _pandapower_solve(z_s, z_n, np.zeros(n, int), z0, z0, v_ll)
    v_o0, _ = _opendss_solve(z_s, z_n, np.zeros(n, int), z0, z0, v_ln, v_ll)
    noload_max_dev = float(max(np.abs(v_e0 - v_ln).max(), np.abs(v_p0 - v_ln).max(),
                               np.abs(v_o0 - v_ln).max()))

    # profile for the in-app chart: scenario C (deep unbalanced), per node
    _, vC_e, vC_p, vC_o = scen[2]
    upstream = np.abs(np.cumsum(z_s))
    profile = {
        "scenario": "post-outage restart (A-heavy)",
        "upstream_ohm": [round(float(x), 4) for x in upstream],
        "phase": [int(x) for x in hpC],
        "v_engine": [round(float(x), 3) for x in vC_e],
        "v_pandapower": [round(float(x), 3) for x in vC_p],
        "v_opendss": [round(float(x), 3) for x in vC_o],
    }

    worst_pp = max(s["max_dev_pandapower_v"] for s in summaries)
    worst_od = max(s["max_dev_opendss_v"] for s in summaries)
    report = {
        "feeder": meta,
        "scenarios": summaries,
        "profile": profile,
        "noload_max_dev_v": round(noload_max_dev, 6),
        "worst_dev_pandapower_v": round(worst_pp, 5),
        "worst_dev_opendss_v": round(worst_od, 5),
        "references": [
            "IEEE European LV Test Feeder (IEEE PES Test Feeder Working Group)",
            "pandapower networks.ieee_european_lv_asymmetric, runpp_3ph (sequence-frame NR)",
            "OpenDSS (OpenDSSDirect.py), explicit 4-wire primitive matrices, snapshot Newton",
        ],
        "mapping": ("Per IEEE cable: z_s = Z1 = (r1+j*x1)*len; z_n = (Z0-Z1)/3 = "
                    "((r0-r1)+j*(x0-x1))/3*len. Engine Z0 = z_s+3*z_n = Z0, Z1 = z_s."),
    }
    with open(OUT, "w") as f:
        json.dump(report, f, indent=2)

    print(f"IEEE feeder: {meta['name']} -- {meta['total_buses']} buses, "
          f"{meta['total_loads']} loads; path {meta['path_buses']} buses "
          f"({meta['path_homes']} homes), end-to-end |Z| {meta['end_to_end_ohm']} ohm")
    for s in summaries:
        print(f"  {s['label']:32s} Vmin {s['v_min_engine']:7.3f}  In {s['neutral_current_a']:6.1f}A  "
              f"VUF {s['vuf_pct']:5.2f}%  dev pp {s['max_dev_pandapower_v']*1000:6.2f} mV  "
              f"dev odss {s['max_dev_opendss_v']*1000:6.2f} mV")
    print(f"  no-load max deviation across all three: {noload_max_dev*1000:.4f} mV")

    assert all(s["engine_converged"] and s["pandapower_converged"] and s["opendss_converged"]
               for s in summaries), "a solver failed to converge"
    assert noload_max_dev < 1e-3, f"no-load not exact: {noload_max_dev} V"
    assert worst_pp < 0.015, f"engine vs pandapower too far on real IEEE data: {worst_pp} V"
    assert worst_od < 0.05, f"engine vs OpenDSS beyond formulation offset: {worst_od} V"
    print(f"self-check passed: engine<->pandapower worst {worst_pp*1000:.2f} mV "
          f"(exact reference), engine<->OpenDSS worst {worst_od*1000:.2f} mV "
          f"(known small formulation offset) on real IEEE European LV cable data")


if __name__ == "__main__":
    main()
