"""Deploying to Alf (runalf.com) with its CLI: which alf.toml, and the command for each kind of deploy.

The deploy itself runs in grove's terminal panel, so the CLI's own output and questions show as they
would in a terminal.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

DASHBOARD = "https://runalf.com/app"

MODES = {
    "live": ("Live", "Build it and put it live."),
    "candidate": ("Candidate", "Start the new version beside the live one. Try it, then promote or discard it in the dashboard."),
    "preview": ("Preview", "A copy of the project with its own address, for this branch. It goes away on its own."),
    "plan": ("Plan only", "Show what a deploy would change, and stop."),
}  # fmt: skip


def cli() -> str | None:
    return shutil.which("alf") or shutil.which("smartalfred")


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
