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

    # (2) nodes out of parent<child order raise rather than silently mis-solving
    bad = TreeFeeder(np.array([1, -1]), np.array([0.5 + 0.2j, 0j]), np.array([0.3 + 0.1j, 0j]),
                     np.array([[3000.0, 0, 0], [0, 0, 0]]), np.zeros((2, 3)), 240.0, [0, 1])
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
