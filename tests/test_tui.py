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


async def click(pilot, selector, **kw):
    """Click once the target is on screen: a slow machine can lay out a new screen late."""

    def ready():
        try:
            w = pilot.app.screen.query_one(selector)
        except Exception:
            return False
        return w.region.area > 0

    assert await wait_for(pilot, ready), f"{selector} never appeared"
    await pilot.pause()
    await pilot.click(selector, **kw)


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
        assert await wait_for(pilot, lambda: isinstance(app.screen, NewWorktreeScreen))
        app.screen.query_one("#name", Input).value = "login page"
        await click(pilot, "#create")
        assert await wait_for(pilot, lambda: app.query_one("#main").current == "detail")
        path = app.current
        assert path.name == "login-page" and path.exists()
        assert git.current_branch(path) == "login-page"

        # add a task and run it
        await click(pilot, "#add-input")
        app.query_one("#add-input", Input).value = "build the login form"
        await pilot.press("enter")
        assert await wait_for(pilot, lambda: [t.title for t in store.load(path).tasks] == ["build the login form"])
        await click(pilot, "#btn-run")
        assert await wait_for(pilot, lambda: store.load(path).tasks[0].status == "done")
        assert await wait_for(pilot, lambda: any(i.task_data.status == "done" for i in app.query(TaskItem)))
        # its output is shown
        assert await wait_for(pilot, lambda: len(app.query_one("#log").lines) > 0)

        # pin it: it moves to the top of the sidebar
        await click(pilot, "#btn-pin")
        assert await wait_for(pilot, lambda: app._sidebar_keys and app._sidebar_keys[0] == path)
        assert store.load(path).pinned

        # overview: card per worktree, quick-add to a chosen worktree
        await pilot.press("v")
        assert await wait_for(pilot, lambda: len(app.query(WtCard)) == 2)
        app.query_one("#ov-wt").value = path
        app.query_one("#ov-input", Input).value = "write tests"
        await click(pilot, "#ov-btn-add")
        assert await wait_for(pilot, lambda: len(store.load(path).tasks) == 2)

        # settings screen opens and closes
        await pilot.press("s")
        assert await wait_for(pilot, lambda: isinstance(app.screen, SettingsScreen))
        await click(pilot, "#close")
        assert await wait_for(pilot, lambda: not isinstance(app.screen, SettingsScreen))


async def test_first_run_asks_for_default_agent(env):
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace('default_agent = "fake"', 'default_agent = ""'))
    # the fake agent's executable is python, which is installed
    repo = git.find_repo(env.root)
    app = GroveApp(repo)
    async with app.run_test(size=(140, 40)) as pilot:
        assert await wait_for(pilot, lambda: isinstance(app.screen, AgentPickerScreen))
        await click(pilot, f"#agent-{app.screen.keys.index('fake')}")
        assert await wait_for(pilot, lambda: not isinstance(app.screen, AgentPickerScreen))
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
        assert await wait_for(pilot, lambda: config.read_tasks(config.global_tasks_path(), "global")[0].enabled is False)
        item = app.screen.query(DefaultItem).first()
        await pilot.click(item, offset=(1, 0))
        assert await wait_for(pilot, lambda: config.read_tasks(config.global_tasks_path(), "global")[0].enabled is True)


async def test_splash_shows_then_gets_out_of_the_way(env):
    from grove.tui.screens import AgentPickerScreen
    from grove.tui.splash import SplashScreen, logo_text

    cfg = env.config / "config.toml"
    text = cfg.read_text().replace("splash = false", "splash = true")
    cfg.write_text(text.replace('default_agent = "fake"', 'default_agent = ""'))
    # the 20 x 20 pixel mark: 2 columns by 1 row per pixel, or half blocks in a small terminal
    lines = logo_text(1.0).plain.split("\n")
    assert len(lines) == 20 and all(len(line) == 40 for line in lines)
    small = logo_text(1.0, scale=1).plain.split("\n")
    assert len(small) == 10 and all(len(line) == 20 for line in small)
    assert logo_text(0.0).plain.strip() == ""
    def lit(text) -> int:
        return sum(len(span.style.split(" on ")[-1]) > 0 for span in text.spans) if text.spans else 0

    assert 0 < lit(logo_text(0.5)) < lit(logo_text(1.0))  # grows, rather than popping in whole

    repo = git.find_repo(env.root)
    app = GroveApp(repo)
    async with app.run_test(size=(140, 40)) as pilot:
        assert await wait_for(pilot, lambda: isinstance(app.screen, SplashScreen))
        await pilot.press("space")  # any key skips it
        assert await wait_for(pilot, lambda: isinstance(app.screen, AgentPickerScreen))  # first run carries on as before

    cfg.write_text(text)
    app = GroveApp(repo)
    async with app.run_test(size=(140, 40)) as pilot:
        assert await wait_for(pilot, lambda: isinstance(app.screen, SplashScreen))
        await pilot.pause(SplashScreen.GROW + SplashScreen.HOLD + 0.5)
        assert not isinstance(app.screen, SplashScreen)
