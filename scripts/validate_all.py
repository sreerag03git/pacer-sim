#!/usr/bin/env python
"""Run every validation script (scripts/validate_*.py) and summarise PASS/FAIL/SKIP.

Each validator is a standalone module that re-derives one physics claim against an
independent reference and exits 0 on success (see validation/REPORT.md). This runner
executes them as subprocesses so one crash cannot abort the rest, and classifies a
missing optional dependency (pandapower / opendssdirect / SALib) as SKIP, not FAIL --
so a run without the dev environment is still meaningful.

    python -m scripts.validate_all            # run all (human summary)
    python -m scripts.validate_all --list     # just list discovered validators
    python -m scripts.validate_all --json     # machine-readable result array on stdout
    python -m scripts.validate_all v9 v12 mv  # run a subset (name-fragment match)

Exit code is non-zero iff any validator genuinely FAILED.
"""
import json
import subprocess
import sys
from pathlib import Path

_DEV_DEPS = ("pandapower", "opendssdirect", "SALib", "salib")
_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
_TIMEOUT_S = 1800.0


def validators() -> list[str]:
    """Discovered validator module stems, excluding this runner."""
    return sorted(p.stem for p in _HERE.glob("validate_*.py") if p.stem != "validate_all")


def run_one(mod: str, timeout: float = _TIMEOUT_S) -> tuple[str, str]:
    """Run scripts.<mod> as a subprocess; return (status, detail)."""
    try:
        r = subprocess.run([sys.executable, "-m", f"scripts.{mod}"], cwd=_ROOT,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "FAIL", f"timed out after {timeout:.0f}s"
    if r.returncode == 0:
        return "PASS", (r.stdout.strip().splitlines() or [""])[-1][:80]
    err = (r.stderr or "") + (r.stdout or "")
    if "ModuleNotFoundError" in err and any(d in err for d in _DEV_DEPS):
        missing = next((d for d in _DEV_DEPS if d in err), "a dev dependency")
        return "SKIP", f"optional dep missing ({missing}); see requirements-dev.txt"
    return "FAIL", (err.strip().splitlines() or [""])[-1][:120]


def main(argv: list[str]) -> int:
    fragments = [a for a in argv if not a.startswith("-")]
    names = validators()
    if fragments:
        names = [n for n in names if any(f.lower() in n.lower() for f in fragments)]
    if "--list" in argv:
        print("\n".join(names))
        return 0
    if not names:
        print("no validators matched", file=sys.stderr)
        return 2

    json_mode = "--json" in argv
    results = []
    for n in names:
        if not json_mode:
            print(f"  running {n} ...", flush=True)
        status, detail = run_one(n)
        results.append((n, status, detail))
        if not json_mode:
            print(f"    {status}: {detail}")

    nfail = sum(s == "FAIL" for _, s, _ in results)
    if json_mode:
        print(json.dumps([{"validator": n, "status": s, "detail": d} for n, s, d in results]))
        return 1 if nfail else 0

    width = max(len(n) for n in names)
    print("\n=== validation summary ===")
    for n, status, detail in results:
        print(f"  {status:4}  {n:<{width}}  {detail}")
    npass = sum(s == "PASS" for _, s, _ in results)
    nskip = sum(s == "SKIP" for _, s, _ in results)
    print(f"\n{npass} passed, {nskip} skipped, {nfail} failed")
    return 1 if nfail else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
