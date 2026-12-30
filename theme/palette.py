"""The light and dark palettes for the app's flat, bordered design system.

Depth comes from a hairline border and a faint drop shadow, not from heavy fills.
The colour story is deliberately restrained: a near-neutral canvas, one muted
indigo accent for affordances and emphasis, and sober semantic tones (red / amber
/ teal) reserved for meaning -- the accent is chrome, never a data series. A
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
        "accent": "#4C5EC4",             # muted indigo -- affordances / fills / emphasis
        "accent_ink": "#3B47A6",         # darker indigo for small accent TEXT (AA on white)
        "cta_bg": "#17181C",             # primary CTA: solid ink
        "cta_fg": "#FFFFFF",
        "danger": "#C0373E",             # fuse blow / overload (AA 4.5:1)
        "caution": "#A27328",            # warnings -- deep amber (AA-large / graphical 3:1)
        "ok": "#317568",                 # healthy / safe (deep teal; AA 4.5:1)
        "accent_soft": "rgba(76, 94, 196, 0.10)",
        "danger_soft": "rgba(192, 55, 62, 0.10)",
        "grid": "rgba(23, 24, 28, 0.06)",
        "outage_band": "rgba(116, 123, 136, 0.08)",
        "shadow_dark": "#E3E7ED",
        "shadow_light": "#FFFFFF",
        "shadow": "0 1px 2px rgba(23,27,35,0.04), 0 2px 6px rgba(23,27,35,0.05)",
        "shadow_hover": "0 2px 5px rgba(23,27,35,0.07), 0 8px 20px rgba(23,27,35,0.08)",
        "shadow_sm": "0 1px 2px rgba(23,27,35,0.05)",
        "shadow_inset": "none",
        "shadow_inset_sm": "none",
        "gradient": "linear-gradient(135deg, #4C5EC4 0%, #3B47A6 100%)",
        "gradient_soft": "linear-gradient(135deg, rgba(76,94,196,0.10), rgba(59,71,166,0.08))",
        # restrained categorical sequence; first three are the three phases
        "cat1": "#4C5EC4",  # indigo
        "cat2": "#317568",  # teal (matches ok)
        "cat3": "#A27328",  # amber (matches caution)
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
        "accent": "#7886E6",
        "accent_ink": "#9AA6F0",
        "cta_bg": "#7886E6",
        "cta_fg": "#15161B",
        "danger": "#E07179",
        "caution": "#E0A54A",
        "ok": "#4FB39E",
        "accent_soft": "rgba(120, 134, 230, 0.16)",
        "danger_soft": "rgba(224, 113, 121, 0.14)",
        "grid": "rgba(230, 232, 238, 0.08)",
        "outage_band": "rgba(137, 144, 160, 0.10)",
        "shadow_dark": "#15171E",
        "shadow_light": "#2F3440",
        "shadow": "0 1px 2px rgba(0,0,0,0.30), 0 2px 8px rgba(0,0,0,0.30)",
        "shadow_hover": "0 2px 6px rgba(0,0,0,0.40), 0 10px 24px rgba(0,0,0,0.40)",
        "shadow_sm": "0 1px 2px rgba(0,0,0,0.35)",
        "shadow_inset": "none",
        "shadow_inset_sm": "none",
        "gradient": "linear-gradient(135deg, #7886E6 0%, #5E6BCB 100%)",
        "gradient_soft": "linear-gradient(135deg, rgba(120,134,230,0.18), rgba(94,107,203,0.12))",
        "cat1": "#7886E6",
        "cat2": "#4FB39E",
        "cat3": "#E0A54A",
        "cat4": "#8893AE",
        "cat5": "#CC8683",
    },
}


def palette(theme: str) -> dict[str, str]:
    """Return the colour dict for ``theme`` (falls back to light)."""
    return PALETTES.get(theme, PALETTES["light"])
