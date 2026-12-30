"""Generate assets/favicon.png -- the PNG fallback for the trefoil favicon.

Matches the SVG trefoil (``_TREFOIL_INNER`` in app.py): a dark rounded tile,
three phase-coloured bars at 0/120/240 degrees, and a white hub. Modern browsers
use the inline SVG favicon; this raster is the fallback for browsers that do not
render SVG favicons. Re-run if the logo geometry or colours change::

    python scripts/make_favicon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

S = 32                       # supersample: the 40-unit logo grid x 32 = 1280 px
N = 40 * S
FINAL = 256                  # downscaled output; browsers scale to 16/32 px
TILE = (0x15, 0x16, 0x1B, 255)
BARS = [(0.0, "#4C5EC4"), (120.0, "#317568"), (240.0, "#A27328")]


def _rgba(c: str) -> tuple[int, int, int, int]:
    return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16), 255)


def main() -> None:
    canvas = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    # dark rounded tile + the SVG's faint light hairline, rgba(255,255,255,0.12)
    ImageDraw.Draw(canvas).rounded_rectangle(
        [0, 0, N - 1, N - 1], radius=11 * S, fill=TILE,
        outline=(255, 255, 255, 31), width=max(1, round(0.8 * S)))
    # three phase bars, each a rounded rect rotated clockwise about the centre
    # (SVG rotate() is clockwise; PIL rotate() is counter-clockwise -> negate)
    for angle, col in BARS:
        bar = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        ImageDraw.Draw(bar).rounded_rectangle(
            [17.6 * S, 6 * S, (17.6 + 4.8) * S, (6 + 13) * S], radius=2.4 * S, fill=_rgba(col))
        canvas = Image.alpha_composite(
            canvas, bar.rotate(-angle, resample=Image.BICUBIC, center=(20 * S, 20 * S)))
    # white hub
    ImageDraw.Draw(canvas).ellipse(
        [(20 - 2.6) * S, (20 - 2.6) * S, (20 + 2.6) * S, (20 + 2.6) * S], fill=(255, 255, 255, 255))

    out = canvas.resize((FINAL, FINAL), Image.LANCZOS)
    path = Path(__file__).resolve().parents[1] / "assets" / "favicon.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path)
    print(f"wrote {path} ({out.size[0]}x{out.size[1]})")


if __name__ == "__main__":
    main()
