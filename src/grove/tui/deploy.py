"""Deploy to Alf: the button's mark, the logo, and the dialog. The deploy runs in the terminal panel."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import NamedTuple

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, RadioButton, RadioSet, Select, Static

from .. import alf, compat, git
from .theme import FG, MUTED

# Alf's colours: the arch's pink → violet → indigo, its floor, the wordmark
ARCH = [(0.0, (0xF0, 0xAB, 0xFC)), (0.45, (0xA7, 0x8B, 0xFA)), (1.0, (0x63, 0x66, 0xF1))]
FLOOR = "#c4b5fd"
WORD = "#eef0f6"

# The mark as pixels: A arch, F floor, W the letters a, l, f. Two pixel rows make one text row.
LOGO = [
    "..AAA............WW...WWWW",
    ".AAAAA...........WW..WWWWW",
    ".AAAAA...........WW..WW...",
    ".AAAAA....WWWWW..WW.WWWWW.",
    ".AAAAA...WW..WW..WW.WWWWW.",
    ".AAAAA..WW...WW..WW..WW...",
    ".AAAAA..WW...WW..WW..WW...",
    ".AAAAA..WW...WW..WW..WW...",
    ".AAAAA...WW..WW..WW..WW...",
    ".AAAAA....WWWWW..WW..WW...",
    "FFFFFFF...................",
]


def _arch(t: float) -> str:
    for (t0, c0), (t1, c1) in zip(ARCH, ARCH[1:]):
        if t <= t1:
            k = (t - t0) / (t1 - t0)
            return "#" + "".join(f"{round(a + (b - a) * k):02x}" for a, b in zip(c0, c1))
    return "#6366f1"


def _pixel(ch: str, y: int) -> str | None:
    if ch == "A":
        return _arch(y / 9)
    return {"F": FLOOR, "W": WORD}.get(ch)


def logo() -> Text:
    """Alf's logo in half blocks (26 x 6)."""
    out = Text()
    for y in range(0, len(LOGO), 2):
        for x in range(len(LOGO[0])):
            top = _pixel(LOGO[y][x], y)
            bottom = _pixel(LOGO[y + 1][x], y + 1) if y + 1 < len(LOGO) else None
            if top and bottom:
                out.append("▀", style=f"{top} on {bottom}") if top != bottom else out.append(" ", style=f"on {top}")
            elif top:
                out.append("▀", style=top)
            elif bottom:
                out.append("▄", style=bottom)
            else:
                out.append(" ")
        if y + 2 < len(LOGO):
            out.append("\n")
    return out


def open_link(app, url: str) -> None:
    """Open a link in the browser; with none here (SSH, a sandbox), copy it and show it. Any thread."""
    opened = compat.open_url(url)
    if not opened:
        compat.copy_text(url)

    def tell() -> None:
        if opened:
            app.notify(f"Opened {url}", timeout=3)
        else:
            app.copy_to_clipboard(url)
            app.notify(f"No browser to open it in here. The link (copied):\n{url}", timeout=30)

    if threading.get_ident() == app._thread_id:
        tell()
    else:
        app.call_from_thread(tell)


def mark(word: str = "alf") -> Text:
    """The one-line button: the arch, and a word."""
    return Text.assemble(("▟▙", "bold #a78bfa"), (f" {word}", "bold"))


class Run(NamedTuple):
    """What the dialog asks grove to run in the terminal panel."""

    folder: Path
    argv: list[str]
    label: str
    kind: str = "deploy"  # deploy, launch, or setup (installing the CLI or signing it in)


class DeployScreen(ModalScreen[Run | None]):
    """Pick what and how to deploy. With no CLI yet it offers to install it, signed out to sign in,
    and with no alf.toml to launch the app on Alf."""

    def __init__(self, folder: Path, label: str, mode: str = "live") -> None:
        super().__init__()
        self.folder = folder
        self.folder_label = label
        self.start_mode = mode
        self.configs = alf.configs(folder)
        self.state = "install" if alf.cli() is None else "deploy" if self.configs else "launch"
        self.missing: set[Path] = set()  # alf.toml files whose project isn't on Alf anymore

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide deploy-dialog"):
            with Horizontal(id="deploy-head"):
                yield Static(logo(), id="alf-logo")
                with Vertical(id="deploy-title"):
                    yield Label("Deploy to Alf", classes="title")
                    yield Static(Text(f"from {self.folder_label}", style=MUTED))
            if self.state != "deploy":
                yield Static(self._message(), classes="message", id="alf-message-text")
                with Horizontal(classes="buttons"):
                    button = {"install": "Install alf", "login": "Sign in", "launch": "Launch on Alf"}[self.state]
                    yield Button(button, id=f"alf-{self.state}", variant="primary")
                    yield Button("Cancel", id="cancel")
                return
            if len(self.configs) > 1:
                yield Label("Which app")
                yield Select(
                    [(self._app_name(c), i) for i, c in enumerate(self.configs)], value=0, allow_blank=False, id="alf-config"
                )
            else:
                yield Static(Text.assemble(("App  ", MUTED), (self._app_name(self.configs[0]), FG)), id="alf-app")
            yield Static("", id="alf-missing", classes="message")
            with Vertical(id="deploy-form"):
                yield Label("How")
                with RadioSet(id="alf-mode"):
                    for key, (title, _) in alf.MODES.items():
                        yield RadioButton(title, value=key == self.start_mode, name=key)
                yield Static("", id="alf-mode-help", classes="muted")
                with Grid(classes="two-col"):
                    with Vertical():
                        yield Label("Message (optional)")
                        yield Input(placeholder="the last commit's subject", id="alf-message")
                    with Vertical(id="alf-preview-box"):
                        yield Label("Preview name")
                        yield Input(value=self._preview_name(), id="alf-preview")
            with Horizontal(classes="buttons"):
                yield Button("Deploy", id="alf-deploy", variant="primary")
                yield Button("Dashboard ↗", id="alf-dashboard", tooltip="Where candidates are promoted or discarded")
                yield Button("Cancel", id="cancel")

    def _message(self) -> str:
        if self.state == "install":
            return (
                "Deploying uses Alf's command-line tool, which isn't on this computer yet. Install alf runs "
                "Alf's installer from runalf.com (no sudo needed), then signs you in: it shows a link and a "
                "code to approve in any browser where you're signed in to Alf. It runs in the panel below, "
                "and this comes back when it's done."
            )
        if self.state == "login":
            return ("alf isn't signed in on this computer. Sign in shows a link and a code: approve it in any "
                    "browser where you're signed in to Alf (it opens one for you when it can).")
        return (
            f"There's no alf.toml in {self.folder_label} yet. Launching puts it on Alf: a project, "
            "its databases, an alf.toml beside the code, and its first deploy. alf asks what it needs."
        )

    def _app_name(self, c: alf.Config) -> str:
        try:
            where = c.path.relative_to(self.folder).as_posix()
        except ValueError:
            where = str(c.path)
        return f"{c.project or '?'}  ·  {where}"

    def _preview_name(self) -> str:
        branch = git.current_branch(self.folder) or "preview"
        return git.slugify(branch.split("/")[-1])[:30] or "preview"

    def on_mount(self) -> None:
        if not self.children:
            return  # closed before it was built (grove quitting)
        self._ready()
        if self.state != "install":
            self._check_signed_in()

    def _ready(self) -> None:
        if self.state == "deploy":
            self._mode_changed()
        self.query_one(f"#alf-{self.state}", Button).focus()

    @work(thread=True, exit_on_error=False)
    def _check_signed_in(self) -> None:
        if alf.signed_in() is False:
            self.app.call_from_thread(self._show_login)
            return
        if self.state == "deploy":
            missing = alf.missing_projects(self.configs)
            if missing:
                self.app.call_from_thread(self._set_missing, missing)

    def _set_missing(self, missing: set[Path]) -> None:
        if self.is_attached and self.state == "deploy":
            self.missing = missing
            self._mode_changed()

    def _is_missing(self) -> bool:
        return self.state == "deploy" and self._config().path in self.missing

    async def _show_login(self) -> None:
        if not self.is_attached:
            return
        self.state = "login"
        await self.recompose()
        self._ready()

    def _mode(self) -> str:
        pressed = self.query_one("#alf-mode", RadioSet).pressed_button
        return (pressed.name if pressed else None) or "live"

    @on(RadioSet.Changed, "#alf-mode")
    @on(Select.Changed, "#alf-config")
    def _mode_changed(self) -> None:
        mode = self._mode()
        self.query_one("#alf-mode-help", Static).update(alf.MODES[mode][1])
        self.query_one("#alf-preview-box").display = mode == "preview"
        missing = self._is_missing()
        note = self.query_one("#alf-missing", Static)
        note.display = missing
        if missing:
            cfg = self._config()
            note.update(
                f"{cfg.project} isn't on Alf anymore: it was deleted, or alf.toml names another organization. "
                "Create it again sets it up from what alf.toml describes (alf launch), and deploys it."
            )
        self.query_one("#deploy-form").display = not missing
        label = "Create it again" if missing else "Show plan" if mode == "plan" else "Deploy"
        self.query_one("#alf-deploy", Button).label = label

    def _config(self) -> alf.Config:
        if len(self.configs) > 1:
            return self.configs[int(self.query_one("#alf-config", Select).value)]  # type: ignore[arg-type]
        return self.configs[0]

    @on(Button.Pressed, "#alf-deploy")
    def _deploy(self) -> None:
        cfg, mode = self._config(), self._mode()
        if self._is_missing():
            self.dismiss(Run(cfg.folder, alf.launch_argv(), f"alf launch · {cfg.project}", "launch"))
            return
        preview = self.query_one("#alf-preview", Input).value.strip() or "preview"
        argv = alf.deploy_argv(mode, self.query_one("#alf-message", Input).value, preview)
        what = {"live": "", "plan": " (plan)", "candidate": " (candidate)", "preview": f" (preview {preview})"}[mode]
        self.dismiss(Run(cfg.folder, argv, f"alf deploy · {cfg.project or cfg.folder.name}{what}"))

    @on(Button.Pressed, "#alf-launch")
    def _launch(self) -> None:
        self.dismiss(Run(self.folder, alf.launch_argv(), f"alf launch · {self.folder_label}", "launch"))

    @on(Button.Pressed, "#alf-install")
    def _install(self) -> None:
        self.dismiss(Run(self.folder, alf.install_argv(), "Installing alf", "setup"))

    @on(Button.Pressed, "#alf-login")
    def _login(self) -> None:
        self.dismiss(Run(self.folder, alf.login_argv(), "Signing alf in", "setup"))

    @on(Button.Pressed, "#alf-dashboard")
    def _dashboard(self) -> None:
        self.open_dashboard(self._config())

    @work(thread=True)
    def open_dashboard(self, cfg: alf.Config | None) -> None:
        open_link(self.app, alf.dashboard_url(cfg))

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)
