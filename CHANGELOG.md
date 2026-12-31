# Changelog

## Solver validation (V9-V12) + repo quality pass

Extends the validation program to the load-flow kernels and hardens the repo, with
**no change to the engine's Monte-Carlo core** -- the golden regression stays
byte-identical and no headline number moves.

- **Independent solver validation.** The four-wire LV kernel is checked against both
  pandapower and OpenDSS (< 14 mV), on the IEEE European LV Test Feeder (< 5 mV), via a
  branched radial-tree importer on the full feeder (< 0.01 mV), and a new unbalanced
  three-phase **MV solver** (regulators, in-line transformers, mutual-coupled lines,
  shunt caps) against OpenDSS and pandapower (< 1.8 mV). Results committed under
  `validation/` with the method and caveats in `validation/REPORT.md`.
- **MV ZIP loads (additive).** `solve_mv` gained optional voltage-dependent wye-load
  exponents (`np_exp`/`nq_exp`: constant power / current / impedance), matching
  `solve_tree`. The default is byte-identical to the constant-power solver. These LV/MV
  solvers are validation capabilities and are **not** wired into the calibrated
  Monte-Carlo loop.
- **Quality pass.** Added a ruff config (`pyproject.toml`) and a parallel CI lint job,
  fixed the real lint findings it surfaced (dead code, unused imports, stray f-strings,
  ambiguous names) without touching behaviour, added engine unit tests (Clopper-Pearson
  CIs, Monte-Carlo self-consistency, Config immutability, device population, MV
  elements), and split the dev-only validation/lint dependencies into
  `requirements-dev.txt` (kept out of `requirements.txt` so pandapower never pins down
  NumPy below the golden-locked version).

## Inrush + IEC gG fuse on by default

The demo default now runs the full fuse physics -- motor locked-rotor inrush and the
IEC 60269 gG fuse calibration are ON (`sc_inrush` / `sc_fusegg` default True), and the
committed instant-open headline is recomputed with them. New headline (120 runs):
Baseline **100%** -> PACER **0.0%** -> Beacon **0.0%** (peak 2.05x -> 1.21x -> 1.20x;
homes dark 179 -> 0 -> 0). PACER now eliminates restart blow-outs outright: the gG curve
melts fast at baseline's ~2x but tolerates PACER's staggered ~1.2x, and the inrush I2t
impulse only deepens baseline's margin. The Beacon adds no marginal blow-out reduction
over PACER-Core here (both 0%) -- consistent with the earlier sweep; its value is
per-phase thermal telemetry, not fuse-saving.

Emergent numbers, not tuned. The bare `Config()` engine default stays resistive / no-
inrush / constant-fuse, so the byte-identical golden regression is unchanged -- the flip
is in the app scenario defaults + the committed precompute only.

## Demo defaults — four-wire on, instant open, judge mode

- **Four-wire load flow is the app default** (`sc_reactance=True`): neutral current
  and NEMA VUF are what a grid judge sees immediately. Under the richer physics the
  headline is Baseline 100% -> PACER **3.3%** -> Beacon **2.5%** (120 runs) -- PACER
  does slightly *better* than in the resistive model (8%). The resistive model stays
  one toggle away and remains the golden-locked regression baseline.
- **Beacon verdict settled.** A four-wire temperature sweep (120 runs/point, 38-46 C)
  finds the Beacon's extra blow-out reduction **never** statistically significant
  (p stays >0.5 even at 45-46 C where rates hit ~30%). So on blow-outs the Beacon is
  telemetry only -- per-phase thermal + phase-rebalancing -- not a fuse-saving tool,
  and the app and deck say exactly that.
- **Instant cold open.** The default four-wire headline is precomputed and committed
  (`engine/precompute.py` + `precomputed_default.pkl`), loaded on open with no
  compute; the loading splash only appears when a scenario is changed. The precompute
  matches the *scenario* regardless of run count.
- **Low interactive n + High-precision button.** Re-runs default to 40 runs (snappy);
  a "High precision (200 runs)" button gives tight CIs on demand.
- **Judge-mode Walkthrough.** A 5-step guided narrative (problem -> blow-out -> PACER
  staggers -> result -> honest Beacon verdict), second in the nav.

## Phase 7 — credibility & export

A new "Credibility" section (app-only):
- **Reproduce a deck figure** — pick a deck slide-9 cell; the app runs that exact
  scenario (fuse tightness + ambient) in the engine and shows the engine's number
  beside the deck's, with the delta. Reinforces that the deck figures are a sanity
  check, never a fit target.
- **Assumptions register** — every assumed value in a table, separated from the
  computed results, plus a tornado chart of the impact estimate's sensitivity to
  each economic assumption.
- **Hardware / BoM / firmware appendix** — real parts (STM32/ESP32, 30 A AC-3
  relay, ZMPT101B, SX126x LoRa on the 865-867 MHz India ISM band), the
  HMAC + rolling-counter signing/replay scheme, and a documented hardware-in-the-
  loop interface so a real MCU can drive the sim as its "grid".
- **Judge results card export** — a one-page, self-contained HTML download of the
  current run (headline, config, Beacon verdict, provenance).

## Phase 6 — technical + 3D visuals (in progress)

New theme modules, wired into the simulator (all computed from the run, theme-aware):
- **3D transformer thermal** (`theme/viz3d.py`) — an oil tank + core + three phase
  windings, each coloured by its live hot-spot temperature (per-phase when that
  model is on), with a minute slider to scrub the restoration; the worst phase is
  named. In the Environment view.
- **IEC single-line diagram** (`theme/technical.py`) — grid -> Dyn transformer -> LV
  busbar -> three fused phase feeders -> loads, labelled with live per-phase peak
  load and fuse status. In the Structure view.
- **Phasor diagram** (`theme/technical.py`) — the three current phasors scaled by
  per-phase load with the neutral phasor (their vector sum) drawn dashed; it grows
  as the phases diverge. Beside the single-line.

Already shipped earlier: the fuse time-current curve (Phase 2) and the 3D
mode-comparison + restart surface (Overview). Deferred: the fully animated restart
playback, the 3D feeder network (needs per-home voltage snapshots stored), and the
2-D ambient x fuse sensitivity heatmap.

## Phase 5 — Beacon evidence view

A dedicated "Does the Beacon earn its cost?" simulator view (app-only; no engine
change). It runs the PACER-Core vs PACER+Beacon two-proportion test on the current
scenario and shows the marginal blow-out reduction with a 95% CI and p-value, then
**auto-generates a one-sentence verdict from the numbers** ("significant (p=..)" or
"no significant extra benefit; the CI includes zero"). A temperature sweep traces
where (if anywhere) the Beacon becomes significant, starring any significant point.
Finally it states the honest positioning: PACER-Core is the zero-infrastructure
hero; the Beacon is justified only where the test says so, and otherwise is
per-phase thermal telemetry + fuse-heat alerting + phase-rebalancing -- quantified
by the per-phase hot-spot spread it removes (Phase 3) when that model is enabled.

## Phase 4 — scenario coverage + robustness (in progress)

All opt-in / default to today's behaviour, so the golden fixture is byte-identical.

- **Coverage sweep** — `Config.module_adoption` (default 1.0): the fraction of homes
  with a PACER Module; the rest run pass-through. Guarded so full adoption draws no
  extra RNG. Added to `SWEEP_VARIABLES` ("Module adoption"), so the sweep tool traces
  blow-out rate vs adoption 0..100%. Test: PACER degrades monotonically toward the
  uncontrolled baseline as adoption falls (0% -> all blow).
- **Fault sweep** — `fault_probability` added to `SWEEP_VARIABLES`, so the sweep tool
  traces blow-out rate vs fault probability (exercising the pass-through rail).
- **Spoofed Beacon** — `Config.beacon_spoofed`: the Beacon broadcasts deliberately
  too-high caps. Because a cap can only *reduce* a device's own duty, the spoof
  collapses to PACER-only and cannot worsen the restart. Test: spoofed `blew` /
  `peak_pu` match PACER-only per trial -- the "signalling can only reduce load" claim.
- **Correlated estimator noise** — `Config.estimator_noise_ohm` (default 0): a
  shared-coupling term that confounds Rule 4's dV/dI when the whole population steps
  together, pre-empting the "your estimator is too clean" critique. Test: the sensed
  stress signal shifts off its clean value, deterministically.

Deferred (next): the multi-day learner (trains the evening voltage bins across days)
-- it restructures the single-day timeline, so it is its own reviewed step.

## Phase 3 — per-phase thermal + safety thresholds

**Three independent per-phase winding hot-spots over a shared top-oil**
(`engine/thermal.py` `PerPhaseIECThermal`, same IEC 60076-7 equations per phase).
Opt-in via `Config.per_phase_thermal` (default **False** = single-hot-spot model,
byte-identical golden). When on, the Beacon is fed real per-phase hot-spots instead
of the current-share proxy, and worst-phase ageing is reported. New outputs:
`hot_spot_phase_c` series and `peak_hot_spot_c`. A seed-7 run shows the Beacon
cutting per-phase hot-spot spread from ~36 C (lockstep baseline) to ~14 C — the
per-phase evidence the single-hot-spot model could not surface.

**IEC 60076-7 safety thresholds** (always on, observational): minutes with hot-spot
> 140 C (advisory) and > 160 C (bubbling / gas risk), as `minutes_hs_over_140` /
`minutes_hs_over_160`. Zero at the 42 C default (peak ~113 C); they fire in hotter
or more overloaded scenarios.

## Phase 2 — motor inrush + real fuse (in progress)

**Locked-rotor motor inrush** (`engine/simulation.py`, `engine/fuse.py`). Opt-in
via `Config.model_inrush` (default **False** = byte-identical golden). Fixed-speed
AC compressors and water pumps draw `I_start = k_LR * I_rated` (k=7) for 0.3 s
decaying to running current; `FuseBank.add_inrush` adds the excess I2t as an
impulse on the element. Modelled as the *aggregate* per phase — motors starting in
the same minute add in the same conductor, so the excess energy is quadratic in
simultaneity (`S*I_run*dI0 + (S/3)*dI0^2`). Result: lockstep baseline restart gets
a real inrush bump (peak fuse-heat 108.8 -> 109.5%), while PACER's stagger makes it
negligible (90.2% unchanged) — inrush is one more thing staggering defeats.
`high_fidelity_inrush` sub-steps the fuse at 1 s for 5 min post-restore (finer melt
timing; with a minute-resolution surrounding sim its effect is small). Inverter
AC/chargers soft-start, so they carry no inrush. Test: inrush lifts lockstep heat
more than staggered, deterministic, hi-fi path runs.

**Fuse calibrated to the IEC 60269 gG envelope** (`engine/fuse.py`). Added a
representative generic gG pre-arcing envelope (`IEC_GG_GATES`, labelled the
standard shape — no manufacturer datasheet bundled; cite IEC 60269-1 cat. gG), a
least-squares fit of the element `(tau, melting_factor)` to it (`fit_gg_params`),
and `FuseBank.time_current_curve()` for overlaying the modelled curve on the
envelope. Opt-in via `Config.fuse_iec_gg` (default **False** keeps the original
constants byte-for-byte). The fit is within ~2x across the sustained-overload
region and tight (~0.8x) at the 2x operating point where restart blow-outs occur.

**Limitation (honest):** a first-order thermal surrogate is gentler than a real
gG curve, so the two agree near ~2x In and diverge at the extremes; the sub-
second high-current end is energy, which the inrush I2t impulse (next) handles,
not `tau`. Opt-in, not the default, so headline numbers are unmoved.

## Phase 1 — electrical physics (in progress)

**Load-flow solver core** (`engine/loadflow.py`, new): a four-wire unbalanced
radial feeder solver via backward-forward sweep (Kersting). Segments carry
complex `Z = R + jX`; the shared neutral carries `-(I_A + I_B + I_C)`, so
unbalanced single-phase loads shift the neutral point and every home's L-N
voltage. Loads are voltage dependent (`P = P0 (V/V0)^np`, `Q = Q0 (V/V0)^nq`).
Reports source **neutral current** and **NEMA MG 1 voltage-unbalance factor
(VUF%)**, with convergence diagnostics (tol 1e-4 pu, max 8 sweeps).

**Wired into the simulation** behind `Config.use_reactance` (default **False** =
today's resistive model, so headline numbers and the golden fixture are unchanged
byte-for-byte). When True, `FeederModel.home_voltages` runs the four-wire solver:
transformer source impedance from `%Z` with `X/R = 5`, LV cable `X/R = 0.4` (one
shared 4-wire route; per-segment Z scaled so end-to-end sag matches the calibrated
resistive feeder), per-device `np/nq` exponents aggregated per home
(`engine/devices.py`), and an off-load tap. New `TrialResult` outputs: `i_neutral_a`
/ `vuf_pct` time series and `peak_neutral_a` / `max_vuf_pct`. A representative seed-7
run gives peak neutral ~35% of rated phase current, VUF peaking ~9% at the surge
instant, home voltage sagging ~240 to ~215 V — physical, not a fitted point.

Tests: NEMA VUF hand-case; balanced population draws ~no neutral current and
`|I_n|` rises monotonically with imbalance; the sweep converges; and a full
`use_reactance=True` trial is deterministic, voltages stay physical, `|I_n|`/VUF
are nonzero, while the default (off) path keeps those outputs zero.

**Limitations (honest):** `use_reactance` is opt-in and not yet the default — the
published comparison still runs the resistive model, so this adds physics without
moving the headline numbers (flipping the default is a separate reviewed step with
its own golden). The fuse current still comes from the nominal-voltage estimate,
not re-derived from the load-flow phase currents; and there is no UI surface for
`|I_n|` / VUF yet (that lands with the Phase 6 visuals).
