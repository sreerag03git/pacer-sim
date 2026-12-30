"""Generate assets/pacer_icon.png -- the browser-tab / app favicon.

The single-colour stamp from the design spec: a green rounded tile with three
white phase arms at 0/120/240 degrees and a green hub. (The full-colour trefoil
-- ``_TREFOIL_INNER`` in app.py -- is used inline in the header.) Re-run if the
mark changes::

    python scripts/make_favicon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

S = 32                       # supersample: the 40-unit logo grid x 32 = 1280 px
N = 40 * S
FINAL = 256                  # downscaled output; browsers scale to 16/32/180 px
GREEN = (0x3B, 0x6D, 0x11, 255)
WHITE = (255, 255, 255, 255)


def main() -> None:
    canvas = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).rounded_rectangle([0, 0, N - 1, N - 1], radius=10 * S, fill=GREEN)
    # three white arms, each a rounded rect rotated clockwise about the centre
    # (SVG rotate() is clockwise; PIL rotate() is counter-clockwise -> negate)
    for angle in (0.0, 120.0, 240.0):
        arm = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        ImageDraw.Draw(arm).rounded_rectangle(
            [17.6 * S, 6 * S, (17.6 + 4.8) * S, (6 + 13) * S], radius=2.4 * S, fill=WHITE)
        canvas = Image.alpha_composite(
            canvas, arm.rotate(-angle, resample=Image.BICUBIC, center=(20 * S, 20 * S)))
    # green hub, over the arms' meeting point
    ImageDraw.Draw(canvas).ellipse(
        [(20 - 2.6) * S, (20 - 2.6) * S, (20 + 2.6) * S, (20 + 2.6) * S], fill=GREEN)

    out = canvas.resize((FINAL, FINAL), Image.LANCZOS)
    path = Path(__file__).resolve().parents[1] / "assets" / "pacer_icon.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.save(path)
    print(f"wrote {path} ({out.size[0]}x{out.size[1]})")


if __name__ == "__main__":
    main()
