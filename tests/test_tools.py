import os
import shutil
import subprocess
from pathlib import Path

import pytest

from grove import alf, compat, computer, config, git, tools


def fake_which(monkeypatch, *have):
    monkeypatch.setattr(tools.shutil, "which", lambda name: f"/usr/bin/{name}" if name in have else None)


def use_claude_and_watch_ci(env):
    """The default agent is Claude Code, Watch CI is on, and origin is on GitHub."""
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace('default_agent = "fake"', 'default_agent = "claude"'))
    env.tasks('[[task]]\nname = "Watch CI"\nwhen = "at_end"\nkind = "shell"\nrun = "grove ci-wait"\n')
    git.git("remote", "add", "origin", "git@github.com:acme/shop.git", cwd=env.root)


def test_each_tool_installs_its_own_way(monkeypatch):
    monkeypatch.setattr(compat, "IS_WINDOWS", False)
    fake_which(monkeypatch, "curl", "brew")
    assert tools.install_argv("claude") == ["sh", "-c", "curl -fsSL https://claude.ai/install.sh | bash"]
    assert tools.install_argv("opencode") == ["sh", "-c", "curl -fsSL https://opencode.ai/install | bash"]
    assert tools.install_argv("gh") == ["brew", "install", "gh"]
    assert tools.install_argv("codex") == ["brew", "install", "--cask", "codex"]  # no npm here
    fake_which(monkeypatch, "curl", "apt-get")
    assert tools.install_argv("gh") == ["sh", "-c", tools.GH_APT]
    assert "apt-get install gh" in tools.install_text(tools.install_argv("gh"))
    fake_which(monkeypatch)
    assert tools.install_argv("claude") is None and tools.install_argv("gh") is None  # docs instead

    monkeypatch.setattr(compat, "IS_WINDOWS", True)
    fake_which(monkeypatch, "winget", "npm")
    assert tools.install_argv("claude")[-1] == "irm https://claude.ai/install.ps1 | iex"
    assert tools.install_argv("gh")[:4] == ["winget", "install", "--id", "GitHub.cli"]
    assert tools.install_argv("codex") == ["cmd", "/c", "npm", "install", "-g", "@openai/codex"]
    assert tools.install_text(tools.install_argv("codex")) == "npm install -g @openai/codex"


def test_npm_installs_into_your_home_when_its_global_folder_isnt_yours(monkeypatch, tmp_path):
    monkeypatch.setattr(compat, "IS_WINDOWS", False)
    fake_which(monkeypatch, "npm")
    system = tmp_path / "usr"
    (system / "lib").mkdir(parents=True)
    monkeypatch.setattr(tools.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, f"{system}\n", ""))
    assert tools.install_argv("codex") == ["/usr/bin/npm", "install", "-g", "@openai/codex"]
    monkeypatch.setattr(tools.os, "access", lambda path, mode: False)
    argv = tools.install_argv("codex")
    assert argv[3:5] == ["--prefix", str(Path.home() / ".local")]


def test_new_install_folders_join_the_path(monkeypatch, tmp_path):
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    monkeypatch.setattr(tools.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join(["/somewhere"]))
    tools.refresh_path()
    tools.refresh_path()  # once only
    parts = os.environ["PATH"].split(os.pathsep)
    assert parts[0] == "/somewhere" and parts.count(str(tmp_path / ".local" / "bin")) == 1


def test_what_this_repo_needs(env, monkeypatch):
    repo = git.find_repo(env.root)
    assert tools.needed(config.load_settings(), repo) == []  # a custom agent, no CI watched
    use_claude_and_watch_ci(env)
    settings = config.load_settings()
    assert tools.needed(settings, repo) == ["claude", "gh"]
    monkeypatch.setattr(tools, "find", lambda key: None if key == "claude" else f"/bin/{key}")
    monkeypatch.setattr(tools, "signed_in", lambda key: False)
    assert tools.problems(settings, repo) == ["claude", "gh"]  # missing; gh signed out
    monkeypatch.setattr(tools, "find", lambda key: f"/bin/{key}")
    monkeypatch.setattr(tools, "signed_in", lambda key: True)
    assert tools.problems(settings, repo) == []


def test_the_setup_that_runs_on_the_computer(env):
    script = computer.setup_script()
    assert "GH_APT" not in script and "SESSION_NAME" not in script
    assert "tmux new-session -d -s grove" in script and "grove url --wait" in script  # grove's server, then its link
    if shutil.which("bash") and not compat.IS_WINDOWS:
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
    git.git("remote", "add", "origin", "git@github.com:acme/shop.git", cwd=env.root)
    assert computer.clone_url(env.root) == "https://github.com/acme/shop.git"
    git.git("remote", "set-url", "origin", "https://gitlab.com/acme/shop.git", cwd=env.root)
    assert computer.clone_url(env.root) == "https://gitlab.com/acme/shop.git"


@pytest.mark.skipif(not shutil.which("bash") or compat.IS_WINDOWS, reason="the computer runs bash")
def test_the_setup_starts_grove_once_and_gives_its_link(env, tmp_path):
    """On the computer: grove's server in tmux (an older grove there makes way), this repository in
    its list, and the link printed. Run again, grove is up: just the repository and the link."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "calls.txt"
    up = tmp_path / "up"
    (bin_ / "tmux").write_text(f'#!/bin/sh\necho "tmux $*" >> "{log}"\n[ "$1" = new-session ] && touch "{up}"\nexit 0\n')
    (bin_ / "grove").write_text(
        f'#!/bin/sh\necho "grove $*" >> "{log}"\n'
        f'if [ "$1" = url ]; then [ -e "{up}" ] && echo "https://grove-x--7300.example.com/?k=KEY" && exit 0; exit 1; fi\n'
    )
    (bin_ / "gh").write_text("#!/bin/sh\nexit 1\n")  # not signed in
    for f in bin_.iterdir():
        f.chmod(0o755)
    home = tmp_path / "home"  # its own: the script puts ~/.local/bin first, and this computer may have a grove there
    home.mkdir()
    run = lambda: subprocess.run(  # noqa: E731
        ["bash", "-c", computer.setup_script(), "grove-setup", "", str(env.root)],
        env={**os.environ, "HOME": str(home), "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True, text=True)

    r = run()
    calls = log.read_text().splitlines()
    assert r.returncode == 0, r.stderr
    assert "tmux kill-session -t grove" in calls
    assert any(c.startswith("tmux new-session -d -s grove") and "grove . --no-open" in c for c in calls)
    assert "https://grove-x--7300.example.com/?k=KEY" in r.stdout

    log.write_text("")
    r = run()
    calls = log.read_text().splitlines()
    assert not any(c.startswith("tmux") for c in calls)  # it's up: left alone
    assert f"grove {env.root} --no-open" in calls and "?k=KEY" in r.stdout


def test_making_a_computer_and_opening_grove_on_it(env, monkeypatch):
    git.git("remote", "add", "origin", "git@github.com:acme/shop.git", cwd=env.root)
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    calls = []
    real_run = subprocess.run

    def run(argv, cwd=None, **kw):
        if argv[0] != "alf":  # git
            return real_run(argv, cwd=cwd, **kw)
        calls.append(argv)
        if argv[1] == "cp":
            assert "tmux new-session -d" in (Path(cwd) / argv[2]).read_text()
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(computer.subprocess, "run", run)
    assert computer.main(["grove", "--size", "l", "--create", "--repo", str(env.root)]) == 0
    assert calls == [
        ["alf", "computer", "create", "grove", "--size", "l", "--keep"],
        ["alf", "cp", "grove-setup.sh", "grove:grove-setup.sh"],
        ["alf", "ssh", "grove", "-t", f"bash grove-setup.sh https://github.com/acme/shop.git {env.root.name}"],
    ]
    calls.clear()
    assert computer.main(["grove", "--repo", str(env.root)]) == 0  # Open: no create
    assert [c[1] for c in calls] == ["cp", "ssh"]


