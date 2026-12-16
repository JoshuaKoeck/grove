"""The Tools dialog: what grove runs, whether it's here and signed in, and buttons to install or sign in."""

from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from .. import git, tools
from ..config import Settings
from .theme import FG, MUTED, PRIMARY
from .theme import RUNNING as AMBER


class ToolsScreen(ModalScreen["tuple[str, str] | str | None"]):
    """Returns (tool, "install" | "login"), "never" (don't ask at start again), or None."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, repo: git.Repo, settings: Settings, auto: bool = False) -> None:
        super().__init__()
        self.repo, self.settings, self.auto = repo, settings, auto
        tools.refresh_path()
        self.needed = tools.needed(settings, repo)
        self.default = tools.agent_tool(settings)
        self.found = {t.key: tools.find(t.key) for t in tools.TOOLS}
        self.install = {t.key: tools.install_argv(t.key) for t in tools.TOOLS if not self.found[t.key]}
        self.signed: dict[str, bool | None] = {}
        self.actions: dict[str, str] = {}  # tool -> what its button does: install, login or docs

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide tools-dialog"):
            yield Label("Tools grove uses", classes="title")
            if self.auto:
                missing = [tools.BY_KEY[k].label for k in self.needed if not self.found.get(k)]
                if missing:
                    intro = (f"grove needs {' and '.join(missing)} for this repo, as it's set up. Install runs "
                             "the official installer in the panel, then signs it in.")
                elif "gh" in self.needed:
                    intro = ("Watch CI and pull requests use the GitHub CLI, and it isn't signed in here. "
                             "Sign in runs gh auth login in the panel.")
                else:
                    intro = "What grove runs, and whether it's here."
            else:
                intro = ("What grove runs, and whether it's here. Install runs each one's official installer "
                         "in the panel (you see it, and answer what it asks), then signs it in.")
            yield Static(intro, classes="message")
            with VerticalScroll(id="tool-rows"):
                for t in tools.TOOLS:
                    with Horizontal(classes="tool-row", id=f"row-{t.key}"):
                        yield Static("", classes="tool-icon", id=f"icon-{t.key}")
                        with Vertical(classes="tool-text"):
                            yield Static("", id=f"name-{t.key}")
                            yield Static("", classes="tool-state", id=f"state-{t.key}")
                        yield Button("", id=f"act-{t.key}", compact=True, classes="chip")
            with Horizontal(classes="buttons"):
                yield Button("Done", id="done", variant="primary")
                if self.auto:
                    yield Button("Don't ask at start", id="never",
                                 tooltip="Settings → Tools still has them (check_tools in config.toml)")

    def on_mount(self) -> None:
        for t in tools.TOOLS:
            self._show(t.key)
            if self.found[t.key]:
                self._check(t.key)

    @work(thread=True)
    def _check(self, key: str) -> None:
        signed = tools.signed_in(key)
        self.app.call_from_thread(self._signed, key, signed)

    def _signed(self, key: str, signed: bool | None) -> None:
        if self.is_attached:
            self.signed[key] = signed
            self._show(key)

    def _show(self, key: str) -> None:
        t = tools.BY_KEY[key]
        need = key in self.needed
        why = "your default agent" if key == self.default else t.why
        name = Text.assemble((t.label, f"bold {FG}"), (f"  {why}", MUTED))
        if need:
            problem = not self.found[key] or self.signed.get(key) is False
            name.append("  needed here", style=AMBER if problem else MUTED)
        self.query_one(f"#name-{key}", Static).update(name)
        icon, state, button = self._state(key)
        self.query_one(f"#icon-{key}", Static).update(icon)
        self.query_one(f"#state-{key}", Static).update(state)
        btn = self.query_one(f"#act-{key}", Button)
        btn.display = bool(button)
        if button:
            label, action, tip = button
            btn.label, btn.tooltip = label, tip
            self.actions[key] = action
            btn.set_class(need, "primary")

    def _state(self, key: str) -> tuple[Text, Text, tuple[str, str, str] | None]:
        t = tools.BY_KEY[key]
        if self.found[key]:
            signed = self.signed.get(key)
            if signed is False:
                login = tools.login_argv(key)
                text = Text("installed, not signed in", style=AMBER)
                return Text(" ✓ ", style=AMBER), text, ("Sign in", "login", tools.install_text(login)) if login else None
            text = Text("installed" + ("  ·  signed in" if signed else ""), style=MUTED)
            return Text(" ✓ ", style=PRIMARY), text, None
        argv = self.install.get(key)
        icon = Text(" ✕ ", style=AMBER) if key in self.needed else Text(" · ", style=MUTED)
        if argv is None:
            return icon, Text(f"not here; no installer grove knows for this system: {t.docs}", style=MUTED), (
                "How ↗", "docs", t.docs)
        cmd = tools.install_text(argv)
        return icon, Text(f"not here  ·  {cmd}", style=MUTED, overflow="ellipsis", no_wrap=True), (
            "Install", "install", cmd)

    @on(Button.Pressed, ".tool-row Button")
    def _act(self, event: Button.Pressed) -> None:
        key = (event.button.id or "").removeprefix("act-")
        action = self.actions.get(key, "")
        if not action:
            return
        if action == "docs":
            from .deploy import open_link

            open_link(self.app, tools.BY_KEY[key].docs)
            return
        self.dismiss((key, action))

    @on(Button.Pressed, "#never")
    def _never(self) -> None:
        self.dismiss("never")

    @on(Button.Pressed, "#done")
    def action_close(self) -> None:
        self.dismiss(None)
