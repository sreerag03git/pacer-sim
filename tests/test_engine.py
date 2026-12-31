"""Engine unit tests: safety rails, swappable thermal interface, Rule 4 estimator.

These complement the golden-regression suite with targeted checks that
exercise mechanisms the headline run does not isolate.

Run with pytest (``python -m pytest tests``) or standalone
(``python tests/test_engine.py``).
"""

from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.config import Config, ControllerMode
from engine.devices import build_devices
from engine.fuse import FuseBank, fit_gg_params, IEC_GG_GATES
from engine.grid import FeederModel
from engine.loadflow import nema_vuf, solve_feeder
from engine.montecarlo import run_monte_carlo, run_sweep
from engine.stats import clopper_pearson, two_proportion_z_test
from engine.pacer_core import PacerController
from engine.simulation import run_trial, scenario_structure
from engine.thermal import (
    IECThermalModel,
    IEEEThermalModel,
    PerPhaseIECThermal,
    TransformerThermalModel,
)


def test_fault_pass_through_fires() -> None:
    """With every device faulted, PACER must fall back to pass-through (no pacing),
    so the restart surge returns and blows the fuse just as the uncontrolled grid
    would -- whereas with no faults the same PACER scenario holds."""
    base = Config(seed=7, mc_runs=1)
    paced = run_trial(base.with_mode(ControllerMode.PACER), trial_index=0)
    faulted_cfg = Config(seed=7, mc_runs=1, fault_probability=1.0)
    faulted = run_trial(faulted_cfg.with_mode(ControllerMode.PACER), trial_index=0)

    # Pass-through removes the stagger/soft-start, so the peak is far higher and
    # the fuse blows -- demonstrating the rail is reachable and actually fires.
    assert faulted.peak_pu > paced.peak_pu + 0.3
    assert faulted.blew and not paced.blew


def test_thermal_interface_is_swappable() -> None:
    """Both the IEC 60076-7 and IEEE C57.91 implementations satisfy the same
    interface and produce physically sane, swappable behaviour."""
    load_profile = [0.75] * 30 + [1.8] * 30 + [0.9] * 60  # pu
    ambient = 40.0
    for model in (IECThermalModel(), IEEEThermalModel()):
        assert isinstance(model, TransformerThermalModel)
        model.reset(ambient)
        start_hs = model.hot_spot_c
        for k in load_profile:
            model.step(k, ambient, dt_min=1.0)
        # Hot-spot sits above top-oil above ambient; ageing accrues; overload heats.
        assert model.hot_spot_c >= model.top_oil_c >= ambient
        assert model.hot_spot_c > start_hs
        assert model.ageing_hours > 0.0


def test_impedance_estimator_tracks_true_feeder_impedance() -> None:
    """Rule 4's self-impedance estimator (median of dV/dI over the device's own
    load steps) must converge to the feeder's true upstream impedance."""
    cfg = Config(homes=60, seed=3)
    srng = np.random.default_rng(np.random.SeedSequence([cfg.seed, 0, 0]))
    dev = build_devices(cfg, srng)
    feeder = FeederModel(dev.home_phase, cfg.v_ln, cfg.power_factor, srng)
    ctrl = PacerController(dev, cfg)
    true_z = feeder.home_upstream_impedance()

    # Probe a few devices spread along the feeders: toggle each one's load on/off
    # (others idle) so its own current step is the only cause of the voltage step.
    targets = [0, dev.n_devices // 3, (2 * dev.n_devices) // 3, dev.n_devices - 1]
    minute = 0
    for tdev in targets:
        for _ in range(8):
            for level in (0.0, 1.0):
                served = np.zeros(dev.n_devices)
                served[tdev] = level
                home_power = np.bincount(dev.home, weights=served * dev.rated_kw, minlength=cfg.homes)
                v_home = feeder.home_voltages(home_power)
                i_dev = served * dev.rated_kw * 1000.0 / (cfg.v_ln * cfg.power_factor)
                ctrl.observe(cfg.day_start_minute + minute, v_home[dev.home], i_dev, valid=True)
                minute += 1

    est = ctrl.z_estimate
    for tdev in targets:
        truth = true_z[dev.home[tdev]]
        assert abs(est[tdev] - truth) < 0.01, f"device {tdev}: est {est[tdev]:.4f} vs true {truth:.4f}"


def test_fault_probability_validation() -> None:
    assert Config(fault_probability=0.5).validate() == []
    assert any("fault probability" in p for p in Config(fault_probability=1.5).validate())


def test_scenario_structure_reconciles() -> None:
    """The population description the UI's Structure view reads must be internally
    consistent (counts reconcile, shapes follow the config) and deterministic."""
    cfg = Config(homes=120, seed=5)
    s = scenario_structure(cfg)

    assert s["n_homes"] == cfg.homes
    # every home sits on exactly one phase; every device has exactly one phase/kind
    assert sum(s["homes_per_phase"]) == s["n_homes"]
    assert sum(s["devices_per_phase"]) == s["n_devices"]
    assert sum(s["kind_counts"]) == s["n_devices"]
    # shapes follow the config
    assert len(s["kind_counts"]) == 5 == len(s["appliance_labels"])
    for key in ("homes_per_phase", "devices_per_phase", "connected_kw_per_phase"):
        assert len(s[key]) == cfg.phases
    # physical sanity
    assert s["total_connected_kw"] > 0.0
    assert s["rated_phase_current_a"] > 0.0
    assert s["n_ac_homes"] <= s["n_homes"]
    assert 0 <= s["n_vulnerable"] <= s["n_devices"]
    # default fuse tightness 1.0 => fuse current equals the rated phase current
    assert abs(s["fuse_current_a"] - s["rated_phase_current_a"]) < 1e-6
    # pure function of the config -> identical on a second call
    assert scenario_structure(cfg) == s


def test_run_sweep_is_deterministic_and_ordered() -> None:
    """The sensitivity sweep must return a clean per-mode curve, be byte-stable
    across re-runs, and never show lockstep baseline beating PACER on blow-outs."""
    base = Config(homes=120, mc_runs=2, seed=7)  # loaded enough to exercise blow-outs
    modes = [ControllerMode.BASELINE, ControllerMode.PACER]
    values = [1.0, 1.2]
    sw = run_sweep(base, "fuse_tightness", values, modes=modes)

    assert sw.values == values and sw.modes == modes and sw.n_runs == base.mc_runs
    for m in modes:
        assert len(sw.rate_pct[m]) == len(values)
        assert all(0.0 <= r <= 100.0 for r in sw.rate_pct[m])
    # PACER's stagger can only match or beat the lockstep restart, per swept value
    for i in range(len(values)):
        assert sw.rate_pct[ControllerMode.BASELINE][i] >= sw.rate_pct[ControllerMode.PACER][i]
    # same seed + inputs => identical curve
    sw2 = run_sweep(base, "fuse_tightness", values, modes=modes)
    assert sw.rate_pct == sw2.rate_pct and sw.peak_pu == sw2.peak_pu


def test_nema_vuf_hand_case() -> None:
    """NEMA MG 1: mean 234 V, worst deviation 6 V -> 2.564% unbalance."""
    assert abs(nema_vuf([240.0, 228.0, 234.0]) - 6.0 / 234.0 * 100.0) < 1e-9
    assert nema_vuf([230.0, 230.0, 230.0]) == 0.0


def test_loadflow_neutral_rises_with_imbalance() -> None:
    """Four-wire sweep (Phase 1): a balanced population draws ~no source neutral
    current; piling load onto one phase makes |I_n| rise monotonically. Converges."""
    n = 30
    home_phase = np.arange(n) % 3  # 10 homes per phase, interleaved
    r = 0.004
    z_seg = np.full(n, r + 1j * 0.4 * r)  # LV cable, X/R = 0.4
    z_src = 0.01 + 1j * 0.05  # transformer, X/R = 5
    tan_phi = float(np.tan(np.arccos(0.90)))

    def neutral(load_w):
        sol = solve_feeder(home_phase, z_seg, z_seg, z_src, z_src,
                           load_w, load_w * tan_phi, 0.0, 0.0, 240.0)
        assert sol.converged
        return abs(sol.i_neutral_src), abs(sol.i_phase_src[0])

    base = np.full(n, 800.0)  # W per home
    i_bal, i_phase = neutral(base)
    assert i_bal < 0.2 * i_phase  # balanced -> neutral far below a phase current

    prev = i_bal
    for extra in (1.5, 2.5, 4.0):
        load = base.copy()
        load[home_phase == 0] *= extra
        cur, _ = neutral(load)
        assert cur > prev
        prev = cur


def test_reactance_path_outputs_and_determinism() -> None:
    """use_reactance wires the four-wire solver into a full trial: neutral current
    and VUF become nonzero, voltages stay physical, the run is deterministic, and
    the flag is off by default (outputs stay zero, old results untouched)."""
    cfg = Config(homes=60, seed=7, use_reactance=True).with_mode(ControllerMode.BASELINE)
    a = run_trial(cfg, trial_index=0)
    b = run_trial(cfg, trial_index=0)
    assert np.array_equal(a.i_neutral_a, b.i_neutral_a)  # deterministic
    assert a.peak_neutral_a > 0.0 and a.max_vuf_pct > 0.0  # imbalance is real
    assert 180.0 < float(a.rep_voltage.max()) < 250.0  # no runaway / overvoltage

    off = run_trial(Config(homes=60, seed=7).with_mode(ControllerMode.BASELINE), trial_index=0)
    assert off.peak_neutral_a == 0.0 and off.max_vuf_pct == 0.0


def test_solve_tree_matches_feeder_and_handles_branches() -> None:
    """The branched solver (engine/feeder_import.solve_tree) reduces to the trusted
    solve_feeder on a chain to machine precision, enforces its node-order precondition,
    tolerates the empty tree, and splits a symmetric lateral pair to equal voltages."""
    from engine.feeder_import import solve_tree, TreeFeeder

    # (1) on a single chain it equals solve_feeder
    rng = np.random.default_rng(3)
    n = 25
    hp = np.arange(n) % 3
    zseg = (0.004 + 1j * 0.0016) * rng.uniform(0.5, 2.0, n)
    p0 = rng.uniform(1500, 4000, n)
    q0 = p0 * 0.3
    sf = solve_feeder(hp, zseg, zseg, 0j, 0j, p0, q0, 0.0, 0.0, 240.0, max_iter=60, tol=1e-12)
    parent = np.arange(-1, n)
    z_s = np.concatenate([[0j], zseg])
    pab = np.zeros((n + 1, 3))
    qab = np.zeros((n + 1, 3))
    for k in range(n):
        pab[k + 1, hp[k]] = p0[k]
        qab[k + 1, hp[k]] = q0[k]
    st = solve_tree(TreeFeeder(parent, z_s, z_s.copy(), pab, qab, 240.0, list(range(n + 1))),
                    max_iter=60, tol=1e-12)
    v_tree = np.array([st.v_ln_abc[k + 1, hp[k]] for k in range(n)])
    assert np.max(np.abs(v_tree - sf.v_home)) < 1e-9

    # (2) malformed node order raises rather than silently mis-solving -- both a bad root
    # and a negative interior parent (which would otherwise negative-index to the last node)
    bad_a = TreeFeeder(np.array([1, -1]), np.array([0.5 + 0.2j, 0j]), np.array([0.3 + 0.1j, 0j]),
                       np.array([[3000.0, 0, 0], [0, 0, 0]]), np.zeros((2, 3)), 240.0, [0, 1])
    bad_b = TreeFeeder(np.array([-1, -1]), np.array([0j, 0.5 + 0.2j]), np.array([0j, 0.3 + 0.1j]),
                       np.array([[0.0, 0, 0], [3000.0, 0, 0]]), np.zeros((2, 3)), 240.0, [0, 1])
    for bad in (bad_a, bad_b):
        try:
            solve_tree(bad)
            raised = False
        except ValueError:
            raised = True
        assert raised

    # (3) the empty tree is tolerated (matches solve_tree's N==0 early return)
    empty = TreeFeeder(np.array([], int), np.array([], complex), np.array([], complex),
                       np.zeros((0, 3)), np.zeros((0, 3)), 240.0, [])
    es = solve_tree(empty)
    assert es.converged and np.isnan(es.v_min())

    # (4) a branch splits correctly: identical laterals match; the heavier one sags more
    z = 0.02 + 1j * 0.008
    parent = np.array([-1, 0, 1, 1])          # head -> n1 -> {n2, n3}
    z_s = np.array([0j, z, z, z])
    z_n = 0.6 * z_s
    pab = np.array([[0, 0, 0], [0, 0, 0], [5000.0, 0, 0], [5000.0, 0, 0]])
    sym = solve_tree(TreeFeeder(parent, z_s, z_n, pab, np.zeros((4, 3)), 240.0, [0, 1, 2, 3]))
    assert sym.converged
    assert abs(sym.v_ln_abc[2, 0] - sym.v_ln_abc[3, 0]) < 1e-9   # symmetric laterals -> equal
    assert abs(sym.v_ln_abc[2, 0]) < 239.0                       # genuine sag
    pab2 = pab.copy()
    pab2[3, 0] = 1000.0
    asym = solve_tree(TreeFeeder(parent, z_s, z_n, pab2, np.zeros((4, 3)), 240.0, [0, 1, 2, 3]))
    assert abs(asym.v_ln_abc[2, 0]) < abs(asym.v_ln_abc[3, 0])   # heavier lateral sags more


def test_solve_mv_matches_scalar_and_handles_elements() -> None:
    """The MV solver (engine/mv_feeder) matches independent scalar fixed-points on a
    decoupled line, reproduces exact no-load regulator/transformer ratios, enforces node
    order, tolerates the empty feeder, and splits symmetric laterals."""
    from engine.mv_feeder import MVFeeder, MVFeederBuilder, solve_mv

    v_ln = 2401.777
    tanphi = float(np.tan(np.arccos(0.9)))

    # (1) no-load element ratios are exact: V_child = ratio * V_parent, no drop
    b = MVFeederBuilder(v_ln)
    r = b.regulator(0, [1.05, 0.975, 1.0])
    b.transformer(r, 0.5, np.zeros((3, 3)))
    sol = solve_mv(b.build())
    assert np.max(np.abs(np.abs(sol.v_node[1]) - v_ln * np.array([1.05, 0.975, 1.0]))) < 1e-9
    assert np.max(np.abs(np.abs(sol.v_node[2]) - 0.5 * np.abs(sol.v_node[1]))) < 1e-9

    # (2) a diagonal (decoupled) line + balanced load == three independent scalar solves
    zd = np.diag([0.3 + 0.6j] * 3)
    s = np.full(3, 900e3) * (1 + 1j * tanphi)
    b = MVFeederBuilder(v_ln)
    n = b.line(0, zd)
    b.wye(n, s)
    sol = solve_mv(b.build(), max_iter=200, tol=1e-13)
    a = np.exp(1j * np.deg2rad(120.0))
    vsrc = v_ln * np.array([1, a ** 2, a])
    scalar = []
    for ph in range(3):
        v = vsrc[ph]
        for _ in range(300):
            v = vsrc[ph] - zd[ph, ph] * np.conj(s[ph] / v)
        scalar.append(v)
    assert np.max(np.abs(sol.v_node[1] - np.array(scalar))) < 1e-7

    # (3) malformed topology raises rather than silently negative-indexing: both a bad
    # root (parent[0]!=-1) and a negative *interior* parent must be rejected
    def _mkfeeder(parent):
        m = parent.size
        return MVFeeder(parent=parent, A=np.array([np.eye(3)] * m, complex),
                        B=np.zeros((m, 3, 3), complex), D=np.array([np.eye(3)] * m, complex),
                        s_wye=np.zeros((m, 3), complex), s_delta=np.zeros((m, 3), complex),
                        y_shunt=np.zeros((m, 3), complex), v_ln=v_ln, bus_id=[str(i) for i in range(m)])
    for bad_parent in (np.array([1, -1]), np.array([-1, -1]), np.array([-1, 0, -1])):
        try:
            solve_mv(_mkfeeder(bad_parent))
            raised = False
        except ValueError:
            raised = True
        assert raised, f"solve_mv accepted malformed parent {bad_parent.tolist()}"
    # the builder rejects an out-of-range load node (no silent negative-index misroute)
    bld = MVFeederBuilder(v_ln)
    bld.line(0, zd)
    try:
        bld.wye(-1, s)
        bad_node = False
    except ValueError:
        bad_node = True
    assert bad_node

    # a load at the clamped source node is counted in i_src (not silently dropped)
    bld = MVFeederBuilder(v_ln)
    bld.wye(0, s)
    isrc = solve_mv(bld.build()).i_src
    assert np.max(np.abs(isrc - np.conj(s / vsrc))) < 1e-6

    # (4) the empty feeder is tolerated
    empty = MVFeeder(parent=np.array([], int), A=np.zeros((0, 3, 3), complex),
                     B=np.zeros((0, 3, 3), complex), D=np.zeros((0, 3, 3), complex),
                     s_wye=np.zeros((0, 3), complex), s_delta=np.zeros((0, 3), complex),
                     y_shunt=np.zeros((0, 3), complex), v_ln=v_ln, bus_id=[])
    es = solve_mv(empty)
    assert es.converged and np.isnan(es.v_min())

    # (5) a branch splits: identical laterals match; the heavier one sags more
    z = np.diag([0.5 + 1.0j] * 3)
    zj = np.diag([0.1 + 0.2j] * 3)
    b = MVFeederBuilder(v_ln)
    j = b.line(0, zj)
    l1, l2 = b.line(j, z), b.line(j, z)
    b.wye(l1, np.full(3, 500e3) * (1 + 1j * tanphi))
    b.wye(l2, np.full(3, 500e3) * (1 + 1j * tanphi))
    sol = solve_mv(b.build())
    assert sol.converged
    assert np.max(np.abs(sol.v_node[l1] - sol.v_node[l2])) < 1e-9     # symmetric -> equal
    b = MVFeederBuilder(v_ln)
    j = b.line(0, zj)
    l1, l2 = b.line(j, z), b.line(j, z)
    b.wye(l1, np.full(3, 900e3) * (1 + 1j * tanphi))
    b.wye(l2, np.full(3, 300e3) * (1 + 1j * tanphi))
    sol = solve_mv(b.build())
    assert abs(sol.v_node[l1, 0]) < abs(sol.v_node[l2, 0])            # heavier sags more


def test_clopper_pearson_interval_properties() -> None:
    """The exact-binomial CI brackets the point estimate, pins the degenerate ends,
    narrows with more data at the same rate, and is undefined for zero trials -- the
    guarantees the headline blow-out-rate interval (V1) relies on."""
    ci = clopper_pearson(5, 100)
    assert ci.low <= ci.proportion <= ci.high
    assert 0.0 < ci.low and ci.high < 1.0
    assert clopper_pearson(0, 50).low == 0.0            # no successes -> lower bound exactly 0
    assert clopper_pearson(50, 50).high == 1.0          # all successes -> upper bound exactly 1
    wide = clopper_pearson(1, 10)
    tight = clopper_pearson(100, 1000)                  # same 10% rate, 100x the data
    assert (wide.high - wide.low) > (tight.high - tight.low)
    assert np.isnan(clopper_pearson(0, 0).proportion)   # zero trials -> undefined


def test_monte_carlo_stats_and_determinism() -> None:
    """A Monte-Carlo comparison is deterministic by seed, PACER never blows the fuse
    more than Baseline, and every aggregate stays self-consistent (rate in [0,1], the
    exact CI brackets it, n_runs honoured)."""
    cfg = Config(homes=80, seed=5, mc_runs=12)
    a = run_monte_carlo(cfg)
    b = run_monte_carlo(cfg)
    base, pacer = a.stats[ControllerMode.BASELINE], a.stats[ControllerMode.PACER]
    assert base.blowout_runs == b.stats[ControllerMode.BASELINE].blowout_runs   # deterministic
    assert pacer.blowout_runs <= base.blowout_runs                              # PACER never worse
    for s in a.stats.values():
        assert s.n_runs == cfg.mc_runs
        rate = s.blowout_runs / s.n_runs
        assert 0.0 <= rate <= 1.0
        assert s.blowout_ci.low <= rate <= s.blowout_ci.high
        assert s.mean_peak_pu > 0.0


def test_config_is_immutable_and_with_mode_is_pure() -> None:
    """Config is a frozen scenario: with_mode returns a copy with only the mode changed
    and leaves the original untouched (so the three modes compare on identical scenarios),
    in-place mutation is refused, and validate() flags an impossible scenario."""
    import dataclasses

    base = Config(homes=120, seed=3)
    orig_mode = base.mode
    paced = base.with_mode(ControllerMode.PACER)
    assert paced.mode == ControllerMode.PACER
    assert base.mode == orig_mode                                  # original untouched
    assert paced.homes == base.homes and paced.seed == base.seed   # everything else identical
    try:
        base.homes = 999  # type: ignore[misc]
        frozen = False
    except dataclasses.FrozenInstanceError:
        frozen = True
    assert frozen
    assert Config(homes=0).validate()            # an impossible scenario -> non-empty problems
    assert not Config(homes=120).validate()      # a sane scenario is clean


def test_build_devices_deterministic_and_well_formed() -> None:
    """build_devices is a pure function of (config, rng): the same seed gives an identical
    population; every home sits on a valid phase; the vulnerable share tracks the config."""
    cfg = Config(homes=2000, seed=9, vulnerable_fraction=0.08)
    d1 = build_devices(cfg, np.random.default_rng(0))
    d2 = build_devices(cfg, np.random.default_rng(0))
    assert np.array_equal(d1.home_phase, d2.home_phase)            # deterministic by rng
    assert d1.n_devices > 0
    assert d1.home_phase.min() >= 0 and d1.home_phase.max() < cfg.phases
    assert abs(d1.home_vulnerable.mean() - cfg.vulnerable_fraction) < 0.03  # ~ configured share


def test_solve_mv_delta_load_and_capacitor() -> None:
    """MV element behaviour the headline validation checks numerically, pinned here with
    no external solver: a balanced delta (line-to-line) load draws balanced source current,
    and a shunt capacitor at a loaded bus raises its voltage versus the same feeder without."""
    from engine.mv_feeder import MVFeederBuilder, solve_mv

    v_ln = 2401.777
    tanphi = float(np.tan(np.arccos(0.9)))
    z = np.diag([0.2 + 0.5j] * 3) + 0.05j * (np.ones((3, 3)) - np.eye(3))  # symmetric, mild mutual

    b = MVFeederBuilder(v_ln)
    n = b.line(0, z)
    b.delta(n, np.full(3, 300e3) * (1 + 1j * tanphi))
    sol = solve_mv(b.build())
    mags = np.abs(sol.i_src)
    assert sol.converged
    assert (mags.max() - mags.min()) / mags.mean() < 1e-4          # balanced delta -> balanced

    def loaded(cap):
        b = MVFeederBuilder(v_ln)
        n = b.line(0, z)
        b.wye(n, np.full(3, 700e3) * (1 + 1j * tanphi))
        if cap:
            b.shunt(n, [1j * (900e3 / 3) / v_ln ** 2] * 3)
        return np.abs(solve_mv(b.build()).v_node[n])

    assert np.all(loaded(cap=True) > loaded(cap=False))           # the cap lifts the voltage


def test_solve_mv_zip_voltage_dependent_loads() -> None:
    """Optional ZIP wye-load exponents: the default (both 0) is byte-identical to an
    explicit zero-exp call, and a constant-impedance load (exp=2) draws less at a sagged
    bus, holding its voltage higher than the constant-power load."""
    from engine.mv_feeder import MVFeederBuilder, solve_mv

    vln = 2401.777
    tanphi = float(np.tan(np.arccos(0.9)))
    b = MVFeederBuilder(vln)
    n = b.line(0, np.diag([0.3 + 0.6j] * 3))
    b.wye(n, np.full(3, 800e3) * (1 + 1j * tanphi))
    f = b.build()

    const_p = solve_mv(f)
    assert np.array_equal(const_p.v_node, solve_mv(f, np_exp=0.0, nq_exp=0.0).v_node)  # default == zero-exp
    const_z = solve_mv(f, np_exp=2.0, nq_exp=2.0)
    assert const_z.converged
    assert np.all(np.abs(const_z.v_node[n]) > np.abs(const_p.v_node[n]))              # constant-Z sags less


def test_two_proportion_z_test_properties() -> None:
    """The pooled two-sided z-test used for the Beacon-vs-PACER verdict: equal rates are
    indistinguishable (z=0, p=1), a 0%-vs-100% gap is overwhelmingly significant, the sign
    of z follows the direction (and p is symmetric), and zero trials are undefined."""
    same = two_proportion_z_test(10, 200, 10, 200)
    assert same.z == 0.0 and same.p_value == 1.0
    assert two_proportion_z_test(0, 200, 0, 200).p_value == 1.0        # no variance, equal -> p=1
    assert two_proportion_z_test(0, 200, 200, 200).p_value < 1e-6      # 0% vs 100%
    a = two_proportion_z_test(5, 200, 40, 200)
    b = two_proportion_z_test(40, 200, 5, 200)
    assert abs(a.z + b.z) < 1e-9 and abs(a.p_value - b.p_value) < 1e-12  # sign flips, p equal
    assert np.isnan(two_proportion_z_test(1, 0, 1, 10).p_value)         # zero trials -> undefined


def test_precomputed_headline_matches_default_scenario() -> None:
    """The committed instant-open headline loads for the app's default scenario (and is
    accepted regardless of run count, since the precompute matches the *scenario*), but is
    refused for any different scenario."""
    from dataclasses import replace

    from engine.precompute import DEFAULT_DEMO, load_precomputed

    assert load_precomputed(DEFAULT_DEMO) is not None
    assert load_precomputed(replace(DEFAULT_DEMO, mc_runs=5)) is not None              # run count ignored
    assert load_precomputed(replace(DEFAULT_DEMO, homes=DEFAULT_DEMO.homes + 1)) is None  # different scenario


def test_ambient_series_diurnal_shape() -> None:
    """The ambient driver is a bounded diurnal sinusoid between night and peak, peaking in
    the afternoon (~15:00) and troughing pre-dawn -- so Rule 7's heat dose is driven by a
    realistic temperature profile, not a constant."""
    from engine.thermal import ambient_series

    a = ambient_series(1440, 0, peak_c=42.0, night_c=28.0)   # one day from midnight
    assert a.shape == (1440,)
    assert 28.0 - 1e-9 <= a.min() and a.max() <= 42.0 + 1e-9
    assert 14 * 60 <= int(np.argmax(a)) <= 16 * 60           # afternoon peak ~15:00
    assert 2 * 60 <= int(np.argmin(a)) <= 6 * 60             # pre-dawn trough


def test_run_sweep_is_well_formed() -> None:
    """run_sweep returns a clean per-mode sensitivity curve: one point per swept value, all
    three curves (rate / homes-dark / peak) populated, rates in [0,100], and PACER's blow-out
    rate never exceeds Baseline's -- here at a 46 C point where lockstep Baseline collapses."""
    from engine.montecarlo import run_sweep

    vals = [46.0]
    modes = [ControllerMode.BASELINE, ControllerMode.PACER]
    cfg = Config(homes=200, seed=7, mc_runs=3, use_reactance=True, model_inrush=True, fuse_iec_gg=True)
    sw = run_sweep(cfg, "ambient_peak_c", vals, modes=modes)
    assert sw.values == vals
    for m in modes:
        assert len(sw.rate_pct[m]) == len(sw.homes_dark[m]) == len(sw.peak_pu[m]) == 1
        assert all(0.0 <= x <= 100.0 for x in sw.rate_pct[m])
    assert sw.rate_pct[ControllerMode.BASELINE][0] == 100.0             # lockstep collapses under heat
    assert sw.rate_pct[ControllerMode.PACER][0] <= sw.rate_pct[ControllerMode.BASELINE][0]


def test_config_key_identifies_scenario() -> None:
    """Config.key() is a stable scenario fingerprint: identical configs share a key and a
    changed scenario field changes it -- the invariant the instant-open precompute cache
    relies on to never serve a stale headline for the wrong scenario."""
    from dataclasses import replace

    c = Config(homes=150, seed=4)
    assert c.key() == Config(homes=150, seed=4).key()        # deterministic
    assert c.key() != replace(c, homes=151).key()            # a scenario field changes the key


def test_build_devices_appliance_mix() -> None:
    """The device population spans every appliance class, each encoded as a valid
    ApplianceKind, with thermal (room-coupled) AC present so Rule 7's heat dose has load."""
    from engine.appliances import ApplianceKind, THERMAL_KINDS

    d = build_devices(Config(homes=1500, seed=2), np.random.default_rng(1))
    kinds = {int(k) for k in d.kind}
    assert kinds.issubset({int(k.value) for k in ApplianceKind})            # all codes valid
    assert len(kinds) >= 3                                                  # a genuine mix
    assert kinds & {int(t.value) for t in THERMAL_KINDS}                    # AC present


def test_fusebank_trips_on_sustained_overload_not_at_rating() -> None:
    """The bare fuse element dynamics: rated current warms it (0 < heat < 100%) but never
    melts; a sustained 3x overload latches 'blown' within the predicted horizon and records
    the minute; time-to-melt is infinite at a safe current and finite above melting."""
    from engine.fuse import FuseBank, fit_gg_params

    fb = FuseBank(100.0, params=fit_gg_params())
    fb.reset(np.zeros(3))                                   # cold start
    for k in range(600):
        fb.step(np.full(3, 100.0), minute=k, dt_min=1.0)   # sustained rated current
    assert not fb.blown.any()
    assert 0.0 < float(fb.heat_percent()[0]) < 100.0
    assert np.isinf(fb.time_to_melt_min(np.full(3, 100.0))[0])       # safe -> never
    assert np.isfinite(fb.time_to_melt_min(np.full(3, 250.0))[0])    # above melting -> finite

    hot = FuseBank(100.0, params=fit_gg_params())
    hot.reset(np.zeros(3))
    over = np.full(3, 300.0)                                # 3x rated
    ttm = float(hot.time_to_melt_min(over)[0])
    assert np.isfinite(ttm)
    for k in range(int(ttm) + 5):
        hot.step(over, minute=k, dt_min=1.0)
    assert hot.blown.all() and (hot.blow_minute >= 0).all()


def test_beacon_guidance_bounded_and_rate_limited() -> None:
    """Mode-C Beacon guidance only ever reduces load and never chatters: the hot-spot
    target map is monotone non-increasing in temperature; one update() moves the per-phase
    cap within the asymmetric rate limits (-tighten .. +relax) and stays in [0,1]; device
    caps stay in [0,1]; and guidance hard-expires (cap -> 1) at the pacing-window end."""
    from engine.beacon import Beacon, BeaconParams

    cfg = Config(homes=120, seed=1)
    dev = build_devices(cfg, np.random.default_rng(0))
    bp = BeaconParams()
    bk = Beacon(dev, cfg, melting_current_a=1.7 * cfg.rated_phase_current_a, params=bp)

    targets = bk._phase_target_pu(np.array([90.0, 111.0, 125.0]))
    assert np.all(np.diff(targets) <= 0.0) and targets.max() <= bp.hs_band_targets_pu[0]

    cap0 = bk._phase_cap.copy()
    bk.update(minute_since_restore=1, phase_current_prev_a=np.full(3, 10.0 * cfg.rated_phase_current_a),
              hotspot_per_phase_c=np.full(3, 130.0), fuse_heat_prev_pct=np.full(3, 95.0))
    d = bk._phase_cap - cap0
    assert np.all(d <= bp.max_relax_step_per_min + 1e-12)
    assert np.all(d >= -bp.max_tighten_step_per_min - 1e-12)
    assert np.all((bk._phase_cap >= 0.0) & (bk._phase_cap <= 1.0))
    assert np.all((bk.device_caps() >= 0.0) & (bk.device_caps() <= 1.0))

    bk.update(minute_since_restore=bp.window_min, phase_current_prev_a=np.full(3, cfg.rated_phase_current_a),
              hotspot_per_phase_c=np.full(3, 130.0), fuse_heat_prev_pct=np.full(3, 95.0))
    assert np.all(bk._phase_cap == 1.0)


def test_feeder_per_home_upstream_impedance_spreads_with_distance() -> None:
    """Each home sees its OWN upstream path impedance (source + cumulative nearer segments),
    not one shared bus -- the physics Rule 4 senses: values span a real range, every home is
    at least the source impedance, and along a phase the cumulative impedance rises near->far."""
    from engine.grid import FeederModel

    home_phase = np.tile([0, 1, 2], 80)                      # 240 homes, balanced across phases
    fm = FeederModel(home_phase, v_ln=240.0, power_factor=0.95, rng=np.random.default_rng(0))
    z = fm.home_upstream_impedance()
    assert z.shape == (240,)
    assert np.all(z >= fm.p.z_source_ohm - 1e-12)            # every home >= source impedance
    assert z.max() > z.min()                                  # genuine spread, not a single bus
    z0 = z[np.nonzero(home_phase == 0)[0]]                    # one phase in near->far appearance order
    assert np.all(np.diff(z0) > 0)                            # strictly increasing with distance


def test_appliance_params_are_physical() -> None:
    """Every appliance class carries physically sane PACER parameters: positive rated power,
    a soft-start duty and back-off multiplier in (0,1], and a back-off floor in [0,1] -- so
    Rules 3 and 5 can never command a device on or above full duty."""
    from engine.appliances import ApplianceKind, params

    for k in ApplianceKind:
        p = params(k)
        assert p.rated_kw > 0.0
        assert 0.0 < p.soft_start_duty <= 1.0
        assert 0.0 < p.backoff_multiplier <= 1.0
        assert 0.0 <= p.backoff_floor <= 1.0


def test_clopper_pearson_widens_with_confidence() -> None:
    """A higher confidence level gives a strictly wider exact interval (90% < 95% < 99%) and
    the stored confidence is echoed back -- so a reported '95% CI' really is the 95% interval."""
    def width(c):
        return c.high - c.low

    assert width(clopper_pearson(5, 100, 0.90)) < width(clopper_pearson(5, 100, 0.95))
    assert width(clopper_pearson(5, 100, 0.95)) < width(clopper_pearson(5, 100, 0.99))
    assert clopper_pearson(5, 100, 0.95).confidence == 0.95


def test_solve_tree_zip_voltage_dependent_loads() -> None:
    """The radial-tree LV solver's optional ZIP wye-load exponents: the default (0) is
    byte-identical to an explicit zero-exp call, and a constant-impedance load (exp=2) draws
    less at a sagged node, holding its voltage above the constant-power case."""
    from engine.feeder_import import TreeFeeder, solve_tree

    f = TreeFeeder(np.array([-1, 0]), np.array([0j, 0.5 + 0.2j]), np.array([0j, 0.3 + 0.1j]),
                   np.array([[0.0, 0, 0], [4000.0, 4000, 4000]]), np.zeros((2, 3)), 240.0, [0, 1])
    const_p = solve_tree(f)
    assert np.array_equal(const_p.v_ln_abc, solve_tree(f, np_exp=0.0, nq_exp=0.0).v_ln_abc)
    const_z = solve_tree(f, np_exp=2.0, nq_exp=2.0)
    assert const_z.converged and const_z.v_min() > const_p.v_min()


def test_build_devices_vulnerable_flag_propagates_from_home() -> None:
    """Each device inherits its home's heat-vulnerable flag exactly (is_vulnerable ==
    home_vulnerable[home]), over a non-degenerate split -- so Rule 7's vulnerable-home
    priority reaches every device of a registered home and no device of any other."""
    d = build_devices(Config(homes=500, seed=3, vulnerable_fraction=0.1), np.random.default_rng(0))
    assert np.array_equal(d.is_vulnerable, d.home_vulnerable[d.home])
    assert d.home_vulnerable.any() and not d.home_vulnerable.all()


def test_run_trial_output_contract() -> None:
    """A single trial returns a self-consistent, physical result: bounded counts, finite
    time-series, monotone outage->restore->end timing, three fuse-heat phases, and no homes
    dark unless the fuse actually blew."""
    r = run_trial(Config(homes=120, seed=7).with_mode(ControllerMode.PACER), 0)
    assert 0 <= r.homes_dark <= r.n_homes
    assert 0 <= r.phases_blown <= 3
    assert r.peak_pu > 0.0 and np.isfinite(r.peak_pu)
    assert r.outage_start < r.restore_minute < r.total_minutes
    for arr in (r.load_pu, r.hot_spot_c, r.rep_voltage, r.homes_online, r.phase_heat_pct):
        assert np.all(np.isfinite(arr))
    assert r.phase_heat_pct.shape[1] == 3
    assert np.all((r.homes_online >= 0) & (r.homes_online <= r.n_homes))
    if not r.blew:
        assert r.homes_dark == 0 and r.phases_blown == 0 and r.blow_minute_abs == -1


def test_fuse_gg_fit_and_tcc() -> None:
    """The surrogate fits the IEC gG envelope (least squares) within a factor of
    ~2 across the sustained-overload region and tightly at the 2x operating point;
    its time-current curve is monotone. The opt-in flag feeds through a trial
    deterministically and actually changes the fuse (default keeps old constants)."""
    p = fit_gg_params()
    assert 1.1 < p.melting_factor <= 1.70 and 0.5 < p.tau_min < 60.0
    fb = FuseBank(100.0, params=p)
    _, t = fb.time_current_curve()
    assert np.all(np.diff(t) <= 1e-9)  # monotone non-increasing with current
    for mult, secs in IEC_GG_GATES:
        tm = float(fb.time_current_curve([mult])[1][0]) * 60.0
        assert max(tm / secs, secs / tm) < 2.5  # within ~2x across the envelope
        if mult == 2.0:
            assert abs(tm - secs) / secs < 0.30  # tight at the operating point

    on = run_trial(Config(homes=60, seed=7, fuse_iec_gg=True).with_mode(ControllerMode.BASELINE), 0)
    on2 = run_trial(Config(homes=60, seed=7, fuse_iec_gg=True).with_mode(ControllerMode.BASELINE), 0)
    off = run_trial(Config(homes=60, seed=7).with_mode(ControllerMode.BASELINE), 0)
    assert np.array_equal(on.phase_heat_pct, on2.phase_heat_pct)  # deterministic
    assert not np.array_equal(on.phase_heat_pct, off.phase_heat_pct)  # flag changes the fuse


def test_inrush_bites_lockstep_not_staggered() -> None:
    """Locked-rotor inrush is quadratic in simultaneity: coincident lockstep
    (baseline) starts lift the fuse heat, while PACER's stagger makes it negligible
    -- which is the point. Deterministic; the high-fidelity path runs; default (off)
    is byte-for-byte covered by the golden."""
    def peak(mode, inrush):
        return float(run_trial(
            Config(seed=7, model_inrush=inrush).with_mode(mode), 0).phase_heat_pct.max())

    base_off, base_on = peak(ControllerMode.BASELINE, False), peak(ControllerMode.BASELINE, True)
    pacer_off, pacer_on = peak(ControllerMode.PACER, False), peak(ControllerMode.PACER, True)
    assert base_on > base_off  # lockstep inrush adds heat
    assert (base_on - base_off) > (pacer_on - pacer_off)  # stagger defeats it

    on = run_trial(Config(seed=7, model_inrush=True).with_mode(ControllerMode.BASELINE), 0)
    on2 = run_trial(Config(seed=7, model_inrush=True).with_mode(ControllerMode.BASELINE), 0)
    assert np.array_equal(on.phase_heat_pct, on2.phase_heat_pct)  # deterministic
    hf = Config(seed=7, model_inrush=True, high_fidelity_inrush=True).with_mode(ControllerMode.BASELINE)
    assert np.array_equal(run_trial(hf, 0).phase_heat_pct, run_trial(hf, 0).phase_heat_pct)


def test_per_phase_thermal_and_safety_flags() -> None:
    """per_phase_thermal gives three independent hot-spots that diverge under
    imbalance (worst phase reported); safety-threshold minute counts are
    observational; the scalar path reproduces the single-phase model; deterministic.
    Default (off) is byte-for-byte covered by the golden."""
    cfg = Config(seed=7, per_phase_thermal=True).with_mode(ControllerMode.PACER_BEACON)
    t = run_trial(cfg, 0)
    assert t.hot_spot_phase_c.shape == (t.total_minutes, 3)
    spread = float((t.hot_spot_phase_c.max(axis=1) - t.hot_spot_phase_c.min(axis=1)).max())
    assert spread > 0.5  # phases load unequally -> hot-spots diverge
    assert abs(t.peak_hot_spot_c - float(t.hot_spot_phase_c.max())) < 1e-6  # worst phase
    assert t.minutes_hs_over_140 >= 0 and t.minutes_hs_over_160 >= 0
    assert np.array_equal(t.hot_spot_phase_c, run_trial(cfg, 0).hot_spot_phase_c)  # deterministic

    # equal phases -> the per-phase model reproduces the single-phase model exactly
    a, b = IECThermalModel(), PerPhaseIECThermal()
    a.reset(40.0)
    b.reset(40.0)
    for _ in range(80):
        a.step(1.3, 42.0, 1.0)
        b.step(1.3, 42.0, 1.0)
    assert abs(a.hot_spot_c - b.hot_spot_c) < 1e-9 and abs(a.ageing_hours - b.ageing_hours) < 1e-9


def test_module_adoption_degrades_toward_baseline() -> None:
    """Phase 4 coverage: lower Module adoption puts more homes in pass-through, so
    PACER's protection weakens toward the uncontrolled baseline. Full adoption draws
    no extra RNG (byte-identical golden, covered by test_golden)."""
    def blown(adopt):
        mc = run_monte_carlo(Config(homes=200, mc_runs=4, seed=7, module_adoption=adopt),
                             modes=[ControllerMode.PACER])
        return mc.stats[ControllerMode.PACER].blowout_runs
    full, half, none = blown(1.0), blown(0.5), blown(0.0)
    assert full <= half <= none and none == 4  # no modules -> uncontrolled -> all blow


def test_spoofed_beacon_cannot_worsen() -> None:
    """Phase 4: a Beacon broadcasting deliberately too-high caps collapses to
    PACER-only -- a cap can only reduce a device's duty, so a spoof never worsens
    the restart (the 'signalling can only reduce load' safety claim)."""
    for i in range(5):
        pac = run_trial(Config(seed=7).with_mode(ControllerMode.PACER), i)
        spoof = run_trial(Config(seed=7, beacon_spoofed=True).with_mode(ControllerMode.PACER_BEACON), i)
        assert spoof.blew == pac.blew
        assert spoof.peak_pu <= pac.peak_pu + 1e-9


def test_estimator_noise_degrades_the_estimate() -> None:
    """Phase 4: correlated noise on Rule 4's dV/dI (a shared-coupling term when the
    population steps together) moves the self-impedance estimate off its clean value
    and is deterministic. Default 0 leaves it untouched (golden)."""
    clean = run_trial(Config(seed=7).with_mode(ControllerMode.PACER), 0)
    cfg = Config(seed=7, estimator_noise_ohm=0.01).with_mode(ControllerMode.PACER)
    noisy = run_trial(cfg, 0)
    # the median z over ~290 devices sits at the prior for both; the noise shows in
    # what the controller actually senses (the impedance-normalised stress signal)
    assert not np.array_equal(noisy.stress_signal, clean.stress_signal)
    assert np.array_equal(noisy.stress_signal, run_trial(cfg, 0).stress_signal)  # deterministic


def _run_standalone() -> int:
    tests = [
        test_fault_pass_through_fires,
        test_thermal_interface_is_swappable,
        test_impedance_estimator_tracks_true_feeder_impedance,
        test_fault_probability_validation,
        test_scenario_structure_reconciles,
        test_run_sweep_is_deterministic_and_ordered,
        test_nema_vuf_hand_case,
        test_loadflow_neutral_rises_with_imbalance,
        test_reactance_path_outputs_and_determinism,
        test_solve_tree_matches_feeder_and_handles_branches,
        test_solve_mv_matches_scalar_and_handles_elements,
        test_clopper_pearson_interval_properties,
        test_monte_carlo_stats_and_determinism,
        test_config_is_immutable_and_with_mode_is_pure,
        test_build_devices_deterministic_and_well_formed,
        test_solve_mv_delta_load_and_capacitor,
        test_solve_mv_zip_voltage_dependent_loads,
        test_two_proportion_z_test_properties,
        test_precomputed_headline_matches_default_scenario,
        test_ambient_series_diurnal_shape,
        test_run_sweep_is_well_formed,
        test_config_key_identifies_scenario,
        test_build_devices_appliance_mix,
        test_fusebank_trips_on_sustained_overload_not_at_rating,
        test_beacon_guidance_bounded_and_rate_limited,
        test_feeder_per_home_upstream_impedance_spreads_with_distance,
        test_appliance_params_are_physical,
        test_clopper_pearson_widens_with_confidence,
        test_solve_tree_zip_voltage_dependent_loads,
        test_build_devices_vulnerable_flag_propagates_from_home,
        test_run_trial_output_contract,
        test_fuse_gg_fit_and_tcc,
        test_inrush_bites_lockstep_not_staggered,
        test_per_phase_thermal_and_safety_flags,
        test_module_adoption_degrades_toward_baseline,
        test_spoofed_beacon_cannot_worsen,
        test_estimator_noise_degrades_the_estimate,
    ]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL  {t.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_standalone())
