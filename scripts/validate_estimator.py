"""V8 -- Rule 4 dV/dI estimator under realistic sensor noise.

Rule 4 senses stress as (learned_normal_V - present_V) / self-measured impedance,
with the self-impedance Z estimated as the median of -dV/dI over a 16-sample ring
(engine/pacer_core.py: observe() + the stress line of serve_pacer). This drives
the whole validation through the ENGINE's real estimator -- it builds a
PacerController and calls the real observe()/z_estimate/learned_normal_v and the
exact stress formula; nothing is re-implemented, and the engine is not modified.

Sensor noise is taken from the real parts:
  * ACS712 current: +/-1.5% total output error (gain) and V_NOISE(PP) = 11 mV at
    100 mV/A (20 A part) -> ~0.11 A p-p ~= 0.018 A RMS floor (Allegro datasheet).
  * ZMPT101B voltage: ~0.2-0.5% linearity / permissible error (Zeming datasheet);
    real calibrated systems ~0.5-1%.
Two components matter differently, and that is the point:
  - SYSTEMATIC gain/offset is fixed per device; Rule 4 is differential (sag and
    dV/dI are both same-sensor differences), so it largely CANCELS.
  - RANDOM per-minute noise is what remains after the controller's per-minute RMS
    averaging (~3000 mains cycles/min reduces the instantaneous datasheet noise);
    it adds spread. We model it directly and sweep optimistic->conservative.

Emergent numbers are reported as-is (no tuning). Self-checking asserts at the end.

    python scripts/validate_estimator.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from engine.config import Config, ControllerMode
from engine.devices import build_devices
from engine.pacer_core import PacerController

OUT = Path(__file__).resolve().parents[1] / "validation"
STRESS_ON_A = 60.0   # Rule 4 back-off trigger (PacerParams.stress_on_a)
T_WARM = 150         # warm-up minutes (fills the 16-sample dV/dI ring many times)

# scenario -> (gain_V_pct, gain_I_pct, sigma_V_frac, sigma_I_amp, label, basis)
SCENARIOS = [
    (0.0, 0.0, 0.0, 0.0, "clean",
     "no noise -- validates the estimator is unbiased"),
    (0.5, 1.5, 0.0, 0.0, "datasheet systematic",
     "ZMPT +/-0.5% + ACS712 +/-1.5% gain (datasheet 'total output error'), no random -- differential cancellation"),
    (0.5, 1.5, 0.0003, 0.02, "+ well-averaged random",
     "residual V 0.03% + I 0.02 A, after per-minute RMS over ~3000 mains cycles (ACS712 ~0.018 A floor)"),
    (0.5, 1.5, 0.001, 0.02, "+ modest random",
     "residual V 0.1% + I 0.02 A -- lighter averaging / lower-res ADC"),
    (0.5, 1.5, 0.005, 0.05, "+ poor/unfiltered",
     "V 0.5% (1.2 V) + I 0.05 A -- low-resolution or noisy field install"),
]


def _run_scenario(gain_v_pct, gain_i_pct, sig_v_frac, sig_i_amp, z_true, i_traj, s_true, rng):
    """Drive the real engine estimator through warm-up + a stress query under the
    given sensor-noise model; return per-device Z_est, Vnorm_est, stress_est."""
    cfg = Config(mode=ControllerMode.PACER)
    D = z_true.size
    dev = build_devices(cfg, np.random.default_rng(0))
    # Reuse the controller machinery but drive our own D-sized signals: trim/pad to D.
    ctrl = PacerController(_DevStub(D), cfg)
    v_ln = cfg.v_ln

    # Fixed per-device sensor calibration (systematic, does not average out).
    g_v = 1.0 + rng.uniform(-gain_v_pct, gain_v_pct, D) / 100.0
    g_i = 1.0 + rng.uniform(-gain_i_pct, gain_i_pct, D) / 100.0
    sig_v = sig_v_frac * v_ln

    def meas_v(v_true):
        return g_v * v_true + (rng.normal(0.0, sig_v, D) if sig_v > 0 else 0.0)

    def meas_i(i_true):
        return g_i * i_true + (rng.normal(0.0, sig_i_amp, D) if sig_i_amp > 0 else 0.0)

    for t in range(T_WARM):
        i_true = i_traj[t]
        v_true = v_ln - z_true * i_true
        ctrl.observe(t, meas_v(v_true), meas_i(i_true), valid=True)

    z_est = ctrl.z_estimate
    vnorm_est = ctrl.learned_normal_v(T_WARM + 10)  # all-day-mean fallback = full average
    # Stress query: impose a known true excess-current stress s_true per device.
    vnorm_true = v_ln - z_true * i_traj.mean(axis=0)
    v_sense_true = vnorm_true - z_true * s_true
    v_sense_meas = meas_v(v_sense_true)
    sag_est = np.maximum(vnorm_est - v_sense_meas, 0.0)
    stress_est = sag_est / np.maximum(z_est, ctrl.p.z_min_ohm)
    return z_est, stress_est


class _DevStub:
    """Minimal stand-in: PacerController.observe()/z_estimate/learned_normal_v read
    only n_devices. (We never call serve_*, which is what uses the device fields.)"""
    def __init__(self, n):
        self.n_devices = n


def main() -> None:
    rng = np.random.default_rng(7)
    D = 4000
    z_true = rng.uniform(0.10, 0.50, D)          # Thevenin self-impedance (ohm): LV service + transformer share
    base_i = rng.uniform(2.0, 8.0, D)            # amps
    s_true = rng.uniform(0.0, 150.0, D)          # true excess-current stress (A), spans the 60 A trigger

    # Warm-up current trajectory: frequent appliance-sized steps (compressor/pump/charger,
    # 2-8 A >> ACS712 noise), mean-reverting so each device's normal is well defined.
    i_traj = np.empty((T_WARM, D))
    cur = base_i.copy()
    for t in range(T_WARM):
        step = rng.choice([0.0, 1.0], size=D, p=[0.3, 0.7]) * rng.uniform(2.0, 8.0, D) * rng.choice([-1.0, 1.0], size=D)
        cur = np.clip(cur + step + 0.2 * (base_i - cur), 0.3, 16.0)
        i_traj[t] = cur

    results = []
    for gv, gi, sv, si, label, basis in SCENARIOS:
        z_est, stress_est = _run_scenario(gv, gi, sv, si, z_true, i_traj, s_true, np.random.default_rng(11))
        z_err = np.abs(z_est - z_true) / z_true
        s_err = stress_est - s_true
        dec_true = s_true > STRESS_ON_A
        dec_est = stress_est > STRESS_ON_A
        accuracy = float(np.mean(dec_true == dec_est))
        # ambiguity band: half-width around 60 A within which <95% of decisions agree
        edges = np.arange(0, 155, 5.0)
        band = 0.0
        for lo in edges[:-1]:
            m = (s_true >= lo) & (s_true < lo + 5)
            if m.sum() >= 20 and np.mean(dec_true[m] == dec_est[m]) < 0.95:
                band = max(band, abs((lo + 2.5) - STRESS_ON_A))
        r = {"scenario": label, "basis": basis,
             "z_err_median_pct": round(float(np.median(z_err) * 100), 2),
             "z_err_p95_pct": round(float(np.percentile(z_err, 95) * 100), 2),
             "stress_bias_a": round(float(np.mean(s_err)), 2),
             "stress_abs_p95_a": round(float(np.percentile(np.abs(s_err), 95)), 2),
             "decision_accuracy_pct": round(accuracy * 100, 2),
             "ambiguity_band_a": round(band, 1)}
        results.append(r)

    print(f"{'scenario':<28}{'Z err med%':>11}{'stress bias':>13}{'|stress| p95':>14}"
          f"{'decision%':>11}{'±band A':>9}")
    for r in results:
        print(f"{r['scenario']:<28}{r['z_err_median_pct']:>10.1f}%{r['stress_bias_a']:>12.1f}A"
              f"{r['stress_abs_p95_a']:>12.1f}A{r['decision_accuracy_pct']:>10.1f}%{r['ambiguity_band_a']:>8.1f}")

    report = {"source": "engine observe()/z_estimate + exact stress formula; engine unmodified",
              "parts": {"current": "ACS712 (+/-1.5% gain, 0.018 A RMS floor)",
                        "voltage": "ZMPT101B (~0.2-0.5% linearity)"},
              "n_devices": D, "warmup_min": T_WARM, "trigger_a": STRESS_ON_A,
              "scenarios": results}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "v8_estimator.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nwrote {OUT / 'v8_estimator.json'}")

    # --- self-checks (emergent, not tuned) ---
    clean = results[0]
    assert abs(clean["stress_bias_a"]) < 1.0 and clean["z_err_median_pct"] < 2.0, \
        f"clean case should be ~unbiased, got {clean}"
    syst = results[1]
    assert syst["decision_accuracy_pct"] > 97.0, \
        f"differential design should cancel systematic gain, got {syst['decision_accuracy_pct']}%"
    print("self-checks passed (clean unbiased; systematic gain cancels).")


if __name__ == "__main__":
    main()
