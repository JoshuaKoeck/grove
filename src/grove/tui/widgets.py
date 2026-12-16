"""List rows for the sidebar (worktrees) and the queue (tasks)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rich.table import Table
from rich.text import Text
from textual.widgets import ListItem, Static

from ..store import DONE, FAILED, PENDING, RUNNING, SKIPPED, Task

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

GROUP_TAG = {
    "on_create": "setup",
    "before_each": "before",
    "after_each": "after",
    "at_end": "end",
    "fix": "fix",
    "user": "",
}


def fmt_duration(secs: float | None) -> str:
    if secs is None:
        return ""
    secs = int(secs)
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m {secs % 60:02d}s"
    return f"{secs // 3600}h {secs % 3600 // 60:02d}m"


@dataclass
class WtView:
    path: Path
    name: str
    branch: str
    is_main: bool
    pinned: bool
    running: bool
    paused: bool
    failed: bool
    interrupted: bool
    done: int
    total: int
    pending: int
    changed: int
    ahead: int
    activity: str
    agent_label: str


def sub_line(v: WtView, with_agent: bool) -> Text:
    parts: list[tuple[str, str]] = []
    if v.is_main or v.branch != v.name:
        parts.append((v.branch or "detached HEAD", "dim"))
    if with_agent:
        parts.append((v.agent_label, "dim"))
    if v.changed:
        parts.append((f"{v.changed} changed", "yellow dim"))
    if v.ahead:
        parts.append((f"↑{v.ahead}", "cyan dim"))
    out = Text()
    for i, (txt, style) in enumerate(parts):
        if i:
            out.append(" · ", style="dim")
        out.append(txt, style=style)
    return out


def wt_text(v: WtView, frame: int, selected: bool) -> Table:
    if v.running:
        icon, style = SPINNER[frame % len(SPINNER)], "bold yellow"
    elif v.failed:
        icon, style = "✗", "bold red"
    elif v.interrupted:
        icon, style = "⚠", "yellow"
    elif v.paused and v.pending:
        icon, style = "⏸", "yellow"
    elif v.pending:
        icon, style = "○", "cyan"
    elif v.total:
        icon, style = "✓", "green"
    else:
        icon, style = "·", "dim"

    grid = Table.grid(expand=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True)

    name = Text()
    if v.pinned:
        name.append("📌 ")
    name.append(v.name, style="bold" if selected else "")
    counts = Text()
    if v.total:
        counts.append(f"{v.done}/{v.total} ", style="dim")
    counts.append(icon, style=style)
    grid.add_row(name, counts)

    grid.add_row(sub_line(v, with_agent=True), Text(""))

    if v.activity:
        grid.add_row(Text(v.activity, style="italic dim"), Text(""))
    return grid


class WorktreeItem(ListItem):
    def __init__(self, view: WtView) -> None:
        super().__init__(classes="wt-item")
        self.view = view
        self._body = Static()

    def compose(self):
        yield self._body

    def show(self, view: WtView, frame: int, selected: bool) -> None:
        self.view = view
        self._body.update(wt_text(view, frame, selected))
        self.set_class(selected, "-current")


def task_text(t: Task, frame: int, runner_alive: bool) -> Table:
    if t.status == RUNNING and not runner_alive:
        icon, style = "⚠", "yellow"
    elif t.status == RUNNING:
        icon, style = SPINNER[frame % len(SPINNER)], "bold yellow"
    else:
        icon, style = {
            PENDING: ("○", "dim"),
            DONE: ("✓", "green"),
            FAILED: ("✗", "bold red"),
            SKIPPED: ("⤼", "dim"),
        }.get(t.status, ("?", ""))

    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(width=1, no_wrap=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis", min_width=12)
    grid.add_column(justify="right", no_wrap=True, max_width=24, overflow="ellipsis")

    title = Text()
    if t.kind == "shell":
        title.append("$ ", style="magenta")
    title_style = "dim strike" if t.status == SKIPPED else ("dim" if t.is_auto and t.status == PENDING else "")
    title.append(t.title, style=title_style)

    meta = []
    tag = GROUP_TAG.get(t.group, "")
    if tag:
        meta.append(tag)
    if t.status == RUNNING and not runner_alive:
        meta.append("interrupted")
    elif t.status in (RUNNING, DONE, FAILED):
        meta.append(fmt_duration(t.duration))
    if t.status == FAILED and t.exit_code not in (None, 0):
        meta.append(f"exit {t.exit_code}")
    grid.add_row(Text(icon, style=style), title, Text(" · ".join(m for m in meta if m), style="dim"))
    if t.note and t.status != SKIPPED:
        note_style = "red" if t.status == FAILED else "dim italic"
        grid.add_row(Text(""), Text(t.note, style=note_style), Text(""))
    return grid


class TaskItem(ListItem):
    def __init__(self, task: Task) -> None:
        super().__init__(classes="task-item")
        self.task_id = task.id
        self.task_data = task
        self._body = Static()

    def compose(self):
        yield self._body

    def show(self, task: Task, frame: int, runner_alive: bool, viewing: bool) -> None:
        self.task_data = task
        self._body.update(task_text(task, frame, runner_alive))
        self.set_class(viewing, "-viewing")
        self.set_class(task.status == FAILED, "-failed")


# ---------------------------------------------------------------- overview cards

from textual.message import Message  # noqa: E402

from ..store import WtState  # noqa: E402


def _ago(ts: float | None) -> str:
    import time

    if not ts:
        return ""
    return fmt_duration(time.time() - ts) + " ago"


def card_body(v: WtView, st: WtState, frame: int, alive: bool, max_next: int = 4) -> Table:
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(width=4, no_wrap=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True)

    grid.add_row(Text(""), sub_line(v, with_agent=False), Text(v.agent_label, style="dim"))

    running = st.running()
    finished = [t for t in st.tasks if t.finished and t.status in (DONE, FAILED)]
    last = max(finished, key=lambda t: t.finished or 0) if finished else None
    now_label = Text("NOW", style="bold")
    if running and alive:
        title = Text(SPINNER[frame % len(SPINNER)] + " ", style="bold yellow")
        title.append(("$ " if running.kind == "shell" else "") + running.title)
        grid.add_row(now_label, title, Text(fmt_duration(running.duration), style="dim"))
        if v.activity and v.activity != running.title:
            grid.add_row(Text(""), Text(v.activity, style="italic dim"), Text(""))
    elif running:
        grid.add_row(now_label, Text("⚠ interrupted — press Run to resume", style="yellow"), Text(""))
    elif v.failed and last and last.status == FAILED:
        grid.add_row(now_label, Text(f"✗ {last.title} failed", style="bold red"), Text(last.note, style="dim"))
    elif v.paused and v.pending:
        grid.add_row(now_label, Text("⏸ paused", style="yellow"), Text(""))
    else:
        grid.add_row(now_label, Text("idle", style="dim"), Text(""))
        if last:
            mark = "✓" if last.status == DONE else "✗"
            grid.add_row(
                Text(""),
                Text(f"{mark} last: {last.title}", style="dim"),
                Text(_ago(last.finished), style="dim"),
            )

    pending = [t for t in st.tasks if t.status == PENDING]
    for i, t in enumerate(pending[:max_next]):
        label = Text("NEXT", style="bold cyan") if i == 0 else Text("")
        title = Text("○ ", style="dim")
        if t.kind == "shell":
            title.append("$ ", style="magenta")
        title.append(t.title, style="dim" if t.is_auto else "")
        grid.add_row(label, title, Text(GROUP_TAG.get(t.group, ""), style="dim"))
    if len(pending) > max_next:
        grid.add_row(Text(""), Text(f"  +{len(pending) - max_next} more", style="dim"), Text(""))
    if not pending:
        grid.add_row(Text("NEXT", style="bold cyan"), Text("nothing queued", style="dim"), Text(""))
    return grid


class WtCard(Static):
    """One worktree on the overview. Click to open it."""

    class Open(Message):
        def __init__(self, path: Path) -> None:
            super().__init__()
            self.path = path

    def __init__(self, path: Path) -> None:
        super().__init__(classes="wt-card")
        self.path = path
        self._sig: object = None

    def show(self, v: WtView, st: WtState, frame: int, alive: bool) -> None:
        sig = (v, st.to_json(), frame if (alive and st.running()) else 0, alive)
        if sig == self._sig:
            return
        self._sig = sig
        self.border_title = ("📌 " if v.pinned else "") + v.name + ("  (main checkout)" if v.is_main else "")
        if v.running:
            status = f"{SPINNER[frame % len(SPINNER)]} running"
        elif v.failed:
            status = "✗ failed"
        elif v.paused and v.pending:
            status = "⏸ paused"
        elif v.pending:
            status = f"○ {v.pending} queued"
        elif v.total:
            status = "✓ done"
        else:
            status = "empty"
        self.border_subtitle = (f"{v.done}/{v.total} · " if v.total else "") + status
        self.set_class(v.running, "-running")
        self.set_class(v.failed, "-failed")
        self.update(card_body(v, st, frame, alive))

    def on_click(self) -> None:
        self.post_message(self.Open(self.path))
