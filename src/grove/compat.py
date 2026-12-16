"""Everything that differs between macOS/Linux and Windows lives here."""

from __future__ import annotations

import base64
import functools
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import IO

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    import msvcrt
else:
    import fcntl


# ---------------------------------------------------------------- file locks


def lock(fh: IO, blocking: bool = True) -> None:
    """Exclusive lock on an open file. Raises OSError if not blocking and it's held."""
    if IS_WINDOWS:
        fh.seek(0)
        while True:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if not blocking:
                    raise
                time.sleep(0.05)
    else:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))


def unlock(fh: IO) -> None:
    if IS_WINDOWS:
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        fcntl.flock(fh, fcntl.LOCK_UN)


def replace_file(src: Path, dst: Path) -> None:
    """os.replace, retrying on Windows where a reader can briefly hold the target open."""
    for attempt in range(40):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if not IS_WINDOWS or attempt == 39:
                raise
            time.sleep(0.05)


# ---------------------------------------------------------------- processes


def popen_group_kwargs() -> dict:
    """Start a child in its own process group, without a console window on Windows."""
    if IS_WINDOWS:
        return {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW,
        }
    return {"start_new_session": True}


def kill_tree(pid: int, grace: float = 4.0) -> None:
    """Stop a process and everything it started: SIGTERM, then SIGKILL after `grace` seconds."""
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    deadline = time.time() + grace
    while time.time() < deadline:
        try:
            os.killpg(pid, 0)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.1)
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _git_bash() -> str | None:
    git = shutil.which("git")
    if git:
        p = Path(git).resolve()
        for root in (p.parent.parent, p.parent.parent.parent):  # Git\cmd\git.exe, Git\mingw64\bin\git.exe
            for cand in (root / "bin" / "bash.exe", root / "usr" / "bin" / "bash.exe"):
                if cand.exists():
                    return str(cand)
    for cand in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
        if Path(cand).exists():
            return cand
    return None


def _runs(exe: str) -> bool:
    try:
        subprocess.run([exe, "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


@functools.lru_cache(maxsize=1)
def git_fix_dir() -> str | None:
    """A folder holding just a `git` that runs, for when the first git on PATH can't.

    The usual case is an old Intel-only git in /usr/local/bin on an Apple Silicon Mac without
    Rosetta ("Bad CPU type in executable"). zsh and Python skip past it to the next git, but bash
    and sh stop there, so a task like `git push` would fail. Putting this folder first in a task's
    PATH fixes that without reordering anything else."""
    if IS_WINDOWS:
        return None
    first = shutil.which("git")
    if not first or _runs(first):
        return None
    seen = {os.path.realpath(first)}
    for d in [*os.environ.get("PATH", "").split(os.pathsep), "/opt/homebrew/bin", "/usr/bin"]:
        cand = os.path.join(d or ".", "git")
        real = os.path.realpath(cand)
        if real in seen or not os.access(cand, os.X_OK):
            continue
        seen.add(real)
        if _runs(cand):
            from .config import config_dir

            shim = config_dir() / "git-fix"
            link = shim / "git"
            try:
                shim.mkdir(parents=True, exist_ok=True)
                if os.path.realpath(link) != real:
                    link.unlink(missing_ok=True)
                    link.symlink_to(cand)
            except OSError:
                return None
            return str(shim)
    return None


def shell_argv(command: str) -> list[str]:
    """How to run a task's shell command. Windows uses Git Bash so the same commands work."""
    if IS_WINDOWS:
        bash = _git_bash()
        return [bash, "-c", command] if bash else ["cmd", "/d", "/s", "/c", command]
    return ["/bin/bash" if Path("/bin/bash").exists() else "/bin/sh", "-c", command]


def resolve_exe(argv: list[str]) -> list[str]:
    """On Windows, find npm-style .cmd shims and .exe files the way a shell would."""
    if IS_WINDOWS and argv:
        found = shutil.which(argv[0])
        if found:
            return [found, *argv[1:]]
    return argv


def is_batch_file(path: str) -> bool:
    return IS_WINDOWS and path.lower().endswith((".cmd", ".bat"))


def user_shell() -> list[str]:
    if IS_WINDOWS:
        for sh in ("pwsh", "powershell"):
            if found := shutil.which(sh):
                return [found]
        return [os.environ.get("COMSPEC", "cmd.exe")]
    return [os.environ.get("SHELL") or "/bin/sh"]


def notify(title: str, message: str) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.run(
                [
                    "osascript",
                    "-e", "on run argv",
                    "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                    "-e", "end run",
                    title,
                    message,
                ],
                timeout=5,
                capture_output=True,
            )
        elif not IS_WINDOWS and shutil.which("notify-send"):
            subprocess.run(["notify-send", title, message], timeout=5, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        pass


def copy_text(text: str) -> bool:
    """Put text on the system clipboard with the platform's own tool. False if there's none to use.

    Over SSH this is the other computer's clipboard, so it's left to the terminal (OSC 52) there.
    """
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    if sys.platform == "darwin":
        argv, data = ["pbcopy"], text.encode("utf-8")
    elif IS_WINDOWS:
        argv, data = ["clip"], text.encode("utf-16")  # with its byte-order mark, clip takes it as Unicode
    elif os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        argv, data = ["wl-copy"], text.encode("utf-8")
    elif os.environ.get("DISPLAY") and shutil.which("xclip"):
        argv, data = ["xclip", "-selection", "clipboard"], text.encode("utf-8")
    elif os.environ.get("DISPLAY") and shutil.which("xsel"):
        argv, data = ["xsel", "--clipboard", "--input"], text.encode("utf-8")
    else:
        return False
    try:
        return subprocess.run(argv, input=data, capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def is_remote() -> bool:
    """Over SSH: this computer's clipboard and browser aren't the ones in front of you."""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


# Terminals grove can tell apart (over SSH, from TERM and iTerm2's LC_TERMINAL), and what each needs
# for a program's copy (OSC 52) to reach your clipboard.
TERMINALS = {
    "iterm2": "In iTerm2: Settings → General → Selection → turn on “Applications in terminal may access clipboard”.",
    "apple": "macOS Terminal can't take what programs copy: select with your terminal instead, then ⌘C.",
    "kitty": "kitty takes it as it is (clipboard_control in kitty.conf, if you changed it, needs write-clipboard).",
    "ghostty": "Ghostty takes it as it is (unless clipboard-write is off in its config).",
    "wezterm": "WezTerm takes it as it is.",
    "alacritty": "Alacritty takes it as it is (unless terminal.osc52 is off in its config).",
    "foot": "foot takes it as it is.",
    "windows-terminal": "Windows Terminal takes it as it is.",
}
ANY_TERMINAL = (
    "• macOS Terminal can't: select with your terminal instead, then ⌘C.\n"
    "• iTerm2: Settings → General → Selection → turn on “Applications in terminal may access clipboard”.\n"
    "• Others: clipboard access (OSC 52) in their settings."
)


def terminal() -> str:
    """Which terminal this is, as far as grove can tell ("" when it can't)."""
    env = os.environ
    program, term = env.get("TERM_PROGRAM", ""), env.get("TERM", "")
    if env.get("LC_TERMINAL") == "iTerm2" or program == "iTerm.app":
        return "iterm2"
    if program == "Apple_Terminal":
        return "apple"
    if env.get("WT_SESSION"):
        return "windows-terminal"
    if "kitty" in term or env.get("KITTY_WINDOW_ID"):
        return "kitty"
    if "ghostty" in term or program == "ghostty":
        return "ghostty"
    if "wezterm" in term or program == "WezTerm":
        return "wezterm"
    if "alacritty" in term:
        return "alacritty"
    if term.startswith("foot"):
        return "foot"
    return ""


def copy_steps() -> str:
    """What this terminal needs for grove's copies to reach your clipboard."""
    return TERMINALS.get(terminal(), ANY_TERMINAL)


def osc52(text: str) -> str:
    """The escape that asks the terminal to put text on its clipboard (OSC 52), the one in front of
    you, even over SSH. Inside GNU screen it goes through screen's passthrough, in pieces it allows."""
    seq = "\x1b]52;c;" + base64.b64encode(text.encode("utf-8")).decode("ascii") + "\a"
    if os.environ.get("STY") and not os.environ.get("TMUX"):
        return "".join(f"\x1bP{seq[i:i + 76]}\x1b\\" for i in range(0, len(seq), 76))
    return seq


def tmux_copy(text: str) -> bool:
    """Inside tmux, its buffer and, with -w, your terminal's clipboard: tmux doesn't pass on a
    program's own OSC 52 unless set-clipboard is on (it's off for programs by default)."""
    if not os.environ.get("TMUX") or not shutil.which("tmux"):
        return False
    try:
        r = subprocess.run(["tmux", "load-buffer", "-w", "-"], input=text.encode("utf-8"), capture_output=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def can_open_browser() -> bool:
    """Is there a browser grove (or a tool it runs) can open here? Not over SSH, nor on Linux with no display."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    if sys.platform == "darwin" or IS_WINDOWS:
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("BROWSER"))


def open_url(url: str) -> bool:
    """Open a link in the browser. False when there's none to open it in (then show the link instead)."""
    if not can_open_browser():
        return False
    import webbrowser

    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False
