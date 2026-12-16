"""grove on an Alf computer: the card in the bottom right, and the dialog that sets it up."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from .. import alf, computer
from .deploy import Run, logo, mark
from .theme import FG, MUTED

AD_WIDTH, AD_HEIGHT = 46, 8


class AlfAd(Vertical):
    """Grove can run on an Alf computer, and stay up. Its buttons are handled by the app."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="ad-head"):
            yield Static(mark("grove, always on"), id="ad-title")
            yield Button("✕", id="ad-close", compact=True, classes="chip ghost icon", tooltip="Don't show this again")
        yield Static(
            "Run grove on an Alf computer: it stays up until you delete it, so your agents keep working "
            "while your laptop sleeps.",
            id="ad-text",
        )
        with Horizontal(id="ad-buttons"):
            yield Button("Set it up", id="ad-setup", compact=True, classes="chip primary")
            yield Button("Learn more ↗", id="ad-more", compact=True, classes="chip ghost")


class ComputerRun(NamedTuple):
    name: str
    size: str
    create: bool


class ComputerScreen(ModalScreen["ComputerRun | Run | None"]):
    """Make an Alf computer (or pick yours) and open grove on it. Signs alf in, or installs it, first."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, repo_root: Path) -> None:
        super().__init__()
        self.repo_root = repo_root
        self.state = "install" if alf.cli() is None else "ready"
        self.existing: dict[str, dict] = {}
        self.url = computer.clone_url(repo_root)

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide deploy-dialog"):
            with Horizontal(id="deploy-head"):
                yield Static(logo(), id="alf-logo")
                with Vertical(id="deploy-title"):
                    yield Label("grove on an Alf computer", classes="title")
                    yield Static(Text("always on, and there from anywhere", style=MUTED))
            if self.state != "ready":
                yield Static(self._message(), classes="message")
                with Horizontal(classes="buttons"):
                    label = "Install alf" if self.state == "install" else "Sign in"
                    yield Button(label, id=f"pc-{self.state}", variant="primary")
                    yield Button("Cancel", id="cancel")
                return
            yield Static(
                "An Alf computer is a Linux machine of your own, kept until you delete it. grove runs there in "
                "tmux, so your queues keep going with this laptop shut. Open it again from here, or from any "
                "computer with alf ssh <name> -t tmux attach -t grove. It's billed by its size, for the hours "
                "it runs (runalf.com/pricing).",
                classes="message",
            )
            with Grid(classes="two-col"):
                with Vertical():
                    yield Label("Computer")
                    yield Input(value="grove", id="pc-name", restrict=r"[a-z0-9-]*", max_length=40)
                with Vertical():
                    yield Label("Size")
                    yield Select(
                        [(("m · 1 GB, 1 core (Alf's default)" if s == "m" else s), s) for s in computer.SIZES],
                        value="m", allow_blank=False, id="pc-size",
                    )
            yield Static("", id="pc-note", classes="muted")
            with Horizontal(classes="buttons"):
                yield Button("Create it", id="pc-go", variant="primary")
                yield Button("Learn more ↗", id="pc-more")
                yield Button("Cancel", id="cancel")

    def _message(self) -> str:
        if self.state == "install":
            return ("This uses Alf's command-line tool, which isn't on this computer yet. Install alf runs "
                    "Alf's installer from runalf.com (no sudo needed) and signs you in, then this comes back.")
        return ("alf isn't signed in on this computer. Sign in shows a link and a code: approve it in any "
                "browser where you're signed in to Alf.")

    def on_mount(self) -> None:
        if not self.children:
            return
        if self.state == "ready":
            self._update()
            self._load()
        self.query_one("Button").focus()

    @work(thread=True, exit_on_error=False)
    def _load(self) -> None:
        if alf.signed_in() is False:
            self.app.call_from_thread(self._show_login)
            return
        found = computer.computers()
        self.app.call_from_thread(self._loaded, found)

    async def _show_login(self) -> None:
        if self.is_attached:
            self.state = "login"
            await self.recompose()
            self.query_one("#pc-login").focus()

    def _loaded(self, found: list[dict] | None) -> None:
        if self.is_attached and self.state == "ready":
            self.existing = {str(c.get("name") or c.get("slug")): c for c in found or []}
            self._update()

    @on(Input.Changed, "#pc-name")
    def _update(self) -> None:
        if self.state != "ready":
            return
        name = self.query_one("#pc-name", Input).value.strip()
        have = self.existing.get(name)
        go = self.query_one("#pc-go", Button)
        self.query_one("#pc-size", Select).disabled = have is not None
        repo = Text(self.url or "no origin: an empty repo there", style=FG if self.url else MUTED)
        if not computer.valid_name(name):
            note = Text("A name: lowercase letters, digits and dashes", style=MUTED)
            go.disabled = True
        elif have is not None:
            state = str(have.get("state") or "")
            note = Text.assemble(("You have this one", FG), (f" ({state})" if state else "", MUTED),
                                 (". Open sets up what's missing and attaches to grove there.\nRepo: ", MUTED), repo)
            go.disabled = False
        else:
            gh = "a GitHub sign-in to clone and push, " if "github.com" in self.url else ""
            note = Text.assemble((f"A new computer. Then: tmux and grove, {gh}and grove started there.\nRepo: ",
                                  MUTED), repo)
            go.disabled = False
        go.label = "Open grove on it" if have is not None else "Create it"
        self.query_one("#pc-note", Static).update(note)

    @on(Button.Pressed, "#pc-go")
    def _go(self) -> None:
        name = self.query_one("#pc-name", Input).value.strip()
        size = str(self.query_one("#pc-size", Select).value)
        self.dismiss(ComputerRun(name, size, name not in self.existing))

    @on(Input.Submitted, "#pc-name")
    def _submitted(self) -> None:
        if not self.query_one("#pc-go", Button).disabled:
            self._go()

    @on(Button.Pressed, "#pc-install")
    def _install(self) -> None:
        self.dismiss(Run(self.repo_root, alf.install_argv(), "Install alf", "setup"))

    @on(Button.Pressed, "#pc-login")
    def _login(self) -> None:
        self.dismiss(Run(self.repo_root, alf.login_argv(), "Sign in to Alf", "setup"))

    @on(Button.Pressed, "#pc-more")
    def _more(self) -> None:
        from .deploy import open_link

        open_link(self.app, computer.DOCS)

    @on(Button.Pressed, "#cancel")
    def action_close(self) -> None:
        self.dismiss(None)
