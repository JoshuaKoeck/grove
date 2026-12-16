import sys
import time

import pytest

from textual import events

from grove import compat, git, term
from grove.tui.app import GroveApp
from grove.tui.terminal import TerminalView, key_bytes

pytestmark = pytest.mark.skipif(not term.supported(), reason="no pseudo-terminal support here")

ECHO = [sys.executable, "-c", "import sys; print('ready', flush=True); print('got', input().strip(), flush=True); input()"]


async def wait_for(pilot, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        if cond():
            return True
    return False


def until(cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_keys_become_what_a_terminal_sends():
    assert key_bytes("enter", "\r", False) == "\r"
    assert key_bytes("up", None, False) == "\x1b[A"
    assert key_bytes("up", None, True) == "\x1bOA"  # the program asked for application cursor keys
    assert key_bytes("ctrl+c", None, False) == "\x03"
    assert key_bytes("ctrl+left", None, False) == "\x1b[1;5D"
    assert key_bytes("shift+enter", None, False) == "\x1b\r"  # a new line in Claude Code's prompt
    assert key_bytes("alt+b", "b", False) == "\x1bb"
    assert key_bytes("a", "a", False) == "a"
    assert key_bytes("question_mark", "?", False) == "?"


def test_screen_keeps_the_main_screen_under_a_full_screen_app():
    screen = term.Screen(20, 3, lambda data: None)
    stream = term.pyte.Stream(screen)
    stream.feed("shell prompt\r\n\x1b[?1049hFULL SCREEN APP\x1b[?1049l")
    assert screen.display[0].rstrip() == "shell prompt"
    assert not screen.alt


def test_shrinking_keeps_what_is_on_screen():
    """Like a terminal: the empty rows under the cursor go first, then the top rows scroll into the scrollback."""
    screen = term.Screen(20, 6, lambda data: None)
    stream = term.pyte.Stream(screen)
    stream.feed("started\r\n")
    screen.resize(5, 20)  # the panel lost a row: nothing's lost
    assert screen.display[0].rstrip() == "started" and screen.cursor.y == 1
    screen.resize(6, 20)
    stream.feed("a\r\nb\r\nc\r\nd\r\ne")  # now the screen's full, the cursor at the bottom
    screen.resize(4, 20)
    assert [l.rstrip() for l in screen.display] == ["b", "c", "d", "e"] and screen.cursor.y == 3
    assert ["".join(ch.data for ch in row.values()).rstrip() for row in screen.history.top] == ["started", "a"]


def test_a_program_runs_in_a_session():
    out = []
    s = term.Session(ECHO, ".", 10, 60, on_exit=out.append)
    assert until(lambda: "ready" in s.text())
    s.write("hello\r")
    assert until(lambda: "got hello" in s.text()), s.text()
    s.write("\r")
    assert until(lambda: not s.alive)
    assert out == [0]


async def test_the_panel_takes_the_keys(env):
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.5)
        app.open_interactive(ECHO, env.root, "echo", "test:echo")
        view = app.terms["test:echo"]
        assert await wait_for(pilot, lambda: view.session is not None and "ready" in view.session.text())
        assert app.focused is view
        for key in "new":  # n is grove's "new worktree": here it's just a letter for the program
            await pilot.press(key)
        await pilot.press("enter")
        assert await wait_for(pilot, lambda: "got new" in view.session.text()), view.session.text()
        assert app.screen is app.screen_stack[0]

        await pilot.press("ctrl+right_square_bracket")  # back to grove
        assert await wait_for(pilot, lambda: not isinstance(app.focused, TerminalView))

        await pilot.click("#term-close")
        assert await wait_for(pilot, lambda: "test:echo" not in app.terms)
        assert app.query_one("#main").current == "overview"


TEXT = [sys.executable, "-c", "print('see /tmp/a-b.txt now'); print('second line', flush=True); input()"]


async def test_select_and_copy(env, monkeypatch):
    copied = []
    monkeypatch.setattr(compat, "copy_text", lambda text: copied.append(text) or True)
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.5)
        app.open_interactive(TEXT, env.root, "text", "test:text")
        view = app.terms["test:text"]
        assert await wait_for(pilot, lambda: view.session is not None and "second line" in view.session.text())

        await pilot.double_click(view, offset=(6, 0))  # a path comes whole
        assert await wait_for(pilot, lambda: copied[-1:] == ["/tmp/a-b.txt"]), copied
        await pilot.triple_click(view, offset=(3, 1))
        assert await wait_for(pilot, lambda: copied[-1:] == ["second line"]), copied

        await pilot.mouse_down(view, offset=(4, 0))  # a drag, from the path to "sec"
        await pilot._post_mouse_events([events.MouseMove], view, offset=(2, 1), button=1)
        await pilot.mouse_up(view, offset=(2, 1))
        assert await wait_for(pilot, lambda: copied[-1:] == ["/tmp/a-b.txt now\nsec"]), copied
        assert view.sel is not None

        await pilot.press("x")  # typing clears it
        assert view.sel is None
