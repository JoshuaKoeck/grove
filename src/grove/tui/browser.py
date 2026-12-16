"""Browser ↗: the link to grove's panel (panel.py), with what it shows and who can open it."""

from __future__ import annotations

import os

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from .. import compat
from .theme import MUTED, PRIMARY


class BrowserScreen(ModalScreen[None]):
    def __init__(self, url: str, port: int, shared: bool) -> None:
        super().__init__()
        self.url = url
        self.port = port
        self.shared = shared

    def compose(self) -> ComposeResult:
        over_ssh = bool(os.environ.get("SSH_CONNECTION")) and not self.shared
        with Vertical(id="dialog", classes="wide browser-dialog"):
            yield Label("grove in your browser", classes="title")
            yield Static(
                "A page beside grove that follows the worktree you open here. Preview shows its dev "
                "server, and Files what your agent shows you and the images it made. When the agent "
                "shows you something, the page goes there by itself.",
                classes="message",
            )
            yield Static(Text(self.url, style=f"bold {PRIMARY} underline link {self.url}"), id="browser-link")
            if self.shared:
                note = ("Only people of your Alf organization can open it, signed in; the key in the link "
                        "keeps everyone else out too.")
            elif over_ssh:
                note = (f"grove runs on another machine. To open it here, connect with the port forwarded: "
                        f"ssh -L {self.port}:localhost:{self.port} (and how you connect), then open the link.")
            else:
                note = "It runs on this computer, for you: the key in the link keeps everyone else out."
            yield Static(Text(note, style=MUTED), id="browser-note")
            with Horizontal(classes="buttons"):
                if compat.can_open_browser():
                    yield Button("Open", id="browser-open", variant="primary")
                yield Button("Copy link", id="browser-copy", variant="default" if compat.can_open_browser() else "primary")
                yield Button("Close", id="browser-close")

    @on(Button.Pressed, "#browser-open")
    def open(self) -> None:
        if not compat.open_url(self.url):
            self.copy()
            return
        self.dismiss(None)

    @on(Button.Pressed, "#browser-copy")
    def copy(self) -> None:
        self.app.copy_to_clipboard(self.url)
        self.app.notify("Copied the link to grove's panel", timeout=3)

    @on(Button.Pressed, "#browser-close")
    def close(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)
