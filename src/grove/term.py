"""A program on a pseudo-terminal, for grove's terminals in the browser (xterm.js draws them).

This is what runs a chat, an agent or a shell: the program sees a real terminal of the page's size,
and what it prints goes to the page as it comes. POSIX systems use a pty; Windows uses ConPTY
through pywinpty.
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
    next read). Asking to read the clipboard ("?") is ignored: a program in a terminal never gets it."""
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
    """One program in one terminal. on_output gets what it prints (raw bytes, from the reader thread),
    on_exit its exit code once it has ended."""

    def __init__(
        self,
        argv: list[str],
        cwd: str,
        rows: int = 30,
        cols: int = 100,
        env: dict[str, str] | None = None,
        on_output: Callable[[bytes], None] = lambda raw: None,
        on_exit: Callable[[int], None] = lambda code: None,
    ) -> None:
        self.argv = argv
        self.size = (rows, cols)
        self.alive = True
        self.exit_code: int | None = None
        self._on_output = on_output
        self._on_exit = on_exit
        env = dict(os.environ if env is None else env)
        env.update(TERM="xterm-256color", COLORTERM="truecolor")
        if "UTF-8" not in (env.get("LC_ALL", "") + env.get("LC_CTYPE", "") + env.get("LANG", "")).upper():
            env["LANG"] = "C.UTF-8" if sys.platform != "darwin" else "en_US.UTF-8"
        # COLUMNS / LINES would win over the terminal's size, and not follow a resize
        for k in ("COLUMNS", "LINES", "TERM_PROGRAM", "TERM_PROGRAM_VERSION", "TMUX", "TMUX_PANE"):
            env.pop(k, None)
        backend = _WinPty if os.name == "nt" else _PosixPty
        self.pty = backend(argv, cwd, env, rows, cols)
        self.thread = threading.Thread(target=self._read, name="grove-term", daemon=True)
        self.thread.start()

    def _read(self) -> None:
        while True:
            data = self.pty.read()
            if not data:
                break
            self._on_output(data.encode("utf-8", "replace") if isinstance(data, str) else data)
        code = self.pty.wait()
        self.pty.close()
        self.exit_code = code
        self.alive = False
        self._on_exit(code)

    def write(self, data: str) -> None:
        if self.alive and data:
            self.pty.write(data)

    def resize(self, rows: int, cols: int) -> None:
        rows, cols = max(rows, 2), max(cols, 10)
        if (rows, cols) != self.size:
            self.size = (rows, cols)
            self.pty.resize(rows, cols)

    def terminate(self) -> None:
        if self.alive:
            self.pty.terminate()


ANSI = re.compile(r"\x1b(\[[0-9;?<>=]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[()][0-9A-Za-z]|[@-Z\\-_=>])")


def plain_text(raw: bytes) -> str:
    """What a terminal's output says, without its escape codes (for finding words in it)."""
    return ANSI.sub("", raw.decode("utf-8", "replace")).replace("\r", "")


__all__ = ["Session", "clipboard_writes", "plain_text", "supported"]
