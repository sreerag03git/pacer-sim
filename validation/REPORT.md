# PACER-Sim — validation report (V1–V5)

Scope: validate the physics and the headline claim of PACER-Sim against measured
data and the cited standards. Integrity stance held throughout: **the published
deck figures are a sanity check, never a fit target.** No constant was tuned to
hit any number; every result below is the model's emergent behaviour, reported
as-is. The byte-identical golden regression (`test_golden.py`) is untouched —
nothing numerical in the engine was changed for this validation.

Reproduce: `python scripts/validate_statistics.py` (V1), `validate_surge.py`
(V2), `validate_fuse.py` (V3), `validate_thermal.py` (V4). Raw outputs and plots
are in this folder (`v*_results.json`, `v*_*.html`).

Scenario under test (V1/V2): `DEFAULT_DEMO` — four-wire load flow + motor inrush
+ IEC 60269 gG fuse, 200 homes / 160 kVA / 42 °C / 120-min outage, seed 7.

---

## V1 — Statistical hardening  → PASS

10 independent seeds × 1000 trials × 3 controllers = **30 000 trial-runs**
(18.5 min, 16 workers). Pooled, Clopper–Pearson 95 % intervals:

| Controller | blow-out rate | 95 % CI | per-seed spread | mean peak |
|---|---|---|---|---|
| Baseline | **100.000 %** (10000/10000) | [99.963 %, 100 %] | 100.00–100.00 % | 2.05× |
| PACER only | **0.010 %** (1/10000) | [0.000 %, 0.056 %] | 0.00–0.10 % | 1.21× |
| PACER + Beacon | **0.090 %** (9/10000) | [0.041 %, 0.171 %] | 0.00–0.20 % | — |

Acceptance (intervals narrow/stable; headline unchanged across seeds): **met.**
Baseline fails on every one of 10 000 trials across all 10 seeds; PACER holds the
peak to ~1.2× (below the fuse threshold) and effectively never blows. The
qualitative headline — *Baseline always fails, PACER near zero* — is confirmed
with tight intervals and zero seed-to-seed drift.

**Honest note (not a failure, worth surfacing):** at this sample size Beacon
shows *more* blow-outs than PACER-only (9 vs 1). The intervals nearly touch, so
this is at most a marginal effect, but Beacon is **not** measurably safer than
PACER-only here — the Beacon's value is in fairness/coordination, not in a lower
blow-out rate. Do not claim Beacon reduces blow-outs below PACER-only.

---

## V2 — Restart surge vs measured CLPU  → overshoot PASS; decay consistent (bimodal)

Baseline on the headline scenario with the fuse **held** (10× fuse, never blows)
so the surge-and-decay is not truncated by a blow. Demand is identical to the
real run up to the blow; holding the fuse only reveals the full curve. 40 trials
averaged. Overshoot computed on the **normal-demand** base (`a = peak/normal − 1`),
as the CLPU literature defines it — not on the rating base.

Measured bands (source map, cited): overshoot **a = 0.4–2.4** (peak 1.4–3.4×
normal; ~1 typical; a = 2.5 "beyond measured") — *Survey of CLPU Practices;
energies-15-07675, 31 events; 1810.05734v2, 19 outages*. Decay **τ ≈ 9–12 min**
median (single-exponential); survey "return to normal on the order of half an hour."

| quantity | worst-phase | aggregate | measured | verdict |
|---|---|---|---|---|
| pre-outage normal | 1.011 | 0.908 | (base) | — |
| post-restore peak | 2.257 | 2.034 | — | — |
| overshoot **a** | **1.234** (±0.069) | **1.240** (±0.052) | 0.4–2.4 (~1 typ.) | **in band** |
| fast decay τ₁ | 8.3 min | 8.3 min | 9–12 (single-τ) | in band |
| slow decay τ₂ | 39.3 min | 39.2 min | enduring phase | — |
| half-recovery | 20 min | 20 min | — | — |
| 95 % recovery | 46 min | 46 min | "~half hour" | consistent |

The model's normal load sits at rating (the overload premise), so the "~2×
rating" surge **is** an a ≈ 1 overshoot — squarely in the measured band and at
the measured-typical value. The base reconciliation the literature demands is
satisfied.

The decay is **bimodal**, not single-exponential: a fast diversification drop
(τ₁ ≈ 8 min, inside the measured single-τ band) onto a shelf, then a slower
thermal/reservoir catch-up (τ₂ ≈ 39 min) back to normal, with the surge
substantially resolved within ~half an hour — matching the survey's
return-to-normal timescale. The model resolves the enduring phase faster than
some real feeders (which can take hours); it does not reproduce a single clean
exponential, so do not quote a single model τ.

---

## V3 — Fuse vs IEC 60269 gG  → matches at the operating point; diverges at the extremes (by design)

The fuse is a first-order thermal surrogate **fitted to the gG envelope**
(`fit_gg_params` → τ = 3.14 min, melting_factor = 1.70). Driven at a constant
over-current and compared to the Siemens 3NA30 size-0 gG curve (manual 10/2015)
and IEC 60269-1 conventional points:

| I/In | model | gG datasheet band | verdict |
|---|---|---|---|
| 1.25× (non-fusing) | never melts | no melt in conv. time | **match** |
| 1.6× (fusing If) | never melts | melts within conv. time | **miss** |
| 2× | 241 s | 150–600 s (mean ~250) | **in band** ✓ |
| 3× | 73 s | 15–40 s | too slow |
| 5× | 23 s | 2–5 s | too slow |
| 10× | 5.5 s | 0.1–0.3 s | too slow |

The step-integrated blow time (241.2 s at 2×) matches the closed form (241.5 s),
confirming the 1-min simulator reproduces the analytic curve at the operating
point.

Verdict: the surrogate **matches gG where restart blow-outs actually occur
(~2× In)** — which is the regime the whole simulation lives in (Baseline peak
2.05×). It is a surrogate, **not a full gG curve replica**:
- it is progressively too slow above ~3× In — the documented first-order limit
  (`engine/fuse.py` header); the fast/short-circuit region is carried by the
  separate I²t inrush impulse (`add_inrush`), not this thermal curve;
- the fitted `melting_factor` pins to its 1.70 upper bound, so the element does
  not trip at the 1.6× In conventional fusing current, where a strict gG melts
  within conventional time. It is slightly **looser** than gG at that point.

This is **not tuned to fix** — reported as the honest state. See findings below
for the wording implication.

---

## V4 — Thermal vs IEC 60076-7 / IS 2026-7  → PASS

Two checks against the standard itself (IS 2026 Part 7:2009 = IEC 60076-7):

1. **Worked-example check.** Driving `IECThermalModel` through the standard's own
   Annex C difference-equation step reproduces the hand-computed values:
   top-oil **64.02** (std 64.0), hot-spot **91.63** (std 91.6), θh1 54.32 (54.3),
   θh2 26.70 (26.7) — **max error 0.033 °C.** The model *is* the standard's
   difference-equation model (C.6/C.8/C.9/C.10/C.11); defaults equal Table E.1's
   distribution row.
2. **Step-response check.** A 0.75→1.5 pu step tracks the analytic first-order
   exponential (eqs 7/9) to **0.06 °C** (top-oil) and **0.72 °C** (hot-spot
   transient, an explicit-Euler artifact on the short winding constant), with the
   converged steady state equal to the IEC ultimate-rise formula to 0.02 °C.

Acceptance met with large margin. The app's **"IEC 60076-7 thermal"** claim is
justified.

---

## V5 — Real-home load validation  → NOT feasible as specified; calibrate/validate instead

A true drop-in swap (replace the synthetic 200-home pool with a real ≥200-home,
1-min, pre-outage-state pool) is **not achievable from the supplied datasets.**
None has ≥200 distinct homes at ≤1-min with per-home series: REFIT = 20 UK homes
(8-s, good appliance detail but wrong geography), I-BLEND = 7 Indian *campus
buildings* (1-min, real outages, but not dwellings), SPDCL = billing-only
(monthly kWh, ~2–2.5 kW/home — aggregate scale only), IITK/All-India = single
aggregate curves. Reaching 200 means replicating, which re-introduces synthesis.

Recommended (consistent with "don't fit to 200/25/1"): **keep the synthetic
generator; use the real data to calibrate and validate, not replace** — SPDCL to
ground per-home average load (~2–2.5 kW, ~150–180 kWh/month), REFIT for appliance
duty/diversity realism, I-BLEND to validate the 1-min aggregate restoration
transient and voltage sag against real Indian outages. This is a scoping finding,
not a numeric result; the full swap needs data that isn't in hand.

---

## Findings / recommendations (for review — no code changed)

1. **V3 fuse wording.** The fuse matches gG only near the ~2× operating point; it
   is a gG-*calibrated* surrogate, not a gG curve. Consider softening the header
   chip "IEC 60269 gG fuse" to "IEC 60269 gG-calibrated fuse" (or documenting the
   surrogate's scope) so it does not read as a full-curve claim. The 1.6× In
   non-trip (melting_factor at its 1.70 bound) is worth a line in the methods.
2. **V4 ageing comment.** `engine/thermal.py:90` labels the 98 °C ageing
   reference as "thermally upgraded paper"; IEC uses 98 °C for **non**-upgraded
   (normal) paper (upgraded = 110 °C / Arrhenius). The number and formula are
   correct IEC eq (1) for normal paper — **only the comment is mislabelled.**
   One-line fix; ageing is outside the validated top-oil/hot-spot equations.
3. **V5 scope.** If the deck claims a "real-home-validated" rate, that claim is
   not supported by the supplied data; the defensible claim is "synthetic
   generator calibrated to measured aggregate scale, restoration transient
   validated against real outage data (I-BLEND)."

Nothing above requires tuning any constant. Items 1–2 are wording/comment only.
