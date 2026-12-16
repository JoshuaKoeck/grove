"""The copy check. Over SSH (or with no clipboard tool here), whether what grove copies reaches your
clipboard is up to your terminal, which grove can't see. So the first time, a card asks, and stays
until it's settled: paste into it to check, follow the steps for your terminal, or select with your
terminal instead. Its buttons are handled by the app."""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Button, Input, Static

from .. import compat

WIDTH = 58


class CopyCheck(Vertical):
    class Works(Message):
        """What was pasted is what grove copied."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.expected = ""
        self._typed = 0

    def compose(self) -> ComposeResult:
        yield Static("[b]Did that reach your clipboard?[/b]", id="cc-title")
        yield Static("", id="cc-text")
        yield Input(placeholder="Paste here to check (⌘V or ctrl+shift+V)", id="cc-paste", compact=True)
        yield Static("", id="cc-result")
        with Horizontal(id="cc-buttons"):
            yield Button("⌶ Select with my terminal", id="cc-select", compact=True, classes="chip",
                         tooltip="Hand the mouse to your terminal, to select and copy with it (F7; any key "
                                 "gives it back)")
            yield Button("✓ Got it", id="cc-ok", compact=True, classes="chip primary",
                         tooltip="Done: don't ask again")

    def on_mount(self) -> None:
        self.query_one("#cc-text", Static).update(
            "Over SSH, grove copies through your terminal, and the terminal has to let it.\n\n" + compat.copy_steps()
        )

    def place(self) -> None:
        """In the bottom right, above the footer, whatever its height."""
        size = self.app.size
        width = min(WIDTH, max(30, size.width - 2))
        self.styles.width = width
        high = self.outer_size.height or 14
        self.styles.offset = (max(0, size.width - width - 1), max(0, size.height - high - 1))

    def on_resize(self) -> None:
        self.place()

    def expect(self, text: str) -> None:
        """grove copied text: check for this."""
        self.expected = text
        self._typed = 0
        self.query_one("#cc-paste", Input).value = ""
        self.query_one("#cc-result", Static).update("")

    @on(Input.Changed, "#cc-paste")
    def _pasted(self, event: Input.Changed) -> None:
        event.stop()
        value = event.value.strip()
        jump, self._typed = len(event.value) - self._typed, len(event.value)
        lines = [line.strip() for line in self.expected.splitlines() if line.strip()]
        result = self.query_one("#cc-result", Static)
        if value and lines and value == lines[0]:  # an input keeps a paste's first line
            result.update("[b green]✓ That's it: copying works here.[/]")
            self.post_message(self.Works())
        elif jump > 1:  # pasted, and it's something else
            result.update("[b red]✗ That's not what grove copied: your terminal didn't take it.[/] See above, "
                          "or select with your terminal.")
        elif not value:
            result.update("")
