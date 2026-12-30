"""The light and dark palettes for the app's flat, bordered design system.

Depth comes from a hairline border and a faint drop shadow, not from heavy fills.
The colour story is deliberately restrained: a near-neutral canvas, one deep
green accent for affordances and emphasis, and the three-phase tones (red / amber
/ teal) carrying both the phases and meaning -- the accent is chrome, never a data
series. A
separate ``panel`` tone gives the SVG drawings a fill that stays legible against a
same-coloured canvas.

Both light and dark are first-class. Every key here is consumed by the injected
CSS (:root variables), the Plotly template or the SVG diagrams, so the whole app
switches in one toggle.
"""

from __future__ import annotations

THEMES = ("light", "dark")

PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#F7F7F8",                 # near-neutral page
        "surface": "#FFFFFF",            # cards
        "surface_2": "#F3F3F4",          # muted fill: hover / table header / inputs
        "panel": "#FFFFFF",              # fill for SVG drawings
        "panel_border": "#E6E6EA",       # visible stroke for drawings
        "border": "#E6E6EA",             # hairline border on cards and inputs
        "text": "#17181C",               # near-black ink
        "muted": "#65666E",              # secondary grey (AA 4.5:1)
        "accent": "#3B6D11",             # deep green -- affordances / fills / emphasis
        "accent_ink": "#356411",         # darker green for small accent TEXT (AA on white)
        "cta_bg": "#17181C",             # primary CTA: solid ink
        "cta_fg": "#FFFFFF",
        "danger": "#C0373E",             # fuse blow / overload (AA 4.5:1)
        "caution": "#A27328",            # warnings -- deep amber (AA-large / graphical 3:1)
        "ok": "#317568",                 # healthy / safe (deep teal; AA 4.5:1)
        "accent_soft": "rgba(59, 109, 17, 0.10)",
        "danger_soft": "rgba(192, 55, 62, 0.10)",
        "grid": "rgba(23, 24, 28, 0.06)",
        "outage_band": "rgba(116, 123, 136, 0.08)",
        "shadow": "0 1px 2px rgba(23,27,35,0.04), 0 2px 6px rgba(23,27,35,0.05)",
        "shadow_hover": "0 2px 5px rgba(23,27,35,0.07), 0 8px 20px rgba(23,27,35,0.08)",
        "shadow_sm": "0 1px 2px rgba(23,27,35,0.05)",
        "shadow_inset": "none",
        "shadow_inset_sm": "none",
        # restrained categorical sequence; first three are the three phases.
        # Amber/teal darkened from #EF9F27/#5DCAA5 to clear WCAG 1.4.11 3:1 on
        # white as data-series colours (scripts/validate_accessibility.py).
        "cat1": "#E24B4A",  # R phase -- red
        "cat2": "#C27C10",  # Y phase -- amber (3.4:1 on white)
        "cat3": "#2C9A7D",  # B phase -- teal (3.5:1 on white)
        "cat4": "#6B7791",  # slate
        "cat5": "#B06A66",  # muted terracotta
    },
    "dark": {
        "bg": "#1B1E27",
        "surface": "#23262F",
        "surface_2": "#2A2E39",
        "panel": "#2A2E39",
        "panel_border": "#3A3F4E",
        "border": "#333845",
        "text": "#E6E8EE",
        "muted": "#8990A0",
        "accent": "#8BC34A",
        "accent_ink": "#A5D672",
        "cta_bg": "#8BC34A",
        "cta_fg": "#15161B",
        "danger": "#E07179",
        "caution": "#E0A54A",
        "ok": "#4FB39E",
        "accent_soft": "rgba(139, 195, 74, 0.16)",
        "danger_soft": "rgba(224, 113, 121, 0.14)",
        "grid": "rgba(230, 232, 238, 0.08)",
        "outage_band": "rgba(137, 144, 160, 0.10)",
        "shadow": "0 1px 2px rgba(0,0,0,0.30), 0 2px 8px rgba(0,0,0,0.30)",
        "shadow_hover": "0 2px 6px rgba(0,0,0,0.40), 0 10px 24px rgba(0,0,0,0.40)",
        "shadow_sm": "0 1px 2px rgba(0,0,0,0.35)",
        "shadow_inset": "none",
        "shadow_inset_sm": "none",
        "cat1": "#E8726F",  # R phase -- red
        "cat2": "#F0B457",  # Y phase -- amber
        "cat3": "#68D0AC",  # B phase -- teal
        "cat4": "#8893AE",
        "cat5": "#CC8683",
    },
}


def palette(theme: str) -> dict[str, str]:
    """Return the colour dict for ``theme`` (falls back to light)."""
    return PALETTES.get(theme, PALETTES["light"])
