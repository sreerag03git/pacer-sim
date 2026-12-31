"""Unbalanced three-phase MV distribution load-flow (validation capability, V12).

PACER's calibrated Monte-Carlo runs on one radial LV route (``solve_feeder``); V11
added a radial *tree* on the LV four-wire model (``solve_tree``). Medium-voltage
primary feeders need elements neither of those represents: full 3x3 mutually-coupled
line matrices, tap-changing voltage regulators, in-line transformers (different
voltage levels), delta-connected loads and shunt capacitors.

This module is a self-contained unbalanced three-phase backward/forward sweep built
on Kersting's generalised matrices (W.H. Kersting, *Distribution System Modeling and
Analysis*). Every series element -- line, regulator, transformer -- is one branch with
three 3x3 matrices::

    forward (voltage):   V[k] = A[k] @ V[parent] - B[k] @ I[k]
    backward (current):  I[parent] += D[k] @ I[k]

so lines, regulators and transformers share one sweep. A[k]=D[k]=diag(ratio) with
ratio = V_child / V_parent at no load (1 for a line, the tap for a regulator, the turns
ratio for a transformer); B[k] is the element's series impedance referred to the child
side (the full 3x3 for a line, usually ~0 for a regulator). Nodes carry wye loads
(line-to-ground), delta loads (line-to-line) and shunt admittances (capacitors).

It is a validation capability only -- deliberately NOT imported by the engine core, so
``solve_feeder`` and the golden Monte-Carlo path stay byte-identical. Validated
element-by-element against pandapower and OpenDSS (see scripts/validate_mv.py, V12).

Scope: radial tree; grounded-wye reference (bus voltages are line-to-ground); constant-
power / constant-admittance elements. In-line transformers are modelled as per-phase
ratio + series impedance (Yg-Yg, the common in-line connection, e.g. IEEE-13 XFM-1); a
phase-shifting delta connection is out of scope.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Balanced positive-sequence source angles, matching engine.loadflow._PHASE_ANGLE_DEG.
_A = np.exp(1j * np.deg2rad(120.0))
_SRC_UNIT = np.array([1.0 + 0j, _A**2, _A])  # [0, -120, +120] deg
_EYE = np.eye(3, dtype=complex)
_EPS_FRAC = 1e-6  # guard load-current division vs a collapsed node, as a fraction of v_ln
#               (relative, not an absolute volt, so it also holds in per-unit)


@dataclass
class MVFeeder:
    """A radial MV feeder as a branch-per-node tree (node 0 = source).

    parent[k] is node k's upstream node (parent[0] = -1); nodes are in BFS order
    (parent[k] < k). A/B/D are the per-branch generalised matrices feeding node k
    (slot 0 is an unused placeholder). Loads/shunts are per node.
    """

    parent: np.ndarray      # (N,) int, parent[0] = -1
    A: np.ndarray           # (N,3,3) complex forward voltage-ratio matrix
    B: np.ndarray           # (N,3,3) complex series-drop matrix (referred to child)
    D: np.ndarray           # (N,3,3) complex backward current-ratio matrix
    s_wye: np.ndarray       # (N,3) complex, line-to-ground load VA per phase
    s_delta: np.ndarray     # (N,3) complex, line-to-line load VA [ab, bc, ca]
    y_shunt: np.ndarray     # (N,3) complex, shunt admittance per phase (caps: +jB)
    v_ln: float             # source line-to-ground voltage magnitude (V)
    bus_id: list            # labels, for reporting

    @property
    def n_nodes(self) -> int:
        return int(self.parent.size)


@dataclass
class MVSolution:
    v_node: np.ndarray      # (N,3) complex line-to-ground voltages
    i_branch: np.ndarray    # (N,3) complex child-side branch currents; slot 0 = total source injection
    i_src: np.ndarray       # (3,) complex total slack current (== i_branch[0])
    iters: int
    converged: bool

    def vmag(self) -> np.ndarray:
        """(N,3) line-to-ground voltage magnitudes."""
        return np.abs(self.v_node)

    def v_min(self) -> float:
        """Smallest line-to-ground magnitude (volts) over non-source nodes (nan if none).
        Absolute, not per-unit: on a feeder with a step-down transformer the LV nodes win
        by construction, so compare per-unit externally for cross-level worst-undervoltage."""
        if self.v_node.shape[0] <= 1:
            return float("nan")
        return float(np.abs(self.v_node[1:]).min())

    def summary(self) -> str:
        """One-glance solve report for logs/debugging (not used by the solver)."""
        n = int(self.v_node.shape[0])
        status = "converged" if self.converged else "NOT converged"
        return (f"MVSolution: {n} nodes, {status} in {self.iters} iters, "
                f"min|V|={self.v_min():.1f} V, max|I_src|={float(np.abs(self.i_src).max()):.1f} A")


class MVFeederBuilder:
    """Append-only builder; nodes are created in parent-before-child order."""

    def __init__(self, v_ln: float) -> None:
        self.v_ln = float(v_ln)
        self._parent = [-1]
        self._A = [_EYE.copy()]
        self._B = [np.zeros((3, 3), complex)]
        self._D = [_EYE.copy()]
        self._sw = [np.zeros(3, complex)]
        self._sd = [np.zeros(3, complex)]
        self._ys = [np.zeros(3, complex)]
        self._id = ["source"]

    def _add(self, parent: int, A, B, D, label) -> int:
        if not (0 <= parent < len(self._parent)):
            raise ValueError(f"parent {parent} out of range for node {len(self._parent)}")
        self._parent.append(int(parent))
        self._A.append(np.asarray(A, complex).reshape(3, 3))
        self._B.append(np.asarray(B, complex).reshape(3, 3))
        self._D.append(np.asarray(D, complex).reshape(3, 3))
        self._sw.append(np.zeros(3, complex))
        self._sd.append(np.zeros(3, complex))
        self._ys.append(np.zeros(3, complex))
        self._id.append(label if label is not None else f"n{len(self._parent) - 1}")
        return len(self._parent) - 1

    def line(self, parent: int, zabc, label=None) -> int:
        """A line segment with full 3x3 series impedance ``zabc`` (ohms)."""
        return self._add(parent, _EYE, zabc, _EYE, label)

    def regulator(self, parent: int, ratio_abc, zabc=None, label=None) -> int:
        """A per-phase tap regulator. ratio_abc = V_child/V_parent (tap, e.g. 1.05)."""
        r = np.asarray(ratio_abc, float)
        if r.shape == ():
            r = np.full(3, float(r))
        A = np.diag(r.astype(complex))
        B = np.zeros((3, 3), complex) if zabc is None else np.asarray(zabc, complex).reshape(3, 3)
        return self._add(parent, A, B, A, label)

    def transformer(self, parent: int, ratio, zabc, label=None) -> int:
        """An in-line Yg-Yg transformer. ratio = V_child/V_parent nominal turns ratio
        (e.g. 0.48/4.16); zabc = series impedance referred to the child (LV) side."""
        r = np.asarray(ratio, float)
        if r.shape == ():
            r = np.full(3, float(r))
        A = np.diag(r.astype(complex))
        return self._add(parent, A, zabc, A, label)

    def _vnode(self, node: int) -> int:
        if not (0 <= node < len(self._parent)):
            raise ValueError(f"node {node} out of range for {len(self._parent)} nodes")
        return node

    def wye(self, node: int, s_abc) -> None:
        """Line-to-ground (star) load VA per phase at ``node`` (adds)."""
        node = self._vnode(node)
        self._sw[node] = self._sw[node] + np.asarray(s_abc, complex)

    def delta(self, node: int, s_abc) -> None:
        """Line-to-line (delta) load VA [ab, bc, ca] at ``node`` (adds)."""
        node = self._vnode(node)
        self._sd[node] = self._sd[node] + np.asarray(s_abc, complex)

    def shunt(self, node: int, y_abc) -> None:
        """Shunt admittance per phase at ``node`` (capacitor: +jB) (adds)."""
        node = self._vnode(node)
        self._ys[node] = self._ys[node] + np.asarray(y_abc, complex)

    def build(self) -> MVFeeder:
        return MVFeeder(
            parent=np.array(self._parent, int),
            A=np.array(self._A), B=np.array(self._B), D=np.array(self._D),
            s_wye=np.array(self._sw), s_delta=np.array(self._sd), y_shunt=np.array(self._ys),
            v_ln=self.v_ln, bus_id=list(self._id),
        )


def _node_injection(v: np.ndarray, f: MVFeeder, np_exp=0.0, nq_exp=0.0) -> np.ndarray:
    """Current drawn INTO local elements at each node (N,3), from present voltages.

    Wye load: conj(S/V_lg), optionally voltage-dependent (ZIP) --
    S = P0*(|V|/Vln)^np_exp + jQ0*(|V|/Vln)^nq_exp (0 = constant power, the default;
    1 = constant current; 2 = constant impedance). Delta load: conj(S/V_ll) (constant
    power) converted to line currents. Shunt: Y*V_lg (a capacitor Y=+jB draws leading).
    With np_exp = nq_exp = 0 this is byte-identical to the constant-power injection."""
    eps = _EPS_FRAC * f.v_ln  # collapsed-node guard, scaled to the voltage base
    inj = np.zeros_like(v)
    # wye (guard tiny |V| so a transient collapse doesn't blow up the division)
    big = np.abs(v) > eps
    s_wye = f.s_wye
    if np.any(np_exp) or np.any(nq_exp):            # voltage-dependent (ZIP) wye loads
        frac = np.where(big, np.abs(v) / f.v_ln, 1.0)
        s_wye = np.real(f.s_wye) * frac ** np_exp + 1j * (np.imag(f.s_wye) * frac ** nq_exp)
    inj = np.where(big & (f.s_wye != 0), np.conj(s_wye / np.where(big, v, 1.0)), inj)
    # shunt admittance
    inj = inj + f.y_shunt * v
    # delta -> line currents, only where a node actually has a delta load
    has_d = np.any(f.s_delta != 0, axis=1)
    if np.any(has_d):
        vll = np.stack([v[:, 0] - v[:, 1], v[:, 1] - v[:, 2], v[:, 2] - v[:, 0]], axis=1)
        okd = (np.abs(vll) > eps) & (f.s_delta != 0)
        idl = np.where(okd, np.conj(f.s_delta / np.where(np.abs(vll) > eps, vll, 1.0)), 0.0)
        line_d = np.stack([idl[:, 0] - idl[:, 2], idl[:, 1] - idl[:, 0], idl[:, 2] - idl[:, 1]], axis=1)
        inj = inj + np.where(has_d[:, None], line_d, 0.0)
    return inj


def solve_mv(feeder: MVFeeder, max_iter: int = 100, tol: float = 1e-8,
             np_exp=0.0, nq_exp=0.0) -> MVSolution:
    """Unbalanced three-phase backward/forward sweep (Kersting generalised matrices).

    np_exp / nq_exp are optional ZIP (voltage-dependent) wye-load exponents -- scalar or
    per-node, length N: 0 = constant power (default), 1 = constant current, 2 = constant
    impedance. The default (both 0) is byte-identical to the constant-power solver."""
    parent = feeder.parent
    n = feeder.n_nodes
    if n == 0:
        z = np.zeros((0, 3), complex)
        return MVSolution(z, z, np.zeros(3, complex), 0, True)
    order_ok = n == 1 or (np.all(parent[1:] >= 0) and np.all(parent[1:] < np.arange(1, n)))
    if not (parent[0] == -1 and order_ok):
        raise ValueError("MVFeeder nodes must be in parent-before-child (BFS) order, "
                         "with every non-root parent a valid earlier node (0 <= parent < k)")
    max_iter = max(int(max_iter), 1)
    np_exp = np.asarray(np_exp, dtype=float)
    nq_exp = np.asarray(nq_exp, dtype=float)
    if np_exp.ndim == 1:                            # per-node exponent -> column to broadcast over (N,3)
        np_exp = np_exp[:, None]
    if nq_exp.ndim == 1:
        nq_exp = nq_exp[:, None]

    vsrc = feeder.v_ln * _SRC_UNIT
    A, B, D = feeder.A, feeder.B, feeder.D

    # initialise by a no-load forward pass so transformer ratios set each level's base
    v = np.tile(vsrc, (n, 1))
    for k in range(1, n):
        v[k] = A[k] @ v[parent[k]]

    converged = False
    it = 0
    i_branch = np.zeros((n, 3), complex)
    for it in range(1, max_iter + 1):
        inj = _node_injection(v, feeder, np_exp, nq_exp)
        # backward: child-side branch current = node injection + sum of children (via D)
        i_branch = inj.copy()
        for k in range(n - 1, 0, -1):
            i_branch[parent[k]] += D[k] @ i_branch[k]
        # forward: propagate voltages root -> leaves
        v_new = v.copy()
        v_new[0] = vsrc
        for k in range(1, n):
            v_new[k] = A[k] @ v_new[parent[k]] - B[k] @ i_branch[k]
        dv = float(np.abs(v_new - v).max())
        v = v_new
        if dv < tol * feeder.v_ln:
            converged = True
            break

    # total slack current = node-0's own injection + every child branch referred to the
    # source side -- exactly what the backward sweep accumulated into i_branch[0].
    return MVSolution(v, i_branch, i_branch[0].copy(), it, converged)
