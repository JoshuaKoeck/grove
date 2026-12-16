"""Everything that differs between macOS/Linux and Windows lives here."""

from __future__ import annotations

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
