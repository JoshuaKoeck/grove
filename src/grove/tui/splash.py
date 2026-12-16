"""The grove mark, drawn in the terminal with half blocks, and the splash screen that grows it."""

from __future__ import annotations

import math
import time
from bisect import bisect_right
from functools import lru_cache

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Static

from .theme import BG, BRAND, FG, MUTED

# Same geometry as site/assets/logo.svg (a 64 x 64 box): three trees, back to front. Each shape
# cuts a GAP into the shapes behind it, which is what separates them in the flat logo.
GAP = 2.6

# ("rect", x, y, w, h, rx) or ("circle", cx, cy, r), with when it starts growing and for how long
SHAPES = [
    (("rect", 14.0, 36.0, 5.0, 22.0, 2.5), 0.18, 0.22),  # left trunk
    (("circle", 16.5, 33.0, 9.0), 0.36, 0.20),  # left canopy
    (("rect", 45.0, 34.0, 5.0, 24.0, 2.5), 0.30, 0.22),  # right trunk
    (("circle", 47.5, 30.0, 9.5), 0.48, 0.20),  # right canopy
    (("rect", 29.5, 30.0, 5.0, 28.0, 2.5), 0.00, 0.28),  # middle trunk
    (("circle", 32.0, 21.0, 12.0), 0.22, 0.24),  # middle canopy
]
END = max(start + span for _, start, span in SHAPES)  # when the last pixel appears


def _inside(shape: tuple, x: float, y: float, grow: float = 0.0) -> bool:
    if shape[0] == "circle":
        _, cx, cy, r = shape
        return math.dist((x, y), (cx, cy)) <= r + grow
    _, rx0, ry0, w, h, rr = shape
    rr = min(rr, 0.8) + grow  # round ends turn into notches at terminal resolution
    left, top, right, bottom = rx0 - grow, ry0 - grow, rx0 + w + grow, ry0 + h + grow
    dx = max(left + rr - x, 0.0, x - (right - rr))
    dy = max(top + rr - y, 0.0, y - (bottom - rr))
    return left <= x <= right and top <= y <= bottom and dx * dx + dy * dy <= rr * rr


def _order_at(x: float, y: float) -> float | None:
    """When the point appears, or None if it's background (or in a gap)."""
    for k in range(len(SHAPES) - 1, -1, -1):  # front to back
        shape, start, span = SHAPES[k]
        if _inside(shape, x, y):
            if shape[0] == "circle":
                return start + span * math.dist((x, y), (shape[1], shape[2])) / shape[3]
            bottom = shape[2] + shape[4]
            return start + span * (bottom - y) / shape[4]  # trunks grow up from the ground
        if _inside(shape, x, y, GAP):
            return None  # the gap a shape cuts into the ones behind it
    return None


SAMPLES = 4  # per pixel side: 16 samples give 17 levels of coverage for smooth edges


@lru_cache(maxsize=4)
def logo_pixels(size: int = 32) -> dict[tuple[int, int], tuple[float, ...]]:
    """Pixel (column, row) -> when each of its samples appears (sorted), for a size x size grid."""
    x0, y0, span = 6.0, 6.0, 52.0
    step = span / size
    out: dict[tuple[int, int], tuple[float, ...]] = {}
    offsets = [(k + 0.5) / SAMPLES for k in range(SAMPLES)]
    for j in range(size):
        for i in range(size):
            hits = sorted(
                o
                for sx in offsets
                for sy in offsets
                if (o := _order_at(x0 + (i + sx) * step, y0 + (j + sy) * step)) is not None
            )
            if hits:
                out[(i, j)] = tuple(hits)
    return out


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ra, rb = _rgb(a), _rgb(b)
    return "#{:02x}{:02x}{:02x}".format(*(round(x + (y - x) * t) for x, y in zip(ra, rb)))


def logo_text(progress: float = 1.0, size: int = 32) -> Text:
    """The mark as half-block text (size columns, size/2 rows), grown up to `progress` (0..1).

    Edges are anti-aliased: each half-cell pixel is blended between the background and the mint by
    how much of it the shape covers, which is what keeps a 32-pixel mark from looking jagged.
    """
    px = logo_pixels(size)
    shown = progress * END
    total = SAMPLES * SAMPLES

    def color(i: int, j: int) -> str | None:
        orders = px.get((i, j))
        if not orders or progress <= 0:
            return None
        covered = bisect_right(orders, shown + 1e-9)
        if covered == 0:
            return None
        return _mix(BG, BRAND, covered / total)

    text = Text(no_wrap=True)
    for row in range(size // 2):
        for i in range(size):
            top, bottom = color(i, row * 2), color(i, row * 2 + 1)
            if top and bottom:
                text.append("▀", style=f"{top} on {bottom}")
            elif top:
                text.append("▀", style=top)
            elif bottom:
                text.append("▄", style=bottom)
            else:
                text.append(" ")
        if row < size // 2 - 1:
            text.append("\n")
    return text


class SplashScreen(Screen[None]):
    """Grows the mark for about a second, then gets out of the way. Any key or click skips it."""

    DEFAULT_CSS = f"""
    SplashScreen {{
        align: center middle;
        background: {BG};
    }}
    SplashScreen > Vertical {{ width: 40; height: auto; }}
    SplashScreen Static {{ width: 100%; content-align: center middle; }}
    SplashScreen #splash-word {{ margin-top: 1; }}
    """

    GROW = 0.9  # seconds to draw the mark
    HOLD = 0.45  # seconds to show it whole

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static("", id="splash-mark")
            yield Static("", id="splash-word")
            yield Static("", id="splash-tag")

    def on_mount(self) -> None:
        self._mark_px = 32 if self.app.size.height >= 22 else 20
        self.query_one("#splash-mark", Static).styles.height = self._mark_px // 2
        self._t0 = time.monotonic()
        self._done = False
        self._timer = self.set_interval(1 / 30, self._frame)

    def _frame(self) -> None:
        t = time.monotonic() - self._t0
        p = min(1.0, t / self.GROW)
        self.query_one("#splash-mark", Static).update(logo_text(p, self._mark_px))
        fade = max(0.0, min(1.0, (t - self.GROW * 0.6) / 0.35))
        word = Text("g r o v e", style=f"bold {_mix(BG, FG, fade)}")
        self.query_one("#splash-word", Static).update(word)
        tag = Text("worktrees · agents · queues", style=_mix(BG, MUTED, fade * 0.9))
        self.query_one("#splash-tag", Static).update(tag)
        if t >= self.GROW + self.HOLD:
            self._finish()

    def _finish(self) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self.dismiss(None)

    def on_key(self, event: events.Key) -> None:
        event.stop()
        self._finish()

    def on_click(self) -> None:
        self._finish()

