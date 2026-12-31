# scripts/

Standalone developer scripts. None is imported by the engine or the app — they are run
directly, and the validators write their results under `../validation/` (surfaced on the
app's **Credibility** page). See [`../validation/REPORT.md`](../validation/REPORT.md) for
the full method, numbers and honest caveats, and the README's *Validation* section for the
summary table.

Run any from the repo root, e.g.:

```bash
python -m scripts.validate_mv            # one validator
python -m scripts.validate_all           # all, with a PASS/FAIL/SKIP summary
python -m scripts.validate_all --json    # machine-readable result array
```

## Validators (`validate_*.py`)

| Script | Claim checked | Independent reference | Writes |
|--------|---------------|-----------------------|--------|
| `validate_statistics.py`    | blow-out-rate confidence intervals | Clopper–Pearson / binomial          | `v1_*.json/.html` |
| `validate_surge.py`         | restart-surge overshoot & decay    | measured CLPU survey                | `v2_*.json/.html` |
| `validate_fuse.py`          | gG pre-arcing curve                | IEC 60269-1 gG gates                | `v3_*.json/.html` |
| `validate_thermal.py`       | hot-spot step response             | IEC 60076-7 worked example          | `v4_*.json/.html` |
| `validate_realhome.py`      | per-home kW calibration            | SPDCL published load data           | `v5_*.json/.html` |
| `validate_sensitivity.py`   | which inputs move the result       | Sobol indices (SALib †)             | `v6_sensitivity.json` |
| `validate_accessibility.py` | theme colour contrast              | WCAG 2.1 AA                         | `v7_accessibility.json` |
| `validate_estimator.py`     | Rule 4 self-impedance estimator    | datasheet sensor-noise recovery     | `v8_estimator.json` |
| `validate_loadflow.py`      | four-wire LV solver                | pandapower † **and** OpenDSS †      | `v9_loadflow.json` |
| `validate_ieee_feeder.py`   | LV solver on a standard feeder     | IEEE European LV Test Feeder †      | `v10_ieee.json` |
| `validate_branched.py`      | radial-tree importer + solver      | OpenDSS † + full IEEE feeder        | `v11_branched.json` |
| `validate_mv.py`            | MV solver (regulators/xfmrs/caps)  | OpenDSS † + pandapower †            | `v12_mv.json` |
| `validate_all.py`           | run every validator above          | —                                   | (summary; `--json`) |

† Needs a **dev-only** dependency (`pandapower`, `opendssdirect`, `networkx` or `SALib`) that
is deliberately kept out of `requirements.txt` — pandapower pins NumPy < 2.5, which would
disturb the golden-locked baseline. Install them in a separate environment via
[`../requirements-dev.txt`](../requirements-dev.txt). `validate_all.py` reports a missing
optional dependency as **SKIP**, not FAIL.

## Asset generators

| Script | Purpose |
|--------|---------|
| `make_favicon.py`  | regenerate the app favicon asset |
| `make_waveform.py` | regenerate a waveform illustration asset |
