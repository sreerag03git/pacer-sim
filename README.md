# PACER-Sim

A minute-by-minute **simulation** of one overloaded low-voltage (LV) distribution
transformer serving ~200 homes, and the deterministic **PACER** controller
(Phase-Aware Coordinated Energisation & Recovery) that staggers the post-outage
restart so the shared street fuse does not blow again. It compares three
controller modes on identical, seeded scenarios:

- **Baseline** — every device waits a fixed 3 minutes, then restarts in lockstep.
- **PACER only** — the seven-rule PACER Core runs locally inside each device, no network.
- **PACER + Beacon** — PACER Core plus an optional per-transformer Beacon broadcasting
  rate-limited, thermal- and phase-aware guidance.

**This is a simulation and a project showcase, not a hardware-validated product.**
Every number is what the modelled physics produces for a given scenario; see
[Honest limitations](#honest-limitations) for what that does and does not mean.

The physics engine (`engine/`) is **pure Python + numpy, with no Streamlit imports**,
runs from the command line, and is covered by a byte-identical golden-regression test.
A Streamlit app (`app.py`, `theme/`) wraps it in an interactive showcase — the
flat, bordered theme (IBM Plex Sans/Mono, a single muted-indigo accent, light/dark) with hand-built
theme-aware SVG technical drawings, an animated restart player, a scrubbable 3D
transformer hot-spot, a fuse time-current curve, and a 2-D sensitivity heatmap.

---

## Install & run

```bash
pip install -r requirements.txt
streamlit run app.py
```

The app opens instantly on a **precomputed** default headline (no wait on first load)
and recomputes live when you change the scenario.

Engine-only headline from the command line (no UI):

```bash
python -m engine.cli            # seed 7, 200 runs
python -m engine.cli --runs 50  # fewer runs, quicker
python -m engine.cli --heatwave heatwave --outage 180 --nameplate 160
```

The CLI runs the bare-`Config` **resistive** model — the reproducible golden baseline.
The **app** default enables the richer four-wire + inrush + gG physics, so its headline
differs from the CLI's. See [Two model configurations](#two-model-configurations).

### Tests

```bash
python -m pytest tests
```

Asserts that (1) `engine/` imports no Streamlit, (2) seed 7 reproduces the committed
golden fixture `tests/golden_seed7.json` byte-for-byte, and (3) re-runs are
byte-identical. To re-baseline after an *intended* engine change:
`python -m tests._make_golden`.

---

## Headline result — the app's default scenario

Default: 200 homes, 160 kVA transformer, per-phase fuse at rated current ("tight
fuse"), 120-min outage, 42 °C peak-summer evening, with **four-wire load flow +
motor inrush + IEC 60269 gG fuse** enabled (the app default). 120 Monte Carlo runs,
seed 7:

| Mode | Blow-outs | Rate | Peak × rating | Homes dark |
|------|-----------|------|---------------|------------|
| Baseline | 120 / 120 | 100.0% | 2.05 | 179 |
| PACER only | 0 / 120 | 0.0% | 1.21 | 0 |
| PACER + Beacon | 0 / 120 | 0.0% | 1.20 | 0 |

**Read this honestly:**

- **0% is for this scenario, not everywhere.** The in-app sensitivity heatmap (ambient
  × fuse tightness) and the 1-D sweeps show the hot-night + very-tight-fuse corner
  where even a staggered restart cannot save the fuse. PACER holds across most of the
  operating envelope — not all of it.
- **The Beacon shows no blow-out benefit over PACER alone** (statistically indistinguishable
  from PACER — see the 200-run two-seed check below). Its value is per-phase thermal telemetry
  and phase-rebalancing, **not** fuse-saving. We do not claim otherwise.
- These are **emergent** numbers. The gG curve melts fast at baseline's ~2× but
  tolerates PACER's staggered ~1.2×, and the inrush impulse only deepens baseline's
  margin — so the lockstep-vs-staggered gap widens under the richer physics. No constant
  was tuned to produce this.

### Deeper check — 200 runs across two seeds (400 trials/mode)

Extending the headline to 200 Monte Carlo trials at each of two independent master seeds:

| Mode | seed 7 | seed 11 | mean peak × | homes dark |
|------|--------|---------|-------------|------------|
| Baseline | 200 / 200 (100%) | 200 / 200 (100%) | 2.05 | 179–180 |
| PACER only | 0 / 200 (0.0%, 95% CI 0–1.8%) | 0 / 200 (0.0%, CI 0–1.8%) | 1.21 | 0 |
| PACER + Beacon | 1 / 200 (0.5%, CI 0–2.8%) | 0 / 200 (0.0%) | 1.19–1.20 | 0 |

PACER records **0 blow-outs in 400 trials** across both seeds (~0.9% pooled 95% upper bound), so
the 0% headline is not a lucky 120-run draw. The single PACER+Beacon event (1 in 400, at seed 7)
is a tail event inside the overlapping interval — statistically indistinguishable from PACER on
blow-out count, with the Beacon's edge in the *lower mean peak*, not the count. That emergent
≈1-in-200 Beacon rate lands on the deck's independent sanity-check figure (**≤1-in-200**) —
matched, not tuned. Reproduce:

```bash
python - <<'PY'
from dataclasses import replace
from engine.precompute import DEFAULT_DEMO
from engine.montecarlo import run_monte_carlo
for seed in (7, 11):
    mc = run_monte_carlo(replace(DEFAULT_DEMO, mc_runs=200, seed=seed))
    for m in mc.modes:
        s = mc.stats[m]
        print(seed, m.value, f"{s.blowout_runs}/{s.n_runs}",
              f"CI {100*s.blowout_ci.low:.1f}-{100*s.blowout_ci.high:.1f}%",
              f"peak {s.mean_peak_pu:.2f}x")
PY
```

---

## Integrity note

The published PACER deck figures are **200 / 25 / 1** at seed 7 (baseline blows
~200/200 runs, PACER-only ~25, PACER+Beacon ≤1). These were used **only as a sanity
check, never as a fit target.** No constant was reverse-engineered, clamped or
special-cased to land on them; every physical quantity is a named, commented constant
from a standard or a typical appliance rating.

What the engine actually produces, and where it diverges from the deck:

- **Baseline matches** — a genuine, reproducible 100% lockstep collapse at ~2× rating.
- **PACER is at least as good as the deck, honestly reported.** In the richer app model
  it reaches 0% at the default (better than the deck's ~25); in the simpler resistive
  model it is around 8%. We report whatever the model gives rather than inflate or
  deflate it.
- **PACER + Beacon does not reproduce the "≤1" as a fuse-saver.** In this engine the
  Beacon adds no statistically significant blow-out reduction over PACER-Core, at the
  default or across a temperature sweep. An earlier build *did* show a Beacon benefit
  under heat, but it rested on a heat-dose over-counting bug (the cooling floor grew by
  wall-clock since the first 32 °C crossing instead of by cumulative minutes above
  32 °C); fixing it removed the apparent advantage. We report the wash — auditing and
  reporting honestly is the whole point.

### Two model configurations

The engine carries both a simpler and a richer electrical/fuse model, chosen by flags:

- **Resistive golden baseline** — bare `Config()`, and the CLI default: per-home
  resistive series impedance, a constant-parameter fuse, no inrush. This is the
  byte-identical regression baseline and the deck-comparison model.
- **Four-wire default** — the app's default scenario: a full unbalanced four-wire load
  flow, the IEC gG fuse calibration, and motor inrush, all **on**. This is what the app
  shows; the bare-`Config` baseline deliberately stays resistive so the golden
  regression is never disturbed by the app's defaults.

---

## What is modelled

- **Electrical (four-wire, app default):** an iterated backward-forward (Kersting)
  load-flow sweep on a radial LV feeder — complex **Z = R + jX**, a shared neutral
  carrying −(I_A + I_B + I_C) with a neutral-point voltage shift, and voltage-dependent
  loads P = P₀(V/V₀)^np. Reports source **neutral current** and NEMA **voltage-unbalance
  factor (VUF)**. The simpler resistive model stays available (`use_reactance=False`).
  (`engine/loadflow.py`, `engine/grid.py`)
- **Fuse:** a first-order I²t element-heating model, calibrated by default (least
  squares) to a **representative generic IEC 60269-1 gG** pre-arcing envelope — *not* a
  specific manufacturer datasheet. Fixed-speed motors add locked-rotor **inrush** (k≈7×)
  as an I²t impulse. (`engine/fuse.py`)
- **Transformer thermal:** IEC 60076-7 top-oil + hot-spot equations at 1-min steps, with
  insulation ageing `V = 2^((θ_hs − 98)/6)`. A second IEEE C57.91 implementation sits
  behind the same interface and is exercised by the tests. (`engine/thermal.py`)
- **Rooms & appliances:** a two-node (air + mass) room model on a diurnal ambient, so
  Rule 7's heat dose is real; and five appliance classes (inverter/fixed AC, inverter &
  e-rickshaw chargers, water pump) with ratings, soft-start, back-off and floors.
  (`engine/thermal.py`, `engine/appliances.py`, `engine/devices.py`)
- **Monte Carlo + statistics:** N randomised trials per mode, Clopper–Pearson intervals
  on the blow-out proportion, and a pooled two-proportion z-test between modes.
  (`engine/montecarlo.py`, `engine/stats.py`)

### The seven PACER rules (`engine/pacer_core.py`)

1. **Outage timer** — ignore supply blips < 60 s; only outages ≥ 60 s count.
2. **Random wait** — window = `min(2 + 8·outage_hours, 25)` min; each device draws a uniform start inside it.
3. **Soft start** — duty cap ramps from the per-appliance value (inverter AC 55%, chargers 30%, fixed-speed AC 55%) to 100% over 30 min.
4. **Stress sensing** — `(learned_normal_V − present_V) / self-measured impedance`; relative to a learned per-time-of-day normal, never absolute voltage, with a self-impedance estimator (median of dV/dI over the device's own load steps).
5. **Back-off** — AC ×0.75 floor 0.35; charger ×0.5 floor 0; then latch and hold 6–12 min.
6. **Stepped return** — small random additive upward steps, so there is no rebound peak.
7. **Heat-dose floor (always wins)** — above 32 °C, start 55% and add 10 points / 5 min (20 for registered-vulnerable homes) up to 100%, keeping the randomised start.

Safety rails under everything: minimum off-time 3 min; ≤ 6 starts/hour; no command can
switch a load *on*; any fault falls back to pass-through.

---

## Validation

Each physics claim is checked by a standalone script in `scripts/` against an
*independent* reference, with the result committed under `validation/` and surfaced in
the app's **Credibility** page. The full write-up — method, exact deviations and honest
caveats — is [`validation/REPORT.md`](validation/REPORT.md).

| #  | Script | Claim checked | Independent reference |
|----|--------|---------------|-----------------------|
| V1 | `validate_statistics.py` | blow-out-rate confidence intervals are exact | Clopper–Pearson / binomial |
| V2 | `validate_surge.py` | restart-surge overshoot & decay | measured CLPU survey |
| V3 | `validate_fuse.py` | gG pre-arcing curve | IEC 60269-1 gG gates |
| V4 | `validate_thermal.py` | hot-spot step response | IEC 60076-7 worked example |
| V5 | `validate_realhome.py` | per-home kW calibration | SPDCL published load data |
| V6 | `validate_sensitivity.py` | which inputs move the result | Sobol indices (SALib) |
| V7 | `validate_accessibility.py` | theme colour contrast | WCAG 2.1 AA |
| V8 | `validate_estimator.py` | Rule 4 self-impedance estimator | sensor-noise recovery |
| V9 | `validate_loadflow.py` | four-wire LV solver | pandapower **and** OpenDSS |
| V10 | `validate_ieee_feeder.py` | LV solver on a standard feeder | IEEE European LV Test Feeder |
| V11 | `validate_branched.py` | radial-tree importer + solver | OpenDSS + full IEEE feeder |
| V12 | `validate_mv.py` | MV solver (regulators, transformers, caps) | OpenDSS + pandapower |

The solver checks (V9–V12) need the dev-only `opendssdirect` / `pandapower`, which are
**not** in `requirements.txt`: pandapower pins NumPy < 2.5 and would disturb the golden
baseline, so install them in a separate environment (see `requirements-dev.txt`). The
LV/MV solvers they exercise are additive validation capabilities — they are *not* wired
into the calibrated Monte-Carlo loop, so none of this moves the headline numbers.

```bash
python -m scripts.validate_mv       # writes validation/v12_mv.json
```

## Honest limitations

- It is a **simulation**, not hardware-validated: no field data, and no bench test of a
  real fuse, Module or Beacon.
- The fuse is a **representative** IEC gG envelope (four gate points), not a named
  manufacturer datasheet.
- Four-wire simplifications: the neutral conductor is sized equal to the phase; the
  largest surge loads (inverter AC, chargers) are modelled constant-power (np = 0); the
  feeder resistance is calibration-derived, not a cable-datasheet R/km.
- Results are **scenario-dependent**: a single headline rate (e.g. 0%) is for one
  configuration — use the heatmap and sweeps for the envelope.
- The Beacon's demonstrated benefit here is **telemetry and phase-rebalancing, not
  blow-out reduction**.

---

## Deploy (Streamlit Community Cloud)

Self-contained — no secrets, databases or external services — so it deploys straight
from this repository: sign in at [share.streamlit.io](https://share.streamlit.io) with
the GitHub account that owns the repo, **Create app → from GitHub**, pick this repo,
branch `main`, main file `app.py`, and deploy. The default headline is precomputed and
loads instantly; a live re-run of a changed scenario is CPU-bound and takes longer on a
free single-vCPU host (lower "Trials per mode" in the sidebar for a quicker pass).

---

## Project structure

```
engine/            pure, UI-free, tested physics + controller
  config.py        immutable scenario configuration (+ model flags)
  appliances.py    appliance profiles
  devices.py       device population builder (struct-of-arrays)
  grid.py          LV feeder model: resistive baseline + four-wire route
  loadflow.py      four-wire unbalanced backward-forward (Kersting) solver
  feeder_import.py radial-tree LV importer + solver (pandapower/CSV) — validation only
  mv_feeder.py     unbalanced 3-phase MV load flow (regulators, transformers, caps) — validation only
  thermal.py       IEC 60076-7 (+ IEEE C57.91) transformer + room models
  fuse.py          first-order I²t fuse, gG calibration, motor inrush
  pacer_core.py    the seven-rule controller
  beacon.py        per-transformer Beacon (mode C)
  simulation.py    one deterministic minute-by-minute trial
  montecarlo.py    N trials + statistics + sensitivity sweep
  stats.py         Clopper–Pearson + two-proportion test
  precompute.py    committed instant-open headline
  cli.py           command-line headline comparison
app.py             Streamlit UI (UI only; drives and reads the engine)
scripts/           standalone validation scripts (validate_*.py) — see Validation below
validation/        committed validation results (v*.json/.html) + REPORT.md
theme/             theme + visuals
  palette.py       the flat, bordered palette: indigo accent (light + dark)
  css.py           injected CSS: tokens + Streamlit restyle
  plotly_template.py  Plotly templates bound to the active theme
  diagrams.py      hand-built, theme-aware SVG flow diagrams
  technical.py     IEC single-line + phasor drawings
  restart_anim.py  animated restart player (SVG + JS, real per-minute data)
  viz3d.py         3D transformer hot-spot
.streamlit/        config.toml (first-paint theme)
tests/             golden-regression + determinism tests
```

The UI (`app.py`, `theme/`) is UI only: all physics and statistics live in the
Streamlit-free `engine` package, which the app drives and reads.
