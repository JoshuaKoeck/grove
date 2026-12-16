"""The grove TUI."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.actions import SkipAction
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.containers import Horizontal, ItemGrid, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    ContentSwitcher,
    Footer,
    Input,
    Label,
    ListView,
    RichLog,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from .. import actions, alf, approvals, chats, compat, computer, config, git, recommend, runner, term, tools, update
from ..chats import Chats
from ..config import load_default_tasks, load_settings
from ..formatters import MD, plain
from ..store import DONE, FAILED, PENDING, RUNNING, SKIPPED, Store, WtState
from .screens import (
    AgentPickerScreen,
    ChatScreen,
    ConfirmScreen,
    HelpScreen,
    NewWorktreeScreen,
    RemoveWorktreeScreen,
    SettingsScreen,
    TaskEditScreen,
    UpdateScreen,
)
from .theme import BRAND, ERROR, ERROR_BG, FAINT, FG, GROVE_THEME, MUTED, NEUTRAL_BG, PRIMARY, PRIMARY_BG, RUNNING_BG, STAR
from .theme import RUNNING as AMBER
from .splash import SplashScreen
from .asks import AskCard
from .deploy import DeployScreen, Run, mark as alf_mark, open_link
from .terminal import TerminalView
from .computer import AD_HEIGHT, AD_WIDTH, AlfAd, ComputerRun, ComputerScreen
from .tools import ToolsScreen
from .screens import NativeSelectScreen
from .copycheck import CopyCheck
from .diffview import Changes, DiffScreen, DiffView, load_changes
from .recommend import RecommendScreen
from .browser import BrowserScreen
from ..panel import Panel, load_shown
from .widgets import PIN, ChatRow, TaskItem, WorktreeItem, WtCard, WtView, markdown_view, pill

KIND_SHORT = [("Prompt", "prompt"), ("Shell", "shell")]
GUI_EDITORS = {"cursor", "code", "code-insiders", "zed", "subl", "windsurf", "idea", "webstorm", "pycharm", "fleet", "mate"}


def last_line(path: Path) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 4096))
            data = f.read().decode(errors="replace")
    except OSError:
        return ""
    for line in reversed(data.splitlines()):
        line = plain(line).strip()
        if line and not line.startswith("──"):
            return line[:200]
    return ""


class Hint(Static):
    """A line of text that opens settings when clicked."""

    def on_click(self) -> None:
        self.app.action_settings()  # type: ignore[attr-defined]


ALF_SETUP = "alf-setup"  # the terminal session installing alf or signing it in


@dataclass
class DiffRange:
    """One choice in the Changes tab's picker."""

    key: str
    label: str
    start: str
    end: str
    title: str


class GroveApp(App[None]):
    CSS_PATH = "app.tcss"
    TITLE = "grove"

    BINDINGS = [
        Binding("v", "overview", "Overview"),
        Binding("n", "new_worktree", "New worktree"),
        Binding("a", "focus_add", "Add task"),
        Binding("r", "run", "Run"),
        Binding("p", "pause", "Pause"),
        Binding("x", "stop", "Stop"),
        Binding("c", "chat", "Chat"),
        Binding("o", "open_chat", "Open agent"),
        Binding("t", "shell", "Shell", show=False),
        Binding("e", "editor", "Editor", show=False),
        Binding("P", "pin", "Pin"),
        Binding("b", "browser", "Browser"),
        Binding("s", "settings", "Settings"),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit", "Quit"),
        Binding("f7", "native_select", "Select with your terminal", show=False, priority=True),
    ]

    def __init__(self, repo: git.Repo) -> None:
        super().__init__()
        self.repo = repo
        self.settings = load_settings()
        self.store = Store(repo.state_root)
        self.chats = Chats(repo.state_root)
        self.updates: list[update.Change] = []
        self.terms: dict[str, TerminalView] = {}
        self.term_current: str | None = None
        self._term_n = 0
        self._alf_after_setup: Path | None = None  # the folder to deploy once alf is set up
        self._after_exit: dict = {}  # terminal key -> what to do when it ends (called with its exit code)
        self._chat_restarted: set[str] = set()  # chats started afresh after "No conversation found"
        self._chat_sig: object = None
        self.wts: list[git.Worktree] = []
        self.states: dict[Path, WtState] = {}
        self.alive: dict[Path, bool] = {}
        self.views: dict[Path, WtView] = {}
        self.gstatus: dict[Path, git.Status] = {}
        self.current: Path | None = None
        self.frame = 0
        self.ticks = 0
        self.follow = True
        self.log_pick: str | None = None  # task picked by the user
        self.log_shown: str | None = None  # task whose log is on screen
        self.log_offset = 0
        self.log_partial = ""
        self.log_md: list[str] = []  # the agent's Markdown, until its block is whole
        self._suggestion_files: list[str] = []  # agents' suggestions waiting (recommend.py)
        self.web: Panel | None = None  # grove in your browser (panel.py)
        self._shown_at = time.time()  # what agents showed you, up to when it's been told
        self._sidebar_keys: list[Path] = []
        self._queue_keys: list[str] = []
        self._card_keys: list[Path] = []
        self._ticking = False
        self._tick_again = False
        self._header_sig: object = None
        self._diff_for: Path | None = None
        self._diff_keys: dict[Path, str] = {}  # the changes you picked to see, per worktree
        self._diff_key_shown = ""
        self._diff_options: list[tuple[str, str]] = []
        self._diff_changes: Changes | None = None

    # ------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        agent_opts = [(a.label, a.key) for a in self.settings.agents.values()]
        with Horizontal(id="topbar"):
            yield Label(Text("grove", style=f"bold {BRAND}"), id="brand")
            yield Label(self.repo.name, id="repo-name")
            yield Static("", id="pills")
            yield Button("↑ Update", id="btn-update", compact=True, classes="chip success",
                         tooltip="A newer grove is out")
            yield Button("✨ Suggestions", id="btn-suggestions", compact=True, classes="chip warning",
                         tooltip="Your agent suggested changes to grove's tasks or settings: see them and pick")
            yield Button("Browser ↗", id="btn-browser", compact=True, classes="chip ghost",
                         tooltip="grove in your browser: this worktree's dev server, and what your agent shows you")
            yield Button(alf_mark(), id="btn-alf", compact=True, classes="chip ghost alf",
                         tooltip="Deploy to Alf: live, as a candidate, or to a preview")
            yield Button("Settings", id="btn-settings", compact=True, classes="chip ghost")
            yield Button("Help", id="btn-help", compact=True, classes="chip ghost")
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Button("◫  Overview", id="btn-overview", classes="nav -current", compact=True)
                with Horizontal(id="chats-head"):
                    yield Label("CHATS", classes="section")
                    yield Static("", classes="spacer")
                    yield Button("+", id="btn-add-chat", compact=True, classes="chip ghost icon",
                                 tooltip="New chat in the main checkout")
                yield Vertical(id="chat-list")
                yield Label("WORKTREES", id="wt-count", classes="section")
                yield ListView(id="wt-list", initial_index=None)
                yield Button("+  New worktree", id="btn-new", compact=True, classes="chip primary wide")
            with ContentSwitcher(id="main", initial="overview"):
                with Vertical(id="overview"):
                    with Horizontal(id="ov-head"):
                        yield Label("Overview", classes="page-title")
                        yield Static("", id="ov-sub")
                    with Horizontal(id="ov-add", classes="input-box"):
                        yield Label("+", classes="box-glyph")
                        yield Input(placeholder="Describe a task and press Enter", id="ov-input")
                        yield Select([], prompt="worktree", id="ov-wt", compact=True)
                        yield Select(KIND_SHORT, value="prompt", allow_blank=False, id="ov-kind", compact=True)
                        yield Button("Add", id="ov-btn-add", compact=True, classes="chip primary")
                    with VerticalScroll(id="ov-scroll"):
                        yield ItemGrid(id="ov-grid", min_column_width=46, stretch_height=False)
                    with Horizontal(id="ov-foot"):
                        yield Hint("", id="ov-hint")
                        yield Button("✨ Recommend for this repo", id="ov-recommend", compact=True, classes="chip ghost",
                                     tooltip="Your agent looks at this repository (reading only) and suggests default "
                                             "tasks and settings for it: its install, tests, CI. You pick what to apply.")
                with Vertical(id="term"):
                    with Horizontal(id="term-head"):
                        yield Label("", id="term-title", classes="page-title")
                        yield Static("", id="term-state")
                        yield Static("", classes="spacer")
                        hint = Static("ctrl+] leaves", id="term-hint")
                        hint.tooltip = "Click outside or press ctrl+] to get back to grove. Scroll up for earlier output."
                        yield hint
                        yield Button("⌶ Select", id="term-select", compact=True, classes="chip ghost",
                                     tooltip="Hand the mouse to your terminal, to select and copy with it (F7, fn+F7 on a Mac; any key "
                                             "gives it back). For when copying doesn't reach your clipboard, as over SSH")
                        yield Button("Dashboard ↗", id="term-dashboard", compact=True, classes="chip",
                                     tooltip="The project in Alf's dashboard: promote or discard a candidate there")
                        yield Button("↻ Restart", id="term-restart", compact=True, classes="chip")
                        yield Button("■ Stop", id="term-stop", compact=True, classes="chip danger",
                                     tooltip="End the program (like closing its terminal window)")
                        yield Button("✕ Close", id="term-close", compact=True, classes="chip ghost",
                                     tooltip="End it if it's running, and close this page")
                    yield Vertical(id="term-stack")
                with Vertical(id="detail"):
                    with Horizontal(id="title-row"):
                        yield Label("", id="wt-title", classes="page-title")
                        yield Static("", id="wt-meta")
                        yield Select(agent_opts, allow_blank=False, id="agent-select", compact=True)
                        yield Select([(f"Access: {v}", k) for k, v in config.ACCESS.items()], allow_blank=False,
                                     id="access-select", compact=True)
                        yield Button("↺ Fresh start", id="btn-new-chat", compact=True, classes="chip ghost",
                                     tooltip="The next queued prompt starts a new conversation")
                        yield Button("☆", id="btn-pin", compact=True, classes="chip ghost icon")
                        yield Button("✕", id="btn-remove", compact=True, classes="chip ghost icon danger-hover",
                                     tooltip="Remove this worktree")
                    with Horizontal(id="actions"):
                        yield Button("▶ Run", id="btn-run", compact=True, classes="chip success")
                        yield Button("‖ Pause", id="btn-pause", compact=True, classes="chip",
                                     tooltip="Finish the current task, then stop")
                        yield Button("■ Stop", id="btn-stop", compact=True, classes="chip danger",
                                     tooltip="Kill the current task now")
                        yield Static("", classes="sep")
                        yield Button("Open agent", id="btn-chat", compact=True, classes="chip primary",
                                     tooltip="Open the agent here, continuing the queue's conversation")
                        yield Button("Shell", id="btn-shell", compact=True, classes="chip")
                        yield Button("Editor", id="btn-editor", compact=True, classes="chip")
                        yield Button(alf_mark("Deploy"), id="btn-deploy", compact=True, classes="chip",
                                     tooltip="Deploy this worktree to Alf: to a preview of its own, as a candidate, or live")
                    yield VerticalScroll(id="asks")
                    with Horizontal(id="work"):
                        with Vertical(id="queue-pane"):
                            with Horizontal(classes="pane-head"):
                                yield Label("QUEUE", id="queue-title", classes="section")
                                yield Static("", classes="spacer")
                                yield Button("↑", id="t-up", compact=True, classes="chip ghost icon", tooltip="Move up")
                                yield Button("↓", id="t-down", compact=True, classes="chip ghost icon", tooltip="Move down")
                                yield Button("↻", id="t-retry", compact=True, classes="chip ghost icon", tooltip="Retry")
                                yield Button("⤼", id="t-skip", compact=True, classes="chip ghost icon", tooltip="Skip")
                                yield Button("✎", id="t-edit", compact=True, classes="chip ghost icon", tooltip="Edit")
                                yield Button("✕", id="t-remove", compact=True, classes="chip ghost icon",
                                             tooltip="Remove from queue")
                                yield Button("Clear", id="t-clear", compact=True, classes="chip ghost",
                                             tooltip="Remove finished tasks")
                            yield ListView(id="queue", initial_index=None)
                            yield Static("Nothing queued yet. Describe a task below.", id="queue-empty")
                            yield Hint("", id="defaults-hint")
                            with Horizontal(id="hold-bar"):
                                yield Static("", id="hold-text")
                                yield Button("✓ Done adding", id="btn-done", compact=True, classes="chip")
                            with Horizontal(id="add-bar", classes="input-box"):
                                yield Label("+", classes="box-glyph")
                                yield Input(placeholder="Add a task…", id="add-input")
                                yield Select(KIND_SHORT, value="prompt", allow_blank=False, id="add-kind", compact=True)
                                yield Button("⤢", id="btn-expand", compact=True, classes="chip ghost icon",
                                             tooltip="Write a longer task")
                                yield Button("Add", id="btn-add", compact=True, classes="chip primary")
                        with TabbedContent(id="right", initial="tab-output"):
                            with TabPane("Output", id="tab-output"):
                                with Horizontal(classes="pane-bar"):
                                    yield Static("", id="output-title")
                                    yield Button("⟲ Follow running", id="btn-follow", compact=True, classes="chip ghost")
                                yield RichLog(id="log", wrap=True, max_lines=5000, min_width=20)
                            with TabPane("Changes", id="tab-diff"):
                                with Horizontal(classes="pane-bar"):
                                    yield Select([("Changes since…", "")], id="diff-since", compact=True,
                                                 allow_blank=False,
                                                 tooltip="Which changes: this branch's, since before your tasks here, "
                                                         "or one task's own")
                                    yield Button("⤢", id="btn-diff-large", compact=True, classes="chip ghost",
                                                 tooltip="Full screen")
                                    yield Button("Refresh", id="btn-diff-refresh", compact=True, classes="chip ghost")
                                yield DiffView(id="diff")
        yield Footer(compact=True)
        yield AlfAd(id="alf-ad")
        yield CopyCheck(id="copy-check")

    def on_mount(self) -> None:
        self.register_theme(GROVE_THEME)
        self.theme = "grove"
        tools.refresh_path()
        self.query_one("#alf-ad").display = False
        self.query_one("#copy-check").display = False
        self._place_ad()
        self.scan_worktrees()
        if self.settings.panel:
            self.web = Panel(self.repo, self.settings.panel_port)
            try:
                started = self.web.start()
            except Exception:
                started = False
            if not started:
                self.web = None
        here = Path.cwd().resolve()
        self.current = next(
            (w.path for w in self.wts if here == w.path or w.path in here.parents),
            self.wts[0].path if self.wts else None,
        )
        self.set_interval(0.5, self.tick)
        self.refresh_git_status()
        self.set_interval(5, self.refresh_git_status)
        self.call_after_refresh(self.tick)
        running = sum(1 for w in self.wts if self.store.runner_alive(w.path))
        if running:
            self.notify(f"{running} queue(s) already running in the background", timeout=4)
        self.query_one("#btn-update").display = False
        self.query_one("#btn-suggestions").display = False
        if self.settings.check_updates:
            self.check_updates()
            self.set_interval(update.CHECK_EVERY, self.check_updates)
        if self.settings.splash:
            self.push_screen(SplashScreen(), callback=lambda _: self.after_splash())
        else:
            self.after_splash()

    def after_splash(self) -> None:
        if self.settings.needs_agent_choice:
            self.call_after_refresh(self.ask_default_agent, True)
        else:
            self.check_tools()

    # ------------------------------------------------------------ tools

    @work(thread=True, exclusive=True, group="tools")
    def check_tools(self) -> None:
        """At start: offer to install (or sign in) what this repo needs and doesn't have."""
        if not self.settings.check_tools:
            return
        if tools.problems(self.settings, self.repo):
            self.call_from_thread(self._offer_tools)

    def _offer_tools(self, tries: int = 0) -> None:
        if isinstance(self.screen, ModalScreen) or self.screen is not self.screen_stack[0]:
            if tries < 60:  # after whatever's open now
                self.set_timer(1, lambda: self._offer_tools(tries + 1))
            return
        self.action_tools(auto=True)

    def action_tools(self, auto: bool = False) -> None:
        self.push_screen(ToolsScreen(self.repo, self.settings, auto=auto), self._tools_chosen)

    def _tools_chosen(self, result: "tuple[str, str] | str | None") -> None:
        if result == "never":
            config.set_setting("check_tools", False)
            self.settings = load_settings()
            self.notify("grove won't ask at start. Settings → Tools has them.", timeout=5)
            return
        if not isinstance(result, tuple):
            return
        key, action = result
        tool = tools.BY_KEY[key]
        argv = tools.install_argv(key) if action == "install" else tools.login_argv(key)
        if not argv:
            self.notify(f"No way to {action} {tool.label} here that grove knows: {tool.docs}", severity="warning")
            return
        term_key = ALF_SETUP if key == "alf" else f"tool:{key}"
        label = f"Install {tool.label}" if action == "install" else f"Sign in · {tool.label}"
        signs_in = action == "install" and key != "alf"  # alf's installer signs in itself
        self._after_exit[term_key] = lambda code: self._tool_ended(key, term_key, code, signs_in)
        self.open_interactive(argv, self.repo.root, label, term_key)

    def _tool_ended(self, key: str, term_key: str, code: int | None, then_sign_in: bool) -> None:
        tools.refresh_path()
        if then_sign_in and not code and tools.find(key):
            self._sign_in_after_install(key, term_key)
        else:
            self._back_to_tools()

    @work(thread=True, group="tools-login")
    def _sign_in_after_install(self, key: str, term_key: str) -> None:
        if tools.signed_in(key) is True:  # credentials from before
            self.call_from_thread(self._back_to_tools)
            return
        argv = tools.login_argv(key)
        if not argv:
            self.call_from_thread(self._back_to_tools)
            return

        def go() -> None:
            self._after_exit[term_key] = lambda code: self._back_to_tools()
            self.open_interactive(argv, self.repo.root, f"Sign in · {tools.BY_KEY[key].label}", term_key)

        self.call_from_thread(go)

    def _back_to_tools(self) -> None:
        self.settings = load_settings()
        if not isinstance(self.screen, ModalScreen):
            self.action_tools()

    # ------------------------------------------------------------ Alf computers

    def _ad_wanted(self) -> bool:
        return (
            self.settings.alf_ad
            and not os.environ.get("GROVE_ON_ALF")
            and self.query_one("#main", ContentSwitcher).current != "term"
            and self.size.width >= 120
            and self.size.height >= 30
            and not self.query_one("#copy-check").display
        )

    def _place_ad(self) -> None:
        ad = self.query_one("#alf-ad")
        ad.styles.offset = (max(0, self.size.width - AD_WIDTH - 1), max(0, self.size.height - AD_HEIGHT - 2))
        self.query_one(CopyCheck).place()

    def on_resize(self) -> None:
        self._place_ad()

    def action_alf_computer(self) -> None:
        def done(result: "ComputerRun | Run | None") -> None:
            if isinstance(result, Run):  # install alf, or sign it in: then back here
                self._after_exit[ALF_SETUP] = lambda code: (
                    self.action_alf_computer() if alf.cli() and not isinstance(self.screen, ModalScreen) else None
                )
                self.open_interactive(result.argv, result.folder, result.label, ALF_SETUP)
            elif isinstance(result, ComputerRun):
                argv = [sys.executable, "-m", "grove", "_computer", result.name, "--size", result.size,
                        "--repo", str(self.repo.root)] + (["--create"] if result.create else [])
                self.open_interactive(argv, self.repo.root, f"grove on {result.name}", f"alf-computer:{result.name}")

        self.push_screen(ComputerScreen(self.repo.root), done)

    def _ad_close(self) -> None:
        config.set_setting("alf_ad", False)
        self.settings = load_settings()
        self.query_one("#alf-ad").display = False
        self.notify("Hidden for good. alf_ad = true in config.toml brings it back.", timeout=5)

    def _ad_more(self) -> None:
        open_link(self, computer.DOCS)

    # ------------------------------------------------------------ updates

    @work(thread=True, exclusive=True, group="update")
    def check_updates(self) -> None:
        changes = update.check()
        self.call_from_thread(self.show_updates, changes or [])

    def show_updates(self, changes: list[update.Change]) -> None:
        first = bool(changes) and not self.updates
        self.updates = changes
        btn = self.query_one("#btn-update", Button)
        btn.display = bool(changes)
        n = len(changes)
        btn.tooltip = f"{n} update{'s' if n != 1 else ''} for grove: click to see what's new"
        if first:
            self.notify("A newer grove is out. ↑ Update (top right) installs it.", timeout=6)

    def action_update(self) -> None:
        def done(result: str | None) -> None:
            if result == "restart":
                self.exit("restart")
            elif result == "quit":
                self.exit()

        self.push_screen(UpdateScreen(self.updates), done)

    # ------------------------------------------------------------ recommendations

    def action_recommend(self) -> None:
        """✨ Recommend: the agent looks at the repository and suggests default tasks and settings."""
        self.push_screen(RecommendScreen(self.repo, self.settings), self._recommended)

    def action_suggestions(self) -> None:
        """What agents suggested from a chat or a task."""
        pending = recommend.load_pending(self.repo, self.settings)
        if not pending.suggestions:
            recommend.done(pending.paths)  # applied by hand since, or no longer apply
            self._check_suggestions()
            self.notify("Nothing left to apply: grove is set up that way already", timeout=4)
            return
        self.push_screen(RecommendScreen(self.repo, self.settings, pending), self._recommended)

    def _recommended(self, applied: bool | None) -> None:
        self.settings = load_settings()
        self._check_suggestions()
        if isinstance(self.screen, SettingsScreen):
            self.screen.reload()
        self.call_later(self.tick)

    def _check_suggestions(self) -> None:
        """Show ✨ Suggestions while agents' suggestions wait, and say so once when new ones come."""
        try:
            names = sorted(p.name for p in recommend.pending_dir(self.repo).glob("*.json"))
        except OSError:
            names = []
        if names == self._suggestion_files:
            return
        new = [n for n in names if n not in self._suggestion_files]
        self._suggestion_files = names
        btn = self.query_one("#btn-suggestions", Button)
        btn.display = bool(names)
        if not names:
            return
        pending = recommend.load_pending(self.repo, self.settings)
        n = len(pending.suggestions)
        btn.label = f"✨ {n} suggestion{'s' if n != 1 else ''}" if n else "✨ Suggestions"
        if new and n:
            who = " and ".join(pending.agents) or "Your agent"
            self.notify(f"{who} suggests {n} change{'s' if n != 1 else ''} to grove's tasks or settings. "
                        "✨ (top right) shows them; nothing changes until you apply them.",
                        title="✨ Suggestions", timeout=10)

    # ------------------------------------------------------------ grove in your browser

    def action_browser(self) -> None:
        """Browser ↗: the link to grove's panel (on an Alf computer, shared for your organization first)."""
        if self.web is None:
            self.notify("grove's browser panel isn't running: it's turned off (panel = false in config.toml), "
                        "or no port was free for it.", severity="warning", timeout=8)
            return
        self._open_browser()

    @work(thread=True, exclusive=True, group="browser")
    def _open_browser(self) -> None:
        web = self.web
        if web is None:
            return
        try:
            url = web.share()
        except Exception as e:  # `computer share` said why
            self.call_from_thread(self.notify, f"Couldn't share grove's panel: {e}", severity="error", timeout=10)
            url = web.url
        self.call_from_thread(self.push_screen, BrowserScreen(url, web.port, web.shared))

    def _check_shown(self) -> None:
        """Say so when an agent shows you something in grove's panel."""
        newest = None
        for w in self.wts:
            items = load_shown(self.repo.state_root, w.path)
            if items and items[0].get("time", 0) > self._shown_at and (newest is None or items[0]["time"] > newest[1]["time"]):
                newest = (w, items[0])
        if newest is None:
            return
        w, item = newest
        self._shown_at = item["time"]
        what = item.get("caption") or item.get("path") or item.get("copy", "").split("/")[-1] or (
            f"localhost:{item.get('port')}{item.get('page', '')}" if item.get("kind") == "page" else item.get("url", "it"))
        who = item.get("by") or "Your agent"
        self.notify(f"{who} showed you {what} ({w.name}). Browser ↗ (b) opens grove's panel; it's there.",
                    title="In your browser", timeout=8)

    # ------------------------------------------------------------ alf

    def action_deploy(self) -> None:
        """Deploy the checkout on screen: the worktree open, else the main one."""
        on_detail = self.query_one("#main", ContentSwitcher).current == "detail"
        self.deploy_from(self.current if on_detail and self.current else self.repo.root)

    def deploy_from(self, folder: Path) -> None:
        main = folder == self.repo.root
        label = f"{folder.name} (main checkout)" if main else f"the worktree {folder.name}"

        def done(result: Run | None) -> None:
            if result is None:
                return
            if result.kind == "setup":  # installing alf or signing it in: then back to this dialog
                self._alf_after_setup = folder
                self.open_interactive(result.argv, result.folder, result.label, ALF_SETUP)
            else:
                self.open_interactive(result.argv, result.folder, result.label, f"alf:{result.folder}")

        setup = self.terms.get(ALF_SETUP)
        running = next((k for k, v in self.terms.items() if k.startswith(f"alf:{folder}") and v.alive), None)
        if setup is not None and setup.alive:
            running = ALF_SETUP
        if running:
            self.show_term(running)
            self.notify("Still running", timeout=3)
            return
        self.push_screen(DeployScreen(folder, label, mode="live" if main else "preview"), done)

    @on(Button.Pressed, "#term-dashboard")
    def _term_dashboard(self) -> None:
        if view := self.terms.get(self.term_current or ""):
            self._open_dashboard(view.cwd)

    @work(thread=True)
    def _open_dashboard(self, folder: Path) -> None:
        cfg = next((c for c in alf.configs(folder) if c.folder == folder), None)
        open_link(self, alf.dashboard_url(cfg))

    # ------------------------------------------------------------ default agent

    def ask_default_agent(self, first_run: bool = False) -> None:
        def done(key: str | None) -> None:
            if key:
                config.set_default_agent(key)
                self.settings = load_settings()
                self.notify(f"New worktrees will use {self.settings.agent(key).label}", timeout=4)
            if first_run:
                self.check_tools()

        self.push_screen(AgentPickerScreen(self.settings, first_run=first_run), done)

    # ------------------------------------------------------------ state refresh

    def scan_worktrees(self) -> None:
        try:
            self.wts = git.list_worktrees(self.repo)
        except git.GitError as e:
            self.notify(str(e), severity="error")

    @work(thread=True, exclusive=True, group="git-status")
    def refresh_git_status(self) -> None:
        result = {}
        for w in list(self.wts):
            if w.path.exists():
                result[w.path] = git.status(w.path)
        self.call_from_thread(lambda: self.gstatus.update(result))

    def build_view(self, w: git.Worktree) -> WtView:
        st = self.states[w.path]
        alive = self.alive[w.path]
        running = st.running()
        pending = sum(t.status == PENDING for t in st.tasks)
        failed = (
            not alive
            and st.paused
            and st.last_event == "failed"
            and any(t.status == FAILED for t in st.tasks)
        )
        open_asks = [a for a in st.asks if a.get("answer") is None]
        if open_asks and alive:
            a = open_asks[0]
            if a.get("kind") == "question":
                q = ((a.get("input") or {}).get("questions") or [{}])[0]
                activity = f"? {q.get('question', 'it asks you something')}"
            else:
                what, detail = approvals.describe(a.get("tool", ""), a.get("input") or {})
                activity = f"? may it {what}: {detail}"
        elif running and alive:
            activity = last_line(self.store.log_path(w.path, running.id)) or running.title
        elif running:
            activity = "⚠ interrupted, press Run to resume"
        elif failed:
            last_failed = [t for t in st.tasks if t.status == FAILED][-1]
            activity = f"✗ {last_failed.title} failed"
        elif st.paused and pending:
            activity = f"⏸ paused · {pending} queued"
        elif pending:
            activity = f"{pending} queued"
        else:
            activity = ""
        done, total = st.counts()
        gs = self.gstatus.get(w.path, git.Status())
        agent = self.settings.agents.get(st.agent) or self.settings.agent(None)
        return WtView(
            path=w.path,
            name=w.name,
            branch=w.branch,
            is_main=w.is_main,
            pinned=bool(st.pinned),
            running=alive and running is not None,
            paused=st.paused,
            failed=failed,
            interrupted=bool(running) and not alive,
            done=done,
            total=total,
            pending=pending,
            changed=gs.changed,
            ahead=gs.ahead,
            activity=activity,
            agent_label=agent.label,
            asking=sum(a.get("answer") is None for a in st.asks) if alive else 0,
            waiting=st.hold and st.needs_at_end and not alive and not pending and not failed,
        )

    def ordered(self) -> list[git.Worktree]:
        pinned = sorted((w for w in self.wts if self.states[w.path].pinned), key=lambda w: self.states[w.path].pinned)
        rest = [w for w in self.wts if not self.states[w.path].pinned]
        return pinned + rest

    def _reset_sigs(self) -> None:
        for w in self.query(".wt-item, .task-item"):
            setattr(w, "_grove_sig", None)

    async def tick(self) -> None:
        if self._ticking:
            self._tick_again = True
            return
        self._ticking = True
        try:
            await self._tick()
            while self._tick_again:
                self._tick_again = False
                await self._tick()
        except NoMatches:
            pass  # the app is shutting down and its widgets are already gone
        finally:
            self._ticking = False

    async def _tick(self) -> None:
        self.ticks += 1
        self.frame += 1
        ad = self.query_one("#alf-ad")
        wanted = self._ad_wanted()
        if ad.display != wanted:
            ad.display = wanted
        if self.ticks % 6 == 0:
            self.scan_worktrees()
        if self.ticks % 4 == 1:
            self._check_suggestions()
            self._check_shown()
        if self.web is not None:
            self.web.set_worktrees(self.wts)
            self.web.set_current(self.current)
        for w in self.wts:
            try:
                self.states[w.path] = self.store.load(w.path)
                self.alive[w.path] = self.store.runner_alive(w.path)
            except OSError:  # being written right now; keep last tick's view
                self.states.setdefault(w.path, WtState(path=str(w.path)))
                self.alive.setdefault(w.path, False)
        for p in list(self.states):
            if p not in {w.path for w in self.wts}:
                del self.states[p]
        self.views = {w.path: self.build_view(w) for w in self.wts}
        if self.current not in self.views:
            self.current = self.wts[0].path if self.wts else None
        self.query_one("#pills", Static).update(self.status_pills())
        self.query_one("#wt-count", Label).update(f"WORKTREES  {len(self.wts)}")
        await self.update_sidebar()
        if self.query_one("#main", ContentSwitcher).current == "overview":
            await self.update_overview()
        else:
            await self.update_detail()

    def _changed(self, widget: object, sig: object) -> bool:
        if getattr(widget, "_grove_sig", None) == sig:
            return False
        setattr(widget, "_grove_sig", sig)
        return True

    async def update_chats(self) -> None:
        """The CHATS list. With none yet, one row for the default agent stands in for the first."""
        items = self.chats.list()
        last = max(items, key=lambda c: c.opened).id if any(c.opened for c in items) else None
        default = self.settings.agent(None)
        def state(c) -> tuple[bool, bool]:
            key = f"chat:{c.id}"
            return key in self.terms and self.terms[key].alive, self._term_shown() == key

        sig = [(c.id, c.name, c.agent, c.id == last, *state(c)) for c in items] or [("first", default.key)]
        if sig == self._chat_sig:
            return
        self._chat_sig = sig
        box = self.query_one("#chat-list", Vertical)
        await box.remove_children()
        if items:
            rows = [ChatRow(c.id, c.name, self.settings.agent(c.agent).label, c.id == last, *state(c)) for c in items]
        else:
            rows = [ChatRow(None, default.label, default.label, True)]
        await box.mount_all(rows)

    async def update_sidebar(self) -> None:
        await self.update_chats()
        order = self.ordered()
        keys = [w.path for w in order]
        lv = self.query_one("#wt-list", ListView)
        if keys != self._sidebar_keys:
            self._sidebar_keys = keys
            await lv.clear()
            await lv.extend([WorktreeItem(self.views[k]) for k in keys])
        on_detail = self.query_one("#main", ContentSwitcher).current == "detail"
        for item in lv.query(WorktreeItem):
            v = self.views.get(item.view.path)
            if v is None:
                continue
            selected = on_detail and v.path == self.current
            sig = (v, selected, self.frame if v.running else 0)
            if self._changed(item, sig):
                item.show(v, self.frame, selected)
        self.query_one("#btn-overview").set_class(self.query_one("#main", ContentSwitcher).current == "overview", "-current")

    async def update_overview(self) -> None:
        order = self.ordered()
        keys = [w.path for w in order]
        grid = self.query_one("#ov-grid", ItemGrid)
        if keys != self._card_keys:
            self._card_keys = keys
            await grid.remove_children()
            await grid.mount_all([WtCard(k) for k in keys])
            sel = self.query_one("#ov-wt", Select)
            old = sel.value
            sel.set_options([((PIN + " " if self.views[k].pinned else "") + self.views[k].name, k) for k in keys])
            if old in keys:
                sel.value = old
            elif self.current in keys:
                sel.value = self.current
        for card in grid.query(WtCard):
            if card.path in self.views:
                card.show(self.views[card.path], self.states[card.path], self.frame, self.alive[card.path])
        running = sum(v.running for v in self.views.values())
        queued = sum(v.pending for v in self.views.values())
        failed = sum(v.failed for v in self.views.values())
        sub = Text()
        sub.append(f"{len(self.views)} worktrees", style=MUTED)
        sub.append("  ·  ", style=FAINT)
        sub.append(f"{running} running", style=AMBER if running else MUTED)
        sub.append("  ·  ", style=FAINT)
        sub.append(f"{queued} queued", style=PRIMARY if queued else MUTED)
        if failed:
            sub.append("  ·  ", style=FAINT)
            sub.append(f"{failed} need you", style=ERROR)
        self.query_one("#ov-sub", Static).update(sub)
        self.query_one("#ov-hint", Hint).update(Text(self.defaults_summary(), style=MUTED))

    def status_pills(self) -> Text:
        running = sum(v.running for v in self.views.values())
        failed = sum(v.failed for v in self.views.values())
        queued = sum(v.pending for v in self.views.values())
        out = Text()
        if running:
            out.append_text(pill(f"● {running} running", AMBER, RUNNING_BG))
            out.append("  ")
        if failed:
            out.append_text(pill(f"✗ {failed} need you", ERROR, ERROR_BG))
            out.append("  ")
        asking = sum(bool(v.asking) for v in self.views.values())
        if asking:
            out.append_text(pill(f"? {asking} waiting for you", AMBER, RUNNING_BG))
            out.append("  ")
        if queued:
            out.append_text(pill(f"{queued} queued", PRIMARY, PRIMARY_BG))
            out.append("  ")
        return out

    def defaults_summary(self) -> str:
        try:
            defaults = [d for d in load_default_tasks(self.repo.state_root) if d.enabled]
        except config.ConfigError as e:
            return f"⚠ {e}"
        parts = []
        after = [d.name for d in defaults if d.when == "after_each"]
        end = [d.name for d in defaults if d.when == "at_end"]
        if after:
            parts.append("after each prompt: " + ", ".join(after))
        if end:
            parts.append("when done: " + " → ".join(end))
        return ("  ·  ".join(parts) or "no default tasks") + "  (click to edit)"

    async def update_detail(self) -> None:
        path = self.current
        if path is None or path not in self.views:
            return
        v = self.views[path]
        st = self.states[path]
        alive = self.alive[path]
        wt = next(w for w in self.wts if w.path == path)

        open_here = (t := self.terms.get(f"agent:{path}")) is not None and t.alive
        header_sig = (v, st.agent, st.session, alive, st.paused, open_here, st.access, st.hold, st.needs_at_end)
        if header_sig != self._header_sig:
            self._header_sig = header_sig
            title = self.query_one("#wt-title", Label)
            title.update(Text.assemble((PIN + " ", STAR) if v.pinned else "", v.name))
            title.tooltip = str(path)
            meta = Text("  ")
            meta.append_text(pill("⎇ " + (v.branch or "detached"), MUTED, NEUTRAL_BG))
            if v.changed:
                meta.append("  ")
                meta.append_text(pill(f"±{v.changed} changed", AMBER, RUNNING_BG))
            if v.ahead:
                meta.append("  ")
                meta.append_text(pill(f"↑{v.ahead} to push", PRIMARY, PRIMARY_BG))
            self.query_one("#wt-meta", Static).update(meta)
            sel = self.query_one("#agent-select", Select)
            agent_key = st.agent if st.agent in self.settings.agents else self.settings.agent(None).key
            if sel.value != agent_key:
                with sel.prevent(Select.Changed):
                    sel.value = agent_key
            running = st.running()
            has_pending = any(t.status == PENDING for t in st.tasks) or (running is not None and not alive)
            self.query_one("#btn-run", Button).disabled = alive or not has_pending
            self.query_one("#btn-pause", Button).disabled = not alive or st.paused
            self.query_one("#btn-pause", Button).label = "‖ Pausing…" if (alive and st.paused) else "‖ Pause"
            self.query_one("#btn-stop", Button).disabled = not alive
            pin = self.query_one("#btn-pin", Button)
            pin.label = Text("★", style=STAR) if v.pinned else "☆"
            pin.tooltip = "Unpin" if v.pinned else "Pin to the top"
            self.query_one("#btn-remove", Button).disabled = wt.is_main
            agent = self.settings.agents.get(st.agent) or self.settings.agent(None)
            chat_btn = self.query_one("#btn-chat", Button)
            chat_btn.label = f"● {agent.label}" if open_here else f"Open {agent.label}"
            chat_btn.tooltip = ("Running in grove: show it" if open_here
                                else "Open the agent here, continuing the queue's conversation")
            self.query_one("#btn-new-chat", Button).disabled = not st.session
            self._access_header(st, agent)
            self._done_header(st, v)

        await self.update_asks(path, st)
        await self.update_queue(path, st, alive)
        self.update_log(path, st)
        self.query_one("#defaults-hint", Hint).update(Text(self.defaults_summary(), style=MUTED))

    ACCESS_HELP = {
        "ask": {
            "grove_prompts": "Edits in the worktree are fine; anything else, it asks you here first.",
            "": "Keeps to the worktree: what it can't do there fails, and it works around it.",
        },
        "auto": {
            "grove_prompts": "Its auto mode decides what's safe. When it isn't sure, it asks you here.",
            "": "Its own judgement decides what's safe to do.",
        },
        "all": {
            "grove_prompts": "It may do anything on this computer, without asking.",
            "": "It may do anything on this computer, without asking.",
        },
    }

    def _access_header(self, st: WtState, agent: config.Agent) -> None:
        sel = self.query_one("#access-select", Select)
        level = runner.access_level(st, self.settings)
        if sel.value != level:
            with sel.prevent(Select.Changed):
                sel.value = level
        sel.disabled = not agent.has_access
        if not agent.has_access:
            sel.tooltip = f"{agent.label}'s run line in config.toml has no {{access}}, so it decides this itself"
        else:
            help = self.ACCESS_HELP[level]["grove_prompts" if agent.grove_prompts else ""]
            sel.tooltip = f"{agent.label}: {help} Changes apply from the next prompt."

    def _done_header(self, st: WtState, v: WtView) -> None:
        self.query_one("#hold-bar").display = st.hold
        if not st.hold:
            return
        btn = self.query_one("#btn-done", Button)
        btn.set_class(v.waiting, "primary")
        ends = " → ".join(d.name for d in load_default_tasks(self.repo.state_root) if d.enabled and d.when == "at_end")
        btn.tooltip = f"That's all the tasks for now: once the queue is empty, run {ends}"
        text = Text("Tasks done. " if v.waiting else "When you're done adding: ", style=PRIMARY if v.waiting else MUTED)
        text.append(ends, style=FG if v.waiting else MUTED)
        self.query_one("#hold-text", Static).update(text)

    async def update_asks(self, path: Path, st: WtState) -> None:
        box = self.query_one("#asks", VerticalScroll)
        open_asks = [a for a in st.asks if a.get("answer") is None]
        sig = (path, tuple(a.get("id") for a in open_asks))
        if not self._changed(box, sig):
            return
        # Keep the cards still waiting, so what's typed into one survives an answer to another.
        ids = {a.get("id") for a in open_asks}
        kept = set()
        for card in list(box.query(AskCard)):
            if card.ask.get("id") in ids:
                kept.add(card.ask.get("id"))
            else:
                await card.remove()
        label = (self.settings.agents.get(st.agent) or self.settings.agent(None)).label
        new = [AskCard(a, label) for a in open_asks if a.get("id") not in kept]
        if new:
            await box.mount_all(new)
        box.display = bool(open_asks)
        if new and not isinstance(self.focused, Input):
            for w in new[0].query("Button"):
                if not w.disabled:
                    w.focus()
                    break

    @on(AskCard.Reply)
    def _ask_reply(self, event: AskCard.Reply) -> None:
        if self.current is None:
            return
        approvals.answer(self.store, self.current, event.ask_id, event.reply)
        self.call_later(self.tick)

    @on(Select.Changed, "#access-select")
    def _access_changed(self, event: Select.Changed) -> None:
        path = self.current
        if path is None or event.value is Select.NULL:
            return
        with self.store.edit(path) as st:
            if st.access == event.value:
                return
            st.access = str(event.value)
        self._header_sig = None
        if event.value == "all":
            self.notify(f"{path.name}: the agent may now do anything on this computer without asking.",
                        severity="warning", timeout=6)

    def action_done_adding(self) -> None:
        if self.current:
            actions.done_adding(self.repo, self.current)
            self._header_sig = None
            self.call_later(self.tick)

    async def update_queue(self, path: Path, st: WtState, alive: bool) -> None:
        lv = self.query_one("#queue", ListView)
        keys = [t.id for t in st.tasks]
        if keys != self._queue_keys:
            prev = lv.highlighted_child
            prev_id = prev.task_id if isinstance(prev, TaskItem) else None
            self._queue_keys = keys
            await lv.clear()
            await lv.extend([TaskItem(t) for t in st.tasks])
            if prev_id in keys:
                lv.index = keys.index(prev_id)
        for item in lv.query(TaskItem):
            t = st.task(item.task_id)
            if t is None:
                continue
            viewing = t.id == self.log_shown
            sig = (tuple(sorted(t.__dict__.items(), key=lambda kv: kv[0])), alive, viewing,
                   self.frame if t.status == RUNNING else 0, int(time.time()) if t.status == RUNNING else 0)
            if self._changed(item, sig):
                item.show(t, self.frame, alive, viewing)
        done, total = st.counts()
        self.query_one("#queue-title", Label).update(f"QUEUE  {done}/{total}" if total else "QUEUE")
        self.query_one("#queue-empty").display = not st.tasks
        self.update_task_buttons(st)

    def selected_task_id(self) -> str | None:
        item = self.query_one("#queue", ListView).highlighted_child
        return item.task_id if isinstance(item, TaskItem) else None

    def update_task_buttons(self, st: WtState) -> None:
        tid = self.selected_task_id()
        t = st.task(tid) if tid else None
        status = t.status if t else None
        self.query_one("#t-up", Button).disabled = status != PENDING
        self.query_one("#t-down", Button).disabled = status != PENDING
        self.query_one("#t-retry", Button).disabled = status not in (FAILED, DONE, SKIPPED)
        self.query_one("#t-skip", Button).disabled = status not in (PENDING, FAILED)
        self.query_one("#t-edit", Button).disabled = status not in (PENDING, FAILED)
        self.query_one("#t-remove", Button).disabled = status in (None, RUNNING)
        self.query_one("#t-clear", Button).disabled = not any(x.status in (DONE, SKIPPED) for x in st.tasks)

    def update_log(self, path: Path, st: WtState) -> None:
        target = None
        if not self.follow and self.log_pick and st.task(self.log_pick):
            target = self.log_pick
        else:
            self.follow = True
            running = st.running()
            if running:
                target = running.id
            else:
                started = [t for t in st.tasks if t.started]
                if started:
                    target = max(started, key=lambda t: t.started or 0).id
        log = self.query_one("#log", RichLog)
        if target != self.log_shown:
            log.clear()
            self.log_shown = target
            self.log_offset = 0
            self.log_partial = ""
            self.log_md = []
        t = st.task(target) if target else None
        title = Text()
        if t:
            title.append(t.title, style="bold")
            title.append(f"  {t.status}", style=MUTED)
        else:
            title.append("Nothing has run here yet", style=MUTED)
        self.query_one("#output-title", Static).update(title)
        self.query_one("#btn-follow", Button).display = not self.follow
        if not target:
            return
        lp = self.store.log_path(path, target)
        try:
            size = lp.stat().st_size
        except OSError:
            return
        if size < self.log_offset:  # file was replaced
            log.clear()
            self.log_offset = 0
            self.log_partial = ""
            self.log_md = []
        if size == self.log_offset:
            self._write_markdown(log)  # nothing more came: the agent's text so far is whole
            return
        with open(lp, "rb") as f:
            start = self.log_offset
            if start == 0 and size > 400_000:
                start = size - 400_000
            f.seek(start)
            data = f.read(size - start)
        self.log_offset = size
        text = self.log_partial + data.decode(errors="replace")
        lines = text.split("\n")
        self.log_partial = lines.pop()
        for line in lines:
            if line.endswith("\r"):  # Windows writes the log's lines with \r\n; a \r left over would
                line = line[:-1]  # read as "back to the start", and the line would show empty
            if line.startswith(MD):
                self.log_md.append(line[1:])
                continue
            self._write_markdown(log)
            log.write(Text.from_ansi(line))

    def _write_markdown(self, log: RichLog) -> None:
        """The agent's text, as Markdown: written once a block is whole (the next line isn't part of it,
        or nothing more came), so a list or a code block isn't cut in two."""
        if self.log_md:
            log.write(markdown_view("\n".join(self.log_md)))
            self.log_md = []

    # ------------------------------------------------------------ navigation

    def open_worktree(self, path: Path) -> None:
        if self.current != path:
            self.current = path
            self.follow = True
            self.log_pick = None
            self.log_shown = None
            self.query_one("#log", RichLog).clear()
            self._queue_keys = []
            self._header_sig = None
            self._diff_for = None
        self.query_one("#main", ContentSwitcher).current = "detail"
        if self.query_one("#right", TabbedContent).active == "tab-diff":
            self.load_diff()
        self.call_later(self.tick)

    def action_overview(self) -> None:
        self.query_one("#main", ContentSwitcher).current = "overview"
        self._card_keys = []
        self.call_later(self.tick)

    @on(Button.Pressed, "#btn-overview")
    def _overview_btn(self) -> None:
        self.action_overview()

    @on(ListView.Selected, "#wt-list")
    def _wt_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, WorktreeItem):
            self.open_worktree(event.item.view.path)

    @on(WtCard.Open)
    def _card_open(self, event: WtCard.Open) -> None:
        self.open_worktree(event.path)

    @on(ListView.Selected, "#queue")
    def _task_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, TaskItem):
            self.follow = False
            self.log_pick = event.item.task_id
            self.call_later(self.tick)

    @on(ListView.Highlighted, "#queue")
    def _task_highlighted(self) -> None:
        if self.current in self.states:
            self.update_task_buttons(self.states[self.current])

    @on(Button.Pressed, "#btn-follow")
    def _follow(self) -> None:
        self.follow = True
        self.log_pick = None
        self.call_later(self.tick)

    def on_key(self, event) -> None:
        if event.key == "escape" and self.screen is self.screen_stack[0]:
            if self.query_one("#main", ContentSwitcher).current == "detail" and not isinstance(
                self.focused, Input
            ):
                self.action_overview()

    # ------------------------------------------------------------ worktree actions

    def _need_current(self) -> Path | None:
        if self.current is None or self.query_one("#main", ContentSwitcher).current != "detail":
            if self.current is None:
                self.notify("Pick a worktree first", severity="warning")
                return None
            self.open_worktree(self.current)
        return self.current

    def action_new_worktree(self) -> None:
        def done(path: Path | None) -> None:
            if path:
                self.scan_worktrees()
                self.refresh_git_status()
                self.notify(f"Created {path.name}", timeout=3)
                self.open_worktree(path)

        self.push_screen(NewWorktreeScreen(self.repo, self.settings), done)

    @on(Button.Pressed, "#btn-new")
    def _new_btn(self) -> None:
        self.action_new_worktree()

    def action_run(self) -> None:
        if path := self._need_current():
            runner.start(self.repo, path)
            self._header_sig = None
            self.notify("Queue started", timeout=2)

    def action_pause(self) -> None:
        if path := self._need_current():
            runner.pause(self.repo, path)
            self._header_sig = None
            self.notify("Pausing after the current task", timeout=2)

    def action_stop(self) -> None:
        if path := self._need_current():
            self._stop(path)

    @work(thread=True)
    def _stop(self, path: Path) -> None:
        runner.stop(self.repo, path)
        self.call_from_thread(self.notify, "Stopped. The task is back in the queue.", timeout=3)

    def action_pin(self) -> None:
        path = self.current
        if path is None:
            return
        pinned = actions.toggle_pin(self.store, path)
        self._header_sig = None
        self.notify(f"{'Pinned' if pinned else 'Unpinned'} {path.name}", timeout=2)
        self.call_later(self.tick)

    def action_open_chat(self) -> None:
        path = self._need_current()
        if path is None:
            return
        key = f"agent:{path}"
        if self.show_term(key):
            return
        st = self.store.load(path)
        agent = self.settings.agents.get(st.agent) or self.settings.agent(None)
        cmd = agent.resume if st.session else agent.interactive
        argv = shlex.split(cmd) + (approvals.chat_args(self.repo.root, path) if agent.grove_prompts else [])

        if self.store.runner_alive(path):
            def chosen(choice: str | None) -> None:
                if choice == "pause":
                    runner.stop(self.repo, path)
                if choice in ("pause", "anyway"):
                    self.open_interactive(argv, path, f"{agent.label} · {path.name}", key)

            self.push_screen(
                ConfirmScreen(
                    "The queue is running here",
                    f"{agent.label} is working on a queued task in {path.name}. "
                    "Opening a chat now means two sessions edit the same files.",
                    [("pause", "Stop queue & open", "primary"), ("anyway", "Open anyway", "default")],
                ),
                chosen,
            )
        else:
            self.open_interactive(argv, path, f"{agent.label} · {path.name}", key)

    # ------------------------------------------------------------ terminal panel

    def _term_shown(self) -> str | None:
        if self.query_one("#main", ContentSwitcher).current != "term":
            return None
        return self.term_current

    def open_panel(self, key: str, argv: list[str], cwd: Path, label: str) -> None:
        old = self.terms.get(key)
        if old is not None and old.alive:
            self.show_term(key)
            return
        if old is not None:
            old.remove()
        self._term_n += 1
        view = TerminalView(key, argv, cwd, label, id=f"term-{self._term_n}")
        self.terms[key] = view
        view.display = False
        self.query_one("#term-stack", Vertical).mount(view)
        self.show_term(key)

    def show_term(self, key: str) -> bool:
        """Bring up a session's page. False if there's no such session running."""
        view = self.terms.get(key)
        if view is None or not (view.alive or view.session is None):
            return False
        for k, v in self.terms.items():
            v.display = k == key
        self.term_current = key
        self.query_one("#main", ContentSwitcher).current = "term"
        self._term_head()
        self.call_after_refresh(view.focus)
        self._chat_sig = None
        self.call_later(self.tick)
        return True

    def _term_head(self) -> None:
        view = self.terms.get(self.term_current or "")
        if view is None:
            return
        self.query_one("#term-title", Label).update(view.label)
        if view.alive or view.session is None:
            state = Text("  ● running", style=f"{BRAND}")
        elif view.error:
            state = Text(f"  {view.error}", style=ERROR)
        else:
            code = view.session.exit_code if view.session else None
            state = Text(f"  ended{'' if not code else f' (exit code {code})'}", style=MUTED)
        self.query_one("#term-state", Static).update(state)
        self.query_one("#term-restart").display = not view.alive and view.session is not None
        self.query_one("#term-stop").display = view.alive or (view.session is None and not view.error)
        self.query_one("#term-dashboard").display = view.key.startswith("alf:")
        self.query_one("#term-restart", Button).label = "↻ Again" if view.key.startswith("alf:") else "↻ Restart"

    def close_term(self, key: str) -> None:
        view = self.terms.pop(key, None)
        if view is None:
            return
        view.terminate()
        view.remove()
        if self.term_current == key:
            self.term_current = None
            if self.query_one("#main", ContentSwitcher).current == "term":
                self.action_overview()
        self._chat_sig = None

    @on(TerminalView.Exited)
    def _term_exited(self, event: TerminalView.Exited) -> None:
        if event.view.key == self.term_current:
            self._term_head()
        view = event.view
        then = self._after_exit.pop(view.key, None)
        if then is not None:
            then(event.code)
        if view.key.startswith("chat:") and event.code and view.session and chats.NOT_SAVED in view.session.text():
            self._restart_unsaved_chat(view.key.removeprefix("chat:"))
        if view.key.startswith("alf:") and event.code and view.session and alf.MISSING in view.session.text():
            self._offer_relaunch(view)
        if event.view.key == ALF_SETUP and self._alf_after_setup is not None:
            folder, self._alf_after_setup = self._alf_after_setup, None
            if alf.cli() is None:
                self.notify("alf didn't install: its installer says why, in the panel", severity="error", timeout=8)
            elif not isinstance(self.screen, ModalScreen):
                self.deploy_from(folder)
        self._chat_sig = None
        self.call_later(self.tick)

    def _offer_relaunch(self, view: TerminalView) -> None:
        """A deploy found alf.toml's project gone (deleted on Alf): offer to make it again."""
        line = next((l.strip() for l in view.session.text().splitlines() if alf.MISSING in l), "") if view.session else ""
        cfg = next((c for c in alf.configs(view.cwd) if c.folder == view.cwd), None)
        name = cfg.project if cfg and cfg.project else "This project"

        def done(choice: str | None) -> None:
            if choice == "relaunch":
                self.open_interactive(alf.launch_argv(), view.cwd, f"alf launch · {name}", f"alf:{view.cwd}")

        message = (f"{name} isn't on Alf anymore: it was deleted, or alf.toml names another organization."
                   + (f"\n\n{line}" if line else "")
                   + "\n\nCreate it again from what alf.toml describes (alf launch), and deploy it?")
        self.push_screen(ConfirmScreen(f"Create {name} again?", message, [("relaunch", "Create it again", "primary")]), done)

    @on(TerminalView.Leave)
    def _term_leave(self) -> None:
        self.query_one("#wt-list", ListView).focus()

    @on(Button.Pressed, "#term-restart")
    def _term_restart(self) -> None:
        key = self.term_current or ""
        view = self.terms.get(key)
        if view is None:
            return
        if key.startswith("chat:"):
            self.open_chat(key.removeprefix("chat:"))  # works out start or resume again
        else:
            self.open_panel(key, view.argv, view.cwd, view.label)

    @on(Button.Pressed, "#term-stop")
    def _term_stop(self) -> None:
        if view := self.terms.get(self.term_current or ""):
            view.terminate()

    @on(Button.Pressed, "#term-close")
    def _term_close(self) -> None:
        if self.term_current:
            self.close_term(self.term_current)

    def on_descendant_focus(self, event) -> None:
        if not self.screen_stack:
            return  # a late focus while grove shuts down
        self.screen.set_class(isinstance(event.widget, TerminalView), "-in-term")

    def action_command_palette(self) -> None:
        if isinstance(self.focused, TerminalView):
            raise SkipAction()  # ctrl+p belongs to the program in the terminal
        super().action_command_palette()

    async def action_quit(self) -> None:
        if isinstance(self.focused, TerminalView):
            raise SkipAction()  # so does ctrl+q
        running = [v for v in self.terms.values() if v.alive]
        if not running:
            self.exit()
            return

        def chosen(choice: str | None) -> None:
            if choice == "quit":
                self.exit()

        n = len(running)
        self.push_screen(
            ConfirmScreen(
                "Quit grove?",
                f"{n} terminal{'s are' if n != 1 else ' is'} still running in grove "
                f"({', '.join(v.label for v in running[:3])}{'…' if n > 3 else ''}). Quitting ends "
                f"{'them' if n != 1 else 'it'}. Agents keep their conversations, so a chat picks up where it was.",
                [("quit", "Quit", "error")],
            ),
            chosen,
        )

    def on_unmount(self) -> None:
        for view in self.terms.values():
            view.terminate()
        if self.web is not None:
            self.web.stop()

    # ------------------------------------------------------------ chats

    def action_chat(self) -> None:
        """Open the chat used last (making the first one if there's none)."""
        items = self.chats.list()
        if not items:
            self.start_chat("", self.settings.agent(None).key)
            return
        self.open_chat(max(items, key=lambda c: (c.opened, c.created)).id)

    def start_chat(self, name: str, agent_key: str) -> None:
        agent = self.settings.agent(agent_key)
        chat = self.chats.add(name, agent.key, fallback=agent.label)
        self.open_chat(chat.id)

    def open_chat(self, chat_id: str) -> None:
        chat = self.chats.get(chat_id)
        if chat is None:
            return
        if self.show_term(f"chat:{chat.id}"):
            return
        agent = self.settings.agent(chat.agent)
        if not config.agent_installed(agent):
            self.notify(f"{agent.label} isn't installed (or isn't on your PATH)", severity="error")
            return
        extra = approvals.chat_args(self.repo.root, self.repo.root) if agent.grove_prompts else []
        argv = chats.command(agent, chat, extra)
        self.chats.opened(chat.id)
        self._chat_sig = None
        label = agent.label if chat.name == agent.label else f"{agent.label} · {chat.name}"
        self.open_interactive(argv, self.repo.root, label, f"chat:{chat.id}")
        self.call_later(self.tick)

    # ------------------------------------------------------------ clipboard

    def copy_to_clipboard(self, text: str) -> None:
        """Every way there is, as no one way works everywhere: your terminal's clipboard (OSC 52, which
        reaches the computer in front of you over SSH; through GNU screen's passthrough), tmux's (which
        passes it on to your terminal), and this computer's own (pbcopy, clip, wl-copy, xclip)."""
        self._clipboard = text
        if self._driver is not None:
            self._driver.write(compat.osc52(text))
        threading.Thread(target=self._copy_elsewhere, args=(text,), daemon=True).start()

    def _copy_elsewhere(self, text: str) -> None:
        compat.tmux_copy(text)
        if compat.copy_text(text) or self.settings.copy_checked:
            return
        try:  # only the terminal could have taken it: ask, until it's settled
            self.call_from_thread(self._check_copy, text)
        except RuntimeError:
            pass  # grove is closing

    def _check_copy(self, text: str) -> None:
        card = self.query_one(CopyCheck)
        card.expect(text)
        if not card.display:
            card.display = True
            self.query_one("#alf-ad").display = False
            self.call_after_refresh(self._place_ad)

    def _copy_checked(self) -> None:
        """Answered (it works, or you'll select with your terminal): not asked again."""
        config.set_setting("copy_checked", True)
        self.settings = load_settings()
        self.query_one("#copy-check").display = False

    @on(CopyCheck.Works)
    def _copy_works(self) -> None:
        self.set_timer(1.5, self._copy_checked)

    def action_native_select(self) -> None:
        """Your terminal's own selection, for when grove's copy can't reach your clipboard."""
        if isinstance(self.screen, NativeSelectScreen):
            self.screen.dismiss(None)  # F7 again: back to grove
        else:
            self.push_screen(NativeSelectScreen())

    def _restart_unsaved_chat(self, chat_id: str) -> None:
        """Claude Code never saved this chat's conversation (nothing was said in it): start it afresh, once."""
        if chat_id in self._chat_restarted:
            return
        self._chat_restarted.add(chat_id)
        self.chats.new_conversation(chat_id)
        self.notify("Nothing was said in that chat before, so there was no conversation to reopen: starting it fresh",
                    timeout=5)
        self.open_chat(chat_id)

    @on(ChatRow.Open)
    def _chat_row_open(self, event: ChatRow.Open) -> None:
        if event.chat_id is None:
            self.start_chat("", self.settings.agent(None).key)
        else:
            self.open_chat(event.chat_id)

    @on(ChatRow.Menu)
    def _chat_row_menu(self, event: ChatRow.Menu) -> None:
        chat = self.chats.get(event.chat_id) if event.chat_id else None
        if chat is None:
            self.action_new_chat()
            return
        label = self.settings.agent(chat.agent).label
        opened = f"last opened {time.strftime('%d %b %H:%M', time.localtime(chat.opened))}" if chat.opened else "not opened yet"
        info = f"{label} in the main checkout ({self.repo.root.name}), {opened}."

        def done(result: tuple[str, str, str] | None) -> None:
            if result is None:
                return
            action, name, agent = result
            if action == "remove":
                self.close_term(f"chat:{chat.id}")
                self.chats.remove(chat.id)
                self.notify(f"Removed “{chat.name}”. Its conversation stays in {label}'s history.", timeout=4)
            else:
                self.chats.update(chat.id, name, agent)
                if action == "fresh" or agent != chat.agent:
                    self.close_term(f"chat:{chat.id}")
                if action == "fresh":
                    self.chats.new_conversation(chat.id)
                if action in ("open", "fresh"):
                    self.open_chat(chat.id)
            self._chat_sig = None
            self.call_later(self.tick)

        self.push_screen(ChatScreen(self.settings, chat.name, chat.agent, info), done)

    def action_new_chat(self) -> None:
        def done(result: tuple[str, str, str] | None) -> None:
            if result:
                self.start_chat(result[1], result[2])

        self.push_screen(ChatScreen(self.settings), done)

    def action_shell(self) -> None:
        if path := self._need_current():
            if not self.show_term(f"shell:{path}"):
                self.open_interactive(compat.user_shell(), path, f"shell · {path.name}", f"shell:{path}")

    def action_editor(self) -> None:
        if path := self._need_current():
            self.open_editor(path)

    def open_interactive(self, argv: list[str], cwd: Path, label: str, key: str | None = None) -> None:
        argv = compat.resolve_exe(argv)
        mode = self.settings.open_mode
        if mode in ("auto", "panel") and term.supported():
            self.open_panel(key or f"run:{cwd}:{label}", argv, cwd, label)
            return
        if mode in ("auto", "panel"):
            mode = "tmux" if os.environ.get("TMUX") else "suspend"
        if mode == "tmux" and shutil.which("tmux"):
            subprocess.run(["tmux", "new-window", "-c", str(cwd), "-n", label[:30], shlex.join(argv)])
            return
        if mode == "terminal" and compat.IS_WINDOWS:
            subprocess.Popen(argv, cwd=str(cwd), creationflags=subprocess.CREATE_NEW_CONSOLE)
            return
        if mode == "terminal" and sys.platform == "darwin":
            cmd = f"cd {shlex.quote(str(cwd))} && {shlex.join(argv)}"
            app = "iTerm" if os.environ.get("TERM_PROGRAM") == "iTerm.app" else "Terminal"
            if app == "iTerm":
                script = [
                    "on run argv",
                    'tell application "iTerm"',
                    "set w to (create window with default profile)",
                    "tell current session of w to write text (item 1 of argv)",
                    "end tell",
                    "end run",
                ]
            else:
                script = [
                    "on run argv",
                    'tell application "Terminal"',
                    "do script (item 1 of argv)",
                    "activate",
                    "end tell",
                    "end run",
                ]
            args = ["osascript"]
            for line in script:
                args += ["-e", line]
            subprocess.run(args + [cmd], capture_output=True)
            return
        try:
            with self.suspend():
                print(f"\n◆ grove › {label}\n   {cwd}\n   Exit to come back to grove.\n", flush=True)
                try:
                    subprocess.run(argv, cwd=str(cwd))
                except FileNotFoundError:
                    print(f"Command not found: {argv[0]}")
                    time.sleep(2)
        except SuspendNotSupported:
            self.notify("This terminal can't hand over control; set open_mode in config.toml", severity="error")
        self.refresh_git_status()

    def open_editor(self, path: Path) -> None:
        ed = self.settings.editor
        if not ed:
            ed = next((c for c in ("cursor", "code", "zed") if shutil.which(c)), "")
        if not ed:
            ed = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ""
        if not ed:
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                self.notify("Set editor in config.toml", severity="warning")
            return
        argv = compat.resolve_exe(shlex.split(ed) + [str(path)])
        if Path(argv[0]).stem.lower() in GUI_EDITORS:
            try:
                subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except FileNotFoundError:
                self.notify(f"Editor not found: {argv[0]}", severity="error")
        else:
            self.open_interactive(argv, path if path.is_dir() else path.parent, f"{Path(argv[0]).stem} · {path.name}")

    def action_remove_worktree(self) -> None:
        path = self._need_current()
        if path is None:
            return
        wt = next((w for w in self.wts if w.path == path), None)
        if wt is None or wt.is_main:
            self.notify("The main checkout can't be removed", severity="warning")
            return
        changed = git.status(path).changed

        def done(result: tuple[bool, bool] | None) -> None:
            if result:
                force, delete_branch = result
                self._remove(wt, force, delete_branch)

        self.push_screen(RemoveWorktreeScreen(wt, changed, self.store.runner_alive(path)), done)

    @work(thread=True)
    def _remove(self, wt: git.Worktree, force: bool, delete_branch: bool) -> None:
        try:
            actions.remove_worktree(self.repo, wt, force=force, delete_branch=delete_branch)
        except actions.ActionError as e:
            self.call_from_thread(self.notify, str(e), severity="error", timeout=8)
            return

        def after() -> None:
            self.scan_worktrees()
            self.notify(f"Removed {wt.name}", timeout=3)
            self.current = self.wts[0].path if self.wts else None
            self.action_overview()

        self.call_from_thread(after)

    @on(Select.Changed, "#agent-select")
    def _agent_changed(self, event: Select.Changed) -> None:
        path = self.current
        if path is None or event.value is Select.NULL:
            return
        st = self.store.load(path)
        if st.agent == event.value:
            return
        actions.set_agent(self.store, path, str(event.value))
        self._header_sig = None
        label = self.settings.agent(str(event.value)).label
        self.notify(f"{path.name} now uses {label}. The next prompt starts a new conversation.", timeout=4)

    @on(Button.Pressed, "#btn-new-chat")
    def _new_chat(self) -> None:
        if self.current:
            actions.new_conversation(self.store, self.current)
            self._header_sig = None
            self.notify("The next prompt starts a fresh conversation", timeout=3)

    # ------------------------------------------------------------ task actions

    def action_focus_add(self) -> None:
        on_overview = self.query_one("#main", ContentSwitcher).current == "overview"
        self.query_one("#ov-input" if on_overview else "#add-input", Input).focus()

    def add_task(self, path: Path, kind: str, text: str) -> None:
        if not text.strip():
            return
        task = actions.add_task(self.repo, self.settings, path, kind, text)
        st = self.store.load(path)
        if st.paused:
            self.notify(f"Queued in {path.name} (paused, press Run to start)", timeout=3)
        elif not self.settings.autostart and not self.store.runner_alive(path):
            self.notify(f"Queued in {path.name}. Press Run to start.", timeout=3)
        else:
            self.notify(f"Queued in {path.name}: {task.title}", timeout=2)
        self.call_later(self.tick)

    @on(Input.Submitted, "#add-input")
    @on(Button.Pressed, "#btn-add")
    def _add(self) -> None:
        inp = self.query_one("#add-input", Input)
        if self.current and inp.value.strip():
            self.add_task(self.current, str(self.query_one("#add-kind", Select).value), inp.value)
            inp.value = ""

    @on(Input.Submitted, "#ov-input")
    @on(Button.Pressed, "#ov-btn-add")
    def _ov_add(self) -> None:
        inp = self.query_one("#ov-input", Input)
        target = self.query_one("#ov-wt", Select).value
        if not inp.value.strip():
            return
        if target is Select.NULL:
            self.notify("Pick which worktree gets the task", severity="warning")
            return
        self.add_task(Path(str(target)), str(self.query_one("#ov-kind", Select).value), inp.value)
        inp.value = ""

    @on(Button.Pressed, "#btn-expand")
    def _expand(self) -> None:
        path = self.current
        if path is None:
            return
        inp = self.query_one("#add-input", Input)
        kind = str(self.query_one("#add-kind", Select).value)

        def done(result: tuple[str, str] | None) -> None:
            if result:
                self.add_task(path, *result)
                inp.value = ""

        self.push_screen(TaskEditScreen(f"New task for {path.name}", kind, inp.value, "Add to queue"), done)

    @on(Button.Pressed, "#t-up")
    def _t_up(self) -> None:
        self._task_op(lambda p, tid: actions.move_task(self.store, p, tid, -1))

    @on(Button.Pressed, "#t-down")
    def _t_down(self) -> None:
        self._task_op(lambda p, tid: actions.move_task(self.store, p, tid, 1))

    @on(Button.Pressed, "#t-retry")
    def _t_retry(self) -> None:
        self._task_op(lambda p, tid: actions.retry(self.repo, p, tid))

    @on(Button.Pressed, "#t-skip")
    def _t_skip(self) -> None:
        self._task_op(lambda p, tid: actions.skip(self.store, p, tid))

    @on(Button.Pressed, "#t-remove")
    def _t_remove(self) -> None:
        self._task_op(lambda p, tid: actions.remove_task(self.store, p, tid))

    @on(Button.Pressed, "#t-clear")
    def _t_clear(self) -> None:
        if self.current:
            n = actions.clear_finished(self.store, self.current)
            self.notify(f"Cleared {n} finished task(s)", timeout=2)
            self.call_later(self.tick)

    @on(Button.Pressed, "#t-edit")
    def _t_edit(self) -> None:
        path, tid = self.current, self.selected_task_id()
        if not path or not tid:
            return
        t = self.store.load(path).task(tid)
        if not t:
            return

        def done(result: tuple[str, str] | None) -> None:
            if result:
                actions.edit_task(self.store, path, tid, *result)
                self.call_later(self.tick)

        self.push_screen(TaskEditScreen("Edit task", t.kind, t.text), done)

    def _task_op(self, fn) -> None:
        path, tid = self.current, self.selected_task_id()
        if path and tid:
            fn(path, tid)
            self._reset_sigs()
            self.call_later(self.tick)

    # ------------------------------------------------------------ diff

    @on(TabbedContent.TabActivated, "#right")
    def _tab(self, event: TabbedContent.TabActivated) -> None:
        if event.tabbed_content.active == "tab-diff" and self._diff_for != self.current:
            self.load_diff()

    @on(Button.Pressed, "#btn-diff-refresh")
    def _diff_refresh(self) -> None:
        self.load_diff()

    @on(Button.Pressed, "#btn-diff-large")
    def _diff_large(self) -> None:
        if self._diff_changes is not None:
            self.push_screen(DiffScreen(self._diff_changes, self.query_one("#diff", DiffView).picked))

    @on(Select.Changed, "#diff-since")
    def _diff_since(self, event: Select.Changed) -> None:
        if not event.value or event.value is Select.BLANK or event.value == self._diff_key_shown or self.current is None:
            return  # grove setting it, not you
        self._diff_keys[self.current] = str(event.value)
        self.load_diff()

    def diff_ranges(self, path: Path, st: WtState) -> list[DiffRange]:
        """The changes there are to see here: this branch's (a worktree), since before your tasks here,
        and each task's own (from where it started to where the next one did, or to now)."""
        ranges: list[DiffRange] = []
        wt = next((w for w in self.wts if w.path == path), None)
        if wt is not None and not wt.is_main:
            base = st.base or git.current_branch(self.repo.root)
            split = git.git("merge-base", base, "HEAD", cwd=path, check=False).strip() if base else ""
            if split:
                ranges.append(DiffRange("branch", f"This branch, since {base}", split, "", f"Changes since {base}"))
        mine = sorted((t for t in st.tasks if t.group == "user" and t.before and t.started), key=lambda t: t.started or 0)
        if len(mine) > 1:
            ranges.append(DiffRange("all", f"Your {len(mine)} tasks here", mine[0].before, "",
                                    f"Changes since before “{mine[0].title}”"))
        for i in reversed(range(len(mine))):
            t = mine[i]
            end = mine[i + 1].before if i + 1 < len(mine) else ""
            icon = "✦" if t.kind == "prompt" else "$"
            ranges.append(DiffRange(f"task:{t.id}", f"{icon} {t.title}", t.before, end,
                                    f"“{t.title}”: what it changed" + ("" if end else " (and since)")))
        if not ranges:
            ranges.append(DiffRange("head", "Not committed yet", "HEAD", "", "Changes not committed yet"))
        return ranges

    @work(thread=True, exclusive=True, group="diff")
    def load_diff(self) -> None:
        path = self.current
        if path is None:
            return
        ranges = self.diff_ranges(path, self.store.load(path))
        wanted = self._diff_keys.get(path)
        picked = next((r for r in ranges if r.key == wanted), None)
        changes = None
        if picked is None:  # yours to pick; until then this branch, or (when it shows nothing: in the main
            for r in ranges:  # checkout, or once it's pushed and merged) since before your tasks here
                changes = load_changes(path, r.start, r.end, r.title)
                picked = r
                if changes.files:
                    break
        else:
            changes = load_changes(path, picked.start, picked.end, picked.title)
        self.call_from_thread(self._show_diff, path, ranges, picked, changes)

    def _show_diff(self, path: Path, ranges: list[DiffRange], picked: DiffRange, changes: Changes) -> None:
        if path != self.current:
            return
        self._diff_for = path
        self._diff_changes = changes
        self._diff_key_shown = picked.key
        since = self.query_one("#diff-since", Select)
        options = [(r.label, r.key) for r in ranges]
        with since.prevent(Select.Changed):  # grove's own: not you picking
            if options != self._diff_options:
                self._diff_options = options
                since.set_options(options)
            since.value = picked.key
        empty = "No changes yet." if picked.key in ("branch", "head") else "Nothing changed."
        self.query_one("#diff", DiffView).show(changes, self.query_one("#diff", DiffView).picked, empty=empty)

    # ------------------------------------------------------------ top bar & misc buttons

    def action_settings(self) -> None:
        def done(_: None) -> None:
            self.settings = load_settings()
            self._header_sig = None
            self._reset_sigs()

        self.push_screen(SettingsScreen(self.repo, self.settings, self.current), done)

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    @on(Button.Pressed)
    def _buttons(self, event: Button.Pressed) -> None:
        handlers = {
            "btn-settings": self.action_settings,
            "btn-help": self.action_help,
            "btn-run": self.action_run,
            "btn-pause": self.action_pause,
            "btn-stop": self.action_stop,
            "btn-chat": self.action_open_chat,
            "btn-shell": self.action_shell,
            "btn-editor": self.action_editor,
            "btn-pin": self.action_pin,
            "btn-remove": self.action_remove_worktree,
            "btn-add-chat": self.action_new_chat,
            "btn-update": self.action_update,
            "btn-suggestions": self.action_suggestions,
            "ov-recommend": self.action_recommend,
            "btn-alf": self.action_deploy,
            "btn-browser": self.action_browser,
            "btn-deploy": self.action_deploy,
            "btn-done": self.action_done_adding,
            "ad-setup": self.action_alf_computer,
            "ad-more": self._ad_more,
            "ad-close": self._ad_close,
            "term-select": self.action_native_select,
            "cc-select": self.action_native_select,
            "cc-ok": self._copy_checked,
        }
        fn = handlers.get(event.button.id or "")
        if fn:
            fn()
