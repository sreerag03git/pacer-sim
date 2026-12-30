"""Regenerate the first-open splash waveform from the engine.

The splash in ``app.py`` (``_WAVE_BASE_D`` / ``_WAVE_PAC_D``) is the REAL
worst-phase load (vs rating) of the committed default scenario -- baseline
vs PACER-only -- over a window around the restart, baked as a static SVG path
so the opening costs nothing at render time. This script derives those paths so
they stay reproducible and auditable: run it and paste the printed constants
back into ``app.py`` if the scenario or the viewBox mapping ever changes.

    python scripts/make_waveform.py

The SVG viewBox is 0 0 600 200; y maps load pu in [0, YMAX] to [BOT, TOP].
"""
from __future__ import annotations

import numpy as np

from engine.precompute import DEFAULT_DEMO
from engine.simulation import run_trial
from engine.config import ControllerMode

FUSE_PU = 1.45          # _FUSE_MELT_PU in app.py
T0, T1 = -40, 220       # window in minutes-from-restoration
VBW, VBH = 600.0, 200.0
PADX, TOP, BOT = 10.0, 14.0, 190.0
YMAX = 2.6              # load pu at the top of the drawing box
STEP = 4               # sample every STEP minutes


def _series(mode: ControllerMode):
    tr = run_trial(DEFAULT_DEMO.with_mode(mode), 0)
    t = np.arange(tr.total_minutes) - tr.restore_minute
    return t, tr.phase_load_pu.max(axis=1)


def _xmap(tt):
    return PADX + (np.clip(tt, T0, T1) - T0) / (T1 - T0) * (VBW - 2 * PADX)


def _ymap(pu):
    return BOT - np.clip(pu, 0, YMAX) / YMAX * (BOT - TOP)


def _path(t, y):
    m = (t >= T0) & (t <= T1)
    xs, ys = _xmap(t[m][::STEP]), _ymap(y[m][::STEP])
    d = "M" + " L".join(f"{x:.1f},{v:.1f}" for x, v in zip(xs, ys))
    length = float(np.sum(np.hypot(np.diff(xs), np.diff(ys))))
    return d, round(length) + 12  # dasharray margin for a clean draw-on


def main() -> None:
    tb, yb = _series(ControllerMode.BASELINE)
    tp, yp = _series(ControllerMode.PACER)
    db, lb = _path(tb, yb)
    dp, lp = _path(tp, yp)
    print(f"baseline peak {yb.max():.3f}x, pacer peak {yp.max():.3f}x (fuse {FUSE_PU}x)")
    print(f"FUSE_Y={_ymap(FUSE_PU):.1f}  RATING_Y={_ymap(1.0):.1f}  (viewBox {VBW:.0f}x{VBH:.0f})")
    print(f"\n_WAVE_BASE_D  (dasharray {lb}):\n{db}")
    print(f"\n_WAVE_PAC_D  (dasharray {lp}):\n{dp}")


if __name__ == "__main__":
    main()
