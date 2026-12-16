"""Rows for the sidebar and queue, and the overview cards."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from rich.markdown import BlockQuote as RichBlockQuote
from rich.markdown import Heading as RichHeading
from rich.markdown import Markdown as RichMarkdown
from rich.table import Table
from rich.text import Text
from textual.message import Message
from textual.widgets import ListItem, Static

from ..store import DONE, FAILED, PENDING, RUNNING, SKIPPED, Task, WtState
from .theme import (
    BRAND,
    ERROR,
    ERROR_BG,
    FAINT,
    FG,
    MUTED,
    NEUTRAL_BG,
    PRIMARY,
    PRIMARY_BG,
    RUNNING as AMBER,
    RUNNING_BG,
    STAR,
    SUCCESS,
    SUCCESS_BG,
    VIOLET,
)

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
PIN = "★"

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


def ago(ts: float | None) -> str:
    if not ts:
        return ""
    secs = int(time.time() - ts)
    if secs < 60:
        return "just now"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


def pill(text: str, fg: str, bg: str) -> Text:
    return Text(f" {text} ", style=f"{fg} on {bg}")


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
    asking: int = 0  # open questions and permission prompts
    waiting: bool = False  # queue done; the end tasks wait for "Done adding"


def status_of(v: WtView, frame: int) -> tuple[str, str, str]:
    """(glyph, color, word) for a worktree."""
    if v.asking:
        return "?", AMBER, "needs you"
    if v.running:
        return SPINNER[frame % len(SPINNER)], AMBER, "running"
    if v.failed:
        return "✗", ERROR, "needs you"
    if v.interrupted:
        return "!", AMBER, "interrupted"
    if v.paused and v.pending:
        return "‖", MUTED, "paused"
    if v.pending:
        return "○", PRIMARY, f"{v.pending} queued"
    if v.waiting:
        return "✓", PRIMARY, "done adding?"
    if v.total:
        return "✓", SUCCESS, "done"
    return "·", FAINT, "idle"


def sub_line(v: WtView, with_agent: bool) -> Text:
    out = Text()
    parts: list[tuple[str, str]] = []
    if v.is_main or v.branch != v.name:
        parts.append(("⎇ " + (v.branch or "detached"), MUTED))
    if with_agent:
        parts.append((v.agent_label, MUTED))
    if v.changed:
        parts.append((f"±{v.changed}", AMBER))
    if v.ahead:
        parts.append((f"↑{v.ahead}", PRIMARY))
    for i, (txt, style) in enumerate(parts):
        if i:
            out.append("  ", style=FAINT)
        out.append(txt, style=style)
    return out


# ---------------------------------------------------------------- sidebar


def wt_text(v: WtView, frame: int, selected: bool) -> Table:
    glyph, color, _ = status_of(v, frame)
    grid = Table.grid(expand=True)
    grid.add_column(width=2, no_wrap=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True)

    name = Text(v.name, style=f"bold {FG}" if selected else FG)
    right = Text()
    if v.pinned:
        right.append(PIN, style=STAR)
    if v.total:
        right.append(f" {v.done}/{v.total}", style=MUTED)
    grid.add_row(Text(glyph, style=f"bold {color}"), name, right)

    detail = Text(v.activity, style=f"italic {MUTED}") if v.activity else sub_line(v, with_agent=True)
    grid.add_row(Text(""), detail, Text(""))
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


class ChatRow(Static):
    """One chat in the sidebar. A click opens it; the ⋯ at the end (or a right click) shows options.

    With chat=None it stands in for the first chat, which is made when it's first clicked."""

    class Open(Message):
        def __init__(self, chat_id: str | None) -> None:
            super().__init__()
            self.chat_id = chat_id

    class Menu(Message):
        def __init__(self, chat_id: str | None) -> None:
            super().__init__()
            self.chat_id = chat_id

    def __init__(self, chat_id: str | None, name: str, agent_label: str, last: bool,
                 running: bool = False, current: bool = False) -> None:
        super().__init__(classes="chat-row" + (" -current" if current else ""), id=f"chat-{chat_id or 'first'}")
        self.running = running
        self.chat_id = chat_id
        self.tooltip = ("Running in grove: click to show it" if running else "Open this chat") + "  ·  ⋯ for options"
        grid = Table.grid(expand=True)
        grid.add_column(width=2, no_wrap=True)
        grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
        grid.add_column(justify="right", no_wrap=True)
        title = Text(name, style=FG)
        if name != agent_label:
            title.append(f"  {agent_label}", style=FAINT)
        glyph = Text("●", style=f"bold {SUCCESS}") if running else Text("❯", style=f"bold {PRIMARY if last else MUTED}")
        grid.add_row(glyph, title, Text("⋯", style=MUTED))
        self.update(grid)

    def on_click(self, event) -> None:
        event.stop()
        if getattr(event, "button", 1) == 3 or event.x >= self.size.width - 3:
            self.post_message(self.Menu(self.chat_id))
        else:
            self.post_message(self.Open(self.chat_id))


# ---------------------------------------------------------------- queue


def task_glyph(t: Task, frame: int, runner_alive: bool) -> tuple[str, str]:
    if t.status == RUNNING and not runner_alive:
        return "!", AMBER
    if t.status == RUNNING:
        return SPINNER[frame % len(SPINNER)], AMBER
    return {
        PENDING: ("○", FAINT),
        DONE: ("✓", SUCCESS),
        FAILED: ("✗", ERROR),
        SKIPPED: ("–", FAINT),
    }.get(t.status, ("?", MUTED))


def kind_icon(kind: str) -> Text:
    """✦ a prompt for the agent, $ a command: told apart at a glance."""
    return Text("$ ", style=VIOLET) if kind == "shell" else Text("✦ ", style=PRIMARY)


def task_text(t: Task, frame: int, runner_alive: bool) -> Table:
    glyph, color = task_glyph(t, frame, runner_alive)
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(width=1, no_wrap=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis", min_width=12)
    grid.add_column(justify="right", no_wrap=True, max_width=24, overflow="ellipsis")

    title = Text()
    title.append_text(kind_icon(t.kind))
    if t.status == SKIPPED:
        title.append(t.title, style=f"strike {FAINT}")
    elif t.is_auto and t.status == PENDING:
        title.append(t.title, style=MUTED)
    elif t.status == RUNNING:
        title.append(t.title, style=f"bold {FG}")
    else:
        title.append(t.title, style=FG)

    meta = Text()
    tag = GROUP_TAG.get(t.group, "")
    if tag:
        meta.append(tag, style=FAINT)
    when = ""
    if t.status == RUNNING and not runner_alive:
        when = "interrupted"
    elif t.status in (RUNNING, DONE, FAILED):
        when = fmt_duration(t.duration)
    if when:
        if tag:
            meta.append("  ")
        meta.append(when, style=AMBER if t.status == RUNNING else MUTED)
    grid.add_row(Text(glyph, style=f"bold {color}"), title, meta)

    note = t.note if t.status != SKIPPED else ""
    if t.status == FAILED and t.exit_code not in (None, 0):
        note = f"exit {t.exit_code}" + (f" · {note}" if note else "")
    if note:
        grid.add_row(Text(""), Text(note, style=ERROR if t.status == FAILED else f"italic {MUTED}"), Text(""))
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


def card_body(v: WtView, st: WtState, frame: int, alive: bool, max_next: int = 4) -> Table:
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(width=4, no_wrap=True)
    grid.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True)

    def label(s: str) -> Text:
        return Text(s, style=FAINT)

    grid.add_row(Text(""), sub_line(v, with_agent=False), Text(v.agent_label, style=MUTED))
    grid.add_row(Text(""), Text(""), Text(""))

    running = st.running()
    finished = [t for t in st.tasks if t.finished and t.status in (DONE, FAILED)]
    last = max(finished, key=lambda t: t.finished or 0) if finished else None

    if v.asking and alive:
        grid.add_row(label("now"), Text(v.activity, style=f"bold {AMBER}"), Text(""))
    elif running and alive:
        title = Text(SPINNER[frame % len(SPINNER)] + " ", style=f"bold {AMBER}")
        title.append_text(kind_icon(running.kind))
        title.append(running.title, style=f"bold {FG}")
        grid.add_row(label("now"), title, Text(fmt_duration(running.duration), style=AMBER))
        if v.activity and v.activity != running.title:
            grid.add_row(Text(""), Text("  " + v.activity, style=f"italic {MUTED}"), Text(""))
    elif running:
        grid.add_row(label("now"), Text("! interrupted, press Run to resume", style=AMBER), Text(""))
    elif v.failed and last and last.status == FAILED:
        grid.add_row(label("now"), Text(f"✗ {last.title} failed", style=f"bold {ERROR}"), Text(""))
        if last.note:
            grid.add_row(Text(""), Text("  " + last.note, style=ERROR), Text(""))
    elif v.paused and v.pending:
        grid.add_row(label("now"), Text("‖ paused", style=MUTED), Text(""))
    elif v.waiting:
        grid.add_row(label("now"), Text("✓ tasks done · Done adding runs the end tasks", style=PRIMARY), Text(""))
    else:
        grid.add_row(label("now"), Text("idle", style=FAINT), Text(""))
        if last:
            mark, color = ("✓", SUCCESS) if last.status == DONE else ("✗", ERROR)
            line = Text(f"{mark} ", style=color)
            line.append(last.title, style=MUTED)
            grid.add_row(Text(""), line, Text(ago(last.finished), style=FAINT))

    pending = [t for t in st.tasks if t.status == PENDING]
    for i, t in enumerate(pending[:max_next]):
        title = Text("○ ", style=FAINT)
        title.append_text(kind_icon(t.kind))
        title.append(t.title, style=MUTED if t.is_auto else FG)
        grid.add_row(label("next") if i == 0 else Text(""), title, Text(GROUP_TAG.get(t.group, ""), style=FAINT))
    if len(pending) > max_next:
        grid.add_row(Text(""), Text(f"  +{len(pending) - max_next} more", style=FAINT), Text(""))
    if not pending:
        grid.add_row(label("next"), Text("nothing queued", style=FAINT), Text(""))
    return grid


def status_pill(v: WtView, frame: int) -> Text:
    glyph, color, word = status_of(v, frame)
    bg = {AMBER: RUNNING_BG, ERROR: ERROR_BG, SUCCESS: SUCCESS_BG, PRIMARY: PRIMARY_BG}.get(color, NEUTRAL_BG)
    return pill(f"{glyph} {word}", color, bg)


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
        sig = (v, st.to_json(), frame if (alive and st.running()) else 0, alive, int(time.time() // 30))
        if sig == self._sig:
            return
        self._sig = sig
        title = Text()
        if v.pinned:
            title.append(PIN + " ", style=STAR)
        title.append(v.name, style=f"bold {FG}")
        self.border_title = title
        sub = status_pill(v, frame)
        if v.total:
            sub = Text.assemble(Text(f"{v.done}/{v.total}  ", style=MUTED), sub)
        self.border_subtitle = sub
        self.set_class(v.running, "-running")
        self.set_class(v.failed, "-failed")
        self.update(card_body(v, st, frame, alive))

    def on_click(self) -> None:
        self.post_message(self.Open(self.path))


class _Heading(RichHeading):
    """Headings at the left, like the rest of the output (Rich centres h1), in grove's colours."""

    LEVEL_ALIGN = {f"h{n}": "left" for n in range(1, 7)}
    STYLES = {"h1": f"bold underline {BRAND}", "h2": f"bold {BRAND}", "h3": f"bold {FG}"}

    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        self.style_name = self.STYLES.get(tag, f"bold {MUTED}")


class _Quote(RichBlockQuote):
    style_name = f"italic {MUTED}"  # Rich's is magenta, which reads like an error here


class _Markdown(RichMarkdown):
    elements = {**RichMarkdown.elements, "heading_open": _Heading, "blockquote_open": _Quote}


def markdown_view(text: str) -> RichMarkdown:
    """The agent's text, as Markdown (headings, lists, code, tables) for the output tab."""
    return _Markdown(text, code_theme="monokai", hyperlinks=True)
