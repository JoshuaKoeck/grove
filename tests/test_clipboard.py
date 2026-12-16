import base64
import os
import sys
import time

import pytest

from textual import events
from textual.widgets import Input

from grove import compat, git, term
from grove.config import load_settings
from grove.tui.app import GroveApp
from grove.tui.copycheck import CopyCheck
from grove.tui.screens import NativeSelectScreen


def b64(text: str) -> bytes:
    return base64.b64encode(text.encode()).decode().encode()


async def wait_for(pilot, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        try:
            if cond():
                return True
        except Exception:
            pass
    return False


def test_what_programs_copy_is_found_in_their_output():
    texts, rest = term.clipboard_writes(b"before\x1b]52;c;" + b64("hello") + b"\x07after")
    assert texts == ["hello"] and rest == b""
    texts, rest = term.clipboard_writes(b"\x1b]52;;" + b64("tmux's way") + b"\x1b\\")  # no "c", ST at the end
    assert texts == ["tmux's way"]
    texts, rest = term.clipboard_writes(b"\x1b]52;c;?\x07")  # reading your clipboard: never
    assert texts == [] and rest == b""
    half = b"\x1b]52;c;" + b64("split across reads")
    texts, rest = term.clipboard_writes(b"output " + half[:12])
    assert texts == [] and rest == half[:12]
    texts, rest = term.clipboard_writes(rest + half[12:] + b"\x07")
    assert texts == ["split across reads"] and rest == b""
    texts, rest = term.clipboard_writes(b"output \x1b]5")  # split inside its very start
    assert rest == b"\x1b]5"
    texts, rest = term.clipboard_writes(rest + b"2;c;" + b64("still found") + b"\x07")
    assert texts == ["still found"]
    texts, rest = term.clipboard_writes(b"\x1b]52;c;broken\x1b[0m and more")  # never finished: not kept
    assert texts == [] and rest == b""


def test_osc52_through_gnu_screen(monkeypatch):
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("STY", raising=False)
    assert compat.osc52("hi") == "\x1b]52;c;aGk=\a"
    raw = compat.osc52("x" * 100)
    monkeypatch.setenv("STY", "1234.pts-0.host")
    pieces = compat.osc52("x" * 100).split("\x1b\\")
    assert pieces[-1] == "" and all(p.startswith("\x1bP") and len(p) <= 2 + 76 for p in pieces[:-1])
    assert "".join(p[2:] for p in pieces[:-1]) == raw


@pytest.mark.skipif(compat.IS_WINDOWS, reason="a shell script stands in for tmux")
def test_inside_tmux_its_clipboard_takes_it(monkeypatch, tmp_path):
    log = tmp_path / "tmux.log"
    fake = tmp_path / "tmux"
    fake.write_text(f'#!/bin/sh\necho "$@" > {log}\ncat >> {log}\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("TMUX", raising=False)
    assert not compat.tmux_copy("not in tmux")
    monkeypatch.setenv("TMUX", "/tmp/tmux-501/default,1,0")
    assert compat.tmux_copy("copied in tmux")
    assert log.read_text() == "load-buffer -w -\ncopied in tmux"


INNER = """
from textual.app import App
class Inner(App):
    def on_mount(self):
        self.copy_to_clipboard("copied by grove over there")
        self.set_timer(0.5, self.exit)
Inner().run()
"""


@pytest.mark.skipif(not term.supported() or compat.IS_WINDOWS, reason="needs a POSIX pseudo-terminal")
async def test_a_program_in_the_panel_copies_to_your_clipboard(env, monkeypatch, tmp_path):
    """grove (any Textual app, vim, tmux...) in the panel, as over SSH: what it copies reaches this clipboard."""
    copied = []
    monkeypatch.setattr(compat, "copy_text", lambda text: copied.append(text) or True)
    script = tmp_path / "inner.py"
    script.write_text(INNER)
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.open_interactive([sys.executable, str(script)], env.root, "inner", "test:inner")
        assert await wait_for(pilot, lambda: "copied by grove over there" in copied), copied
        assert app._clipboard == "copied by grove over there"


def test_steps_for_the_terminal_grove_can_tell(monkeypatch):
    for k in ("TERM_PROGRAM", "LC_TERMINAL", "WT_SESSION", "KITTY_WINDOW_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    assert compat.terminal() == "" and compat.copy_steps() == compat.ANY_TERMINAL  # macOS Terminal over SSH, say
    monkeypatch.setenv("LC_TERMINAL", "iTerm2")  # iTerm2 sends it over SSH
    assert compat.terminal() == "iterm2" and "Applications in terminal may access clipboard" in compat.copy_steps()
    monkeypatch.delenv("LC_TERMINAL")
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    assert "can't" in compat.copy_steps()
    monkeypatch.delenv("TERM_PROGRAM")
    monkeypatch.setenv("TERM", "xterm-kitty")
    assert compat.terminal() == "kitty"


def over_ssh(monkeypatch, local_copy=False):
    calls = []
    monkeypatch.setattr(compat, "copy_text", lambda text: calls.append(("local", text)) or local_copy)
    monkeypatch.setattr(compat, "tmux_copy", lambda text: calls.append(("tmux", text)) or False)
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 22 10.0.0.2 22")
    monkeypatch.delenv("STY", raising=False)
    return calls


async def test_every_way_and_a_check_that_stays_until_answered(env, monkeypatch):
    calls = over_ssh(monkeypatch)
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.3)
        written = []
        monkeypatch.setattr(app._driver, "write", lambda data: written.append(data))
        card = app.query_one(CopyCheck)
        assert not card.display
        app.copy_to_clipboard("one")
        assert await wait_for(pilot, lambda: card.display)
        assert written == [compat.osc52("one")] and ("tmux", "one") in calls and ("local", "one") in calls
        assert not [n for n in app._notifications if "F7" in n.message]  # no toast that goes before it's read

        await pilot.pause(2)
        app.copy_to_clipboard("two")
        assert await wait_for(pilot, lambda: card.expected == "two")
        await pilot.pause(1)
        assert card.display  # it doesn't time out: it waits for an answer
        region = card.region
        assert region.right <= 140 and region.bottom <= 40 and region.x > 60  # in the bottom right

        monkeypatch.setattr(app._driver, "_disable_mouse_support", lambda: None, raising=False)
        monkeypatch.setattr(app._driver, "_enable_mouse_support", lambda: None, raising=False)
        await pilot.click("#cc-select")  # select with the terminal instead: the card stays
        assert await wait_for(pilot, lambda: isinstance(app.screen, NativeSelectScreen))
        await pilot.press("x")
        assert await wait_for(pilot, lambda: not isinstance(app.screen, NativeSelectScreen))
        assert card.display

        await pilot.click("#cc-ok")
        assert await wait_for(pilot, lambda: not card.display)
        assert load_settings().copy_checked
        app.copy_to_clipboard("three")
        await pilot.pause(0.5)
        assert not card.display  # answered: not asked again


async def test_pasting_checks_it(env, monkeypatch):
    over_ssh(monkeypatch)
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.3)
        card = app.query_one(CopyCheck)
        app.copy_to_clipboard("git push origin main\nsecond line")
        assert await wait_for(pilot, lambda: card.display)
        paste = app.query_one("#cc-paste", Input)
        result = app.query_one("#cc-result")

        paste.focus()
        paste.post_message(events.Paste("something from before"))
        assert await wait_for(pilot, lambda: "didn't take it" in str(result.render()))
        assert card.display and not load_settings().copy_checked

        paste.value = ""
        await pilot.pause(0.1)
        paste.post_message(events.Paste("git push origin main\nsecond line"))
        assert await wait_for(pilot, lambda: "copying works" in str(result.render()))
        assert await wait_for(pilot, lambda: not card.display)
        assert load_settings().copy_checked


async def test_no_check_where_grove_copies_itself(env, monkeypatch):
    over_ssh(monkeypatch, local_copy=True)  # pbcopy and the like worked
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.3)
        app.copy_to_clipboard("here")
        await pilot.pause(0.5)
        assert not app.query_one(CopyCheck).display


async def test_f7_hands_the_mouse_to_your_terminal(env, monkeypatch):
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        mouse = []
        monkeypatch.setattr(app._driver, "_disable_mouse_support", lambda: mouse.append("off"), raising=False)
        monkeypatch.setattr(app._driver, "_enable_mouse_support", lambda: mouse.append("on"), raising=False)
        await pilot.press("f7")
        assert await wait_for(pilot, lambda: isinstance(app.screen, NativeSelectScreen))
        assert mouse == ["off"]
        await pilot.press("v")  # any key gives it back, and does nothing else
        assert await wait_for(pilot, lambda: not isinstance(app.screen, NativeSelectScreen))
        assert mouse == ["off", "on"]
