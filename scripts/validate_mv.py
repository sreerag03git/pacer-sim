"""V12 -- validate engine/mv_feeder.py (the unbalanced MV solver) element by element
against OpenDSS, assemble a full branched MV feeder with every element and check it
end-to-end against OpenDSS, and cross-check a symmetric sub-case against pandapower.

OpenDSS is the primary reference (it natively models full 3x3 line matrices, tap
regulators, transformers, delta loads and shunt caps); pandapower corroborates the
symmetric wye sub-case in a different (sequence) frame -- the same two tools cross-
checked in V9-V11. A pure-numpy self-check (no external solver) also pins the matrix
sweep against independent scalar fixed-points and the exact no-load element ratios, so
the core is covered even where OpenDSS/pandapower are absent (e.g. CI).

Run:  python scripts/validate_mv.py   (needs dev-only OpenDSSDirect.py + pandapower)
Writes validation/v12_mv.json. OpenDSS loads are pinned Vminpu=0.8 (stay constant-PQ,
matching the engine) and lines carry cmatrix=0 (no shunt charging).
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine.mv_feeder import MVFeederBuilder, solve_mv  # noqa: E402

VLL = 4160.0
VLN = VLL / np.sqrt(3)
TANPHI = float(np.tan(np.arccos(0.9)))
CMAT = "cmatrix=(0 | 0 0 | 0 0 0)"
VLIM = "Vminpu=0.8 Vmaxpu=1.2"
SRC = f"New Circuit.t basekv={VLL/1000} pu=1.0 phases=3 bus1=src R1=1e-6 X1=1e-6 R0=1e-6 X0=1e-6"

ZABC = np.array([
    [0.20 + 0.50j, 0.06 + 0.20j, 0.06 + 0.18j],
    [0.06 + 0.20j, 0.21 + 0.49j, 0.06 + 0.19j],
    [0.06 + 0.18j, 0.06 + 0.19j, 0.20 + 0.51j],
])
ZABC2 = np.array([
    [0.30 + 0.62j, 0.09 + 0.24j, 0.08 + 0.22j],
    [0.09 + 0.24j, 0.31 + 0.60j, 0.09 + 0.23j],
    [0.08 + 0.22j, 0.09 + 0.23j, 0.30 + 0.63j],
])


# --------------------------------------------------------------------------- OpenDSS
def _dss():
    import opendssdirect as dss
    return dss


def dss_run(lines):
    dss = _dss()
    dss.Command("Clear")
    for ln in lines:
        dss.Command(ln)
    dss.Command("Set voltagebases=[4.16, 0.48]")
    dss.Command("Calcvoltagebases")
    dss.Command("Set tolerance=1e-10")
    dss.Command("Set maxiterations=200")
    dss.Command("Solve")
    if not dss.Solution.Converged():
        raise RuntimeError("OpenDSS did not converge")


def dss_vlg(bus):
    dss = _dss()
    dss.Circuit.SetActiveBus(bus)
    v = np.array(dss.Bus.Voltages())
    v = v[0::2] + 1j * v[1::2]
    nodes = list(dss.Bus.Nodes())
    out = np.zeros(3, complex)
    for ph in (1, 2, 3):
        if ph in nodes:
            out[ph - 1] = v[nodes.index(ph)]
    return out


def _rmat(z):
    return "|".join(" ".join(f"{x:.8f}" for x in row[: i + 1]) for i, row in enumerate(z.real))


def _xmat(z):
    return "|".join(" ".join(f"{x:.8f}" for x in row[: i + 1]) for i, row in enumerate(z.imag))


def _line(name, b1, b2, z):
    return (f"New Line.{name} bus1={b1} bus2={b2} phases=3 rmatrix=({_rmat(z)}) "
            f"xmatrix=({_xmat(z)}) {CMAT} length=1 units=none")


def _wye(name, bus, s):
    out = []
    for i, ph in enumerate((1, 2, 3)):
        out.append(f"New Load.{name}{ph} bus1={bus}.{ph} phases=1 conn=wye model=1 "
                   f"kV={np.abs(VLN)/1000:.8f} kW={s[i].real/1000:.8f} kvar={s[i].imag/1000:.8f} {VLIM}")
    return out


# --------------------------------------------------------------------------- elements
def check_elements():
    """Each MV element in isolation: engine vs OpenDSS, returns dict name -> dev (V)."""
    out = {}

    # 3x3 mutual line
    S = np.array([800e3, 600e3, 500e3]) * (1 + 1j * TANPHI)
    b = MVFeederBuilder(VLN); n = b.line(0, ZABC); b.wye(n, S)
    sol = solve_mv(b.build())
    dss_run([SRC, _line("l1", "src", "b", ZABC)] + _wye("l", "b", S))
    out["mutual_line"] = float(np.abs(sol.v_node[1] - dss_vlg("b")).max())

    # per-phase tap regulator
    taps = [1.05, 1.025, 1.0]
    S = np.array([700e3, 650e3, 600e3]) * (1 + 1j * TANPHI)
    b = MVFeederBuilder(VLN); r = b.regulator(0, taps); n = b.line(r, ZABC); b.wye(n, S)
    sol = solve_mv(b.build())
    dl = [SRC]
    for i, ph in enumerate((1, 2, 3)):
        dl.append(f"New Transformer.rg{ph} phases=1 windings=2 buses=(src.{ph}.0, rb.{ph}.0) "
                  f"conns=(wye,wye) kvs=({VLN/1000:.8f},{VLN/1000:.8f}) kvas=(5000,5000) "
                  f"xhl=0.0001 %rs=(1e-5,1e-5) taps=(1.0,{taps[i]})")
    dl += [_line("l1", "rb", "b", ZABC)] + _wye("l", "b", S)
    dss_run(dl)
    out["regulator"] = float(np.abs(sol.v_node[2] - dss_vlg("b")).max())

    # Yg-Yg step-down transformer 4.16/0.48 kV
    VLL_LV = 480.0; VLN_LV = VLL_LV / np.sqrt(3)
    kva, xhl = 5000.0, 6.0
    zt = (1.0 + 1j * xhl) / 100 * ((VLL_LV / 1000) ** 2 * 1000 / kva)
    S = np.array([300e3, 250e3, 200e3]) * (1 + 1j * TANPHI)
    b = MVFeederBuilder(VLN); n1 = b.line(0, ZABC); n2 = b.transformer(n1, VLN_LV / VLN, zt * np.eye(3)); b.wye(n2, S)
    sol = solve_mv(b.build())
    dl = [SRC, _line("l1", "src", "m", ZABC),
          f"New Transformer.xf phases=3 windings=2 buses=(m, lv) conns=(wye,wye) "
          f"kvs=({VLL/1000},{VLL_LV/1000}) kvas=({kva},{kva}) xhl={xhl} %rs=(0.5,0.5)"]
    for i, ph in enumerate((1, 2, 3)):
        dl.append(f"New Load.l{ph} bus1=lv.{ph} phases=1 conn=wye model=1 kV={VLN_LV/1000:.8f} "
                  f"kW={S[i].real/1000:.8f} kvar={S[i].imag/1000:.8f} {VLIM}")
    dss_run(dl)
    out["transformer"] = float(np.abs(sol.v_node[2] - dss_vlg("lv")).max())

    # delta (line-to-line) load
    Sd = np.array([400e3, 300e3, 200e3]) * (1 + 1j * TANPHI)
    b = MVFeederBuilder(VLN); n = b.line(0, ZABC); b.delta(n, Sd)
    sol = solve_mv(b.build())
    dl = [SRC, _line("l1", "src", "b", ZABC)]
    for i, pr in ((0, "1.2"), (1, "2.3"), (2, "3.1")):
        dl.append(f"New Load.d{i} bus1=b.{pr} phases=1 conn=delta model=1 kV={VLL/1000:.8f} "
                  f"kW={Sd[i].real/1000:.8f} kvar={Sd[i].imag/1000:.8f} {VLIM}")
    dss_run(dl)
    out["delta_load"] = float(np.abs(sol.v_node[1] - dss_vlg("b")).max())

    # shunt capacitor
    S = np.array([800e3, 600e3, 500e3]) * (1 + 1j * TANPHI)
    Q3 = 900e3; Bph = (Q3 / 3) / VLN ** 2
    b = MVFeederBuilder(VLN); n = b.line(0, ZABC); b.wye(n, S); b.shunt(n, [1j * Bph] * 3)
    sol = solve_mv(b.build())
    dss_run([SRC, _line("l1", "src", "b", ZABC)] + _wye("l", "b", S)
            + [f"New Capacitor.c1 bus1=b phases=3 kvar={Q3/1000} kv={VLL/1000}"])
    out["shunt_cap"] = float(np.abs(sol.v_node[1] - dss_vlg("b")).max())
    return out


def check_full_feeder():
    """A branched MV feeder with every element, end-to-end vs OpenDSS.
    Returns (bus rows for the app, worst dev in V)."""
    taps = [1.05, 1.025, 1.0]
    VLL_LV = 480.0; VLN_LV = VLL_LV / np.sqrt(3)
    kva, xhl = 2000.0, 6.0
    zt = (1.0 + 1j * xhl) / 100 * ((VLL_LV / 1000) ** 2 * 1000 / kva)
    Sa = np.array([500e3, 450e3, 400e3]) * (1 + 1j * TANPHI)
    Sb = np.array([300e3, 350e3, 250e3]) * (1 + 1j * TANPHI)
    Sdb = np.array([150e3, 120e3, 100e3]) * (1 + 1j * TANPHI)
    Sd = np.array([120e3, 100e3, 90e3]) * (1 + 1j * TANPHI)
    Q3 = 600e3; Bph = (Q3 / 3) / VLN ** 2

    bld = MVFeederBuilder(VLN)
    a = bld.line(0, ZABC, "a"); bld.wye(a, Sa); bld.shunt(a, [1j * Bph] * 3)
    rg = bld.regulator(a, taps, label="rg")
    bb = bld.line(rg, ZABC2, "b"); bld.wye(bb, Sb); bld.delta(bb, Sdb)
    c = bld.line(a, ZABC, "c")
    d = bld.transformer(c, VLN_LV / VLN, zt * np.eye(3), "d"); bld.wye(d, Sd)
    sol = solve_mv(bld.build())
    idx = {"a": a, "rg": rg, "b": bb, "c": c, "d": d}
    vnom = {"a": VLN, "rg": VLN, "b": VLN, "c": VLN, "d": VLN_LV}

    dl = [SRC, _line("l1", "src", "a", ZABC)] + _wye("la", "a", Sa)
    dl.append(f"New Capacitor.ca bus1=a phases=3 kvar={Q3/1000} kv={VLL/1000}")
    for i, ph in enumerate((1, 2, 3)):
        dl.append(f"New Transformer.rg{ph} phases=1 windings=2 buses=(a.{ph}.0, rg.{ph}.0) conns=(wye,wye) "
                  f"kvs=({VLN/1000:.8f},{VLN/1000:.8f}) kvas=(5000,5000) xhl=0.0001 %rs=(1e-5,1e-5) taps=(1.0,{taps[i]})")
    dl.append(_line("l2", "rg", "b", ZABC2))
    dl += _wye("lb", "b", Sb)
    for i, pr in ((0, "1.2"), (1, "2.3"), (2, "3.1")):
        dl.append(f"New Load.db{i} bus1=b.{pr} phases=1 conn=delta model=1 kV={VLL/1000:.8f} "
                  f"kW={Sdb[i].real/1000:.8f} kvar={Sdb[i].imag/1000:.8f} {VLIM}")
    dl.append(_line("l3", "a", "c", ZABC))
    dl.append(f"New Transformer.xf phases=3 windings=2 buses=(c, d) conns=(wye,wye) "
              f"kvs=({VLL/1000},{VLL_LV/1000}) kvas=({kva},{kva}) xhl={xhl} %rs=(0.5,0.5)")
    for i, ph in enumerate((1, 2, 3)):
        dl.append(f"New Load.ld{ph} bus1=d.{ph} phases=1 conn=wye model=1 kV={VLN_LV/1000:.8f} "
                  f"kW={Sd[i].real/1000:.8f} kvar={Sd[i].imag/1000:.8f} {VLIM}")
    dss_run(dl)

    rows, worst = [], 0.0
    for bn in ("a", "rg", "b", "c", "d"):
        ve = sol.v_node[idx[bn]]
        vd = dss_vlg(bn)
        dev = float(np.abs(ve - vd).max())
        worst = max(worst, dev)
        rows.append({"id": bn, "level": "LV" if bn == "d" else "MV",
                     "v_eng_pu": [float(x) for x in np.abs(ve) / vnom[bn]],
                     "v_dss_pu": [float(x) for x in np.abs(vd) / vnom[bn]],
                     "dev_mv": dev * 1000})
    return rows, worst, bool(sol.converged), int(sol.iters)


def check_pandapower():
    """A symmetric-line radial MV feeder + wye loads: engine vs pandapower runpp_3ph."""
    import pandapower as pp
    Zs, Zm = 0.25 + 0.55j, 0.08 + 0.20j
    zsym = np.full((3, 3), Zm); np.fill_diagonal(zsym, Zs)
    Z1, Z0 = Zs - Zm, Zs + 2 * Zm
    P = [np.array([600e3, 500e3, 400e3]), np.array([300e3, 350e3, 250e3])]
    bld = MVFeederBuilder(VLN)
    n1 = bld.line(0, zsym); bld.wye(n1, P[0] * (1 + 1j * TANPHI))
    n2 = bld.line(n1, zsym); bld.wye(n2, P[1] * (1 + 1j * TANPHI))
    sol = solve_mv(bld.build())

    net = pp.create_empty_network()
    buses = [pp.create_bus(net, vn_kv=VLL / 1000) for _ in range(3)]
    pp.create_ext_grid(net, buses[0], vm_pu=1.0, s_sc_max_mva=1e6, rx_max=0.1, r0x0_max=0.1, x0x_max=1.0)
    for f, t in ((0, 1), (1, 2)):
        pp.create_line_from_parameters(net, buses[f], buses[t], length_km=1.0, r_ohm_per_km=Z1.real,
                                       x_ohm_per_km=Z1.imag, r0_ohm_per_km=Z0.real, x0_ohm_per_km=Z0.imag,
                                       c_nf_per_km=0, c0_nf_per_km=0, max_i_ka=10)
    for bi, Pw in ((1, P[0]), (2, P[1])):
        pp.create_asymmetric_load(net, buses[bi], p_a_mw=Pw[0] / 1e6, p_b_mw=Pw[1] / 1e6, p_c_mw=Pw[2] / 1e6,
                                  q_a_mvar=Pw[0] * TANPHI / 1e6, q_b_mvar=Pw[1] * TANPHI / 1e6,
                                  q_c_mvar=Pw[2] * TANPHI / 1e6, type="wye")
    pp.runpp_3ph(net)
    vn = VLN
    worst = 0.0
    for k, bi in ((n1, 1), (n2, 2)):
        ppv = np.array([net.res_bus_3ph.vm_a_pu[buses[bi]], net.res_bus_3ph.vm_b_pu[buses[bi]],
                        net.res_bus_3ph.vm_c_pu[buses[bi]]]) * vn
        worst = max(worst, float(np.abs(np.abs(sol.v_node[k]) - ppv).max()))
    return worst, bool(net["converged"])


def self_check():
    """Pure-numpy checks needing no external solver (also the basis of the CI test).
    (1) no-load element ratios are exact; (2) a diagonal-Z (decoupled) balanced line
    equals three independent scalar fixed-point solves."""
    # (1) no-load ratios: V_child = ratio * V_source, no drop
    b = MVFeederBuilder(VLN); r = b.regulator(0, [1.05, 0.975, 1.0]); b.transformer(r, 0.5, np.zeros((3, 3)))
    sol = solve_mv(b.build())
    noload = float(np.abs(np.abs(sol.v_node[1]) - VLN * np.array([1.05, 0.975, 1.0])).max())
    noload2 = float(np.abs(np.abs(sol.v_node[2]) - 0.5 * np.abs(sol.v_node[1])).max())

    # (2) diagonal line (no mutual) + balanced load == independent scalar fixed points
    zd = np.diag([0.3 + 0.6j] * 3)
    S = np.array([900e3, 900e3, 900e3]) * (1 + 1j * TANPHI)
    b = MVFeederBuilder(VLN); n = b.line(0, zd); b.wye(n, S)
    sol = solve_mv(b.build(), max_iter=200, tol=1e-13)
    a = np.exp(1j * np.deg2rad(120.0))
    vsrc = VLN * np.array([1, a ** 2, a])
    scalar = []
    for ph in range(3):
        v = vsrc[ph]
        for _ in range(200):
            v = vsrc[ph] - zd[ph, ph] * np.conj(S[ph] / v)
        scalar.append(v)
    diag_dev = float(np.abs(sol.v_node[1] - np.array(scalar)).max())
    return {"noload_ratio_dev_v": max(noload, noload2), "diagonal_scalar_dev_v": diag_dev}


def main():
    sc = self_check()
    print("self-check (pure numpy):", sc)
    elems = check_elements()
    print("elements vs OpenDSS (V):", {k: round(v, 6) for k, v in elems.items()})
    rows, worst_full, conv, iters = check_full_feeder()
    print(f"full feeder vs OpenDSS: worst {worst_full*1000:.4f} mV, converged {conv}, {iters} iters")
    pp_worst, pp_conv = check_pandapower()
    print(f"pandapower cross-check: worst {pp_worst*1000:.4f} mV, converged {pp_conv}")

    out = {
        "feeder": {"v_ln": VLN, "v_ll": VLL, "lv_v_ln": 480.0 / np.sqrt(3),
                   "description": "Branched MV feeder: 3x3 mutual lines, a per-phase tap "
                                  "regulator, a Yg-Yg 4.16/0.48 kV in-line transformer, "
                                  "unbalanced wye + delta loads and a shunt capacitor."},
        "self_check": sc,
        "elements": [{"name": k, "dev_v": v, "reference": "OpenDSS"} for k, v in elems.items()],
        "full_feeder": {"buses": rows, "worst_dev_opendss_v": worst_full,
                        "converged": conv, "iters": iters},
        "pandapower_check": {"worst_dev_v": pp_worst, "converged": pp_conv,
                             "note": "symmetric-line wye sub-case, sequence frame"},
        "references": [
            "R.C. Dugan, OpenDSS (EPRI) -- unbalanced three-phase distribution solver",
            "pandapower runpp_3ph (sequence-frame three-phase Newton)",
            "W.H. Kersting, Distribution System Modeling and Analysis (generalised matrices)",
        ],
        "scope": "Radial tree; grounded-wye (line-to-ground) reference; constant-power loads "
                 "and constant-admittance shunts; Yg-Yg in-line transformers (phase-shifting "
                 "delta connections out of scope). Validated against OpenDSS (all elements) and "
                 "pandapower (symmetric sub-case). solve_mv is a validation capability -- it is "
                 "NOT wired into the calibrated PACER Monte-Carlo loop, which stays on the "
                 "radial LV route; solve_feeder and the golden run are byte-identical.",
    }
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "validation", "v12_mv.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=2)
    print("wrote", path)

    assert sc["noload_ratio_dev_v"] < 1e-9, "no-load ratio not exact"
    assert sc["diagonal_scalar_dev_v"] < 1e-7, "diagonal case disagrees with scalar solve"
    assert max(elems.values()) < 5e-3, "an element disagrees with OpenDSS"
    assert worst_full < 5e-3, "full feeder disagrees with OpenDSS"
    assert pp_worst < 5e-3, "pandapower cross-check disagrees"
    assert conv and pp_conv
    print("ALL MV VALIDATION CHECKS PASSED")


if __name__ == "__main__":
    main()
