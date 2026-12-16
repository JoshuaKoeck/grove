"""Write the logo files from the pixel map in src/grove/logo.py.

    python scripts/make_logo.py

It writes site/assets/{logo,logo-ink,icon,wordmark,wordmark-ink}.svg, the PNGs next to them (those
need Pillow: pip install pillow), and the growing mark into site/index.html between the
<!-- mark --> comments.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from grove.logo import SIZE, pixels, rows  # noqa: E402

ASSETS = ROOT / "site" / "assets"
MINT, INK, PAPER, NIGHT = "#5BD69A", "#0D1017", "#E8ECF3", "#0D1017"
FONT = "Inter, 'SF Pro Display', -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
TILE, PAD, RADIUS = 32, 6, 7  # the app icon: a 32-unit rounded square with the mark in the middle


def path() -> str:
    return "".join(f"M{x} {y}h{w}v1h-{w}z" for x, y, w in rows())


def svg(w: float, h: float, body: str, px: float = 8, label: str = "grove") -> str:
    """px: the size it shows at by default, in screen pixels per unit (8 makes a 160 px logo)."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w * px:g}" height="{h * px:g}" '
        f'shape-rendering="crispEdges" role="img" aria-label="{label}">{body}</svg>\n'
    )


def write_svgs() -> None:
    mark = path()
    (ASSETS / "logo.svg").write_text(svg(SIZE, SIZE, f'<path fill="{MINT}" d="{mark}"/>'))
    (ASSETS / "logo-ink.svg").write_text(svg(SIZE, SIZE, f'<path fill="{INK}" d="{mark}"/>'))
    (ASSETS / "icon.svg").write_text(
        svg(
            TILE,
            TILE,
            f'<rect width="{TILE}" height="{TILE}" rx="{RADIUS}" fill="{NIGHT}" shape-rendering="geometricPrecision"/>'
            f'<path fill="{MINT}" transform="translate({PAD} {PAD})" d="{mark}"/>',
        )
    )
    # 1 logo pixel = 3.2 units, so the mark is 64 tall next to 38-unit type
    for name, fg, text in (("wordmark.svg", MINT, PAPER), ("wordmark-ink.svg", INK, INK)):
        body = (
            f'<path fill="{fg}" transform="scale(3.2)" d="{mark}"/>'
            f'<text x="80" y="47" fill="{text}" font-family="{FONT}" font-size="40" font-weight="600" '
            f'letter-spacing="-1.2" shape-rendering="geometricPrecision">grove</text>'
        )
        (ASSETS / name).write_text(svg(228, 64, body, px=1))


def write_pngs() -> None:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("skipping the PNGs: pip install pillow")
        return
    unit = 32
    for name, color in (("logo.png", MINT), ("logo-ink.png", INK)):
        im = Image.new("RGBA", (SIZE * unit, SIZE * unit), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for x, y in pixels():
            d.rectangle([x * unit, y * unit, (x + 1) * unit - 1, (y + 1) * unit - 1], fill=color)
        im.save(ASSETS / name)
    # the icon: a smooth rounded tile (drawn big, then scaled down), then crisp pixels on top
    big = Image.new("RGBA", (TILE * unit * 4, TILE * unit * 4), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle([0, 0, big.width - 1, big.height - 1], RADIUS * unit * 4, fill=NIGHT)
    icon = big.resize((TILE * unit, TILE * unit), Image.LANCZOS)
    d = ImageDraw.Draw(icon)
    for x, y in pixels():
        x0, y0 = (x + PAD) * unit, (y + PAD) * unit
        d.rectangle([x0, y0, x0 + unit - 1, y0 + unit - 1], fill=MINT)
    icon.save(ASSETS / "icon.png")


def write_inline_mark() -> None:
    """The hero's mark: one square per pixel, each with when it appears (--t) for the CSS to grow it.

    The squares overlap a hair, so no seams show when the page is zoomed by an odd amount."""
    squares = "".join(f'<rect x="{x}" y="{y}" width="1.05" height="1.05" style="--t:{t:.3f}"/>' for (x, y), t in pixels().items())
    block = (
        "<!-- mark: written by scripts/make_logo.py -->\n"
        f'        <svg class="mark" viewBox="0 0 {SIZE} {SIZE}" width="100" height="100" shape-rendering="crispEdges" '
        f'aria-hidden="true"><g fill="currentColor">{squares}</g></svg>\n'
        "        <!-- /mark -->"
    )
    page = ROOT / "site" / "index.html"
    html = page.read_text()
    new, n = re.subn(r"<!-- mark: written by scripts/make_logo.py -->.*?<!-- /mark -->", lambda _: block, html, flags=re.S)
    if n != 1:
        sys.exit("site/index.html needs one <!-- mark: written by scripts/make_logo.py --> ... <!-- /mark --> block")
    page.write_text(new)


if __name__ == "__main__":
    write_svgs()
    write_pngs()
    write_inline_mark()
    print("wrote", ", ".join(sorted(p.name for p in ASSETS.iterdir())), "and the mark in site/index.html")
