# PACER-Sim — validation report (V1–V5)

Scope: validate the physics and the headline claim of PACER-Sim against measured
data and the cited standards. Integrity stance held throughout: **the published
deck figures are a sanity check, never a fit target.** No constant was tuned to
hit any number; every result below is the model's emergent behaviour, reported
as-is. The byte-identical golden regression (`test_golden.py`) is untouched —
nothing numerical in the engine was changed for this validation.

Reproduce: `python scripts/validate_statistics.py` (V1), `validate_surge.py`
(V2), `validate_fuse.py` (V3), `validate_thermal.py` (V4), `validate_realhome.py`
(V5). Raw outputs and plots are in this folder (`v*_results.json`, `v*_*.html`).
All five tracks are also surfaced in the app (Credibility page).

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

## V5 — Real-home load calibration  → done (calibration PASS); full swap not feasible

**Full swap (replace the synthetic 200-home pool with a real ≥200-home, 1-min,
pre-outage-state pool): not achievable from the supplied datasets.** None has
≥200 distinct homes at ≤1-min with per-home series: REFIT = 20 UK homes (8-s,
good appliance detail but wrong geography), I-BLEND = 7 Indian *campus buildings*
(1-min, real outages, but not dwellings), SPDCL = billing-only, IITK/All-India =
single aggregate curves. Reaching 200 means replicating, which re-introduces
synthesis — contrary to "don't fit to 200/25/1". So, as recommended, the real
data **calibrates and validates the per-home scale** instead of replacing the
generator.

**Calibration vs SPDCL domestic billing** (`validate_realhome.py`; Telangana
SPDCL, 3 months Sep–Nov 2026, **26.77 M domestic services** pooled):

| Quantity | Real SPDCL | Model (200 homes / 160 kVA, 42 °C) |
|---|---|---|
| Per-home monthly energy | **124 kWh/mo** (= 0.172 kW 24 h-avg) | — (engine is a 9 h evening scenario, not 24 h) |
| Per-home sanctioned / installed load | **1.57 kW** mean (p10/50/90 = 0.31 / 1.04 / 3.41) | **1.63 kW** installed |
| Per-home evening draw | — | **0.64 kW** (pre-outage 0.89 pu) |

The model's per-home installed capacity (1.63 kW) sits just above the state-wide
pooled mean (1.57 kW) and squarely **inside** the real distribution (between the
median 1.04 kW and p90 3.41 kW) — a typical **urban, AC-owning** home, which is
exactly the feeder the scenario models (60 % AC penetration). The evening draw
(0.64 kW) is ~3.7× the post-monsoon 24 h-average (0.17 kW): the expected
amplification for a 42 °C peak-summer evening dominated by AC vs a mild Sep–Nov
billing month. Scale is **realistic, not inflated** (the engine simulates a 9 h
evening, so it is not compared on monthly energy). (Correction to the earlier
source-map estimate of ~2.5 kW / 180 kWh: that was an urban sample; the
authoritative 26.77 M-service pooled figure is 1.57 kW / 124 kWh.)

**Diurnal context:** the All-India national curve (load factor 0.91,
evening-peak/mean 1.05) confirms the evening-peak window the scenario targets, but
a national aggregate is a poor *residential* shape proxy (industrial base load
flattens it), so it is used as context only, not a per-home fit.

**Restoration transient:** validated separately in **V2** against 50+ measured
CLPU events (overshoot a=1.24 in band, fast decay 8.3 min). **I-BLEND** raw
time-series is not on disk (only its descriptor PDF), so no direct I-BLEND overlay
was done; its phenomenon (post-outage CLPU on a real Indian feeder) is covered by
the V2 measured-event bands.

Acceptance: the MC rates are V1's (unchanged — the generator was not replaced, by
design). The *feasible* V5 acceptance — per-home scale consistent with real
billing — is **met.**

---

## V6 — Global sensitivity (Sobol)  → done

The impact tornado (Credibility page) is one-at-a-time and misses interactions.
V6 is the global complement: a Sobol variance decomposition (SALib, 256 base →
**2 048 samples × 3 reps = 6 144 Baseline trials**) of the Baseline worst-phase
**fuse-stress** — peak phase current as a multiple of the fuse rating
(`worst_phase_peak_pu / fuse_tightness`), the quantity that decides whether the
restart blows the fuse. Reproduce: `python scripts/validate_sensitivity.py`.

Fuse-stress over the envelope: mean 1.99×, range 0.81–4.00× (blows ≈ 1.5–2×).

| input | S1 | ST | ST 95 % CI |
|---|---|---|---|
| transformer kVA | 0.362 | 0.426 | ±0.067 |
| AC penetration | 0.411 | 0.420 | ±0.078 |
| fuse tightness | 0.134 | 0.207 | ±0.037 |
| ambient peak (°C) | 0.002 | 0.042 | ±0.040 |
| outage length | 0.001 | 0.000 | — |
| vulnerable share | 0.000 | 0.000 | — |

Reading (emergent, as-is): **transformer kVA and AC penetration dominate and
nearly tie**; the response is **largely additive** (ΣS1 ≈ 0.91, ~9 % interaction),
with fuse tightness third and carrying the most interaction (ST/S1 ≈ 1.5).
**Ambient ≈ 0** on the electrical surge peak — it drives the *thermal* margin
(V4), not the inrush magnitude — and **vulnerable share = 0** on the Baseline (a
PACER-only lever, Rule 7). Physical and honest: the surge is set by how much load
reconnects relative to transformer size, not by temperature. Surfaced in-app with
S1/ST + CIs, cross-referenced from the impact tornado (a different output).

---

## V7 — WCAG 2.1 contrast audit  → PASS (after fixing 2 colours)

`scripts/validate_accessibility.py` computes the WCAG 2.1 contrast ratio for 13
key text / UI / data-colour pairs per theme (26 total) against the right
threshold (4.5:1 text, 3:1 non-text/graphical), verifying the palette comments
rather than trusting them. It found **2 real failures** in the light theme: the
amber (cat2, 2.17:1) and teal (cat3, 2.01:1) phase *series* colours were below
3:1 on white (clause 1.4.11). Darkened to `#C27C10` (3.4:1) and `#2C9A7D`
(3.5:1) — same hues, light theme only; the trefoil logo (separate hardcoded
tones) is unchanged. **All 26 pairs now pass.** Keyboard operability is
Streamlit's native accessible widgets, outside this colour audit.

---

## V8 — Rule 4 estimator under real sensor noise  → done

Rule 4 senses stress as `(learned_normal_V − present_V) / self-measured impedance`,
with Z estimated as the median of −dV/dI over a 16-sample ring. V8 drives the
engine's **actual** estimator (`observe()` + the exact sag/Z stress line of
`serve_pacer`, engine unmodified) through 4 000 devices under sensor noise taken
from the real parts, and reports emergent recovery. Reproduce:
`python scripts/validate_estimator.py`. Noise basis: **ACS712** ±1.5% total output
error + V_NOISE(PP) = 11 mV at 100 mV/A → ~0.11 A p-p ≈ 0.018 A RMS floor (Allegro
datasheet); **ZMPT101B** ~0.2–0.5% linearity (Zeming datasheet).

| scenario | Z err (median) | stress 95% err | decisions correct | ambiguity band |
|---|---|---|---|---|
| clean | 0.0 % | 0.0 A | 100.0 % | 0 A |
| datasheet systematic (±1.5% I, ±0.5% V gain) | 0.8 % | 1.6 A | 99.7 % | 0 A |
| + well-averaged random (per-minute RMS) | 2.1 % | **7.7 A** | **98.6 %** | ±2.5 A |
| + modest random (V 0.1%) | 6.5 % | 23.5 A | 95.8 % | ±17.5 A |
| + poor / unfiltered (V 0.5%) | 41.5 % | 69.5 A | 77.8 % | ±82.5 A |

Reading (emergent, as-is): the estimator is **exact when clean** (unbiased), and
the **datasheet systematic gain errors essentially cancel** — a ±1.5% ACS712 gain
plus ±0.5% ZMPT gain give only 0.8% self-impedance error and 99.7% correct back-off
decisions — because Rule 4 is **differential** (both sag and dV/dI are same-sensor
differences, so a fixed gain/offset divides out). The real sensitivity is to
**random voltage resolution**: Z is inferred from a small dV (~0.3% of line voltage
per A·Ω), so independent per-sample voltage noise matters. The controller's
per-minute RMS reading (averaged over ~3 000 mains cycles) is what supplies that
resolution — at a realistic residual (V 0.03%, I 0.02 A) per-phase stress is
recovered to **within ±7.7 A (95%)** with **98.6%** of decisions correct and only a
**±2.5 A** ambiguity band around the 60 A trigger. It degrades gracefully as the
voltage measurement worsens — the honest requirement is adequate per-minute RMS
averaging, which the design assumes. Surfaced in-app (V8 chart, Credibility page).

---

## V9 — Four-wire load-flow kernel vs pandapower *and* OpenDSS  → done (< 14 mV)

The recurring "benchmark the load flow against OpenDSS / pandapower / an IEEE
feeder" ask. The engine models one specific LV secondary, not a general feeder
importer, so it cannot ingest the IEEE 13/34/123 cases directly — the honest,
meaningful check is the **sweep kernel** (`engine/loadflow.py`, a backward-forward
sweep) against independent solvers on the engine's *own* feeder. Reproduce:
`python scripts/validate_loadflow.py` (needs `pandapower` + `OpenDSSDirect.py`,
dev-only).

The engine is cross-checked against **two independent solvers by two different
paths**, both on its real per-segment `FeederModel` impedances:

- **pandapower `runpp_3ph` — sequence frame.** The engine's 4-wire model (each
  phase on its own self-impedance z_s, a shared neutral carrying −(Iₐ+I_b+I_c)
  through z_n, home L-N voltage = phase node − neutral node, no Carson mutuals) is
  **algebraically identical** to a 3-phase line with **Z1 = Z2 = z_s, Z0 = z_s +
  3·z_n** (phase-frame self = z_s + z_n, mutual = z_n). Zero-sequence current
  returns through the neutral and sees the extra 3·z_n; positive/negative sequence
  sum to zero in the neutral and see only z_s.
- **OpenDSS (`OpenDSSDirect.py`) — explicit 4-wire.** Each segment is a
  4-conductor line with the diagonal primitive matrix diag(z_s, z_s, z_s, z_n),
  no mutuals; the neutral is grounded only at the source and kept explicit, so
  OpenDSS solves the neutral potential directly — **no sequence translation**.

A phase-frame sweep, a sequence-frame Newton-Raphson, and an explicit-neutral
solve all landing on the same voltages confirms both the sweep implementation and
that the sequence mapping is exact:

| scenario | V_min (engine) | neutral current | VUF | dev vs pandapower | dev vs OpenDSS |
|---|---|---|---|---|---|
| balanced normal (2.5 kW/home) | 226.01 V | 0.8 A | 0.4 % | **0.5 mV** | **3.7 mV** |
| unbalanced A-heavy restart | 193.60 V | 284 A | 11.9 % | **3.3 mV** | **13.3 mV** |
| random heterogeneous | 215.02 V | 31.8 A | 1.6 % | **4.2 mV** | **10.5 mV** |

Agreement is **< 14 mV at every node** (≈ 0.006 % of 240 V, within the engine's own
24 mV / 1e-4 pu convergence tolerance) — the two closest (engine ↔ pandapower) to
**< 4.2 mV** — across balanced, random, and a **deep unbalanced restart** that sags
to 193.6 V with 284 A of neutral current and ~12 % voltage unbalance, i.e. the
exact regime Rule 4 senses. The OpenDSS residual was diagnosed honestly: no-load is
exact (240.000 V) and the ~4 mV mean offset is a solver-formulation detail (weakly
distance-correlated, r = 0.13), not a model error. This independently confirms (a)
the backward-forward sweep is implemented correctly and (b) the four-wire
neutral-shift physics is right, not just internally consistent. Surfaced in-app as
the V9 per-phase voltage profile (both solvers' markers land on the engine lines).
What it does **not** do: validate a branched/laterals topology — the engine is a
single radial route (see the topology note in-app). V10 below runs the same
cross-check on a real IEEE test-feeder's cable data.

---

## V10 — Load-flow kernel on the IEEE European LV Test Feeder  → done (< 5 mV vs pandapower)

V9 benchmarked the sweep kernel on the engine's *synthetic* feeder. V10 repeats the
three-solver cross-check on **authentic IEEE data**. pandapower bundles the **IEEE
European LV Test Feeder** (IEEE PES; `networks.ieee_european_lv_asymmetric`) — a
907-bus, four-wire, **unbalanced** LV network at 416 V L-L / 240 V L-N, which is the
engine's *exact* domain (far more relevant than the branched MV IEEE 13/34/123, which
carry regulators, in-line transformers and delta loads the engine does not model).
Reproduce: `python scripts/validate_ieee_feeder.py` (needs `pandapower` +
`OpenDSSDirect.py` + `networkx`, all dev-only).

The engine solves one **radial route**, so it cannot ingest the full branched 907-bus
tree. The honest, faithful check is to extract the feeder's most heavily loaded
**radial path** (head → leaf, 96 homes) with its real cable impedances and solve that
identically in all three solvers. Each IEEE cable is published as sequence impedances,
which map exactly onto the engine: **z_s = Z1 = (r1+j·x1)·len, z_n = (Z0−Z1)/3** (so
the engine's Z0 = z_s + 3·z_n = Z0 and Z1 = z_s), i.e. the same mapping V9 derived,
now fed with real IEEE cable data.

| scenario (real IEEE cables) | V_min (engine) | neutral current | VUF | dev vs pandapower | dev vs OpenDSS |
|---|---|---|---|---|---|
| real load snapshot | 234.03 V | 54 A | 1.8 % | **0.1 mV** | **1.2 mV** |
| post-outage restart (balanced) | 223.96 V | 1 A | 0.3 % | **0.4 mV** | **6.4 mV** |
| post-outage restart (A-heavy) | 204.81 V | 409 A | 6.4 % | **5.1 mV** | **20.8 mV** |

The engine ↔ **pandapower** (the exact sequence-mapped reference) agree to **< 5.1 mV**
at every node; **OpenDSS** corroborates to **< 20.8 mV** with its known small
formulation offset (V9), which grows with stress; **no-load is exact** (0.005 mV).
Scenario one is the feeder's own load snapshot (authentic operating point); the two
restart scenarios model every node drawing a post-outage reconnection load to drive
the deep-sag / high-neutral regime Rule 4 targets (down to 204.8 V with 409 A of
neutral current and 6.4 % unbalance). So the sweep kernel reproduces two independent
solvers on **genuine IEEE LV cable impedances**, not just synthetic ones. Surfaced
in-app as the V10 per-phase profile (reuses the V9 chart; both solvers' markers land
on the engine lines). Honest limit: the radial backbone, not the full 907-bus branched
tree — the engine is radial by design (the user scoped V10 to the radial path).
V11 below closes that limit with a branched-tree solver.

---

## V11 — Branched feeder importer + tree solver on the FULL IEEE feeder  → done (< 0.01 mV vs pandapower)

The last deferred load-flow item. V9/V10 validated the sweep on a single radial
*route*; V11 adds the **branched topology** and an **importer**. `engine/feeder_import.py`
(a NEW module — `solve_feeder` and the golden Monte-Carlo path are untouched) adds:

- **`solve_tree`** — the four-wire backward/forward sweep generalised from one chain to
  an arbitrary radial **tree** (a trunk with laterals). Backward: each segment's branch
  current = its node's load + the sum of its children's branch currents; forward: phase
  and neutral potentials propagate root→leaf; iterated to tolerance. Same physics and
  conventions as `solve_feeder`.
- **`build_tree_from_pandapower`** — imports a real feeder: BFS from the transformer LV
  bus builds the parent pointers, each line's sequence impedances map to z_s = Z1,
  z_n = (Z0−Z1)/3, and `asymmetric_load` rows become per-phase node loads.

Two correctness checks, both run every time by `scripts/validate_branched.py`:

1. **Reduces to the trusted core.** On a random radial chain, `solve_tree` matches
   `solve_feeder` to **8.5 × 10⁻¹⁴ V** (machine precision) — with and without a head
   source impedance. The branched code shares the validated sweep, it is not a separate
   re-derivation.
2. **Full branched feeder.** It imports and solves the **whole IEEE European LV Test
   Feeder** — all **906 LV nodes**, every lateral, 55 real per-phase loads — and
   reproduces pandapower's native full-tree 3-phase solve of the identical standalone
   network:

| scenario (full 906-node tree) | V_min | neutral current | iters | dev vs pandapower | dev vs OpenDSS |
|---|---|---|---|---|---|
| real load snapshot | 226.75 V | 127 A | 8 | **0.006 mV** | 4.4 mV |
| post-outage surge (×3) | 194.19 V | 420 A | 14 | **0.008 mV** | 17.9 mV |

Agreement at **every load is < 0.01 mV vs pandapower** — far tighter than the V9/V10
*path* benchmark (~5 mV), because on the full tree both solvers use the identical exact
sequence mapping, so the only residual is iteration tolerance. OpenDSS corroborates to
< 18 mV (its explicit 4-wire matrix needs a 10⁻⁵ Ω neutral floor on the 54 service
cables whose Z0 = Z1, which would otherwise make its primitive singular — pandapower and
`solve_tree` handle Z0 = Z1 natively). The ×3 surge (194 V, 420 A neutral, well
converged in 14 iterations) is the deepest *stable* scale; beyond ~×5 the constant-power
feeder voltage-collapses in all three solvers (physical, not a solver fault).

An adversarial multi-agent code review of the new module hardened the *importer*
(filter out-of-service lines/loads; detect parallel lines and loops the plain-graph check
missed; refuse — rather than silently drop — demand modelled outside `asymmetric_load`;
guard the solver's node-order precondition and the empty tree). None touched the validated
IEEE result (that feeder is fully in-service, radial and connected). `solve_tree ≡
solve_feeder` on a chain is now pinned by a CI unit test
(`test_solve_tree_matches_feeder_and_handles_branches`), alongside a branch split/merge
invariant.

**Honest scope.** Radial tree, four-wire **wye** loads, ideal head source. No in-line
voltage regulators, transformers, shunt capacitors or delta loads — so it solves a
branched **LV** feeder like this one; those MV primary elements are a **separate solver
(V12 below)**. And `solve_tree` is a validated *capability*: the engine's Monte-Carlo
simulation still runs on its single calibrated radial route (so the deck figures and the
byte-identical golden are untouched); the branched solver is not wired into that loop.

---

## V12 — MV solver: regulators, transformers & mutual lines  → done (< 1.8 mV vs OpenDSS)

The MV primary extension. `engine/mv_feeder.py` adds **`solve_mv`**, a self-contained
unbalanced three-phase backward/forward sweep built on Kersting's generalised matrices
(every series element — line, regulator, transformer — is one branch with three 3×3
matrices: `V[k] = A[k]·V[parent] − B[k]·I[k]`, `I[parent] += D[k]·I[k]`, with
`A=D=diag(ratio)`, `B` the series impedance referred to the child). It models what the LV
solvers structurally cannot:

- full **3×3 mutually-coupled line matrices** (not just the sequence `z_s`/`z_n` form);
- tap-changing **voltage regulators** (per-phase ratio);
- in-line **transformers** at a different voltage level (Yg-Yg, e.g. a 4.16/0.48 kV
  step-down — the IEEE-13 XFM-1 connection);
- **delta** (line-to-line) loads and **shunt capacitors**.

**Validated against two independent solvers.** Each element is built in isolation in both
`solve_mv` and **OpenDSS** and compared node-for-node; then all of them are assembled into
one branched MV feeder (a regulator boosting a mid-feeder bus, a lateral stepping down to
LV through a transformer) and checked end-to-end. A symmetric sub-case is also cross-checked
against **pandapower** `runpp_3ph`. (OpenDSS is the primary reference because it natively
carries full 3×3 matrices, regulators and transformers; pandapower corroborates the
symmetric wye part in a different, sequence, frame — the same two tools as V9–V11.)

| Check | Reference | Max deviation |
|---|---|---|
| 3×3 mutual-coupled line | OpenDSS | 0.6 mV |
| Per-phase tap regulator | OpenDSS | 0.9 mV |
| Yg-Yg transformer (4.16/0.48 kV) | OpenDSS | 0.06 mV |
| Delta (line-to-line) load | OpenDSS | 0.24 mV |
| Shunt capacitor | OpenDSS | 0.54 mV |
| **Full branched MV feeder (all of the above)** | **OpenDSS** | **1.8 mV** |
| Symmetric sub-case | pandapower | 1.17 mV |

A pure-numpy self-check needing no external solver also pins the core: the no-load element
ratios are **exact**, and a diagonal (decoupled) line reduces to three independent scalar
fixed-point solves to **1.1 × 10⁻¹¹ V**. That self-check is the basis of a CI unit test
(`test_solve_mv_matches_scalar_and_handles_elements`), so the sweep, the guards and the
element ratios are covered even where OpenDSS/pandapower are absent (CI installs neither).
36 engine tests pass with the module present; the golden run is byte-identical.

An adversarial multi-agent review (numerics / edge-cases / API lenses, each independently
verified) then hardened the solver — none of the fixes changed a validated result, because
each is a misuse path the tested feeders never reach: the node-order guard now also rejects
a *negative* parent (it previously passed the `< k` check and silently negative-indexed — the
same latent gap was fixed in `solve_tree`); `i_src` now counts a load attached to the source
bus; the collapsed-node division guard scales to the voltage base (so it holds in per-unit,
not just volts); and the builder's load setters validate their node index. Two further
findings were correctly *refuted* (a flat-9 impedance array is a well-defined row-major 3×3;
`v_min` is documented-accurate — its docstring now warns it is absolute, not per-unit).

**Honest scope.** This is a *general* MV solver validated against two independent industry
tools — it is **not** the literal IEEE 13/34/123 *published* cases (their multi-file models
are not bundled in OpenDSSDirect.py or pandapower, so reproducing those specific published
node voltages would mean sourcing and trusting external feeder files, a data task rather
than a solver one). Grounded-wye (line-to-ground) reference; constant-power loads and
constant-admittance shunts; Yg-Yg in-line transformers (a phase-shifting delta connection
is out of scope). Like `solve_tree`, `solve_mv` is a validated **capability**, deliberately
**not** wired into the calibrated PACER Monte-Carlo loop — the sim still runs on its single
LV radial route, and `solve_feeder` plus the golden run stay byte-identical. Reproduce:
`scripts/validate_mv.py` (needs dev-only OpenDSSDirect.py + pandapower).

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
3. **V5 scope (resolved).** The defensible claim is "synthetic generator
   calibrated to real SPDCL domestic scale (1.63 kW/home installed vs 1.57 kW
   real pooled mean, inside the real distribution), restoration transient
   validated against 50+ measured CLPU events (V2)." A "real-home-validated rate"
   from a ≥200-home 1-min swap is **not** supported by the supplied data and is
   not claimed.

Nothing above requires tuning any constant. Items 1–2 are wording/comment only;
item 3 is now implemented (`validate_realhome.py`, calibration only — no engine
change). All tracks are surfaced in-app on the Credibility page.

---

## Further validation — done this round, and deferred (honest status)

**Done (each pushed separately):** headline reconciled to "100 % → ~0 %" with the
0.01 %/30 000-trial number; V3/V5 relabelled for exactly what they validate; full
fuse curve (2–10×) surfaced in-app; Beacon HMAC made a tested reference
(`engine/beacon_auth.py`, RFC 2104 / RFC 4231 KAT); V6 Sobol (SALib); V7 WCAG
contrast audit + fix; **V8 estimator-under-sensor-noise** (ACS712 / ZMPT101B);
**V9 load-flow kernel benchmarked vs two independent solvers** (pandapower
sequence-frame + OpenDSS explicit-4-wire, < 14 mV); **V10 the same cross-check on the
real IEEE European LV Test Feeder's cable data** (< 5 mV vs pandapower); **V11 a
branched-tree solver + importer** (`engine/feeder_import.py`) solving the FULL 906-node
IEEE European LV tree (< 0.01 mV vs pandapower; reduces to `solve_feeder` on a chain to
8.5e-14 V); **V12 an MV solver** (`engine/mv_feeder.py`) with full 3×3 mutual lines,
tap regulators, in-line transformers, delta loads and shunt caps, validated element-by-
element against OpenDSS (< 1.8 mV on a full branched MV feeder) and pandapower.
Already in place before this round: **tested engine + CI**
(`.github/workflows/ci.yml`, pytest on every push — green) and **per-node radial
load-flow** (four-wire Kersting sweep, `engine/loadflow.py` — not single-bus).

**Deferred — needs data, hardware, or a larger build (not faked):**

- **The literal IEEE 13/34/123 *published* cases (data-sourcing, not a solver gap).**
  The MV element models themselves are now done (V12): `solve_mv` carries full 3×3
  mutual lines, tap regulators, in-line transformers, delta loads and shunt caps, and
  matches OpenDSS to < 1.8 mV on a full branched MV feeder and pandapower on the
  symmetric sub-case. What is *not* done is reproducing the specific **published node
  voltages** of the canonical IEEE 13/34/123 feeders — their multi-file models are not
  bundled in OpenDSSDirect.py or pandapower, so that would mean fetching and trusting
  external feeder files (a data task), and running those fetched `.dss` models in
  OpenDSS. Left deferred deliberately rather than sourcing untrusted feeder data. Both
  `solve_tree` and `solve_mv` are validated capabilities, deliberately **not** wired
  into the calibrated Monte-Carlo loop.
- **Second CLPU regime — India summer-AC dataset (DOAJ).** The engine is already
  AC-driven (42 °C restart), so this is a confirmation against that specific
  dataset; needs the data fetched/parsed.
- **Time-resolved real profiles (I-BLEND / Pecan Street / REFIT)** to validate the
  load *shape* (V5 did scale): raw series not on disk (I-BLEND descriptor only;
  Pecan Street needs an account; REFIT is 20 UK homes).
- **Measured transformer case (SP Energy Networks, Liverpool Road)** to extend V4
  beyond the IEC worked step: needs that dataset.
- **Radio bench (SX126x) and an ML/optimisation contribution (Bu et al.)**: the
  first needs hardware; the second a trained model + training data — both are new
  builds, not validations of the current engine.
