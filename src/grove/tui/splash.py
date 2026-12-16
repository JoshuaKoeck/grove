"""The splash screen: the pixel-art grove mark grows for about a second, then gets out of the way."""

from __future__ import annotations

import time

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Static

from ..logo import SIZE, pixels
from .theme import BG, BRAND, BRAND_LIGHT, FG, MUTED

SPARK = 0.08  # how long a new pixel stays light before it settles (a fraction of the growth)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ra, rb = _rgb(a), _rgb(b)
    return "#{:02x}{:02x}{:02x}".format(*(round(x + (y - x) * t) for x, y in zip(ra, rb)))


def logo_text(progress: float = 1.0, scale: int = 2) -> Text:
    """The mark grown up to `progress` (0..1), as SIZE*scale columns by SIZE*scale/2 rows of text.

    Each logo pixel is scale x scale half blocks, which comes out square in a terminal.
    """
    px = pixels()

    def color(x: int, y: int) -> str | None:
        t = px.get((x // scale, y // scale))
        if t is None or progress <= 0 or t > progress:
            return None
        return BRAND_LIGHT if progress < 1 and progress - t < SPARK else BRAND

    n = SIZE * scale
    text = Text(no_wrap=True)
    for row in range(n // 2):
        for x in range(n):
            top, bottom = color(x, row * 2), color(x, row * 2 + 1)
            if top and top == bottom:
                text.append(" ", style=f"on {top}")  # a cell's background fills it edge to edge
            elif top and bottom:
                text.append("▀", style=f"{top} on {bottom}")
            elif top:
                text.append("▀", style=top)
            elif bottom:
                text.append("▄", style=bottom)
            else:
                text.append(" ")
        if row < n // 2 - 1:
            text.append("\n")
    return text


class SplashScreen(Screen[None]):
    """Grows the mark for about a second, then gets out of the way. Any key or click skips it."""

    DEFAULT_CSS = f"""
    SplashScreen {{
        align: center middle;
        background: {BG};
    }}
    SplashScreen > Vertical {{ width: 44; height: auto; }}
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
        self._scale = 2 if self.app.size.height >= 28 else 1
        self.query_one("#splash-mark", Static).styles.height = SIZE * self._scale // 2
        self._t0 = time.monotonic()
        self._done = False
        self._timer = self.set_interval(1 / 30, self._frame)

    def _frame(self) -> None:
        t = time.monotonic() - self._t0
        p = min(1.0, t / self.GROW)
        self.query_one("#splash-mark", Static).update(logo_text(p, self._scale))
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

