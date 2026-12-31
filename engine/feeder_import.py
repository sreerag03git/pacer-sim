"""Branched four-wire load flow + feeder importer (additive extension of loadflow.py).

`engine/loadflow.py`'s `solve_feeder` solves a single radial *route* (homes strung
along one chain) with a reverse-cumulative-sum sweep. This module generalises the
SAME backward/forward sweep to an arbitrary radial *tree* (a trunk with laterals),
and adds an importer that builds the tree from a real feeder model.

`solve_tree` is a faithful generalisation of `solve_feeder`: on a single chain it
reproduces it to numerical precision (checked in scripts/validate_branched.py). It is
a NEW function -- `solve_feeder` and the engine's golden Monte-Carlo path are not
touched. Loads may be per-phase (so single-phase taps and three-phase loads both
work); each segment carries a phase self-impedance z_s (all three phases) and a
shared neutral z_n = (Z0 - Z1)/3, exactly as the sequence mapping in V9/V10.

Scope (honest): radial tree, four-wire wye loads, voltage-dependent exponential load
model, ideal balanced source at the head. No mutual-coupled 3x3 line matrices beyond
the sequence (z_s, z_n) form, no in-line voltage regulators / transformers / shunt
capacitors / delta loads -- so it solves a branched LV secondary such as the IEEE
European LV Test Feeder, not the MV IEEE 13/34/123 with their regulators and
transformers (those remain a further extension).

Pure numpy + an optional networkx/pandapower import only inside the importer.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from engine.loadflow import _PHASE_ANGLE_DEG


@dataclass
class TreeFeeder:
    """A radial-tree feeder. Node 0 is the head (slack); every other node k has a
    parent and an upstream segment (z_s[k], z_n[k]). Loads are per-phase."""
    parent: np.ndarray        # (N,) int, parent[0] = -1 (head)
    z_s: np.ndarray           # (N,) complex, phase self-Z of the segment feeding node k (z_s[0]=0)
    z_n: np.ndarray           # (N,) complex, neutral Z of that segment (z_n[0]=0)
    p_abc: np.ndarray         # (N,3) float, active load per phase at node k (W)
    q_abc: np.ndarray         # (N,3) float, reactive load per phase at node k (var)
    v_ln: float               # head line-to-neutral voltage (V)
    bus_id: list              # external id of each node (for mapping results back)

    @property
    def n_nodes(self) -> int:
        return int(self.parent.size)

    def end_to_end_ohm(self) -> float:
        """|Z| of the longest root->leaf phase path (near->far reach of the tree)."""
        N = self.parent.size
        if N == 0:
            return 0.0
        zc = np.zeros(N, dtype=complex)
        for k in range(1, N):                      # parent precedes child (BFS order)
            zc[k] = zc[self.parent[k]] + self.z_s[k]
        return float(np.abs(zc).max())


@dataclass
class TreeSolution:
    v_ln_abc: np.ndarray      # (N,3) complex line-to-neutral voltage at every node
    v_neutral: np.ndarray     # (N,) complex neutral-conductor potential
    i_src_phase: np.ndarray   # (3,) complex head phase currents
    i_src_neutral: complex    # head neutral current
    iters: int
    converged: bool

    def v_min(self) -> float:
        """Smallest line-to-neutral magnitude over all nodes/phases. In a loads-only
        radial model the minimum falls on a loaded node anyway -- the neutral shift
        lifts unloaded phases above nominal."""
        if self.v_ln_abc.size == 0:
            return float("nan")
        return float(np.abs(self.v_ln_abc).min())

    def summary(self) -> str:
        """One-glance solve report for logs/debugging (not used by the solver)."""
        n = int(self.v_ln_abc.shape[0])
        status = "converged" if self.converged else "NOT converged"
        return (f"TreeSolution: {n} nodes, {status} in {self.iters} iters, "
                f"min|V|={self.v_min():.1f} V, |I_n,src|={abs(self.i_src_neutral):.1f} A")


def solve_tree(
    tree: TreeFeeder,
    z_src_ph: complex = 0j,
    z_src_n: complex = 0j,
    np_exp=0.0,
    nq_exp=0.0,
    max_iter: int = 40,
    tol: float = 1e-8,
) -> TreeSolution:
    """Backward/forward sweep on a radial tree (Kersting ladder generalised to
    laterals). Returns per-node three-phase line-to-neutral voltages.

    Nodes must be in a valid forward order: parent index < child index (node 0 is the
    head). `z_src_*` are an optional aggregate head impedance; `tol` is in pu of v_ln.
    """
    parent = np.asarray(tree.parent, dtype=int)
    N = parent.size
    vsrc = tree.v_ln * np.exp(1j * np.deg2rad(_PHASE_ANGLE_DEG))
    if N == 0:
        return TreeSolution(np.zeros((0, 3), complex), np.zeros(0, complex),
                            np.zeros(3, complex), 0j, 0, True)
    order_ok = N == 1 or (np.all(parent[1:] >= 0) and np.all(parent[1:] < np.arange(1, N)))
    if not (parent[0] == -1 and order_ok):
        raise ValueError("TreeFeeder nodes must be in forward order: node 0 the head, "
                         "0 <= parent index < child index (use build_tree_from_pandapower)")
    max_iter = max(int(max_iter), 1)

    z_s = np.asarray(tree.z_s, dtype=complex)
    z_n = np.asarray(tree.z_n, dtype=complex)
    s_abc = np.asarray(tree.p_abc, dtype=float) + 1j * np.asarray(tree.q_abc, dtype=float)  # (N,3) VA
    np_exp = np.asarray(np_exp, dtype=float)
    nq_exp = np.asarray(nq_exp, dtype=float)
    if np_exp.ndim == 1:                            # per-node exponent -> column to broadcast over (N,3)
        np_exp = np_exp[:, None]
    if nq_exp.ndim == 1:
        nq_exp = nq_exp[:, None]
    mag_abc = np.abs(s_abc)
    has_load = mag_abc > 0.0

    rev = range(N - 1, 0, -1)                       # children before parents (BFS reversed)

    v_ph = np.tile(vsrc, (N, 1)).astype(complex)    # (N,3) phase-conductor potential
    v_n = np.zeros(N, dtype=complex)                # neutral-conductor potential
    tol_v = tol * tree.v_ln
    it = 0
    converged = False
    for it in range(1, max_iter + 1):
        v_ln_abc = v_ph - v_n[:, None]              # (N,3) what each load sees
        amag = np.abs(v_ln_abc)
        frac = np.where(amag > 1e-6, amag / tree.v_ln, 1.0)
        s = (np.real(s_abc) * frac ** np_exp) + 1j * (np.imag(s_abc) * frac ** nq_exp)
        i_load = np.where(has_load & (amag > 1e-6), np.conj(s / v_ln_abc), 0.0)  # (N,3)

        # backward sweep: branch current feeding node k = its own load + the branch
        # currents of its children (reverse BFS order visits children before parents)
        j_ph = i_load.copy()
        for k in rev:
            j_ph[parent[k]] += j_ph[k]
        j_n = -j_ph.sum(axis=1)                     # (N,) neutral branch current

        # forward sweep: head holds vsrc behind the (optional) source impedance
        v_ph_new = np.empty((N, 3), dtype=complex)
        v_n_new = np.empty(N, dtype=complex)
        v_ph_new[0] = vsrc - z_src_ph * j_ph[0]
        v_n_new[0] = -z_src_n * j_n[0]
        for k in range(1, N):
            pk = parent[k]
            v_ph_new[k] = v_ph_new[pk] - z_s[k] * j_ph[k]
            v_n_new[k] = v_n_new[pk] - z_n[k] * j_n[k]

        dv = float(np.max(np.abs((v_ph_new - v_n_new[:, None]) - v_ln_abc)))
        v_ph, v_n = v_ph_new, v_n_new
        if dv < tol_v:
            converged = True
            break

    return TreeSolution(v_ph - v_n[:, None], v_n, j_ph[0].copy(), complex(j_n[0]), it, converged)


def build_tree_from_pandapower(net, load_scale: float = 1.0) -> TreeFeeder:
    """Import a pandapower feeder (e.g. networks.ieee_european_lv_asymmetric) as a
    radial TreeFeeder rooted at the transformer LV bus.

    Each line's sequence impedances map to the four-wire form z_s = Z1, z_n =
    (Z0-Z1)/3 (the V9/V10 mapping). Only in-service lines and in-service
    asymmetric_load rows are imported (per-phase wye loads). The in-service LV network
    reachable from the head must be a radial tree: a loop or a parallel line raises, and
    demand modelled outside asymmetric_load (net.load / sgen / storage) raises rather
    than being silently dropped. Loads on buses with no path to the head are not part of
    this feeder and are excluded.
    """
    import networkx as nx

    root = int(net.trafo.lv_bus.iloc[0])
    v_ll = float(net.bus.vn_kv.loc[root]) * 1000.0
    v_ln = v_ll / np.sqrt(3.0)

    lines = net.line[net.line.in_service] if "in_service" in net.line else net.line
    g = nx.Graph()
    edges = []
    for _, L in lines.iterrows():
        a, b = int(L.from_bus), int(L.to_bus)
        g.add_edge(a, b, idx=int(L.name))
        edges.append((a, b))
    comp = nx.node_connected_component(g, root)
    # Count real in-service line ROWS inside the root component: a tree has nodes-1.
    # (a plain nx.Graph collapses parallel lines, so counting graph edges would miss
    # a same-bus-pair parallel -- count the rows to catch loops AND parallels.)
    n_edges = sum(1 for a, b in edges if a in comp and b in comp)
    if n_edges != len(comp) - 1:
        raise ValueError("LV network is not radial (loop or parallel line in the root "
                         "component); solve_tree needs a tree")
    # refuse to silently drop demand modelled outside asymmetric_load
    for tbl in ("load", "sgen", "storage"):
        t = getattr(net, tbl, None)
        if t is not None and len(t) and (("in_service" not in t) or bool(t.in_service.any())):
            raise ValueError(f"net.{tbl} has entries; build_tree_from_pandapower imports "
                             "only asymmetric_load (per-phase wye loads)")

    bfs = list(nx.bfs_tree(g, root).nodes())        # root first, parent before child
    idx = {b: i for i, b in enumerate(bfs)}
    N = len(bfs)
    parent = np.full(N, -1, dtype=int)
    z_s = np.zeros(N, dtype=complex)
    z_n = np.zeros(N, dtype=complex)
    for p, c in nx.bfs_tree(g, root).edges():
        row = net.line.loc[g[p][c]["idx"]]
        Lkm = row.length_km
        z1 = complex(row.r_ohm_per_km, row.x_ohm_per_km) * Lkm
        z0 = complex(row.r0_ohm_per_km, row.x0_ohm_per_km) * Lkm
        k = idx[c]
        parent[k] = idx[p]
        z_s[k] = z1
        z_n[k] = (z0 - z1) / 3.0

    p_abc = np.zeros((N, 3))
    q_abc = np.zeros((N, 3))
    aloads = net.asymmetric_load
    if "in_service" in aloads:
        aloads = aloads[aloads.in_service]
    for _, Ld in aloads.iterrows():
        b = int(Ld.bus)
        if b in idx:
            k = idx[b]
            p_abc[k] += np.array([Ld.p_a_mw, Ld.p_b_mw, Ld.p_c_mw]) * 1e6 * load_scale
            q_abc[k] += np.array([Ld.q_a_mvar, Ld.q_b_mvar, Ld.q_c_mvar]) * 1e6 * load_scale

    return TreeFeeder(parent, z_s, z_n, p_abc, q_abc, v_ln, bfs)
