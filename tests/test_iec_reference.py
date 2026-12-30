"""IEC reference-reproduction tests.

These pin the two standards-based models against the *published reference
behaviour* of their standards, so the compliance claims ("IEC 60076-7 thermal",
"IEC 60269 gG fuse") are substantiated rather than merely asserted.

IEC 60076-7:2018 (loading guide for oil-immersed transformers), ONAN
distribution class -- reproduced exactly:
  * rated load (K=1) at 20 C ambient reaches the 98 C normal-life reference
    hot-spot (= 20 + dTor 55 + dThr 23) and 75 C top-oil;
  * the 1-min difference equations converge to the standard's algebraic
    steady-state rises  dTo = dTor*((1+R K^2)/(1+R))^x,  dTh = dThr*K^y;
  * the insulation relative-ageing rate doubles per +6 K: V = 2^((theta_h-98)/6).

IEC 60269-1 (low-voltage fuses, utilisation category gG) -- the first-order
element surrogate is a deliberate *approximation*, not a datasheet. A first-order
thermal element is flatter than a real gG pre-arcing curve, so engine/fuse.py
fits it to agree near the ~2x In restart-overload point (where restart blow-outs
occur) and lets it diverge at the extremes. These tests therefore verify the
properties that DO hold (carries rated current, no melt at the conventional
non-fusing current, inverse-time, tracks the gG envelope within ~30% across
2-2.5x In) and explicitly pin the known limitations at the extremes, so the "gG"
claim is scoped honestly.
"""
import numpy as np
import pytest

from engine.thermal import IECThermalModel, IECThermalParams
from engine.fuse import fit_gg_params, FuseBank, IEC_GG_GATES, _model_melt_min


def _steady(k: float, amb: float, minutes: int = 4000) -> IECThermalModel:
    """Drive a fresh model to thermal steady state at constant load/ambient."""
    m = IECThermalModel()
    m.reset(amb)
    for _ in range(minutes):
        m.step(k, amb, 1.0)
    return m


# --------------------------------------------------------------------------- #
# IEC 60076-7 transformer thermal
# --------------------------------------------------------------------------- #
def test_rated_load_reaches_98C_reference_hotspot():
    """At rated load and 20 C ambient the steady hot-spot is the IEC normal-life
    reference of 98 C (top-oil 75 C)."""
    m = _steady(1.0, 20.0)
    assert m.top_oil_c == pytest.approx(75.0, abs=0.05)
    assert m.hot_spot_c == pytest.approx(98.0, abs=0.05)


def test_steady_state_matches_iec_algebraic_rise():
    """The difference-equation steady state equals the standard's algebraic rises
    for a range of loads and ambients."""
    p = IECThermalParams()
    for k, amb in [(0.5, 20.0), (0.75, 25.0), (1.0, 20.0), (1.25, 20.0), (1.0, 40.0)]:
        m = _steady(k, amb)
        oil = p.delta_theta_or * ((1 + p.R * k * k) / (1 + p.R)) ** p.x
        grad = p.delta_theta_hr * k ** p.y
        assert m.top_oil_c == pytest.approx(amb + oil, abs=1e-3)
        assert m.hot_spot_c == pytest.approx(amb + oil + grad, abs=1e-3)


def test_ageing_rate_doubles_every_6K():
    """IEC relative ageing rate V = 2^((theta_h-98)/6): steady hot-spots of
    92/98/104/110 C accrue ageing at 0.5/1/2/4 hours per hour."""
    for amb, expected in [(14.0, 0.5), (20.0, 1.0), (26.0, 2.0), (32.0, 4.0)]:
        m = _steady(1.0, amb)  # at K=1 the steady hot-spot is amb + 78 K
        assert m.hot_spot_c == pytest.approx(amb + 78.0, abs=0.05)
        a0 = m.ageing_hours
        for _ in range(60):
            m.step(1.0, amb, 1.0)
        assert (m.ageing_hours - a0) == pytest.approx(expected, rel=1e-3)


def test_hotspot_monotonic_in_load():
    """Hotter running at higher load: steady hot-spot strictly increases with K."""
    hs = [_steady(k, 20.0).hot_spot_c for k in (0.5, 0.75, 1.0, 1.25)]
    assert all(b > a for a, b in zip(hs, hs[1:]))


# --------------------------------------------------------------------------- #
# IEC 60269-1 gG fuse
# --------------------------------------------------------------------------- #
def test_fuse_carries_rated_current_indefinitely():
    """IEC 60269: a fuse carries its rated current without melting (10 h at In)."""
    fb = FuseBank(100.0, params=fit_gg_params())
    fb.reset(np.zeros(3))
    for t in range(600):
        fb.step(np.full(3, 100.0), t, 1.0)
    assert not fb.any_blown()


def test_fuse_no_melt_at_conventional_nonfusing_current():
    """IEC 60269 gG conventional non-fusing current (1.25 In) must not melt."""
    fp = fit_gg_params()
    assert not np.isfinite(_model_melt_min(1.25, fp.tau_min, fp.melting_factor))


def test_fuse_inverse_time_monotonic():
    """Inverse-time: larger sustained overloads melt no slower."""
    fp = fit_gg_params()
    t = _model_melt_min(np.array([1.8, 2.0, 2.5, 3.0, 5.0]), fp.tau_min, fp.melting_factor)
    assert np.all(np.diff(t) <= 0)


def test_gg_tracks_envelope_near_restart_operating_point():
    """Across the ~2-2.5x In restart-overload band the surrogate tracks the generic
    IEC gG pre-arcing envelope within 30% (it is fitted to agree here)."""
    fp = fit_gg_params()
    gate = dict(IEC_GG_GATES)
    for ratio in (2.0, 2.5):
        model_s = float(_model_melt_min(ratio, fp.tau_min, fp.melting_factor)) * 60.0
        assert abs(model_s - gate[ratio]) / gate[ratio] < 0.30


def test_gg_surrogate_limitations_at_extremes_are_pinned():
    """Document the KNOWN limitations so the 'gG' claim stays scoped. A first-order
    element is flatter than a real gG curve, so the least-squares fit maxes out its
    melting factor (~1.70) -- which means it does NOT melt at the 1.6 In conventional
    *fusing* current -- and at 3x In it is markedly slower than the gG gate. These are
    expected (see engine/fuse.py), not regressions; this test keeps them visible."""
    fp = fit_gg_params()
    gate = dict(IEC_GG_GATES)
    # fit saturates the melting factor high -> 1.6 In does not melt (deviation from
    # the IEC conventional fusing current; acceptable because restart blow-outs are a
    # ~2x In phenomenon, not a 1.6x one).
    assert fp.melting_factor >= 1.6
    assert not np.isfinite(_model_melt_min(1.6, fp.tau_min, fp.melting_factor))
    # at 3x In the first-order surrogate is slower than the (steeper) real gG curve.
    model_3x_s = float(_model_melt_min(3.0, fp.tau_min, fp.melting_factor)) * 60.0
    assert model_3x_s > gate[3.0]
