"""What the agent is waiting on you for: a permission prompt or a question, with the answers as buttons."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Button, Input, Label, Static

from .. import approvals
from .theme import FG, MUTED
from .theme import RUNNING as AMBER


class AskCard(Vertical):
    """One open request. Posts Reply with the answer for approvals.answer."""

    class Reply(Message):
        def __init__(self, ask_id: str, reply: dict) -> None:
            super().__init__()
            self.ask_id = ask_id
            self.reply = reply

    def __init__(self, ask: dict, agent_label: str) -> None:
        super().__init__(classes="ask-card")
        self.ask = ask
        self.agent_label = agent_label
        self.picked: dict[int, list[str]] = {}  # question number -> chosen labels

    @property
    def questions(self) -> list[dict]:
        qs = (self.ask.get("input") or {}).get("questions") or []
        return [q for q in qs if isinstance(q, dict)]

    def compose(self) -> ComposeResult:
        if self.ask.get("kind") == "question":
            yield from self._question()
        else:
            yield from self._permission()

    def _permission(self) -> ComposeResult:
        tool, inp = self.ask.get("tool", ""), self.ask.get("input") or {}
        what, detail = approvals.describe(tool, inp)
        _, rule = approvals.rule_for(tool, inp)
        yield Label(Text.assemble(("? ", f"bold {AMBER}"), (f"{self.agent_label} wants to {what}", f"bold {FG}")))
        if detail:
            yield Static(detail, classes="ask-detail")
        with Horizontal(classes="ask-buttons"):
            yield Button("Allow", id="ask-allow", compact=True, classes="chip success")
            yield Button(f"Always allow {rule} here", id="ask-always", compact=True, classes="chip",
                         tooltip="Allow this now, and the same kind of thing in this worktree from now on")
            yield Button("Don't allow", id="ask-deny", compact=True, classes="chip danger")
            yield Input(placeholder="…or tell it what to do instead (Enter)", id="ask-instead", compact=True)

    def _question(self) -> ComposeResult:
        qs = self.questions
        single = len(qs) == 1 and not qs[0].get("multiSelect")
        for i, q in enumerate(qs):
            head = Text.assemble(("? ", f"bold {AMBER}"), (f"{self.agent_label} asks", f"bold {FG}"))
            if q.get("header"):
                head.append(f"  ·  {q['header']}", style=MUTED)
            yield Label(head)
            yield Static(str(q.get("question", "")), classes="ask-question")
            for j, opt in enumerate(q.get("options") or []):
                with Horizontal(classes="ask-option"):
                    yield Button(str(opt.get("label", "")), id=f"opt-{i}-{j}", compact=True, classes="chip")
                    if opt.get("description"):
                        yield Static(Text(str(opt["description"]), style=MUTED), classes="ask-option-help")
            hint = "Or your own answer, then Enter" if single else "Or your own answer"
            yield Input(placeholder=hint + (" (multiple choices allowed above)" if q.get("multiSelect") else ""),
                        id=f"other-{i}", classes="ask-other", compact=True)
        with Horizontal(classes="ask-buttons"):
            if not single:
                yield Button("Send", id="ask-send", compact=True, classes="chip primary")
            yield Button("Skip", id="ask-skip", compact=True, classes="chip ghost",
                         tooltip="Don't answer: it carries on without one")

    # ------------------------------------------------------------ answers

    def _reply(self, reply: dict) -> None:
        self.post_message(self.Reply(self.ask["id"], reply))
        self.disabled = True

    @on(Button.Pressed, "#ask-allow")
    def _allow(self) -> None:
        self._reply({"allow": True})

    @on(Button.Pressed, "#ask-always")
    def _always(self) -> None:
        self._reply({"allow": True, "always": True})

    @on(Button.Pressed, "#ask-deny")
    def _deny(self) -> None:
        self._reply({"allow": False, "message": self.query_one("#ask-instead", Input).value.strip()})

    @on(Input.Submitted, "#ask-instead")
    def _instead(self, event: Input.Submitted) -> None:
        if event.value.strip():
            self._reply({"allow": False, "message": event.value.strip()})

    @on(Button.Pressed, ".ask-option Button")
    def _option(self, event: Button.Pressed) -> None:
        _, i, j = (event.button.id or "").split("-")
        q = self.questions[int(i)]
        label = str((q.get("options") or [])[int(j)].get("label", ""))
        chosen = self.picked.setdefault(int(i), [])
        if q.get("multiSelect"):
            if label in chosen:
                chosen.remove(label)
            else:
                chosen.append(label)
            event.button.set_class(label in chosen, "-picked")
            return
        self.picked[int(i)] = [label]
        for b in self.query(".ask-option Button"):
            if (b.id or "").startswith(f"opt-{i}-"):
                b.set_class(b is event.button, "-picked")
        self.query_one(f"#other-{i}", Input).value = ""  # one answer: the option you clicked
        if len(self.questions) == 1:
            self._send()

    @on(Input.Changed, ".ask-other")
    def _typing(self, event: Input.Changed) -> None:
        i = int((event.input.id or "other-0").split("-")[1])
        if event.value.strip() and not self.questions[i].get("multiSelect"):
            self.picked.pop(i, None)  # one answer: the one you're typing
            for b in self.query(".ask-option Button"):
                if (b.id or "").startswith(f"opt-{i}-"):
                    b.remove_class("-picked")

    @on(Input.Submitted, ".ask-other")
    def _other(self, event: Input.Submitted) -> None:
        if len(self.questions) == 1 and event.value.strip():
            self._send()

    @on(Button.Pressed, "#ask-send")
    def _send(self) -> None:
        answers = {}
        for i, q in enumerate(self.questions):
            other = self.query_one(f"#other-{i}", Input).value.strip()
            chosen = list(self.picked.get(i, []))
            if other:
                chosen = chosen + [other] if q.get("multiSelect") else [other]
            if not chosen:
                self.app.notify("Pick an answer for each question, or Skip", severity="warning", timeout=3)
                return
            answers[str(q.get("question", ""))] = ", ".join(chosen)
        self._reply({"answers": answers})

    @on(Button.Pressed, "#ask-skip")
    def _skip(self) -> None:
        self._reply({"allow": False})
