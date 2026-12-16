import subprocess
import sys
import time
import types

import pytest

from grove import actions, alf, config, git, term
from grove.tui.app import ALF_SETUP, GroveApp
from grove.tui.deploy import LOGO, DeployScreen, logo


async def wait_for(pilot, cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        if cond():
            return True
    return False


async def click(pilot, selector):
    def ready():
        try:
            return pilot.app.screen.query_one(selector).region.area > 0
        except Exception:
            return False

    assert await wait_for(pilot, ready), f"{selector} never appeared"
    await pilot.pause()
    await pilot.click(selector)


def add_alf_toml(root, where="app"):
    (root / where).mkdir()
    (root / where / "alf.toml").write_text('project = "shop"\norganization = "acme"\n')
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "alf"], cwd=root, check=True)


def test_logo():
    lines = logo().plain.split("\n")
    assert len(lines) == (len(LOGO) + 1) // 2 and {len(line) for line in lines} == {len(LOGO[0])}


def test_finds_alf_toml_and_builds_commands(env):
    add_alf_toml(env.root)
    [cfg] = alf.configs(env.root)
    assert (cfg.project, cfg.organization, cfg.folder) == ("shop", "acme", env.root / "app")
    assert alf.deploy_argv("live")[1:] == ["deploy", "--wait"]
    assert alf.deploy_argv("candidate", "try it")[1:] == ["deploy", "--candidate", "-m", "try it", "--wait"]
    assert alf.deploy_argv("preview", preview="login")[1:] == ["deploy", "--preview", "login", "--wait"]
    assert alf.deploy_argv("plan")[1:] == ["deploy", "--plan"]


async def test_deploy_a_worktree_to_its_own_preview(env, monkeypatch):
    add_alf_toml(env.root)
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    monkeypatch.setattr(alf, "signed_in", lambda: True)
    repo = git.find_repo(env.root)
    wt = actions.create_worktree(repo, config.load_settings(), "login page", "main", "fake", [])
    app = GroveApp(repo)
    ran = []
    app.open_interactive = lambda argv, cwd, label, key=None: ran.append((argv, cwd, key))  # type: ignore[method-assign]
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(wt)
        await click(pilot, "#btn-deploy")
        assert await wait_for(pilot, lambda: isinstance(app.screen, DeployScreen))
        assert app.screen.query_one("#alf-preview").value == "login-page"
        await click(pilot, "#alf-deploy")
        assert await wait_for(pilot, lambda: bool(ran))
    argv, cwd, key = ran[0]
    assert argv == ["alf", "deploy", "--preview", "login-page", "--wait"]
    assert cwd == wt / "app" and key == f"alf:{wt / 'app'}"


def test_finds_the_cli_where_its_installer_puts_it(tmp_path, monkeypatch):
    monkeypatch.setattr(alf, "shutil", types.SimpleNamespace(which=lambda name: None))  # not on the PATH
    monkeypatch.setenv("SMARTALFRED_INSTALL_DIR", str(tmp_path))
    assert alf.install_dirs()[0] == tmp_path  # where it was told to go, before the usual places
    exe = tmp_path / ("smartalfred.exe" if sys.platform == "win32" else "smartalfred")
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    assert alf.cli() == str(exe)
    assert "login" in alf.install_argv()[-1]


async def test_signed_out_offers_to_sign_in(env, monkeypatch):
    add_alf_toml(env.root)
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    monkeypatch.setattr(alf, "signed_in", lambda: False)
    app = GroveApp(git.find_repo(env.root))
    ran = []
    app.open_interactive = lambda argv, cwd, label, key=None: ran.append((argv, key))  # type: ignore[method-assign]
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        await click(pilot, "#btn-alf")
        await click(pilot, "#alf-login")
        assert await wait_for(pilot, lambda: bool(ran))
    assert ran == [(alf.login_argv(), ALF_SETUP)]


@pytest.mark.skipif(not term.supported(), reason="no pseudo-terminal support here")
async def test_without_alf_it_installs_it_then_carries_on(env, tmp_path, monkeypatch):
    """The button's there with no alf installed; Install alf runs the installer in the panel, then the dialog is back."""
    add_alf_toml(env.root)
    bin_dir = tmp_path / "bin"
    monkeypatch.setattr(alf, "shutil", types.SimpleNamespace(which=lambda name: None))
    monkeypatch.setattr(alf, "install_dirs", lambda: [bin_dir])
    monkeypatch.setattr(alf, "signed_in", lambda: True)
    exe = bin_dir / ("smartalfred.exe" if sys.platform == "win32" else "smartalfred")
    installer = (
        "import os, pathlib; p = pathlib.Path(%r); p.parent.mkdir(parents=True); "
        "p.write_text('#!/bin/sh\\n'); os.chmod(p, 0o755); print('Installed', flush=True)" % str(exe)
    )
    monkeypatch.setattr(alf, "install_argv", lambda: [sys.executable, "-c", installer])
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        assert app.query_one("#btn-alf").display
        await click(pilot, "#btn-alf")
        assert await wait_for(pilot, lambda: isinstance(app.screen, DeployScreen))
        assert app.screen.state == "install"
        await click(pilot, "#alf-install")
        assert await wait_for(pilot, lambda: ALF_SETUP in app.terms)
        assert await wait_for(
            pilot, lambda: isinstance(app.screen, DeployScreen) and bool(app.screen.query("#alf-deploy")), timeout=20
        )
        assert app.screen.state == "deploy"
        assert exe.exists() and "Installed" in app.terms[ALF_SETUP].session.text()


async def test_a_deleted_project_can_be_made_again(env, monkeypatch):
    add_alf_toml(env.root)
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    monkeypatch.setattr(alf, "signed_in", lambda: True)
    monkeypatch.setattr(alf, "missing_projects", lambda configs: {c.path for c in configs})
    app = GroveApp(git.find_repo(env.root))
    ran = []
    app.open_interactive = lambda argv, cwd, label, key=None: ran.append((argv, cwd))  # type: ignore[method-assign]
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        await click(pilot, "#btn-alf")
        assert await wait_for(pilot, lambda: str(app.screen.query_one("#alf-deploy").label) == "Create it again")
        assert "shop isn't on Alf anymore" in str(app.screen.query_one("#alf-missing").render())
        await click(pilot, "#alf-deploy")
        assert await wait_for(pilot, lambda: bool(ran))
    assert ran == [(["alf", "launch"], env.root / "app")]


def test_no_browser_shows_the_link(monkeypatch):
    from grove import compat

    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 22 10.0.0.2 22")
    monkeypatch.setattr(alf, "cli", lambda: "alf")
    assert not compat.can_open_browser() and not compat.open_url("https://runalf.com")
    assert alf.login_argv() == ["alf", "login", "--no-browser"]
    assert alf.install_argv()[-1].endswith("login --no-browser") or "login --no-browser" in alf.install_argv()[-1]
