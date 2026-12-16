"""The terminal panel: a program's screen drawn inside grove, with keys, paste and the mouse sent to it."""

from __future__ import annotations

import threading
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

from .. import term

ANSI = {
    "black": 0, "red": 1, "green": 2, "brown": 3, "yellow": 3, "blue": 4, "magenta": 5, "cyan": 6, "white": 7,
    "brightblack": 8, "brightred": 9, "brightgreen": 10, "brightbrown": 11, "brightyellow": 11,
    "brightblue": 12, "brightmagenta": 13, "brightcyan": 14, "brightwhite": 15,
}  # fmt: skip


def _color(c: str) -> str | None:
    if c == "default":
        return None
    if c in ANSI:
        return f"color({ANSI[c]})"
    if len(c) == 6:
        return f"#{c}"
    return None


_styles: dict[tuple, Style] = {}


def style_of(ch) -> Style:
    key = (ch.fg, ch.bg, ch.bold, ch.italics, ch.underscore, ch.strikethrough, ch.reverse)
    s = _styles.get(key)
    if s is None:
        fg, bg = _color(ch.fg), _color(ch.bg)
        s = Style(
            color=fg, bgcolor=bg, bold=ch.bold or None, italic=ch.italics or None,
            underline=ch.underscore or None, strike=ch.strikethrough or None, reverse=ch.reverse or None,
        )
        _styles[key] = s
    return s


CURSOR = Style(reverse=True)

KEYS = {
    "enter": "\r", "tab": "\t", "shift+tab": "\x1b[Z", "backspace": "\x7f", "ctrl+h": "\x7f", "escape": "\x1b",
    "delete": "\x1b[3~", "insert": "\x1b[2~", "pageup": "\x1b[5~", "pagedown": "\x1b[6~",
    "shift+enter": "\x1b\r", "alt+enter": "\x1b\r", "ctrl+enter": "\x1b\r", "ctrl+j": "\n", "newline": "\n",
    "ctrl+space": "\x00", "ctrl+@": "\x00", "ctrl+backslash": "\x1c", "ctrl+circumflex_accent": "\x1e",
    "ctrl+underscore": "\x1f", "alt+backspace": "\x1b\x7f", "ctrl+backspace": "\x17",
    "f1": "\x1bOP", "f2": "\x1bOQ", "f3": "\x1bOR", "f4": "\x1bOS", "f5": "\x1b[15~", "f6": "\x1b[17~",
    "f7": "\x1b[18~", "f8": "\x1b[19~", "f9": "\x1b[20~", "f10": "\x1b[21~", "f11": "\x1b[23~", "f12": "\x1b[24~",
}  # fmt: skip
ARROWS = {"up": "A", "down": "B", "right": "C", "left": "D", "home": "H", "end": "F"}
MODS = {"shift": 2, "alt": 3, "shift+alt": 4, "ctrl": 5, "shift+ctrl": 6, "ctrl+shift": 6, "alt+ctrl": 7, "ctrl+alt": 7}
LEAVE_KEYS = {"ctrl+right_square_bracket", "ctrl+]"}


def key_bytes(key: str, character: str | None, app_cursor: bool) -> str | None:
    """What a terminal sends for this key (xterm's sequences)."""
    if key in KEYS:
        return KEYS[key]
    mods, _, base = key.rpartition("+")
    if base in ARROWS:
        if not mods:
            return ("\x1bO" if app_cursor else "\x1b[") + ARROWS[base]
        if mods in MODS:
            return f"\x1b[1;{MODS[mods]}{ARROWS[base]}"
    if mods == "ctrl" and len(base) == 1 and base.isalpha():
        return chr(ord(base.lower()) - 96)
    if mods in ("alt", "meta") and character:
        return "\x1b" + character[-1]
    if mods == "alt" and len(base) == 1:
        return "\x1b" + base
    if character and (character.isprintable() or character in "\r\t"):
        return character
    return None


class TerminalView(Widget, can_focus=True):
    """Shows one Session. It starts the program once it knows its size."""

    DEFAULT_CSS = """
    TerminalView { width: 1fr; height: 1fr; background: $background; color: $foreground; }
    """

    class Exited(Message):
        def __init__(self, view: "TerminalView", code: int) -> None:
            super().__init__()
            self.view = view
            self.code = code

    class Leave(Message):
        pass

    def __init__(self, key: str, argv: list[str], cwd: Path, label: str, **kw) -> None:
        super().__init__(**kw)
        self.key = key
        self.argv = argv
        self.cwd = cwd
        self.label = label
        self.session: term.Session | None = None
        self.back = 0  # lines scrolled back into the history
        self._dirty = threading.Event()
        self._cache: dict[int, Strip] = {}
        self.error = ""

    # ------------------------------------------------------------ the program

    @property
    def alive(self) -> bool:
        return self.session is not None and self.session.alive

    def on_mount(self) -> None:
        self.set_interval(1 / 30, self._flush)

    def on_resize(self, event: events.Resize) -> None:
        rows, cols = max(event.size.height, 2), max(event.size.width, 10)
        if self.session is None and not self.error:
            self._start(rows, cols)
        elif self.session is not None:
            self.session.resize(rows, cols)
        self._cache.clear()
        self.refresh()

    def _start(self, rows: int, cols: int) -> None:
        try:
            self.session = term.Session(
                self.argv, str(self.cwd), rows, cols, on_output=self._dirty.set, on_exit=self._exited
            )
        except OSError as e:
            self.error = f"Couldn't start {self.argv[0]}: {e.strerror or e}"
            self.post_message(self.Exited(self, 127))

    def _exited(self, code: int) -> None:
        self._dirty.set()
        try:
            self.app.call_from_thread(self.post_message, self.Exited(self, code))
        except RuntimeError:
            pass  # grove is closing

    def terminate(self) -> None:
        if self.session is not None:
            self.session.terminate()

    def _flush(self) -> None:
        if not self._dirty.is_set() or self.session is None:
            return
        self._dirty.clear()
        with self.session.lock:
            dirty = set(self.session.screen.dirty)
            self.session.screen.dirty.clear()
        if self.back:
            self._cache.clear()
        else:
            for y in dirty:
                self._cache.pop(y, None)
        self.refresh()

    # ------------------------------------------------------------ drawing

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        if self.session is None:
            if self.error and y == 0:
                return Strip([Segment(self.error, Style(color="red"))]).extend_cell_length(width)
            return Strip.blank(width, self.rich_style)
        s = self.session
        with s.lock:
            screen = s.screen
            history = screen.history.top
            show_cursor = self.has_focus and not self.back and not screen.cursor.hidden
            if self.back:
                first = len(history) - self.back
                i = first + y
                row = history[i] if 0 <= i < len(history) else screen.buffer[i - len(history)] if i >= 0 else None
                cursor_x = None
            else:
                cursor_here = show_cursor and y == screen.cursor.y
                if not cursor_here and y in self._cache:
                    return self._cache[y]
                row = screen.buffer[y] if y < screen.lines else None
                cursor_x = screen.cursor.x if cursor_here else None
            columns = screen.columns
            strip = self._strip(row, columns, cursor_x).extend_cell_length(width).crop(0, width)
        strip = strip.apply_style(self.rich_style)
        if not self.back and cursor_x is None:
            self._cache[y] = strip
        return strip

    def _strip(self, row, columns: int, cursor_x: int | None) -> Strip:
        if row is None:
            return Strip([])
        segments: list[Segment] = []
        text: list[str] = []
        style: Style | None = None
        for x in range(columns):
            ch = row[x]
            if ch.data == "":
                continue  # the second half of a wide character
            st = style_of(ch)
            if x == cursor_x:
                st = st + CURSOR
            if st is not style:
                if text:
                    segments.append(Segment("".join(text), style))
                text, style = [], st
            text.append(ch.data or " ")
        if text:
            segments.append(Segment("".join(text), style))
        return Strip(segments)

    def on_focus(self) -> None:
        self._cache.clear()
        self.refresh()
        if self.session and self.session.mode(term.FOCUS_EVENTS):
            self.session.write("\x1b[I")

    def on_blur(self) -> None:
        self._cache.clear()
        self.refresh()
        if self.session and self.session.mode(term.FOCUS_EVENTS):
            self.session.write("\x1b[O")

    # ------------------------------------------------------------ input

    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        if event.key in LEAVE_KEYS:
            self.post_message(self.Leave())
            return
        if self.session is None or not self.session.alive:
            return
        data = key_bytes(event.key, event.character, self.session.mode(term.CURSOR_KEYS))
        if data:
            self._to_bottom()
            self.session.write(data)

    def on_paste(self, event: events.Paste) -> None:
        event.stop()
        if self.session is None or not self.session.alive:
            return
        text = event.text.replace("\r\n", "\n")
        self._to_bottom()
        if self.session.mode(term.BRACKETED_PASTE):
            self.session.write(f"\x1b[200~{text}\x1b[201~")
        else:
            self.session.write(text.replace("\n", "\r"))

    def _to_bottom(self) -> None:
        if self.back:
            self.back = 0
            self._cache.clear()
            self.refresh()

    def _mouse_mode(self) -> bool:
        s = self.session
        return bool(s and s.alive and any(s.mode(m) for m in term.MOUSE_MODES))

    def _send_mouse(self, button: int, event: events.MouseEvent, release: bool = False) -> None:
        assert self.session is not None
        mods = (4 if event.shift else 0) + (8 if event.meta else 0) + (16 if event.ctrl else 0)
        x, y = event.x + 1, event.y + 1
        if self.session.mode(term.MOUSE_SGR):
            self.session.write(f"\x1b[<{button + mods};{x};{y}{'m' if release else 'M'}")
        else:
            b = 3 if release else button + mods
            self.session.write(f"\x1b[M{chr(32 + b)}{chr(32 + min(x, 223))}{chr(32 + min(y, 223))}")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.focus()
        if self._mouse_mode():
            event.stop()
            self._send_mouse(max(event.button - 1, 0), event)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self._mouse_mode():
            event.stop()
            self._send_mouse(max(event.button - 1, 0), event, release=True)

    def on_mouse_move(self, event: events.MouseMove) -> None:
        s = self.session
        if s and s.alive and event.button and any(s.mode(m) for m in term.MOUSE_DRAG):
            self._send_mouse(32 + max(event.button - 1, 0), event)

    def _wheel(self, up: bool, event: events.MouseEvent) -> None:
        event.stop()
        s = self.session
        if s is None:
            return
        if self._mouse_mode():
            self._send_mouse(64 if up else 65, event)
        elif s.screen.alt:
            if s.alive:
                s.write(("\x1bOA" if up else "\x1bOB") * 3)  # what terminals do for full-screen apps
        else:
            with s.lock:
                most = len(s.screen.history.top)
            self.back = max(0, min(most, self.back + (3 if up else -3)))
            self._cache.clear()
            self.refresh()

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        self._wheel(True, event)

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        self._wheel(False, event)
