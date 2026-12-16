"""grove on an Alf computer: a Linux machine of your own on Alf, kept until you delete it.

`grove _computer NAME` (what the dialog runs, in a terminal in grove) makes the computer if asked,
copies SETUP over and runs it there over `alf ssh`. SETUP installs what's missing (tmux, grove,
and for a GitHub repo the GitHub CLI, signed in), clones this repo, starts grove's server in a tmux
session called grove (so it keeps going: close the tab, shut the laptop), adds the repository to it,
and prints grove's link (Alf shares grove's ports: an https address only your organization opens).
Running it again skips what's done.

A computer from the "Deploy on Alf" button (computer/alf.toml) gets tmux, gh and grove when it's
made, and a line in ~/.bashrc that runs `grove _computer-start` at each login: the first time it
asks which repository (unless the deploy form had one) and runs SETUP; later, SETUP finds grove up
and just prints its link. Either way the login ends in a shell.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from . import alf, git

SESSION = "grove"
SAVED = ".grove-repo"  # in the computer's home: the folder grove works in there
ASK = (
    "Which repository should grove work on? Its address (https://github.com/you/app, or you/app),\n"
    "or Enter for a new, empty one: "
)
SIZES = ["xs", "s", "m", "l", "xl", "2xl", "3xl"]
DOCS = "https://runalf.com/docs/computers"

SETUP = r"""#!/usr/bin/env bash
# grove's setup on an Alf computer (written by grove; safe to run again).
set -u
url="${1:-}"; dir="${2:-repo}"
export PATH="$HOME/.local/bin:$PATH"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

if ! command -v tmux >/dev/null; then
  say "Installing tmux"
  sudo apt-get update -qq && sudo apt-get install -y -qq tmux
fi
if ! command -v grove >/dev/null; then
  say "Installing grove"
  curl -LsSf https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.sh | sh
fi

if [ ! -d "$dir/.git" ]; then
  case "$url" in
    *github.com*)
      if ! command -v gh >/dev/null; then
        say "Installing the GitHub CLI"
        GH_APT
      fi
      if ! gh auth status --hostname github.com >/dev/null 2>&1; then
        say "Sign in to GitHub, so this computer can clone the repo and push"
        gh auth login --hostname github.com --git-protocol https --web && gh auth setup-git
      fi
      ;;
  esac
  if [ -n "$url" ]; then
    say "Cloning $url"
    git clone "$url" "$dir" || { say "Couldn't clone it. Here's a shell: open grove on this computer again to try again"; exec bash -l; }
  else
    mkdir -p "$dir" && git -C "$dir" init -q
  fi
fi

# Commits need a name: GitHub's, with its private noreply address, when there's none yet.
if [ -z "$(git config --global user.email)" ] && command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
  git config --global user.name "$(gh api user --jq '.name // .login')"
  git config --global user.email "$(gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"')"
fi

cd "$dir" || exit 1
export GROVE_ON_ALF=1
if grove url >/dev/null 2>&1; then
  grove "$PWD" --no-open >/dev/null  # this repository, in grove's list
else
  say "Starting grove, in tmux so it keeps running after you disconnect"
  tmux kill-session -t SESSION_NAME 2>/dev/null  # an older grove (the one that ran in the terminal)
  tmux new-session -d -s SESSION_NAME -c "$PWD" "GROVE_ON_ALF=1 grove . --no-open; exec bash -l"
fi
say "grove's link (Alf shares it for your organization: a few seconds)"
if link=$(grove url --wait); then
  printf '\n  Open grove in your browser:\n\n    \033[1;4m%s\033[0m\n\n' "$link"
  echo "  It runs in tmux here (tmux attach -t SESSION_NAME shows it; grove stop stops it)."
else
  echo "  grove didn't start: tmux attach -t SESSION_NAME shows why."
fi
if [ -n "${GROVE_SHELL:-}" ]; then exec bash -l; fi
"""


def setup_script() -> str:
    from .tools import GH_APT

    return SETUP.replace("GH_APT", GH_APT).replace("SESSION_NAME", SESSION)


def https_url(url: str) -> str:
    """A repository's address as a computer can clone it: GitHub over HTTPS (your SSH keys aren't
    there), and you/app taken as GitHub's."""
    url = url.strip()
    m = re.match(r"^(?:ssh://)?git@github\.com[:/](.+?)(?:\.git)?/?$", url)
    if m:
        return f"https://github.com/{m.group(1)}.git"
    if re.fullmatch(r"[\w.-]+/[\w.-]+", url):
        return f"https://github.com/{url.removesuffix('.git')}.git"
    return url


def clone_url(repo_root: Path) -> str:
    """origin, as a computer can clone it."""
    try:
        url = git.git("remote", "get-url", "origin", cwd=repo_root, timeout=10).strip()
    except Exception:
        return ""
    return https_url(url)


def repo_name(url: str) -> str:
    """The folder a clone of url goes in."""
    name = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1].removesuffix(".git") if url else ""
    return re.sub(r"[^A-Za-z0-9._-]", "-", name).strip(".-") or "project"


def start(argv: list[str]) -> int:
    """`grove _computer-start`: what each login runs on a computer from grove's deploy button. The
    first time, which repository (GROVE_REPO from the deploy form, or asked), then SETUP: GitHub,
    the clone, grove in tmux, its link. Later logins just print the link. Then a shell."""
    home = Path.home()
    saved = home / SAVED
    folder = None
    try:
        p = Path(saved.read_text(encoding="utf-8").strip())
        if (p / ".git").exists():
            folder = p
    except OSError:
        pass
    url = ""
    if folder is None:
        url = https_url(os.environ.get("GROVE_REPO", ""))
        if not url and sys.stdin.isatty():
            try:
                url = https_url(input(ASK))
            except (EOFError, KeyboardInterrupt):
                print()
                return 1
        folder = home / repo_name(url)
        saved.write_text(str(folder), encoding="utf-8")
    os.environ["GROVE_SHELL"] = "1"  # after the link: this login's shell
    os.execvp("bash", ["bash", "-c", setup_script(), "grove-setup", url, str(folder)])
    return 0  # not reached: bash took over


def computers() -> list[dict] | None:
    """Your Alf computers (name, state, ...), or None when alf can't say."""
    exe = alf.cli()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "computers", "--json"], capture_output=True, text=True, timeout=20)
        data = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    items = data.get("computers", data) if isinstance(data, dict) else data
    return [c for c in items if isinstance(c, dict)] if isinstance(items, list) else None


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name))


def run(name: str, size: str, create: bool, repo_root: Path) -> int:
    """Make the computer if asked, then grove on it, in this terminal."""
    exe = alf.cli()
    if not exe:
        print("alf isn't installed here: grove's Deploy button installs it.")
        return 1
    if create:
        print(f"Making the Alf computer {name} ({size}), kept until you delete it…", flush=True)
        r = subprocess.run([exe, "computer", "create", name, "--size", size, "--keep"])
        if r.returncode:
            return r.returncode
    with tempfile.TemporaryDirectory() as tmp:
        # A relative path: alf cp would read C:\... as a computer called C.
        (Path(tmp) / "grove-setup.sh").write_bytes(setup_script().encode())
        r = subprocess.run([exe, "cp", "grove-setup.sh", f"{name}:grove-setup.sh"], cwd=tmp)
        if r.returncode:
            return r.returncode
    url = clone_url(repo_root)
    remote = "bash grove-setup.sh " + shlex.join([url, repo_root.name])
    print(f"Setting up grove on {name}…", flush=True)
    return subprocess.run([exe, "ssh", name, "-t", remote]).returncode


def main(argv: list[str]) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="grove _computer")
    p.add_argument("name")
    p.add_argument("--size", default="m", choices=SIZES)
    p.add_argument("--create", action="store_true")
    p.add_argument("--repo", default=".")
    a = p.parse_args(argv)
    return run(a.name, a.size, a.create, git.find_repo(a.repo).root)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
