"""✨ Recommendations: what your agent suggests for grove's default tasks and settings, to tick and
apply. Asked for with ✨ Recommend (the agent looks at the repository, read-only), or sent by an agent
in a chat or a task (✨ Suggestions, top right). Nothing changes until you apply them."""

from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Label, LoadingIndicator, Static

from .. import config, git, recommend
from ..config import Settings
from .theme import ERROR, FAINT, MUTED


class RecommendScreen(ModalScreen[bool]):
    """Dismissed with True when something was applied."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, repo: git.Repo, settings: Settings, pending: recommend.Pending | None = None) -> None:
        super().__init__()
        self.repo = repo
        self.settings = settings
        self.pending = pending
        self.found: list[recommend.Suggestion] = list(pending.suggestions) if pending else []
        self.asking: recommend.Asking | None = None
        self.agent = settings.agent(None).label

    def compose(self) -> ComposeResult:
        who = ", ".join(self.pending.agents) if self.pending and self.pending.agents else self.agent
        with Vertical(id="dialog", classes="wide rec-dialog"):
            yield Label(f"✨ Recommendations from {who}", classes="title")
            yield Static(
                Text(f"For {self.repo.name}. Tick what you want: nothing changes until you apply it.", style=MUTED),
                id="rec-sub",
            )
            with Vertical(id="rec-wait"):
                yield LoadingIndicator(id="rec-spinner")
                yield Static(
                    Text(f"{self.agent} is looking at this repository (reading only: it changes nothing)…"),
                    id="rec-status",
                )
                yield Static("", id="rec-activity")
            yield VerticalScroll(id="rec-list")
            yield Static("", id="rec-note")
            with Horizontal(classes="buttons"):
                yield Button("Try again", id="rec-again")
                yield Button("Stop", id="rec-stop")
                yield Button("Dismiss" if self.pending else "Close", id="rec-close")
                yield Button("Apply", id="rec-apply", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#rec-again").display = False
        if self.pending is not None:
            self._show(self.found, [], "")
        else:
            self._ask()

    # ------------------------------------------------------------ asking

    def _ask(self) -> None:
        self.found = []
        self.query_one("#rec-wait").display = True
        self.query_one("#rec-list").display = False
        self.query_one("#rec-apply").display = False
        self.query_one("#rec-again").display = False
        self.query_one("#rec-note", Static).update("")
        self.query_one("#rec-activity", Static).update("")
        self.query_one("#rec-stop").display = True
        self.query_one("#rec-close").display = False
        self.asking = recommend.Asking(self.repo, self.settings, on_line=self._line_from_thread)
        self._run(self.asking)

    def _line_from_thread(self, line: str) -> None:
        try:
            self.app.call_from_thread(self._activity, line)
        except RuntimeError:
            pass

    def _activity(self, line: str) -> None:
        self.query_one("#rec-activity", Static).update(Text(line[:200], style=FAINT, no_wrap=True, overflow="ellipsis"))

    @work(thread=True, exclusive=True, group="recommend")
    def _run(self, asking: recommend.Asking) -> None:
        found, skipped, error = asking.run()
        if not asking.cancelled:
            try:
                self.app.call_from_thread(self._show, found, skipped, error)
            except RuntimeError:
                pass

    # ------------------------------------------------------------ the list

    def _show(self, found: list[recommend.Suggestion], skipped: list[str], error: str) -> None:
        self.asking = None
        self.found = found
        self.query_one("#rec-wait").display = False
        box = self.query_one("#rec-list", VerticalScroll)
        box.remove_children()
        note = Text()
        if error:
            note.append(error, style=ERROR)
        elif not found:
            note.append(f"Nothing to add: grove's tasks and settings already fit {self.repo.name}.", style=MUTED)
        if skipped:
            note.append(("\n" if note else "") + "Left out: " + "; ".join(skipped), style=FAINT)
        self.query_one("#rec-note", Static).update(note)
        rows = []
        for i, s in enumerate(found):
            rows.append(Checkbox(Text(s.title()), True, id=f"rec-{i}", compact=True))
            rows.append(Static(Text(s.detail(), style=MUTED), classes="rec-detail"))
            if s.why:
                rows.append(Static(Text(s.why, style=FAINT), classes="rec-why"))
        box.mount_all(rows)
        box.display = bool(found)
        self.query_one("#rec-apply").display = bool(found)
        self.query_one("#rec-again").display = self.pending is None and bool(error or not found)
        self.query_one("#rec-stop").display = False
        self.query_one("#rec-close").display = True
        self._count()
        if found:
            self.query_one("#rec-apply").focus()

    def _chosen(self) -> list[recommend.Suggestion]:
        return [s for i, s in enumerate(self.found) if self.query_one(f"#rec-{i}", Checkbox).value]

    @on(Checkbox.Changed)
    def _count(self) -> None:
        if not self.found:
            return
        n = len(self._chosen())
        apply = self.query_one("#rec-apply", Button)
        apply.label = f"Apply {n}" if n else "Apply"
        apply.disabled = n == 0

    # ------------------------------------------------------------ buttons

    @on(Button.Pressed, "#rec-apply")
    def _apply(self) -> None:
        chosen = self._chosen()
        if not chosen:
            return
        try:
            recommend.apply(self.repo, chosen)
        except (OSError, config.ConfigError) as e:
            self.query_one("#rec-note", Static).update(Text(f"Couldn't apply them: {e}", style=ERROR))
            return
        if self.pending:
            recommend.done(self.pending.paths)
        n = len(chosen)
        self.app.notify(
            f"Applied {n}: " + "; ".join(s.title() for s in chosen)[:300] + ". Settings (s) shows them.",
            title="✨ Recommendations", timeout=8,
        )
        self.dismiss(True)

    @on(Button.Pressed, "#rec-again")
    def _again(self) -> None:
        self._ask()

    @on(Button.Pressed, "#rec-stop")
    def _stop(self) -> None:
        self.action_close()

    @on(Button.Pressed, "#rec-close")
    def _close_button(self) -> None:
        if self.pending:
            recommend.done(self.pending.paths)  # dismissed: an agent can suggest them again
        self.action_close()

    def action_close(self) -> None:
        if self.asking:
            self.asking.cancel()
        self.dismiss(False)
