import base64
import os

import pytest


from grove import compat, term


def b64(text: str) -> bytes:
    return base64.b64encode(text.encode()).decode().encode()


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
class Inner(App):
    def on_mount(self):
        self.copy_to_clipboard("copied by grove over there")
        self.set_timer(0.5, self.exit)
Inner().run()
"""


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


