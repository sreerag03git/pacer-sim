"""V7 -- WCAG 2.1 contrast audit of the app palette (both themes).

The palette comments claim AA ratios; this verifies them computationally instead
of trusting the comments. Computes the WCAG 2.1 contrast ratio for every key
text / UI / data-colour pair against the relevant threshold:
  - normal text:            AA 4.5:1  (1.4.3)
  - large text / UI / graphical objects / data series: AA 3:1 (1.4.3 / 1.4.11)

Writes validation/v7_accessibility.json. Keyboard operability is provided by
Streamlit's native accessible widgets (radios, selects, buttons), outside this
colour audit.

    python scripts/validate_accessibility.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from theme.palette import PALETTES

OUT = Path(__file__).resolve().parents[1] / "validation"


def _lin(c: float) -> float:
    c /= 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_c: str) -> float:
    h = hex_c.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(fg: str, bg: str) -> float:
    l1, l2 = _luminance(fg), _luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


# (foreground key, background key, threshold, what it is)
PAIRS = [
    ("text", "bg", 4.5, "body text on page"),
    ("text", "surface", 4.5, "body text on card"),
    ("muted", "surface", 4.5, "secondary text on card"),
    ("muted", "bg", 4.5, "secondary text on page"),
    ("accent_ink", "surface", 4.5, "accent text on card"),
    ("danger", "surface", 4.5, "danger text on card"),
    ("ok", "surface", 4.5, "ok text on card"),
    ("cta_fg", "cta_bg", 4.5, "primary button label"),
    ("caution", "surface", 3.0, "caution (large/graphical) on card"),
    ("accent", "bg", 3.0, "accent affordance/fill vs page"),
    ("cat1", "surface", 3.0, "R-phase series on card"),
    ("cat2", "surface", 3.0, "Y-phase series on card"),
    ("cat3", "surface", 3.0, "B-phase series on card"),
]


def main() -> None:
    results = {}
    worst = 99.0
    n_fail = 0
    for theme, pal in PALETTES.items():
        rows = []
        for fg, bg, thr, what in PAIRS:
            ratio = contrast(pal[fg], pal[bg])
            ok = ratio >= thr
            n_fail += (not ok)
            worst = min(worst, ratio / thr)  # headroom; <1 means fail
            rows.append({"pair": f"{fg} on {bg}", "what": what, "ratio": round(ratio, 2),
                         "threshold": thr, "pass": bool(ok)})
        results[theme] = rows

    report = {"standard": "WCAG 2.1 AA (1.4.3 text, 1.4.11 non-text)",
              "pairs_checked": len(PAIRS) * len(PALETTES), "failures": n_fail,
              "all_pass": n_fail == 0, "themes": results}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "v7_accessibility.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    for theme, rows in results.items():
        print(f"\n=== {theme} ===")
        for r in rows:
            flag = "PASS" if r["pass"] else "**FAIL**"
            print(f"  {flag}  {r['ratio']:>5.2f}:1  (>= {r['threshold']}:1)  {r['pair']:<22} {r['what']}")
    print(f"\n{'ALL PASS' if n_fail == 0 else str(n_fail) + ' FAILURES'} "
          f"across {len(PAIRS) * len(PALETTES)} pairs -> {OUT / 'v7_accessibility.json'}")


if __name__ == "__main__":
    main()
