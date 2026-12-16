import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from grove import alf, compat, computer, config, git, tools
from grove.tui.app import GroveApp
from grove.tui.computer import ComputerScreen
from grove.tui.tools import ToolsScreen


async def wait_for(pilot, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        try:
            if cond():
                return True
        except Exception:  # not built yet
            pass
    return False


async def click(pilot, selector):
    """Click once it's laid out: a widget that's only just shown has no size for a moment."""
    assert await wait_for(pilot, lambda: pilot.app.screen.query_one(selector).region.area > 0), f"{selector} never showed"
    await pilot.click(selector)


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


async def test_missing_tools_are_offered_at_start_then_signed_in(env, monkeypatch):
    use_claude_and_watch_ci(env)
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace("check_tools = false", "check_tools = true"))
    here = {"gh": "/bin/gh"}
    monkeypatch.setattr(tools, "find", lambda key: here.get(key))
    monkeypatch.setattr(tools, "signed_in", lambda key: True if key == "gh" else False if key in here else None)
    monkeypatch.setattr(tools, "install_argv", lambda key: ["installer", key])
    app = GroveApp(git.find_repo(env.root))
    ran = []
    app.open_interactive = lambda argv, cwd, label, key=None: ran.append((argv, key))  # type: ignore[method-assign]
    async with app.run_test(size=(140, 44)) as pilot:
        assert await wait_for(
            pilot, lambda: isinstance(app.screen, ToolsScreen) and str(app.screen.query_one("#act-claude").label) == "Install"
        )
        assert "needs Claude Code" in str(app.screen.query_one(".message").render())
        await click(pilot, "#act-claude")
        assert await wait_for(pilot, lambda: bool(ran))
        assert ran == [(["installer", "claude"], "tool:claude")]
        here["claude"] = "/bin/claude"  # the installer worked: now it signs in
        app._after_exit.pop("tool:claude")(0)
        assert await wait_for(pilot, lambda: len(ran) == 2)
        assert ran[1] == (["/bin/claude", "auth", "login"], "tool:claude")
        app._after_exit.pop("tool:claude")(0)  # signed in: the list again
        assert await wait_for(pilot, lambda: isinstance(app.screen, ToolsScreen))
        await click(pilot, "#done")


async def test_dont_ask_again(env, monkeypatch):
    use_claude_and_watch_ci(env)
    monkeypatch.setattr(tools, "find", lambda key: None)
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 44)) as pilot:
        await pilot.pause(0.3)
        app.action_tools(auto=True)
        assert await wait_for(pilot, lambda: isinstance(app.screen, ToolsScreen) and bool(app.screen.query("#never")))
        await click(pilot, "#never")
        await pilot.pause(0.2)
    assert "check_tools = false" in (env.config / "config.toml").read_text()
    assert not config.load_settings().check_tools


def test_the_setup_that_runs_on_the_computer(env):
    script = computer.setup_script()
    assert "GH_APT" not in script and "SESSION_NAME" not in script and "tmux new-session -A -s grove" in script
    if shutil.which("bash") and not compat.IS_WINDOWS:
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
    git.git("remote", "add", "origin", "git@github.com:acme/shop.git", cwd=env.root)
    assert computer.clone_url(env.root) == "https://github.com/acme/shop.git"
    git.git("remote", "set-url", "origin", "https://gitlab.com/acme/shop.git", cwd=env.root)
    assert computer.clone_url(env.root) == "https://gitlab.com/acme/shop.git"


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
            assert "tmux new-session" in (Path(cwd) / argv[2]).read_text()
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


async def test_the_card_and_its_dialog(env, monkeypatch):
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace("alf_ad = false", "alf_ad = true"))
    monkeypatch.delenv("GROVE_ON_ALF", raising=False)
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    monkeypatch.setattr(alf, "signed_in", lambda: True)
    monkeypatch.setattr(computer, "computers", lambda: [{"name": "old-box", "state": "stopped"}])
    app = GroveApp(git.find_repo(env.root))
    ran = []
    app.open_interactive = lambda argv, cwd, label, key=None: ran.append((argv, key))  # type: ignore[method-assign]
    async with app.run_test(size=(140, 44)) as pilot:
        ad = app.query_one("#alf-ad")
        assert await wait_for(pilot, lambda: ad.display)
        assert ad.region.right <= 140 and ad.region.bottom <= 43  # bottom right, above the footer
        await click(pilot, "#ad-setup")
        assert await wait_for(pilot, lambda: isinstance(app.screen, ComputerScreen) and bool(app.screen.existing))
        assert str(app.screen.query_one("#pc-go").label) == "Create it"
        app.screen.query_one("#pc-name").value = "old-box"
        await pilot.pause(0.2)
        assert str(app.screen.query_one("#pc-go").label) == "Open grove on it"
        app.screen.query_one("#pc-name").value = "grove"
        await pilot.pause(0.2)
        await click(pilot, "#pc-go")
        assert await wait_for(pilot, lambda: bool(ran))
        argv, key = ran[0]
        assert argv[1:4] == ["-m", "grove", "_computer"] and argv[-1] == "--create" and key == "alf-computer:grove"
        await click(pilot, "#ad-close")
        await pilot.pause(0.2)
        assert not ad.display
    assert not config.load_settings().alf_ad


@pytest.mark.parametrize("on_alf", [True])
async def test_no_card_on_an_alf_computer(env, monkeypatch, on_alf):
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace("alf_ad = false", "alf_ad = true"))
    monkeypatch.setenv("GROVE_ON_ALF", "1")
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 44)) as pilot:
        await pilot.pause(1.2)
        assert not app.query_one("#alf-ad").display
