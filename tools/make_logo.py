"""Generate the CataPack logo assets (run from the repository root).

The mark: two four-point stars on a diagonal (large = reference, small =
comparison) and a straight arrow from the comparison to the reference,
in white on a night-blue rounded badge. Outputs:

- src/catapack/_assets/catapack-mark.svg and PNGs at 16–256 px (GUI, icon)
- src/catapack/_assets/catapack.ico (Windows window/taskbar icon)
- docs/manual/_static/catapack-logo-{light,dark}.svg (mark + name, manual/README)
- docs/manual/_static/catapack-mark.svg and favicon.png

Requires Pillow (a Matplotlib dependency). Deterministic output.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

BADGE, GLYPH = "#0d1523", "#ffffff"
BOX = 120.
BIG, SMALL = ((40., 40.), 26.), ((84., 84.), 18.)
ARROW = ((74., 74.), (59., 59.))          # shaft from the small to the large star
HEAD = ((52., 52.), (55.05, 64.95), (64.95, 55.05))
STAR = "M0 -1C0.12 -0.12 0.12 -0.12 1 0C0.12 0.12 0.12 0.12 0 1C-0.12 0.12 -0.12 0.12 -1 0C-0.12 -0.12 -0.12 -0.12 0 -1Z"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def star_points(center, radius, samples=24):
    """Polygon of the concave four-point star (cubic Bézier sides)."""
    tips = [(0, -1), (1, 0), (0, 1), (-1, 0), (0, -1)]
    points = []
    for (x0, y0), (x1, y1) in zip(tips, tips[1:]):
        cx, cy = .12*np.sign(x0+x1), .12*np.sign(y0+y1)
        for t in np.linspace(0, 1, samples, endpoint=False):
            a, b, c, d = (1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t**2, t**3
            x = a*x0+(b+c)*cx+d*x1
            y = a*y0+(b+c)*cy+d*y1
            points.append((center[0]+radius*x, center[1]+radius*y))
    return points


def render(size):
    """Supersampled raster of the badge mark at size×size pixels."""
    scale = 8*size/BOX
    canvas = Image.new("RGBA", (8*size, 8*size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    s = lambda pts: [(x*scale, y*scale) for x, y in pts]
    draw.rounded_rectangle((0, 0, 8*size-1, 8*size-1), radius=26*scale, fill=BADGE)
    for center, radius in (BIG, SMALL):
        draw.polygon(s(star_points(center, radius)), fill=GLYPH)
    draw.line(s(ARROW), fill=GLYPH, width=max(1, round(5*scale)))
    for end in ARROW:  # round caps
        r = 2.5*scale
        draw.ellipse((end[0]*scale-r, end[1]*scale-r, end[0]*scale+r, end[1]*scale+r), fill=GLYPH)
    draw.polygon(s(HEAD), fill=GLYPH)
    return canvas.resize((size, size), Image.LANCZOS)


def mark_svg(size=None):
    attrs = f' width="{size}" height="{size}"' if size else ""
    star = lambda c, r: f'<path transform="translate({c[0]:g} {c[1]:g}) scale({r:g})" fill="{GLYPH}" d="{STAR}"/>'
    head = " ".join(f"{x:g} {y:g}" for x, y in HEAD)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"{attrs} role="img" aria-label="CataPack">'
            f'<rect width="120" height="120" rx="26" fill="{BADGE}"/>{star(*BIG)}{star(*SMALL)}'
            f'<line x1="{ARROW[0][0]:g}" y1="{ARROW[0][1]:g}" x2="{ARROW[1][0]:g}" y2="{ARROW[1][1]:g}" '
            f'stroke="{GLYPH}" stroke-width="5" stroke-linecap="round"/><path d="M{head}Z" fill="{GLYPH}"/></svg>\n')


def wordmark_svg(text_color):
    inner = mark_svg().split(">", 1)[1].rsplit("</svg>", 1)[0]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 120" role="img" aria-label="CataPack">'
            f'{inner}<text x="140" y="80" fill="{text_color}" font-family="Segoe UI, Helvetica, Arial, sans-serif" '
            'font-size="56" font-weight="600" letter-spacing="0.5">CataPack</text></svg>\n')


def main(root=Path(".")):
    assets, static = root/"src/catapack/_assets", root/"docs/manual/_static"
    assets.mkdir(parents=True, exist_ok=True)
    (assets/"catapack-mark.svg").write_text(mark_svg(), encoding="utf-8")
    images = {size: render(size) for size in SIZES}
    for size, image in images.items():
        image.save(assets/f"catapack-mark-{size}.png", optimize=True)
    images[256].save(assets/"catapack.ico", sizes=[(s, s) for s in SIZES])
    (static/"catapack-mark.svg").write_text(mark_svg(), encoding="utf-8")
    (static/"catapack-logo-light.svg").write_text(wordmark_svg("#172b42"), encoding="utf-8")
    (static/"catapack-logo-dark.svg").write_text(wordmark_svg("#e4edf8"), encoding="utf-8")
    images[64].save(static/"favicon.png", optimize=True)
    print(f"Logo assets written to {assets} and {static}")


if __name__ == "__main__":
    main()
