"""The command-line tools grove runs: whether they're here, and installing and signing in the missing ones.

Every install uses the tool's own official way (its install script, npm, Homebrew or winget), run in
grove's terminal panel so you see it and answer what it asks (a sudo password, say). Nothing here
runs on its own: the Tools dialog offers it, and you click.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import alf, compat, git
from .config import Settings, load_default_tasks


@dataclass(frozen=True)
class Tool:
    key: str
    label: str
    exe: str
    why: str
    docs: str


TOOLS = [
    Tool("claude", "Claude Code", "claude", "an agent for queues and chats", "https://code.claude.com/docs/en/setup"),
    Tool("codex", "Codex", "codex", "an agent for queues and chats", "https://developers.openai.com/codex/cli"),
    Tool("opencode", "OpenCode", "opencode", "an agent for queues and chats", "https://opencode.ai/docs"),
    Tool("gh", "GitHub CLI", "gh", "Watch CI and pull requests", "https://github.com/cli/cli#installation"),
    Tool("alf", "Alf", "alf", "deploys, and Alf computers", "https://runalf.com/docs/cli"),
]
BY_KEY = {t.key: t for t in TOOLS}

# GitHub's own steps for Debian and Ubuntu: its apt repository, then the package.
GH_APT = (
    "(type -p wget >/dev/null || (sudo apt-get update && sudo apt-get install -y wget))"
    " && sudo mkdir -p -m 755 /etc/apt/keyrings"
    " && out=$(mktemp) && wget -nv -O$out https://cli.github.com/packages/githubcli-archive-keyring.gpg"
    " && cat $out | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg > /dev/null"
    " && sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg"
    ' && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg]'
    ' https://cli.github.com/packages stable main" | sudo tee /etc/apt/sources.list.d/github-cli.list > /dev/null'
    " && sudo apt-get update && sudo apt-get install -y gh"
)


def bin_dirs() -> list[Path]:
    """Where installers put programs: folders a new shell would have on PATH, but grove's may not yet."""
    home = Path.home()
    dirs = [home / ".local" / "bin", home / ".opencode" / "bin", home / ".npm-global" / "bin"]
    if compat.IS_WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        dirs += [
            local / "Microsoft" / "WinGet" / "Links",
            Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "GitHub CLI",
            Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "npm",
        ]
    else:
        dirs += [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/home/linuxbrew/.linuxbrew/bin")]
    return dirs + alf.install_dirs()


def refresh_path() -> None:
    """Add those folders to grove's PATH (and so its agents' and tasks'), the ones that exist."""
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    have = {os.path.normcase(os.path.normpath(p)) for p in parts}
    new = []
    for d in bin_dirs():
        norm = os.path.normcase(os.path.normpath(str(d)))
        if norm not in have and d.is_dir():
            have.add(norm)
            new.append(str(d))
    if new:
        os.environ["PATH"] = os.pathsep.join(parts + new)


def find(key: str) -> str | None:
    if key == "alf":
        return alf.cli()
    return shutil.which(BY_KEY[key].exe)


def _shell(script: str) -> list[str]:
    return ["sh", "-c", script]


def _npm(package: str) -> list[str] | None:
    """npm install -g, into ~/.local when npm's own global folder isn't writable (a system Node)."""
    npm = shutil.which("npm")
    if not npm:
        return None
    if compat.IS_WINDOWS:
        return ["cmd", "/c", "npm", "install", "-g", package]
    try:
        prefix = subprocess.run([npm, "prefix", "-g"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        prefix = ""
    if prefix and os.access(prefix, os.W_OK) and os.access(Path(prefix) / "lib", os.W_OK):
        return [npm, "install", "-g", package]
    return [npm, "install", "-g", "--prefix", str(Path.home() / ".local"), package]


def install_argv(key: str) -> list[str] | None:
    """The tool's own way to install it here, or None when there's no way grove knows (see its docs)."""
    win, curl, brew = compat.IS_WINDOWS, shutil.which("curl"), shutil.which("brew")
    if key == "alf":
        return alf.install_argv()
    if key == "claude":
        if win:
            return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                    "irm https://claude.ai/install.ps1 | iex"]
        return _shell("curl -fsSL https://claude.ai/install.sh | bash") if curl else None
    if key == "codex":
        return _npm("@openai/codex") or (["brew", "install", "--cask", "codex"] if brew else None)
    if key == "opencode":
        if win:
            return _npm("opencode-ai")
        return _shell("curl -fsSL https://opencode.ai/install | bash") if curl else _npm("opencode-ai")
    if key == "gh":
        if win:
            return ["winget", "install", "--id", "GitHub.cli", "-e", "--source", "winget"] if shutil.which("winget") else None
        if brew:
            return ["brew", "install", "gh"]
        if shutil.which("apt-get"):
            return _shell(GH_APT)
        if shutil.which("dnf"):
            return _shell("sudo dnf install -y gh")
        return None
    return None


def install_text(argv: list[str]) -> str:
    """The install command as you'd type it."""
    if argv[:2] == ["sh", "-c"]:
        return "the GitHub CLI's apt repository, then apt-get install gh (with sudo)" if argv[2] == GH_APT else argv[2]
    if argv[:1] == ["powershell"]:
        return argv[-1]
    if argv[:2] == ["cmd", "/c"]:
        argv = argv[2:]
    return shlex.join([Path(argv[0]).name, *argv[1:]])


def login_argv(key: str) -> list[str] | None:
    """Signs the tool in (each shows a link and a code where it can't open a browser)."""
    exe = find(key)
    if not exe:
        return None
    return {
        "claude": [exe, "auth", "login"],
        "codex": [exe, "login"],
        "opencode": [exe, "auth", "login"],
        "gh": [exe, "auth", "login"],
        "alf": alf.login_argv() if key == "alf" else None,
    }.get(key)


def signed_in(key: str) -> bool | None:
    """True or False when the tool can say, None when it can't (or isn't here)."""
    if key == "alf":
        return alf.signed_in() if alf.cli() else None
    exe = find(key)
    status = {"claude": ["auth", "status"], "gh": ["auth", "status", "--hostname", "github.com"],
              "codex": ["login", "status"]}.get(key)
    if not exe or not status:
        return None
    try:
        r = subprocess.run([exe, *status], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.returncode == 0


def agent_tool(settings: Settings) -> str | None:
    """The tool behind the default agent, if it's one of these."""
    try:
        exe = Path(shlex.split(settings.agent(None).run)[0]).stem.lower()
    except (ValueError, IndexError):
        return None
    return next((t.key for t in TOOLS if t.exe == exe), None)


def uses_gh(repo: git.Repo) -> bool:
    """A default task needs gh (Watch CI, Open pull request) and the repo is on GitHub."""
    tasks = [t for t in load_default_tasks(repo.state_root) if t.enabled and t.kind == "shell"]
    if not any("ci-wait" in t.run or "gh " in f"{t.run} " for t in tasks):
        return False
    try:
        return "github.com" in git.git("remote", "get-url", "origin", cwd=repo.root, check=True, timeout=10)
    except Exception:
        return False


def needed(settings: Settings, repo: git.Repo) -> list[str]:
    """The tools this repo needs, as grove's set up: the default agent's, and gh when CI is watched."""
    out = [k for k in [agent_tool(settings)] if k]
    if uses_gh(repo):
        out.append("gh")
    return out


def problems(settings: Settings, repo: git.Repo) -> list[str]:
    """What's wrong with the needed ones: missing, or (gh) signed out. Slow-ish: run it off the UI thread."""
    refresh_path()
    out = []
    for key in needed(settings, repo):
        if not find(key):
            out.append(key)
        elif key == "gh" and signed_in("gh") is False:
            out.append(key)
    return out
