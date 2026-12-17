"""Updates: is there a newer grove on GitHub, and installing it.

grove is installed from the source archive of the main branch (install.sh / install.ps1), so a
version is a commit. The archive stamps _build.py with the commit it was made from. grove asks
GitHub for newer commits that change the app (src/), at most every few hours, and updates by
installing the latest archive with uv, the same way the installer does.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from . import _build
from .config import config_dir

REPO = "JoshuaKoeck/grove"
ARCHIVE = f"https://github.com/{REPO}/archive/refs/heads/main.tar.gz"
SOURCE = f"grove @ {ARCHIVE}"
INSTALL_SH = f"curl -LsSf https://raw.githubusercontent.com/{REPO}/main/install.sh | sh"
INSTALL_PS1 = f'powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/{REPO}/main/install.ps1 | iex"'
CHECK_EVERY = 6 * 3600
API = f"https://api.github.com/repos/{REPO}/commits?sha=main&path=src&per_page=30"


@dataclass
class Change:
    sha: str
    title: str
    date: str


def installed() -> tuple[str, str]:
    """(commit, date) of this install, or ("", "") when it isn't from the source archive."""
    if re.fullmatch(r"[0-9a-f]{40}", _build.COMMIT):
        return _build.COMMIT, _build.DATE
    return "", ""


_on_disk: tuple[float, str] = (-1.0, "")  # (_build.py's mtime, its commit), read again only when it changes


def on_disk() -> str:
    """The commit of the grove installed now. An update from outside the page (grove update, uv, the
    installer) replaces the files while this grove runs on with the code it started with."""
    global _on_disk
    f = Path(__file__).with_name("_build.py")
    try:
        mtime = f.stat().st_mtime
        if mtime != _on_disk[0]:
            m = re.search(r'^COMMIT = "([0-9a-f]{40})"', f.read_text(encoding="utf-8"), re.M)
            _on_disk = (mtime, m[1] if m else "")
    except OSError:
        return ""
    return _on_disk[1]


def restart_needed() -> bool:
    """A newer grove is installed than the one running: it shows once grove restarts."""
    running, disk = installed()[0], on_disk()
    return bool(running and disk and disk != running)


def describe() -> str:
    commit, date = installed()
    if not commit:
        return "a source checkout"
    return f"{commit[:7]} from {_when(date).strftime('%d %b %Y')}"


def _when(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def fetch(commit: str, date: str, timeout: float = 6.0) -> list[Change]:
    """Commits on main that change the app and are newer than `commit`, newest first."""
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "grove-update-check"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    since = _when(date)
    out = []
    for c in data:
        when = c["commit"]["committer"]["date"]
        if c["sha"] == commit or _when(when) <= since:
            break
        out.append(Change(c["sha"], c["commit"]["message"].splitlines()[0], when))
    return out


def _cache_file() -> Path:
    return config_dir() / "update-check.json"


def check(force: bool = False) -> list[Change] | None:
    """What's new since this version ([] = up to date). None when it can't tell: a source
    checkout, or GitHub can't be reached and there's no earlier answer."""
    commit, date = installed()
    if not commit:
        return None
    try:
        cached = json.loads(_cache_file().read_text(encoding="utf-8"))
        if cached.get("commit") != commit:
            cached = None
    except (OSError, ValueError):
        cached = None
    if cached and not force and time.time() - cached.get("checked", 0) < CHECK_EVERY:
        return [Change(**c) for c in cached.get("changes", [])]
    try:
        changes = fetch(commit, date)
    except (OSError, ValueError, KeyError, TypeError):
        return [Change(**c) for c in cached["changes"]] if cached else None
    try:
        _cache_file().parent.mkdir(parents=True, exist_ok=True)
        _cache_file().write_text(
            json.dumps({"commit": commit, "checked": time.time(), "changes": [asdict(c) for c in changes]}),
            encoding="utf-8",
        )
    except OSError:
        pass
    return changes


def uv_path() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    exe = "uv.exe" if os.name == "nt" else "uv"
    for d in (Path.home() / ".local" / "bin", Path.home() / ".cargo" / "bin"):
        if (d / exe).exists():
            return str(d / exe)
    return None


def _via_pipx() -> bool:
    prefix = Path(sys.prefix)  # pipx keeps grove in .../pipx/venvs/grove, uv in .../uv/tools/grove
    return prefix.name == "grove" and prefix.parent.name == "venvs" and "pipx" in str(prefix).lower()


def install_argv() -> list[str] | None:
    """The installer's uv command (pipx's, if pipx installed this grove), or None when that
    tool can't be found (then the install one-liner updates)."""
    if _via_pipx():
        pipx = shutil.which("pipx")
        return [pipx, "install", "--force", os.environ.get("GROVE_SOURCE") or ARCHIVE] if pipx else None
    uv = uv_path()
    if not uv:
        return None
    source = os.environ.get("GROVE_SOURCE") or SOURCE
    return [uv, "tool", "install", "--force", "--refresh-package", "grove", "--python", ">=3.11", source]


def install_command() -> str:
    return INSTALL_PS1 if os.name == "nt" else INSTALL_SH


# Windows keeps grove.exe locked while grove runs, so there the update waits for grove to exit,
# in a console window of its own.
AFTER_EXIT = os.name == "nt"


def _ps(arg: str) -> str:
    return "'" + arg.replace("'", "''") + "'"


def windows_script(argv: list[str], pids: list[int]) -> str:
    return "; ".join(
        [
            f"Wait-Process -Id {','.join(map(str, pids))} -ErrorAction SilentlyContinue",
            "Write-Host 'Updating grove...'",
            "& " + " ".join(_ps(a) for a in argv),
            "if ($LASTEXITCODE -eq 0) { Write-Host ''; Write-Host 'grove is updated. Run grove to start it.' }"
            " else { Write-Host ''; Write-Host 'The update failed (see above).' }",
            "Read-Host 'Press Enter to close'",
        ]
    )


def update_after_exit(argv: list[str]) -> None:
    pids = [os.getpid(), os.getppid()]  # grove.exe is the parent of this Python
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", windows_script(argv, pids)],
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        close_fds=True,
    )


def restart() -> None:
    """Start the updated grove in place of this one (macOS, Linux)."""
    exe = sys.argv[0] if os.path.isabs(sys.argv[0]) and os.path.exists(sys.argv[0]) else shutil.which("grove")
    if not exe:
        print("grove is updated. Run grove to start it.")
        return
    os.execv(exe, [exe, *sys.argv[1:]])


def main(argv: list[str]) -> int:
    """grove update [--check]"""
    if "--check" in argv:
        changes = check(force=True)
        print(f"grove {describe()}")
        if changes is None:
            print("Can't tell whether there's a newer version" + ("" if installed()[0] else " (not installed from GitHub)."))
            return 1
        if not changes:
            print("Up to date.")
            return 0
        print(f"{len(changes)} update{'s' if len(changes) != 1 else ''} on GitHub:")
        for c in changes:
            print(f"  · {c.title}")
        print("Run grove update to install.")
        return 0
    if not installed()[0]:
        print("This grove runs from a source checkout: update it with git pull.")
        return 1
    argv_ = install_argv()
    if argv_ is None:
        print(f"uv isn't on your PATH. Update with the install command:\n  {install_command()}")
        return 1
    if AFTER_EXIT:
        update_after_exit(argv_)
        print("Updating in a new window once grove has closed.")
        return 0
    code = subprocess.call(argv_)
    if code == 0:
        print("grove is updated.")
    return code
