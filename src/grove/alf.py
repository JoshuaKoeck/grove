"""Deploying to Alf (runalf.com) with its CLI: which alf.toml, and the command for each kind of deploy.

The deploy itself runs in a terminal in grove, so the CLI's own output and questions show as they
would in a terminal.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from . import compat
import tomllib
from dataclasses import dataclass
from pathlib import Path

DASHBOARD = "https://runalf.com/app"
INSTALL_SH = "https://runalf.com/cli.sh"
INSTALL_PS1 = "https://runalf.com/cli.ps1"

MODES = {
    "live": ("Live", "Build it and put it live."),
    "candidate": ("Candidate", "Start the new version beside the live one. Try it, then promote or discard it in the dashboard."),
    "preview": ("Preview", "A copy of the project with its own address, for this branch. It goes away on its own."),
    "plan": ("Plan only", "Show what a deploy would change, and stop."),
}  # fmt: skip


def install_dirs() -> list[Path]:
    """Where Alf's installer puts the CLI, so grove finds it before that folder is on the PATH."""
    dirs = [Path(os.environ["SMARTALFRED_INSTALL_DIR"])] if os.environ.get("SMARTALFRED_INSTALL_DIR") else []
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return dirs + [Path(local) / "Programs" / "smartalfred"]
    return dirs + [Path("/usr/local/bin"), Path.home() / ".local" / "bin"]


def cli() -> str | None:
    """Alf's CLI: smartalfred, or alf, its short name."""
    found = shutil.which("smartalfred") or shutil.which("alf")
    if found:
        return found
    exe = "smartalfred.exe" if os.name == "nt" else "smartalfred"
    for d in install_dirs():
        if (d / exe).is_file() and os.access(d / exe, os.X_OK):
            return str(d / exe)
    return None


def _login_args() -> list[str]:
    """`login` shows a link and a code either way; with no browser here, it doesn't try to open one."""
    return ["login"] + ([] if compat.can_open_browser() else ["--no-browser"])


def login_argv() -> list[str]:
    return [cli() or "alf", *_login_args()]


def install_argv() -> list[str]:
    """Alf's own installer, then `login` (you approve it in a browser). No sudo or admin needed."""
    login = " ".join(_login_args())
    if os.name == "nt":
        script = (
            f"irm {INSTALL_PS1} | iex; "
            "$d = if ($env:SMARTALFRED_INSTALL_DIR) { $env:SMARTALFRED_INSTALL_DIR } "
            "else { Join-Path $env:LOCALAPPDATA 'Programs\\smartalfred' }; "
            f"$e = Join-Path $d 'smartalfred.exe'; if (Test-Path $e) {{ & $e {login} }}"
        )
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script]
    fetch = f"if command -v curl >/dev/null 2>&1; then curl -fsSL {INSTALL_SH}; else wget -qO- {INSTALL_SH}; fi"
    return ["sh", "-c", f"{{ {fetch}; }} | sh -s {login}"]  # the script runs `smartalfred login` once it's in


@dataclass
class Account:
    """Who alf is signed in as, and the organization it uses when alf.toml names none."""

    email: str = ""
    org: str = ""  # its name: Root
    org_slug: str = ""  # root

    def org_label(self, slug: str = "") -> str:
        """An organization as people know it: "Root (root)" for this one, else the slug as written."""
        if slug and slug not in (self.org_slug, self.org):
            return slug
        if self.org and self.org_slug and self.org != self.org_slug:
            return f"{self.org} ({self.org_slug})"
        return self.org or self.org_slug or slug


def parse_whoami(text: str) -> Account:
    """`alf whoami`'s lines: "Signed in as  you@example.com (You)", "Organization  Root (root), as owner".
    (Its --json leaves out which organization is in use.)"""
    acct = Account()
    for line in text.splitlines():
        key, _, rest = line.strip().partition("  ")
        rest = rest.strip()
        if key == "Signed in as":
            acct.email = rest.split(" (")[0]
        elif key == "Organization":
            m = re.match(r"(.+?) \(([^()]+)\)", rest)
            acct.org, acct.org_slug = (m[1], m[2]) if m else (rest.split(",")[0], "")
    return acct


def whoami() -> tuple[bool | None, Account | None]:
    """Is the CLI signed in on this computer, and as whom? None when it can't tell (no CLI, offline, slow)."""
    exe = cli()
    if not exe:
        return None, None
    try:
        r = subprocess.run([exe, "whoami"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    if r.returncode == 0:
        return True, parse_whoami(r.stdout)
    return (False if "not signed in" in (r.stdout + r.stderr).lower() else None), None


def signed_in() -> bool | None:
    return whoami()[0]


@dataclass
class Config:
    path: Path  # the alf.toml
    project: str
    organization: str

    @property
    def folder(self) -> Path:
        return self.path.parent


def configs(folder: Path) -> list[Config]:
    """The alf.toml files in this checkout (git's files, so nothing ignored), the top one first."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", "alf.toml", "*/alf.toml"],
            cwd=folder, capture_output=True, text=True, timeout=10,
        ).stdout
        paths = sorted({folder / p for p in out.splitlines() if p.strip()}, key=lambda p: (len(p.parts), str(p)))
    except (OSError, subprocess.TimeoutExpired):
        paths = [folder / "alf.toml"] if (folder / "alf.toml").exists() else []
    found = []
    for p in paths:
        try:
            data = tomllib.loads(p.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        if "template" in data:
            continue  # a one-click's or a deploy button's file: Alf deploys those from its page, not alf deploy
        found.append(Config(p, str(data.get("project", "")), str(data.get("organization", ""))))
    return found


def deploy_argv(mode: str, message: str = "", preview: str = "") -> list[str]:
    argv = [cli() or "alf", "deploy"]
    if mode == "plan":
        return argv + ["--plan"]
    if mode == "candidate":
        argv.append("--candidate")
    elif mode == "preview":
        argv += ["--preview", preview or "preview"]
    if message.strip():
        argv += ["-m", message.strip()]
    return argv + ["--wait"]


def launch_argv() -> list[str]:
    return [cli() or "alf", "launch"]


MISSING = "has no project called"  # what alf says when alf.toml names a project that isn't there


def missing_projects(configs: list[Config]) -> set[Path]:
    """The alf.toml files whose project isn't on Alf (deleted since, or never made). Empty when it can't tell."""
    exe = cli()
    if not exe:
        return set()
    by_org: dict[str, list[Config]] = {}
    for c in configs:
        if c.project:
            by_org.setdefault(c.organization, []).append(c)
    missing: set[Path] = set()
    for org, cs in by_org.items():
        argv = [exe, "projects", "--json"] + (["--org", org] if org else [])
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=15)
            data = json.loads(r.stdout) if r.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            data = None
        items = data.get("projects", data) if isinstance(data, dict) else data
        if not isinstance(items, list):
            continue  # can't tell: say nothing
        names = {str(p.get(k)) for p in items if isinstance(p, dict) for k in ("slug", "name", "id")}
        missing.update(c.path for c in cs if c.project not in names)
    return missing


def dashboard_url(cfg: Config | None) -> str:
    """The project's page in the dashboard (where candidates are promoted), else the dashboard."""
    exe = cli()
    if not exe or cfg is None or not cfg.project:
        return DASHBOARD
    argv = [exe, "projects", "--json"] + (["--org", cfg.organization] if cfg.organization else [])
    try:
        data = json.loads(subprocess.run(argv, capture_output=True, text=True, timeout=15).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return DASHBOARD
    items = data.get("projects", data) if isinstance(data, dict) else data
    for p in items if isinstance(items, list) else []:
        if cfg.project in (p.get("slug"), p.get("name"), p.get("id")):
            return f"{DASHBOARD}/projects/{p['id']}"
    return DASHBOARD
