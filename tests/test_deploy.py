import subprocess
import time

from grove import actions, alf, config, git
from grove.tui.app import GroveApp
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


async def test_no_alf_no_buttons(env, monkeypatch):
    monkeypatch.setattr(alf, "cli", lambda: None)
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        assert not app.query_one("#btn-alf").display and not app.query_one("#btn-deploy").display
