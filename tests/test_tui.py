import asyncio
import time

from textual.widgets import Input, ListView

from grove import config, git
from grove.store import Store
from grove.tui.app import GroveApp
from grove.tui.screens import AgentPickerScreen, NewWorktreeScreen, SettingsScreen
from grove.tui.widgets import TaskItem, WtCard


async def wait_for(pilot, cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        if cond():
            return True
    return False


async def test_full_flow(env):
    repo = git.find_repo(env.root)
    store = Store(repo.state_root)
    app = GroveApp(repo)
    async with app.run_test(size=(160, 45)) as pilot:
        await pilot.pause(0.6)
        # overview shows the main checkout
        assert app.query_one("#main").current == "overview"
        assert len(app.query(WtCard)) == 1

        # create a worktree from the dialog
        await pilot.press("n")
        await pilot.pause(0.2)
        assert isinstance(app.screen, NewWorktreeScreen)
        app.screen.query_one("#name", Input).value = "login page"
        await pilot.click("#create")
        assert await wait_for(pilot, lambda: app.query_one("#main").current == "detail")
        path = app.current
        assert path.name == "login-page" and path.exists()
        assert git.current_branch(path) == "login-page"

        # add a task and run it
        await pilot.click("#add-input")
        app.query_one("#add-input", Input).value = "build the login form"
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert [t.title for t in store.load(path).tasks] == ["build the login form"]
        await pilot.click("#btn-run")
        assert await wait_for(pilot, lambda: store.load(path).tasks[0].status == "done")
        assert await wait_for(pilot, lambda: any(i.task_data.status == "done" for i in app.query(TaskItem)))
        # its output is shown
        assert await wait_for(pilot, lambda: len(app.query_one("#log").lines) > 0)

        # pin it: it moves to the top of the sidebar
        await pilot.click("#btn-pin")
        assert await wait_for(pilot, lambda: app._sidebar_keys and app._sidebar_keys[0] == path)
        assert store.load(path).pinned

        # overview: card per worktree, quick-add to a chosen worktree
        await pilot.press("v")
        assert await wait_for(pilot, lambda: len(app.query(WtCard)) == 2)
        app.query_one("#ov-wt").value = path
        app.query_one("#ov-input", Input).value = "write tests"
        await pilot.click("#ov-btn-add")
        assert await wait_for(pilot, lambda: len(store.load(path).tasks) == 2)

        # settings screen opens and closes
        await pilot.press("s")
        await pilot.pause(0.3)
        assert isinstance(app.screen, SettingsScreen)
        await pilot.click("#close")
        await pilot.pause(0.2)
        assert not isinstance(app.screen, SettingsScreen)


async def test_first_run_asks_for_default_agent(env):
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace('default_agent = "fake"', 'default_agent = ""'))
    # the fake agent's executable is python, which is installed
    repo = git.find_repo(env.root)
    app = GroveApp(repo)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        assert isinstance(app.screen, AgentPickerScreen)
        await pilot.click(f"#agent-{app.screen.keys.index('fake')}")
        await pilot.pause(0.2)
        assert not isinstance(app.screen, AgentPickerScreen)
    assert config.load_settings().default_agent == "fake"


async def test_settings_dot_toggles_default(env):
    env.tasks(
        """
        [[task]]
        name = "Push"
        when = "at_end"
        kind = "shell"
        run = "git push"
        """
    )
    from grove.tui.screens import DefaultItem

    repo = git.find_repo(env.root)
    app = GroveApp(repo)
    async with app.run_test(size=(150, 45)) as pilot:
        await pilot.pause(0.4)
        await pilot.press("s")
        await pilot.pause(0.4)
        item = app.screen.query(DefaultItem).first()
        await pilot.click(item, offset=(1, 0))
        await pilot.pause(0.3)
        assert config.read_tasks(config.global_tasks_path(), "global")[0].enabled is False
        item = app.screen.query(DefaultItem).first()
        await pilot.click(item, offset=(1, 0))
        await pilot.pause(0.3)
        assert config.read_tasks(config.global_tasks_path(), "global")[0].enabled is True
