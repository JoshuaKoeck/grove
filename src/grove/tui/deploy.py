"""Deploy to Alf: the button's mark, the logo, and the dialog. The deploy runs in the terminal panel."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, RadioButton, RadioSet, Select, Static

from .. import alf, git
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


def mark(word: str = "alf") -> Text:
    """The one-line button: the arch, and a word."""
    return Text.assemble(("▟▙", "bold #a78bfa"), (f" {word}", "bold"))


class DeployScreen(ModalScreen[tuple[Path, list[str], str] | None]):
    """Pick what and how to deploy. Returns (folder, command, label) for the terminal panel."""

    def __init__(self, folder: Path, label: str, mode: str = "live") -> None:
        super().__init__()
        self.folder = folder
        self.folder_label = label
        self.start_mode = mode
        self.configs = alf.configs(folder)

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide deploy-dialog"):
            with Horizontal(id="deploy-head"):
                yield Static(logo(), id="alf-logo")
                with Vertical(id="deploy-title"):
                    yield Label("Deploy to Alf", classes="title")
                    yield Static(Text(f"from {self.folder_label}", style=MUTED))
            if not self.configs:
                yield Static(
                    f"There's no alf.toml in {self.folder_label} yet. Launching puts it on Alf: a project, "
                    "its databases, an alf.toml beside the code, and its first deploy. alf asks what it needs.",
                    classes="message",
                )
                with Horizontal(classes="buttons"):
                    yield Button("Launch on Alf", id="alf-launch", variant="primary")
                    yield Button("Cancel", id="cancel")
                return
            if len(self.configs) > 1:
                yield Label("Which app")
                yield Select(
                    [(self._app_name(c), i) for i, c in enumerate(self.configs)], value=0, allow_blank=False, id="alf-config"
                )
            else:
                yield Static(Text.assemble(("App  ", MUTED), (self._app_name(self.configs[0]), FG)), id="alf-app")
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
        if self.configs:
            self._mode_changed()
            self.query_one("#alf-deploy", Button).focus()
        else:
            self.query_one("#alf-launch", Button).focus()

    def _mode(self) -> str:
        pressed = self.query_one("#alf-mode", RadioSet).pressed_button
        return (pressed.name if pressed else None) or "live"

    @on(RadioSet.Changed, "#alf-mode")
    def _mode_changed(self) -> None:
        mode = self._mode()
        self.query_one("#alf-mode-help", Static).update(alf.MODES[mode][1])
        self.query_one("#alf-preview-box").display = mode == "preview"
        self.query_one("#alf-deploy", Button).label = "Show plan" if mode == "plan" else "Deploy"

    def _config(self) -> alf.Config:
        if len(self.configs) > 1:
            return self.configs[int(self.query_one("#alf-config", Select).value)]  # type: ignore[arg-type]
        return self.configs[0]

    @on(Button.Pressed, "#alf-deploy")
    def _deploy(self) -> None:
        cfg, mode = self._config(), self._mode()
        preview = self.query_one("#alf-preview", Input).value.strip() or "preview"
        argv = alf.deploy_argv(mode, self.query_one("#alf-message", Input).value, preview)
        what = {"live": "", "plan": " (plan)", "candidate": " (candidate)", "preview": f" (preview {preview})"}[mode]
        self.dismiss((cfg.folder, argv, f"alf deploy · {cfg.project or cfg.folder.name}{what}"))

    @on(Button.Pressed, "#alf-launch")
    def _launch(self) -> None:
        self.dismiss((self.folder, alf.launch_argv(), f"alf launch · {self.folder_label}"))

    @on(Button.Pressed, "#alf-dashboard")
    def _dashboard(self) -> None:
        self.open_dashboard(self._config())

    @work(thread=True)
    def open_dashboard(self, cfg: alf.Config | None) -> None:
        import webbrowser

        url = alf.dashboard_url(cfg)
        webbrowser.open(url)
        self.app.call_from_thread(self.notify, f"Opened {url}", timeout=3)

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)
