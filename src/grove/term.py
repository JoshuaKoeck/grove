"""A program on a pseudo-terminal, with its screen kept by pyte (an xterm emulator).

This is what runs a chat, an agent or a shell inside grove: the program sees a real terminal of
the panel's size, and the panel draws pyte's copy of its screen. POSIX systems use a pty;
Windows uses ConPTY through pywinpty.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable

import pyte
from pyte.screens import Margins, StaticDefaultDict


def _private(mode: int) -> int:
    return mode << 5  # how pyte keeps DEC private modes


CURSOR_KEYS = _private(1)  # DECCKM: arrows send ESC O A
BRACKETED_PASTE = _private(2004)
FOCUS_EVENTS = _private(1004)
MOUSE_MODES = (_private(9), _private(1000), _private(1002), _private(1003))
MOUSE_DRAG = (_private(1002), _private(1003))
MOUSE_SGR = _private(1006)
ALT_SCREEN = (1049, 1047, 47)

HISTORY = 5000


def supported() -> bool:
    if os.name != "nt":
        return True
    try:
        import winpty  # noqa: F401
    except ImportError:
        return False
    return True


# A program asking the terminal to put text on the clipboard (OSC 52): ESC ] 52 ; <where> ; <base64> BEL|ST
OSC52 = re.compile(rb"\x1b\]52;[^;\x07\x1b]*;([^\x07\x1b]*)(?:\x07|\x1b\\)")
OSC52_START = b"\x1b]52;"
OSC52_OPEN = re.compile(rb"\x1b\]52;[^;\x07\x1b]*(?:;[^\x07\x1b]*)?\x1b?\Z")  # can still be finished
OSC52_MAX = 8 * 1024 * 1024  # an unfinished one longer than this is dropped


def clipboard_writes(buf: bytes) -> tuple[list[str], bytes]:
    """The texts programs copied (OSC 52) in buf, and the start of one not finished yet (for the
    next read). Asking to read the clipboard ("?") is ignored: a program in the panel never gets it."""
    texts = []
    for m in OSC52.finditer(buf):
        payload = m.group(1)
        if not payload or payload == b"?":
            continue
        try:
            texts.append(base64.b64decode(payload, validate=False).decode("utf-8", "replace"))
        except (ValueError, TypeError):
            continue
    start = buf.rfind(OSC52_START)
    if start != -1 and OSC52_OPEN.match(buf, start) and len(buf) - start <= OSC52_MAX:
        return texts, buf[start:]
    for k in range(len(OSC52_START) - 1, 0, -1):  # the read ended inside "ESC ] 5 2 ;"
        if buf.endswith(OSC52_START[:k]):
            return texts, buf[-k:]
    return texts, b""


class Screen(pyte.HistoryScreen):
    """pyte's screen plus what agents' terminal apps use: the alternate screen, answers to their
    queries, a title and the bell. Scrollback only keeps the main screen."""

    def __init__(self, columns: int, lines: int, reply: Callable[[str], None]) -> None:
        super().__init__(columns, lines, history=HISTORY, ratio=0.5)
        self._reply = reply
        self.alt = False
        self._main: tuple[dict, object] | None = None
        self.title = ""
        self.bells = 0

    def write_process_input(self, data: str) -> None:
        self._reply(data)

    def resize(self, lines: int | None = None, columns: int | None = None) -> None:
        """Shrink as terminals do: drop the empty rows below the cursor first, then scroll the rest
        off the top into the scrollback (pyte drops them from the top, lost, even when they hold
        everything on screen and the rows below are empty)."""
        lines = lines or self.lines
        if lines < self.lines:
            old = self.lines
            below = max(0, old - 1 - self.cursor.y)
            cut = min(below, old - lines)  # empty rows under the cursor: just go
            for y in range(old - cut, old):
                self.buffer.pop(y, None)
            extra = old - cut - lines  # rows that still don't fit: into the scrollback
            if extra > 0:
                if not self.alt:
                    for y in range(extra):
                        self.history.top.append(self.buffer[y])
                rows = {y - extra: self.buffer[y] for y in range(extra, old - cut) if y in self.buffer}
                self.buffer.clear()
                self.buffer.update(rows)
                self.cursor.y = max(0, self.cursor.y - extra)
            self.lines = lines
            self.dirty.update(range(lines))
            self.set_margins()
        super().resize(lines, columns)

    def set_title(self, param: str) -> None:
        self.title = param

    def bell(self, *args, **kwargs) -> None:
        self.bells += 1

    def set_mode(self, *modes: int, **kwargs) -> None:
        if kwargs.get("private") and any(m in ALT_SCREEN for m in modes):
            self._enter_alt()
            modes = tuple(m for m in modes if m not in ALT_SCREEN)
        super().set_mode(*modes, **kwargs)

    def reset_mode(self, *modes: int, **kwargs) -> None:
        if kwargs.get("private") and any(m in ALT_SCREEN for m in modes):
            self._leave_alt()
            modes = tuple(m for m in modes if m not in ALT_SCREEN)
        super().reset_mode(*modes, **kwargs)

    def _enter_alt(self) -> None:
        if self.alt:
            return
        saved = {}
        for y, row in self.buffer.items():
            copy = StaticDefaultDict(row.default)
            copy.update(row)
            saved[y] = copy
        self._main = (saved, self.cursor)
        self.cursor = pyte.screens.Cursor(self.cursor.x, self.cursor.y, self.cursor.attrs)
        self.alt = True
        self.erase_in_display(2)

    def _leave_alt(self) -> None:
        if not self.alt:
            return
        self.alt = False
        if self._main:
            rows, cursor = self._main
            self.buffer.clear()
            self.buffer.update(rows)
            self.cursor = cursor  # type: ignore[assignment]
            self._main = None
        self.dirty.update(range(self.lines))

    def index(self) -> None:
        if self.alt:
            pyte.Screen.index(self)
        else:
            super().index()

    def erase_in_display(self, how: int = 0, *args, **kwargs) -> None:
        if how == 3:  # clear the scrollback
            self.history.top.clear()
            self.dirty.update(range(self.lines))
            return
        super().erase_in_display(how, *args, **kwargs)

    def after_event(self, event: str) -> None:
        pass  # pyte trims lines here after paging; grove never pages pyte's history


# ---------------------------------------------------------------- processes

_CTTY = """
import os, sys
if os.name != "nt":
    import fcntl, termios
    try:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    except OSError:
        pass
try:
    os.execvp(sys.argv[1], sys.argv[1:])
except OSError as e:
    print(f"grove: can't run {sys.argv[1]}: {e.strerror}")
    sys.exit(127)
"""


class _PosixPty:
    text = False

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], rows: int, cols: int) -> None:
        master, slave = os.openpty()
        _set_size(slave, rows, cols)
        try:
            # A small Python step in between makes the pty this session's controlling terminal
            # (so ctrl+c, job control and SIGWINCH behave), then becomes the program.
            self.proc = subprocess.Popen(
                [sys.executable, "-c", _CTTY, *argv],
                stdin=slave, stdout=slave, stderr=slave, cwd=cwd, env=env, start_new_session=True, close_fds=True,
            )
        finally:
            os.close(slave)
        self.fd = master

    def read(self) -> bytes:
        try:
            return os.read(self.fd, 65536)
        except OSError:
            return b""

    def write(self, data: str) -> None:
        raw = data.encode("utf-8", "replace")
        while raw:
            try:
                n = os.write(self.fd, raw)
            except OSError:
                return
            raw = raw[n:]

    def resize(self, rows: int, cols: int) -> None:
        _set_size(self.fd, rows, cols)

    def wait(self) -> int:
        return self.proc.wait()

    def terminate(self) -> None:
        import signal

        try:
            os.killpg(self.proc.pid, signal.SIGHUP)  # what closing a terminal window does
        except OSError:
            pass

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


def _set_size(fd: int, rows: int, cols: int) -> None:
    import fcntl
    import struct
    import termios

    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except OSError:
        pass


class _WinPty:
    text = True

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str], rows: int, cols: int) -> None:
        from winpty import PtyProcess  # type: ignore[import-not-found]

        exe = shutil.which(argv[0], path=env.get("PATH")) or argv[0]
        self.proc = PtyProcess.spawn([exe, *argv[1:]], cwd=cwd, env=env, dimensions=(rows, cols))

    def read(self) -> str:
        while True:  # pywinpty hands back "" for its own keep-alive messages; only EOF ends it
            try:
                data = self.proc.read(65536)
            except EOFError:
                return ""
            if data:
                return data

    def write(self, data: str) -> None:
        try:
            self.proc.write(data)
        except Exception:  # EOFError, OSError, or pywinpty's WinptyError once it has ended
            pass

    def resize(self, rows: int, cols: int) -> None:
        try:
            self.proc.setwinsize(rows, cols)
        except Exception:  # pywinpty's WinptyError (not an OSError) once the program has ended
            pass

    def wait(self) -> int:
        while self.proc.isalive():
            time.sleep(0.05)
        return self.proc.exitstatus or 0

    def terminate(self) -> None:
        try:
            self.proc.terminate(force=True)
        except OSError:
            pass

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- a session


class Session:
    """One program in one terminal. on_output and on_exit are called from the reader thread."""

    def __init__(
        self,
        argv: list[str],
        cwd: str,
        rows: int,
        cols: int,
        on_output: Callable[[], None] = lambda: None,
        on_exit: Callable[[int], None] = lambda code: None,
        env: dict[str, str] | None = None,
        on_copy: Callable[[str], None] = lambda text: None,
    ) -> None:
        self.argv = argv
        self.lock = threading.RLock()
        self.screen = Screen(cols, rows, self.write)
        self.alive = True
        self.exit_code: int | None = None
        self._on_output = on_output
        self._on_exit = on_exit
        self._on_copy = on_copy
        self._osc = b""  # the start of an OSC 52 not finished in the last read
        env = dict(os.environ if env is None else env)
        env.update(TERM="xterm-256color", COLORTERM="truecolor")
        # COLUMNS / LINES would win over the terminal's size, and not follow a resize
        for k in ("COLUMNS", "LINES", "TERM_PROGRAM", "TERM_PROGRAM_VERSION", "TMUX", "TMUX_PANE"):
            env.pop(k, None)
        backend = _WinPty if os.name == "nt" else _PosixPty
        self.pty = backend(argv, cwd, env, rows, cols)
        self.stream: pyte.Stream = pyte.Stream(self.screen) if self.pty.text else pyte.ByteStream(self.screen)
        self.thread = threading.Thread(target=self._read, name="grove-term", daemon=True)
        self.thread.start()

    def _read(self) -> None:
        while True:
            data = self.pty.read()
            if not data:
                break
            with self.lock:
                self.stream.feed(data)
            self._clipboard(data)
            self._on_output()
        code = self.pty.wait()
        self.pty.close()
        self.exit_code = code
        self.alive = False
        self._on_exit(code)

    def _clipboard(self, data: bytes | str) -> None:
        """Pass on what programs copy (OSC 52), as a terminal does: grove inside, over SSH, say."""
        raw = data.encode("utf-8", "replace") if isinstance(data, str) else data
        if not self._osc and OSC52_START not in raw and b"\x1b" not in raw[-len(OSC52_START):]:
            return
        texts, self._osc = clipboard_writes(self._osc + raw)
        for text in texts:
            self._on_copy(text)

    def write(self, data: str) -> None:
        if self.alive and data:
            self.pty.write(data)

    def resize(self, rows: int, cols: int) -> None:
        rows, cols = max(rows, 2), max(cols, 10)
        with self.lock:
            if (rows, cols) == (self.screen.lines, self.screen.columns):
                return
            self.screen.resize(lines=rows, columns=cols)
            self.screen.dirty.update(range(rows))
        self.pty.resize(rows, cols)

    def terminate(self) -> None:
        if self.alive:
            self.pty.terminate()

    def mode(self, flag: int) -> bool:
        return flag in self.screen.mode

    def text(self) -> str:
        """The screen as plain text (for tests and debugging)."""
        with self.lock:
            return "\n".join(self.screen.display).rstrip()


__all__ = ["Margins", "Screen", "Session", "supported"]
