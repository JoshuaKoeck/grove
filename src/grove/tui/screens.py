"""Modal dialogs and the settings screen."""

from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Checkbox,
    Input,
    Label,
    ListItem,
    ListView,
    RichLog,
    Select,
    Static,
    Switch,
    TextArea,
)

from .. import actions, config, git, update
from ..config import (
    KIND_CHOICES,
    ON_FAIL_CHOICES,
    ON_FAIL_LABELS,
    WHEN_CHOICES,
    WHEN_LABELS,
    DefaultTask,
    Settings,
)
from .theme import ERROR, FAINT, FG, MUTED, RUNNING, SUCCESS

KIND_OPTIONS = [("Prompt for the agent", "prompt"), ("Shell command", "shell")]


# ---------------------------------------------------------------- first run


class AgentPickerScreen(ModalScreen[str | None]):
    """Asked once: which coding agent new worktrees use."""

    def __init__(self, settings: Settings, first_run: bool) -> None:
        super().__init__()
        self.settings = settings
        self.first_run = first_run

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="agent-picker"):
            yield Label("Welcome to grove" if self.first_run else "Default coding agent", classes="title")
            yield Static(
                "Which coding agent should new worktrees use?\n"
                "You only pick this once. Change it later in Settings, "
                "or pick a different agent for a single worktree.",
                classes="muted",
            )
            self.keys = list(self.settings.agents)
            any_installed = False
            for i, a in enumerate(self.settings.agents.values()):
                installed = config.agent_installed(a)
                any_installed |= installed
                label = a.label + ("" if installed else "  (not installed)")
                if a.key == self.settings.default_agent:
                    label += "  ✓ current"
                yield Button(
                    label,
                    id=f"agent-{i}",
                    variant="primary" if installed else "default",
                    disabled=not installed,
                    classes="agent-choice",
                )
            if not any_installed:
                yield Static(
                    "None of these are installed yet. Install one (or add yours to config.toml), "
                    "then pick it in Settings.",
                    classes="error",
                )
            if not self.first_run or not any_installed:
                yield Button("Not now" if self.first_run else "Cancel", id="cancel", classes="agent-choice")

    @on(Button.Pressed)
    def picked(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        self.dismiss(self.keys[int(bid.removeprefix("agent-"))] if bid.startswith("agent-") else None)


# ---------------------------------------------------------------- confirm


class ConfirmScreen(ModalScreen[str | None]):
    """Generic question with a few buttons. Returns the chosen button id."""

    def __init__(self, title: str, message: str, buttons: list[tuple[str, str, str]]) -> None:
        super().__init__()
        self.title_text = title
        self.message = message
        self.buttons = buttons  # (id, label, variant)

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.title_text, classes="title")
            yield Static(self.message, classes="message")
            with Horizontal(classes="buttons"):
                for bid, label, variant in self.buttons:
                    yield Button(label, id=bid, variant=variant)  # type: ignore[arg-type]
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None if event.button.id == "cancel" else event.button.id)

    def key_escape(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- chats


class ChatScreen(ModalScreen[tuple[str, str, str] | None]):
    """A new chat, or the options for one. Returns (action, name, agent), where action is "open",
    "fresh" (open it with a new conversation), "save" or "remove"."""

    def __init__(self, settings: Settings, name: str = "", agent: str = "", info: str = "") -> None:
        super().__init__()
        self.settings = settings
        self.new = not name
        self.name_value = name
        self.agent_value = agent or settings.agent(None).key
        self.info = info

    def compose(self) -> ComposeResult:
        agents = self.settings.agents.values()
        with Vertical(id="dialog", classes="chat-dialog"):
            yield Label("New chat" if self.new else self.name_value, classes="title")
            yield Static(
                self.info
                or "The agent as you'd run it yourself, in the main checkout. Its own commands work there, "
                "like /mcp or ! for a shell command. It runs inside grove and keeps running while "
                "you look at something else (ctrl+] leaves it).",
                classes="message muted",
            )
            with Grid(classes="two-col"):
                with Vertical():
                    yield Label("Name")
                    yield Input(value=self.name_value, placeholder="optional", id="chat-name")
                with Vertical():
                    yield Label("Agent")
                    yield Select(
                        [(a.label + ("" if config.agent_installed(a) else " (not installed)"), a.key) for a in agents],
                        value=self.agent_value,
                        allow_blank=False,
                        id="chat-agent",
                    )
            with Horizontal(classes="buttons"):
                if self.new:
                    yield Button("Start chat", id="open", variant="primary")
                else:
                    yield Button("Open", id="open", variant="primary")
                    yield Button("New conversation", id="fresh",
                                 tooltip="Leave this conversation in the agent's history and start another")
                    yield Button("Remove", id="remove", variant="error",
                                 tooltip="Take it off the list; the conversation stays in the agent's history")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        if self.new:
            self.query_one("#chat-name", Input).focus()
        else:
            self.query_one("#open", Button).focus()

    def _result(self, action: str) -> tuple[str, str, str]:
        return (action, self.query_one("#chat-name", Input).value.strip(), str(self.query_one("#chat-agent", Select).value))

    @on(Input.Submitted, "#chat-name")
    def _submitted(self) -> None:
        self.dismiss(self._result("open" if self.new else "save"))

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None if event.button.id == "cancel" else self._result(str(event.button.id)))

    def key_escape(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- update


class UpdateScreen(ModalScreen[str | None]):
    """What's new, and installing it. Returns "restart" once it's installed (macOS, Linux), or
    "quit" when the update waits for grove to close (Windows)."""

    def __init__(self, changes: list[update.Change]) -> None:
        super().__init__()
        self.changes = changes

    def compose(self) -> ComposeResult:
        n = len(self.changes)
        news = Text()
        for c in self.changes[:8]:
            news.append("  ·  ", style=MUTED)
            news.append(c.title + "\n", style=FG)
        if n > 8:
            news.append(f"     and {n - 8} more\n", style=MUTED)
        with Vertical(id="dialog", classes="wide update-dialog"):
            yield Label("Update grove", classes="title")
            yield Static(
                f"You have {update.describe()}. "
                + (f"{n} update{'s' if n != 1 else ''} on GitHub:" if n else "Install the newest version from GitHub."),
                classes="muted",
            )
            yield Static(news, id="update-news")
            log = RichLog(id="update-log", wrap=True, markup=False)
            log.display = False
            yield log
            yield Static("", id="update-status")
            with Horizontal(classes="buttons"):
                yield Button("Update now", id="update-go", variant="primary")
                yield Button("Restart grove", id="update-restart", variant="primary")
                yield Button("Copy command", id="update-copy")
                yield Button("Later", id="cancel")

    def on_mount(self) -> None:
        for bid in ("#update-restart", "#update-copy"):
            self.query_one(bid, Button).display = False
        self.query_one("#update-go", Button).focus()

    def _status(self, text: str, style: str = FG) -> None:
        self.query_one("#update-status", Static).update(Text(text, style=style))

    @on(Button.Pressed, "#update-go")
    def _go(self) -> None:
        argv = update.install_argv()
        if argv is None:
            self._status(
                "grove can't find the tool that installed it (uv) on your PATH. "
                f"Run the install command again:\n\n  {update.install_command()}"
            )
            self.query_one("#update-go", Button).display = False
            self.query_one("#update-copy", Button).display = True
            return
        if update.AFTER_EXIT:
            update.update_after_exit(argv)
            self.dismiss("quit")
            return
        self.query_one("#update-go", Button).disabled = True
        self.query_one("#update-log", RichLog).display = True
        self._status("Updating…", RUNNING)
        self._install(argv)

    @work(thread=True, exclusive=True)
    def _install(self, argv: list[str]) -> None:
        log = self.query_one("#update-log", RichLog)
        try:
            proc = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, errors="replace", env={**os.environ, "NO_COLOR": "1"},
            )
        except OSError as e:
            self.app.call_from_thread(self._done, False, str(e))
            return
        assert proc.stdout is not None
        for line in proc.stdout:
            self.app.call_from_thread(log.write, line.rstrip())
        self.app.call_from_thread(self._done, proc.wait() == 0, "")

    def _done(self, ok: bool, error: str) -> None:
        go = self.query_one("#update-go", Button)
        if ok:
            self._status("grove is updated. Restart it to use the new version.", SUCCESS)
            go.display = False
            restart = self.query_one("#update-restart", Button)
            restart.display = True
            restart.focus()
        else:
            self._status(error or "The update failed (see above).", ERROR)
            go.disabled = False
            go.label = "Try again"

    @on(Button.Pressed, "#update-restart")
    def _restart(self) -> None:
        self.dismiss("restart")

    @on(Button.Pressed, "#update-copy")
    def _copy(self) -> None:
        self.app.copy_to_clipboard(update.install_command())
        self.notify("Copied the install command", timeout=2)

    @on(Button.Pressed, "#cancel")
    def _later(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- new worktree


class NewWorktreeScreen(ModalScreen[Path | None]):
    def __init__(self, repo: git.Repo, settings: Settings) -> None:
        super().__init__()
        self.repo = repo
        self.settings = settings

    def compose(self) -> ComposeResult:
        branches = git.local_branches(self.repo)
        current = git.current_branch(self.repo.root)
        if current not in branches and branches:
            current = branches[0]
        agents = self.settings.agents.values()
        default_agent = self.settings.agent(None).key
        with Vertical(id="dialog", classes="wide"):
            yield Label("New worktree", classes="title")
            yield Label("Name")
            yield Input(placeholder="e.g. fix-login", id="name")
            yield Static("", id="preview", classes="muted")
            with Grid(classes="two-col"):
                with Vertical():
                    yield Label("Start from branch")
                    yield Select([(b, b) for b in branches], value=current, allow_blank=False, id="base")
                with Vertical():
                    yield Label("Agent")
                    yield Select(
                        [(a.label + ("" if config.agent_installed(a) else " (not installed)"), a.key) for a in agents],
                        value=default_agent,
                        allow_blank=False,
                        id="agent",
                    )
            yield Label("First tasks (optional, one per line)")
            yield TextArea(id="tasks", placeholder="Add a login page with email + password\nWrite tests for it")
            yield Static("", id="error", classes="error")
            with Horizontal(classes="buttons"):
                yield Button("Create", id="create", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#name", Input).focus()
        self._update_preview("")

    @on(Input.Changed, "#name")
    def _name_changed(self, event: Input.Changed) -> None:
        self._update_preview(event.value)

    def _update_preview(self, raw: str) -> None:
        name = git.slugify(raw) if raw.strip() else "<name>"
        path = actions.worktree_path_for(self.repo, self.settings, name)
        try:
            shown = path.relative_to(self.repo.root.parent)
            shown = f"../{shown}"
        except ValueError:
            shown = str(path)
        self.query_one("#preview", Static).update(f"Branch {self.settings.branch_prefix}{name}  ·  folder {shown}")

    @on(Input.Submitted, "#name")
    def _submit(self) -> None:
        self._create()

    @on(Button.Pressed, "#create")
    def _create_pressed(self) -> None:
        self._create()

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)

    def _create(self) -> None:
        name = self.query_one("#name", Input).value.strip()
        if not name:
            self.query_one("#error", Static).update("Give the worktree a name.")
            return
        base = str(self.query_one("#base", Select).value)
        agent = str(self.query_one("#agent", Select).value)
        tasks = self.query_one("#tasks", TextArea).text.splitlines()
        self.query_one("#create", Button).disabled = True
        self.query_one("#error", Static).update("Creating…")
        self._do_create(name, base, agent, tasks)

    @work(thread=True, exclusive=True)
    def _do_create(self, name: str, base: str, agent: str, tasks: list[str]) -> None:
        try:
            path = actions.create_worktree(self.repo, self.settings, name, base, agent, tasks)
        except actions.ActionError as e:
            self.app.call_from_thread(self._failed, str(e))
            return
        self.app.call_from_thread(self.dismiss, path)

    def _failed(self, msg: str) -> None:
        self.query_one("#error", Static).update(msg)
        self.query_one("#create", Button).disabled = False


# ---------------------------------------------------------------- remove worktree


class RemoveWorktreeScreen(ModalScreen[tuple[bool, bool] | None]):
    def __init__(self, wt: git.Worktree, changed: int, running: bool) -> None:
        super().__init__()
        self.wt = wt
        self.changed = changed
        self.running = running

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(f"Remove {self.wt.name}?", classes="title")
            lines = [f"This deletes the folder {self.wt.path}"]
            if self.changed:
                lines.append(f"⚠ It has {self.changed} uncommitted change(s), which will be lost.")
            if self.running:
                lines.append("⚠ Its queue is running and will be stopped.")
            yield Static("\n".join(lines), classes="message")
            if self.wt.branch:
                yield Checkbox(f"Also delete the branch {self.wt.branch}", id="delete-branch")
            with Horizontal(classes="buttons"):
                yield Button("Remove", id="remove", variant="error")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "remove":
            self.dismiss(None)
            return
        boxes = self.query("#delete-branch")
        delete_branch = bool(boxes) and boxes.first(Checkbox).value
        self.dismiss((self.changed > 0, delete_branch))

    def key_escape(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- task editor


class TaskEditScreen(ModalScreen[tuple[str, str] | None]):
    """Write or edit one task. Returns (kind, text)."""

    def __init__(self, title: str, kind: str = "prompt", text: str = "", ok_label: str = "Save") -> None:
        super().__init__()
        self.heading = title
        self.kind = kind
        self.text = text
        self.ok_label = ok_label

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide"):
            yield Label(self.heading, classes="title")
            yield Select(KIND_OPTIONS, value=self.kind, allow_blank=False, id="kind")
            yield TextArea(self.text, id="text", classes="tall")
            with Horizontal(classes="buttons"):
                yield Button(self.ok_label, id="ok", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#text", TextArea).focus()

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            text = self.query_one("#text", TextArea).text.strip()
            if text:
                self.dismiss((str(self.query_one("#kind", Select).value), text))
                return
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)


# ---------------------------------------------------------------- settings


class DefaultItem(ListItem):
    class Toggle(Message):
        def __init__(self, item: "DefaultItem") -> None:
            super().__init__()
            self.item = item

    def __init__(self, task: DefaultTask, overridden: bool) -> None:
        super().__init__()
        self.dt = task
        self.overridden = overridden

    def on_click(self, event) -> None:
        if event.x <= 2:  # the ●/○ dot
            self.post_message(self.Toggle(self))

    def compose(self) -> ComposeResult:
        t = self.dt
        line = Text()
        line.append("● " if t.enabled else "○ ", style=SUCCESS if t.enabled else FAINT)
        line.append(t.name, style=FG if t.enabled else MUTED)
        line.append(f"  {t.kind}" + (" · repo" if t.scope == "repo" else ""), style=FAINT)
        if self.overridden:
            line.append(" · overridden in this repo", style=RUNNING)
        yield Static(line)


class SettingsScreen(Screen[None]):
    """Default agent + the default tasks that get added to queues."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, repo: git.Repo, settings: Settings, current_wt: Path | None) -> None:
        super().__init__()
        self.repo = repo
        self.settings = settings
        self.current_wt = current_wt
        self.tasks: list[DefaultTask] = config.load_task_lists(repo.state_root)
        self.selected: int | None = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="settings-top"):
            yield Label("Settings", classes="title")
            yield Static("", id="agent-line")
            yield Button("Change agent", id="change-agent", compact=True)
            yield Button("✨ Recommend", id="recommend", compact=True,
                         tooltip="Your agent looks at this repository (reading only) and suggests default tasks "
                                 "and settings for it. You pick what to apply.")
            yield Button("Tools", id="tools", compact=True, tooltip="Install or sign in the tools grove runs")
            yield Button("Open config.toml", id="open-config", compact=True)
            yield Button("Close", id="close", compact=True, variant="primary")
        with Horizontal(id="settings-body"):
            with Vertical(id="defaults-left"):
                yield Label("Default tasks", classes="section")
                yield Static(
                    "Added to every worktree's queue automatically. Click one to edit it, "
                    "or click its dot to turn it on or off.",
                    classes="muted",
                )
                yield VerticalScroll(id="defaults-groups")
                with Horizontal(classes="buttons"):
                    yield Button("+ New", id="new", compact=True, variant="success")
                    yield Button("↑", id="up", compact=True)
                    yield Button("↓", id="down", compact=True)
            with VerticalScroll(id="defaults-form"):
                with Horizontal(classes="inline"):
                    yield Switch(True, id="f-enabled")
                    yield Label("Enabled")
                yield Label("Name")
                yield Input(id="f-name", compact=True)
                yield Label("When")
                yield Select([(WHEN_LABELS[w], w) for w in WHEN_CHOICES], allow_blank=False, id="f-when", compact=True)
                yield Label("What")
                yield Select(KIND_OPTIONS, allow_blank=False, id="f-kind", compact=True)
                yield Label("Command or prompt", id="f-run-label")
                yield TextArea(id="f-run")
                yield Static(
                    "Shell commands run in the worktree with $GROVE_BRANCH, $GROVE_BASE, "
                    "$GROVE_REPO, $GROVE_WORKTREE and $GROVE_TASK set.",
                    classes="muted",
                )
                yield Label("If it fails")
                yield Select(
                    [(ON_FAIL_LABELS[o], o) for o in ON_FAIL_CHOICES], allow_blank=False, id="f-onfail", compact=True
                )
                with Horizontal(classes="inline", id="f-fixes-row"):
                    yield Label("Give up after")
                    yield Input("3", id="f-fixes", type="integer", classes="small", compact=True)
                    yield Label("fix attempts")
                yield Label("Applies to")
                yield Select(
                    [("All repos", "global"), (f"Only {self.repo.name}", "repo")],
                    allow_blank=False,
                    id="f-scope",
                    compact=True,
                )
                with Horizontal(classes="buttons"):
                    yield Button("Save", id="save", variant="primary")
                    yield Button("Run it now", id="run-now")
                    yield Button("Delete", id="delete", variant="error")

    def on_mount(self) -> None:
        self._agent_line()
        self._render_list()
        self._load_form(0 if self.tasks else None)

    def _agent_line(self) -> None:
        a = self.settings.agent(None)
        line = Text()
        line.append("Default agent  ", style=MUTED)
        line.append(a.label, style="bold")
        self.query_one("#agent-line", Static).update(line)

    def _render_list(self) -> None:
        box = self.query_one("#defaults-groups", VerticalScroll)
        box.remove_children()
        repo_names = {t.name for t in self.tasks if t.scope == "repo"}
        widgets = []
        for when in WHEN_CHOICES:
            items = [
                DefaultItem(t, t.scope == "global" and t.name in repo_names)
                for t in self.tasks
                if t.when == when
            ]
            widgets.append(Label(WHEN_LABELS[when], classes="group-label"))
            if items:
                lv = ListView(*items, initial_index=None, classes="defaults-list")
                widgets.append(lv)
            else:
                widgets.append(Static("  nothing", classes="muted"))
        box.mount_all(widgets)
        self.call_after_refresh(self._mark_selected)

    def _mark_selected(self) -> None:
        for item in self.query(DefaultItem):
            sel = self.selected is not None and item.dt is self.tasks[self.selected]
            item.set_class(sel, "-current")

    @on(DefaultItem.Toggle)
    def _dot_toggle(self, event: "DefaultItem.Toggle") -> None:
        if event.item.dt not in self.tasks:
            return
        i = self.tasks.index(event.item.dt)
        t = replace(self.tasks[i], enabled=not self.tasks[i].enabled)
        self.tasks[i] = t
        self._persist(("Enabled " if t.enabled else "Disabled ") + f"“{t.name}”")
        self._load_form(i)

    @on(ListView.Selected, ".defaults-list")
    def _picked(self, event: ListView.Selected) -> None:
        # a click on the dot also selects; by then the list was redrawn, so the item may be stale
        if isinstance(event.item, DefaultItem) and event.item.dt in self.tasks:
            self._load_form(self.tasks.index(event.item.dt))

    def _load_form(self, idx: int | None) -> None:
        self.selected = idx
        form = self.query_one("#defaults-form")
        form.display = idx is not None
        if idx is None:
            return
        t = self.tasks[idx]
        self.query_one("#f-name", Input).value = t.name
        self.query_one("#f-when", Select).value = t.when
        self.query_one("#f-kind", Select).value = t.kind
        self.query_one("#f-run", TextArea).text = t.run
        self.query_one("#f-onfail", Select).value = t.on_fail
        self.query_one("#f-fixes", Input).value = str(t.max_fixes)
        self.query_one("#f-scope", Select).value = t.scope
        self.query_one("#f-enabled", Switch).value = t.enabled
        self.query_one("#f-fixes-row").display = t.on_fail == "fix"
        self.query_one("#run-now", Button).disabled = self.current_wt is None
        self._mark_selected()

    @on(Select.Changed, "#f-onfail")
    def _onfail_changed(self, event: Select.Changed) -> None:
        self.query_one("#f-fixes-row").display = event.value == "fix"

    def _form_task(self) -> DefaultTask | None:
        if self.selected is None:
            return None
        try:
            fixes = max(1, int(self.query_one("#f-fixes", Input).value or 3))
        except ValueError:
            fixes = 3
        return replace(
            self.tasks[self.selected],
            name=self.query_one("#f-name", Input).value.strip() or "Task",
            when=str(self.query_one("#f-when", Select).value),
            kind=str(self.query_one("#f-kind", Select).value),
            run=self.query_one("#f-run", TextArea).text.strip(),
            on_fail=str(self.query_one("#f-onfail", Select).value),
            max_fixes=fixes,
            scope=str(self.query_one("#f-scope", Select).value),
            enabled=self.query_one("#f-enabled", Switch).value,
        )

    def _persist(self, msg: str) -> None:
        try:
            config.save_default_tasks(self.repo.state_root, self.tasks)
        except OSError as e:
            self.notify(f"Couldn't save: {e}", severity="error")
            return
        self._render_list()
        self.notify(msg, timeout=2)

    @on(Button.Pressed, "#save")
    def _save(self) -> None:
        t = self._form_task()
        if t is None:
            return
        if not t.run:
            self.notify("Add a command or prompt first", severity="warning")
            return
        self.tasks[self.selected] = t  # type: ignore[index]
        self._persist(f"Saved “{t.name}”")

    @on(Switch.Changed, "#f-enabled")
    def _toggle(self, event: Switch.Changed) -> None:
        if self.selected is None or self.tasks[self.selected].enabled == event.value:
            return
        self.tasks[self.selected] = replace(self.tasks[self.selected], enabled=event.value)
        self._persist(("Enabled " if event.value else "Disabled ") + f"“{self.tasks[self.selected].name}”")

    @on(Button.Pressed, "#new")
    def _new(self) -> None:
        t = DefaultTask(name="New task", when="at_end", kind="shell", run="", scope="global")
        self.tasks.append(t)
        self._render_list()
        self._load_form(len(self.tasks) - 1)
        self.query_one("#f-name", Input).focus()

    @on(Button.Pressed, "#delete")
    def _delete(self) -> None:
        if self.selected is None:
            return
        t = self.tasks.pop(self.selected)
        self._persist(f"Deleted “{t.name}”")
        self._load_form(min(self.selected, len(self.tasks) - 1) if self.tasks else None)

    @on(Button.Pressed, "#up")
    def _up(self) -> None:
        self._move(-1)

    @on(Button.Pressed, "#down")
    def _down(self) -> None:
        self._move(1)

    def _move(self, delta: int) -> None:
        i = self.selected
        if i is None:
            return
        t = self.tasks[i]
        j = i + delta
        while 0 <= j < len(self.tasks) and self.tasks[j].when != t.when:
            j += delta
        if not 0 <= j < len(self.tasks):
            return
        self.tasks[i], self.tasks[j] = self.tasks[j], self.tasks[i]
        self.selected = j
        self._persist("Reordered")

    @on(Button.Pressed, "#run-now")
    def _run_now(self) -> None:
        t = self._form_task()
        if t is None or self.current_wt is None or not t.run:
            return
        actions.queue_default(self.repo, self.settings, self.current_wt, t)
        self.notify(f"Queued “{t.name}” in {self.current_wt.name}", timeout=2)

    @on(Button.Pressed, "#change-agent")
    def _change_agent(self) -> None:
        def done(key: str | None) -> None:
            if key:
                config.set_default_agent(key)
                self.settings = config.load_settings()
                self.app.settings = self.settings  # type: ignore[attr-defined]
                self._agent_line()
                self.notify(f"New worktrees will use {self.settings.agent(key).label}", timeout=3)

        self.app.push_screen(AgentPickerScreen(self.settings, first_run=False), done)

    @on(Button.Pressed, "#recommend")
    def _recommend(self) -> None:
        self.app.action_recommend()  # type: ignore[attr-defined]

    def reload(self) -> None:
        """Recommendations were applied: show the tasks as they are now."""
        self.settings = config.load_settings()
        self.tasks = config.load_task_lists(self.repo.state_root)
        self._render_list()
        self._load_form(0 if self.tasks else None)

    @on(Button.Pressed, "#tools")
    def _tools(self) -> None:
        self.dismiss(None)
        self.app.call_later(self.app.action_tools)  # type: ignore[attr-defined]

    @on(Button.Pressed, "#open-config")
    def _open_config(self) -> None:
        self.app.open_editor(config.config_dir() / "config.toml")  # type: ignore[attr-defined]

    @on(Button.Pressed, "#close")
    def action_close(self) -> None:
        self.dismiss(None)


class NativeSelectScreen(ModalScreen[None]):
    """grove lets go of the mouse, so your terminal's own selection and copy work (⌘C, ctrl+shift+C).
    Nothing changes on screen but a line at the bottom; any key gives the mouse back."""

    DEFAULT_CSS = """
    NativeSelectScreen #native-bar {
        dock: bottom; width: 100%; height: 1; padding: 0 1;
        background: #F2B950; color: #11141B; text-style: bold;
    }
    """

    def compose(self) -> ComposeResult:
        yield Static("Your terminal has the mouse: select and copy with it as usual (⌘C on a Mac). Any key gives it back to grove.",
                     id="native-bar")

    def on_mount(self) -> None:
        driver = self.app._driver
        if driver is None or not hasattr(driver, "_disable_mouse_support"):
            self.app.notify("This terminal can't hand the mouse back", severity="warning")
            self.dismiss(None)
            return
        driver._disable_mouse_support()

    def on_unmount(self) -> None:
        driver = self.app._driver
        if driver is not None and hasattr(driver, "_enable_mouse_support"):
            driver._enable_mouse_support()

    def on_key(self, event) -> None:
        event.stop()
        event.prevent_default()
        self.dismiss(None)


class HelpScreen(ModalScreen[None]):
    TEXT = """\
[b]Chats[/b] (top left) are plain agent sessions in the main checkout, as if you
had started the agent yourself: /mcp, ! shell commands and the rest all work.
Click one to open it, + for another, ⋯ to rename, start over or remove one.

Chats, Open, Shell and deploys run in a [b]terminal panel[/b] inside grove. Every key
goes to the program there; click outside it or press ctrl+] to come back.
Drag over its text to copy it (double click: a word, triple: the line).
Over SSH, and copies don't reach your clipboard? F7 (fn+F7 on a Mac) or ⌶ Select
hands the mouse to your terminal, to select and copy with it; any key gives it back.

[b]▟▙ alf[/b] (top bar) and [b]▟▙ Deploy[/b] (a worktree) deploy to Alf: live, as a
candidate, or to a preview of the worktree's own. The first time, it installs
Alf's CLI and signs you in.

[b]Tools[/b] (Settings): the CLIs grove runs. Install runs each one's own installer
in the panel, then signs it in. grove offers them at start when one is missing.

[b]Always on[/b]: the card in the bottom right sets grove up on an Alf computer,
kept until you delete it, so your queues keep going with your laptop shut.

[b]↑ Update[/b] shows up top right when a newer grove is out.

[b]Worktrees[/b] are below. Click one to open it. ★ pinned ones stay on top.
Each worktree has its own branch, folder and agent conversation.

[b]Queue[/b]: type a task at the bottom and press Enter. Tasks run one by one in
the background, continuing the same agent conversation. They keep running
after you quit grove.

[b]Default tasks[/b] (Settings) are added for you: when a worktree is created,
before or after each prompt, and when you're done (e.g. push and watch CI).
Those end tasks wait for [b]✓ Done adding[/b] (above the add-task box), so they
don't run while you're still adding tasks. A default set to "fix" asks the
agent to fix a failure, then runs the end tasks again.

[b]Access[/b] (next to the agent): how much it may do on its own. Ask first,
Auto, or Allow all. When Claude Code wants to do more, or asks you a question,
the worktree shows it above the queue: answer with the buttons there.

[b]Open[/b] (in a worktree) opens the agent there, continuing the queue's
conversation so you can take over.

[b]Keys[/b]  c chat · n new · a add task · r run · p pause · x stop · o open agent
      t shell · e editor · P pin · s settings · ? help · q quit"""

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide"):
            yield Label("How grove works", classes="title")
            with VerticalScroll(id="help-body"):
                yield Static(self.TEXT, markup=True)
            with Horizontal(classes="buttons"):
                yield Button("Got it", id="ok", variant="primary")

    @on(Button.Pressed)
    def close(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)
