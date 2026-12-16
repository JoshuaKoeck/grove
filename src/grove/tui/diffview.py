"""What changed, file by file: the files as a tree on the left, the picked one's diff on the right
(every file's at the top of the tree), with line numbers and the language's colours. The Changes
tab has one; ⤢ opens the same thing full screen (DiffScreen)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from rich.style import Style
from rich.syntax import Syntax
from rich.text import Span, Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, Label, RichLog, Static, Tree
from textual.widgets.tree import TreeNode

from .. import git
from ..git import FileChange
from .theme import ACCENT, ERROR, ERROR_BG, FAINT, FG, MUTED, RUNNING, SUCCESS, SUCCESS_BG, VIOLET

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)")
MARK = {"A": ("+", SUCCESS), "?": ("+", SUCCESS), "M": ("●", RUNNING), "D": ("−", ERROR), "R": ("→", VIOLET)}


@dataclass
class Changes:
    """One set of changes: from `start` to `end` (a commit, or "" for the worktree as it is)."""

    path: Path
    start: str
    end: str = ""
    title: str = ""
    files: list[FileChange] = field(default_factory=list)
    everything: str = ""  # every file's diff, for the top of the tree

    @property
    def added(self) -> int:
        return sum(f.added for f in self.files)

    @property
    def removed(self) -> int:
        return sum(f.removed for f in self.files)


def load_changes(path: Path, start: str, end: str = "", title: str = "", max_lines: int = 4000) -> Changes:
    files = git.changed_files(path, start, end)
    parts = []
    left = max_lines
    for f in files:
        if left <= 0:
            parts.append(f"… and {len(files) - len(parts)} more files: pick one on the left")
            break
        text = git.file_diff(path, start, end, f, max_lines=left)
        parts.append(text)
        left -= text.count("\n") + 1
    return Changes(path, start, end, title, files, "\n".join(parts))


# ---------------------------------------------------------------- drawing a diff


def _plain_colours(text: Text) -> Text:
    """A highlighted line without the colour theme's own background, so added/removed tints show."""
    text.spans = [Span(s.start, s.end, Style(color=s.style.color, bold=s.style.bold, italic=s.style.italic))
                  for s in text.spans if isinstance(s.style, Style)]
    text.style = ""
    return text


class _Highlighter:
    def __init__(self) -> None:
        self.name = ""
        self.syntax: Syntax | None = None

    def file(self, name: str) -> None:
        if name == self.name:
            return
        self.name = name
        lexer = Syntax.guess_lexer(name) if name else "default"
        self.syntax = None if lexer in ("default", "text") else Syntax("", lexer, theme="monokai", background_color="default")

    def line(self, content: str) -> Text:
        if self.syntax is None:
            return Text(content, style=FG)
        text = self.syntax.highlight(content)
        text.rstrip()  # (in place) the newline highlight() ends with
        return _plain_colours(text)


def render_diff(text: str) -> list[Text]:
    """A unified diff as lines to show: each file's name as a heading, then its hunks with the old and
    new line numbers, added lines tinted green and removed ones red."""
    out: list[Text] = []
    hl = _Highlighter()
    old = new = 0
    name = ""
    for line in text.splitlines():
        if line.startswith("diff --git ") or line.startswith("diff --no-index"):
            name = ""
            continue
        if line.startswith(("index ", "new file mode", "deleted file mode", "old mode", "new mode", "similarity index")):
            continue
        if line.startswith("--- "):
            if line != "--- /dev/null":
                name = line[6:] if line.startswith("--- a/") else line[4:]
            continue
        if line.startswith("+++ "):
            if line != "+++ /dev/null":
                name = line[6:] if line.startswith("+++ b/") else line[4:]
            hl.file(name)
            if out:
                out.append(Text(""))
            out.append(Text.assemble(("━━ ", FAINT), (name, f"bold {FG}")))
            continue
        if line.startswith(("rename from ", "rename to ")):
            if line.startswith("rename to "):
                out.append(Text(f"renamed to {line[10:]}", style=VIOLET))
            continue
        if line.startswith("Binary files"):
            out.append(Text("  a binary file: not shown", style=MUTED))
            continue
        m = HUNK.match(line)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            out.append(Text.assemble(("      ⋯     ", FAINT), (m.group(3).strip(), f"italic {ACCENT}")))
            continue
        if line.startswith("\\"):
            out.append(Text(f"            {line[2:]}", style=FAINT))
            continue
        if line.startswith("… "):
            out.append(Text(line, style=MUTED))
            continue
        sign, content = (line[:1], line[1:]) if line[:1] in "+- " else (" ", line)
        if sign == "+":
            gutter, bg, mark = f"{'':>5} {new:>5} ", SUCCESS_BG, ("+", SUCCESS)
            new += 1
        elif sign == "-":
            gutter, bg, mark = f"{old:>5} {'':>5} ", ERROR_BG, ("−", ERROR)
            old += 1
        else:
            gutter, bg, mark = f"{old:>5} {new:>5} ", "", (" ", FAINT)
            old += 1
            new += 1
        row = Text.assemble((gutter, FAINT), mark, " ")
        row.append_text(hl.line(content))
        if bg:
            row.style = f"on {bg}"  # the whole width, written with expand
        out.append(row)
    return out


# ---------------------------------------------------------------- the view


class DiffView(Horizontal):
    """The tree of changed files and the diff of the one picked."""

    def __init__(self, *, large: bool = False, **kwargs) -> None:
        super().__init__(**kwargs)
        self.large = large
        self.changes: Changes | None = None
        self.picked: str | None = None  # a file's path, or None for all of them

    def compose(self) -> ComposeResult:
        tree: Tree = Tree("", classes="diff-tree")
        tree.show_root = True
        tree.guide_depth = 2
        yield tree
        yield RichLog(wrap=False, max_lines=30000, min_width=20, auto_scroll=False, classes="diff-text")

    def show(self, changes: Changes, picked: str | None = None, empty: str = "No changes.") -> None:
        self.changes = changes
        self.picked = picked if picked and any(f.path == picked for f in changes.files) else None
        tree = self.query_one(Tree)
        tree.clear()
        n = len(changes.files)
        root_label = Text.assemble(
            (f"{n} file{'s' if n != 1 else ''}", f"bold {FG}"), "  ",
            (f"+{changes.added}", SUCCESS), " ", (f"−{changes.removed}", ERROR),
        ) if n else Text("Nothing changed", style=MUTED)
        tree.root.set_label(root_label)
        tree.root.data = None
        target = self._fill(tree.root, changes.files)
        tree.root.expand_all()
        log = self.query_one(RichLog)
        log.clear()
        if not n:
            log.write(Text(empty, style=MUTED))
            return
        node = target.get(self.picked) if self.picked else None
        self.call_after_refresh(lambda: tree.move_cursor(node or tree.root))
        self._draw()

    def _fill(self, root: TreeNode, files: list[FileChange]) -> dict[str, TreeNode]:
        """Folders as branches (a folder with only one folder in it is one branch: "src/app"), files as leaves."""
        nested: dict = {}
        for f in files:
            parts = PurePosixPath(f.path).parts
            d = nested
            for part in parts[:-1]:
                d = d.setdefault(part + "/", {})
            d[parts[-1]] = f
        found: dict[str, TreeNode] = {}

        def add(node: TreeNode, d: dict) -> None:
            for key in sorted(d, key=lambda k: (not k.endswith("/"), k.lower())):
                value = d[key]
                if isinstance(value, dict):
                    label = key
                    while len(value) == 1 and next(iter(value)).endswith("/"):
                        only = next(iter(value))
                        label, value = label + only, value[only]
                    add(node.add(Text(label, style=MUTED), data=None), value)
                else:
                    f: FileChange = value
                    glyph, colour = MARK.get(f.status, ("●", RUNNING))
                    label = Text.assemble((glyph + " ", colour), (key, FG if f.status != "D" else f"strike {MUTED}"))
                    if f.binary:
                        label.append("  bin", style=FAINT)
                    elif f.added or f.removed:
                        label.append(f"  +{f.added}", style=FAINT)
                        label.append(f" −{f.removed}", style=FAINT)
                    found[f.path] = node.add_leaf(label, data=f)

        add(root, nested)
        return found

    @on(Tree.NodeHighlighted)
    def _picked(self, event: Tree.NodeHighlighted) -> None:
        event.stop()
        data = event.node.data
        if event.node is not event.node.tree.root and data is None:
            return  # a folder
        path = data.path if isinstance(data, FileChange) else None
        if path != self.picked:
            self.picked = path
            self._draw()

    @on(Tree.NodeSelected)
    def _selected(self, event: Tree.NodeSelected) -> None:
        event.stop()

    def _draw(self) -> None:
        if self.changes is None:
            return
        self._load(self.changes, self.picked)

    @work(thread=True, exclusive=True, group="diff-file")
    def _load(self, changes: Changes, picked: str | None) -> None:
        if picked is None:
            text = changes.everything
        else:
            f = next(f for f in changes.files if f.path == picked)
            text = git.file_diff(changes.path, changes.start, changes.end, f)
        lines = render_diff(text)
        try:
            self.app.call_from_thread(self._write, changes, picked, lines)
        except RuntimeError:
            pass

    def _write(self, changes: Changes, picked: str | None, lines: list[Text]) -> None:
        if changes is not self.changes or picked != self.picked:
            return  # something else was picked meanwhile
        log = self.query_one(RichLog)
        log.clear()
        for line in lines or [Text("No text changes (a mode or a rename only).", style=MUTED)]:
            log.write(line, expand=True)
        log.scroll_home(animate=False)

    def step(self, delta: int) -> None:
        """The next (or previous) file."""
        if self.changes is None or not self.changes.files:
            return
        paths = [f.path for f in self.changes.files]
        i = paths.index(self.picked) + delta if self.picked in paths else (0 if delta > 0 else len(paths) - 1)
        i = max(0, min(len(paths) - 1, i))
        tree = self.query_one(Tree)
        for node in _walk(tree.root):
            if isinstance(node.data, FileChange) and node.data.path == paths[i]:
                tree.move_cursor(node)
                tree.scroll_to_node(node)
                return


def _walk(node: TreeNode):
    yield node
    for child in node.children:
        yield from _walk(child)


class DiffScreen(Screen[None]):
    """The changes full screen: room for long lines and a big tree."""

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("n,j", "step(1)", "Next file"),
        Binding("p,k", "step(-1)", "Previous file"),
    ]

    def __init__(self, changes: Changes, picked: str | None = None) -> None:
        super().__init__()
        self.changes = changes
        self.picked = picked

    def compose(self) -> ComposeResult:
        with Vertical(id="diff-screen"):
            with Horizontal(id="diff-screen-head"):
                yield Label(self.changes.title or "Changes", id="diff-screen-title")
                yield Static("n / p: next and previous file", id="diff-screen-keys")
                yield Button("✕ Close", id="diff-screen-close", compact=True, classes="chip ghost")
            yield DiffView(large=True, id="diff-screen-view")

    def on_mount(self) -> None:
        self.query_one(DiffView).show(self.changes, self.picked)

    def action_step(self, delta: int) -> None:
        self.query_one(DiffView).step(delta)

    @on(Button.Pressed, "#diff-screen-close")
    def action_close(self) -> None:
        self.dismiss(None)
