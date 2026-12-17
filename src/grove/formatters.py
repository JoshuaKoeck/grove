"""Turn an agent's machine output into readable log lines.

What the agent writes for you (its text, in Markdown) goes in the log with MD in front of each line,
so the output tab can show it as Markdown while commands and their output stay as they are.

Its tool calls are styled with terminal colours (the output tab shows them; plain() takes them out):
each call on a line, the tool's name in bold, and what came back under it (│), dimmed and cut short.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

MD = "\x1f"  # (ASCII unit separator) the line is the agent's Markdown

ESC = re.compile(r"\x1b(\[[0-9;?<>=:]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[()][0-9A-Za-z]|[@-Z\\-_=>])")
BOLD, DIM, RED, GREEN, RESET = "\x1b[1m", "\x1b[2m", "\x1b[31m", "\x1b[32m", "\x1b[0m"

RESULT_LINES = 4  # what a tool gave back: its first lines, then how many more
ERROR_LINES = 8
WIDTH = 180  # a line longer than this is cut
BAR = "│ "  # before each line of a result: a box-drawing line is in every monospace font, so columns stay in line


def plain(line: str) -> str:
    """A log line as text: without the Markdown mark or terminal colours."""
    return ESC.sub("", line[1:] if line.startswith(MD) else line)


def _short(value: object, limit: int = WIDTH) -> str:
    s = " ".join(str(value).split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _cut(line: str, limit: int = WIDTH) -> str:
    line = line.rstrip()
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _lines(n: int) -> str:
    return f"{n} line" + ("" if n == 1 else "s")


def _tool_name(name: str) -> str:
    """mcp__claude_ai_Alf__deploy → Alf · deploy; the built-in tools as they are."""
    if name.startswith("mcp__"):
        server, _, tool = name[5:].partition("__")
        server = server.removeprefix("claude_ai_").replace("_", " ")
        return f"{server} · {tool}" if tool else server
    return name


def _text(content: object) -> str:
    """A tool result's content as text (it's a string, or a list of parts)."""
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict):
                parts.append(c.get("text", "") if c.get("type", "text") == "text" else f"[{c.get('type')}]")
        return "\n".join(p for p in parts if p)
    return "" if content is None else str(content)


class ClaudeStream:
    """Formats `claude -p --output-format stream-json --verbose` events.

    A call's result goes right under it. Calls made side by side are shown one after another: a call
    waits (unshown) while the one before it has no result yet, so results never land under the wrong call.
    """

    def __init__(self, cwd: Path | str | None = None) -> None:
        self.is_error = False
        self.finished = False  # Claude said it's done, and that it went well
        self.session_id = ""
        self.cwd = str(cwd).rstrip("/\\") if cwd else ""
        self.calls: dict[str, tuple[str, dict]] = {}  # tool_use id → (name, input)
        self.open = ""  # the call shown last, while its result hasn't come
        self.waiting: list[tuple[str, str]] = []  # calls (id, line) not shown yet, in order
        self.results: dict[str, list[str]] = {}  # results that came for those

    # -------------------------------------------------- how a call and its result look

    def _path(self, p: object) -> str:
        s = str(p or "")
        if self.cwd and s.startswith(self.cwd + "/"):
            return s[len(self.cwd) + 1:]
        return s

    def _summary(self, name: str, inp: dict) -> str:
        if name == "Bash" and inp.get("command"):
            cmd = str(inp["command"]).strip().splitlines() or [""]
            more = f"  {DIM}(+{_lines(len(cmd) - 1)}){RESET}" if len(cmd) > 1 else ""
            return _cut(cmd[0]) + more
        for key in ("file_path", "notebook_path", "path"):
            if inp.get(key):
                where = self._path(inp[key])
                if name == "Read" and inp.get("offset"):
                    where += f"  {DIM}from line {inp['offset']}{RESET}"
                if name in ("Grep", "Glob") and inp.get("pattern"):
                    return f"{_short(inp['pattern'], 120)}  {DIM}in {where}{RESET}"
                return where
        if name == "TodoWrite":
            return ""
        if name == "AskUserQuestion":
            qs = inp.get("questions") or []
            if qs and isinstance(qs[0], dict):
                return _short(qs[0].get("question", ""))
        for key in ("pattern", "url", "query", "description", "skill", "prompt", "command"):
            if inp.get(key):
                return _short(inp[key])
        for v in inp.values():
            if isinstance(v, str) and v:
                return _short(v)
        return ""

    def _call_line(self, name: str, inp: dict) -> str:
        summary = self._summary(name, inp)
        return f"{GREEN}⏺{RESET} {BOLD}{_tool_name(name)}{RESET}" + (f"  {summary}" if summary else "")

    def _result_lines(self, name: str, inp: dict, content: object, is_error: bool) -> list[str]:
        text = ESC.sub("", _text(content)).replace("\r\n", "\n")
        lines = [ln.rsplit("\r", 1)[-1] for ln in text.split("\n")]  # a progress line redrawn: its last state
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)
        if is_error:
            shown = [_cut(ln) for ln in lines[:ERROR_LINES]] or ["(failed)"]
            if len(lines) > ERROR_LINES:
                shown.append(f"… +{_lines(len(lines) - ERROR_LINES)}")
            shown[0] = f"✗ {shown[0]}"
            return [f"  {RED}{BAR}{ln}{RESET}" for ln in shown]
        brief = self._brief(name, inp, lines)
        if brief is not None:
            shown = brief
        else:
            shown = [_cut(ln) for ln in lines[:RESULT_LINES]]
            if len(lines) > RESULT_LINES:
                shown.append(f"… +{_lines(len(lines) - RESULT_LINES)}")
        if not shown:
            return []
        return [f"  {DIM}{BAR}{ln}{RESET}" for ln in shown]

    def _brief(self, name: str, inp: dict, lines: list[str]) -> list[str] | None:
        """A few words instead of what came back, for tools whose result is long and says little."""
        if name == "Read":
            return [f"Read {_lines(len(lines))}"]
        if name in ("Edit", "MultiEdit"):
            edits = inp.get("edits") if name == "MultiEdit" else [inp]
            added = removed = 0
            for e in edits or []:
                if isinstance(e, dict):
                    added += len(str(e.get("new_string", "")).splitlines())
                    removed += len(str(e.get("old_string", "")).splitlines())
            return [f"+{added} −{removed} lines"]
        if name == "Write":
            return [f"Wrote {_lines(len(str(inp.get('content', '')).splitlines()))}"]
        if name == "TodoWrite":
            marks = {"completed": "☒", "in_progress": "◼"}
            return [f"{marks.get(t.get('status'), '☐')} {_cut(str(t.get('content', '')))}"
                    for t in inp.get("todos") or [] if isinstance(t, dict)]
        if name == "Glob":
            return [f"Found {len(lines)} file" + ("" if len(lines) == 1 else "s")] if lines else ["No files"]
        return None

    # -------------------------------------------------- results under their calls

    def _flush(self) -> list[str]:
        """Show the waiting calls, in order, each with its result if it came."""
        out: list[str] = []
        self.open = ""
        while self.waiting:
            tid, line = self.waiting.pop(0)
            out.append(line)
            if tid in self.results:
                out += self.results.pop(tid)
            else:
                self.open = tid  # its result goes right under it; the next ones wait for it
                break
        return out

    def _call(self, tid: str, line: str) -> list[str]:
        if self.open or self.waiting:
            self.waiting.append((tid, line))
            return []
        self.open = tid
        return [line]

    def _result(self, tid: str, lines: list[str]) -> list[str]:
        if tid and tid == self.open:
            self.open = ""
            return lines + self._flush()
        if any(t == tid for t, _ in self.waiting):
            self.results[tid] = lines
            return []
        return lines  # a result for a call we didn't see: as it comes

    def _end_calls(self) -> list[str]:
        """What's still waiting, shown before anything else comes (text, the end)."""
        out: list[str] = []
        self.open = ""
        while self.waiting:
            tid, line = self.waiting.pop(0)
            out.append(line)
            out += self.results.pop(tid, [])
        return out

    # -------------------------------------------------- events

    def feed(self, line: str) -> list[str]:
        line = line.strip()
        if not line:
            return []
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            return [line]
        if not isinstance(ev, dict):
            return [line]
        t = ev.get("type")
        if ev.get("parent_tool_use_id") and t in ("assistant", "user"):
            return []  # a subagent's own steps: its call and what it found are shown, not each step
        if t == "system" and ev.get("subtype") == "init":
            self.session_id = ev.get("session_id", "")
            model = ev.get("model", "")
            return [f"{DIM}● Claude session {self.session_id[:8]}" + (f" · {model}" if model else "") + RESET]
        if t == "assistant":
            out: list[str] = []
            for block in (ev.get("message") or {}).get("content") or []:
                bt = block.get("type")
                if bt == "text" and block.get("text", "").strip():
                    out += self._end_calls()
                    out.append("")
                    out.extend(MD + line for line in block["text"].strip("\n").rstrip().splitlines())
                elif bt == "tool_use":
                    name, inp = block.get("name", "tool"), block.get("input") or {}
                    tid = str(block.get("id") or "")
                    self.calls[tid] = (name, inp)
                    out += self._call(tid, self._call_line(name, inp))
            return out
        if t == "user":
            out = []
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    tid = str(block.get("tool_use_id") or "")
                    name, inp = self.calls.get(tid, ("", {}))
                    out += self._result(tid, self._result_lines(name, inp, block.get("content"), bool(block.get("is_error"))))
            return out
        if t == "result":
            self.is_error = bool(ev.get("is_error")) or ev.get("subtype") not in (None, "success")
            self.finished = not self.is_error
            secs = (ev.get("duration_ms") or 0) / 1000
            cost = ev.get("total_cost_usd")
            turns = ev.get("num_turns")
            bits = [f"{secs:.0f}s"]
            if turns:
                bits.append(f"{turns} turns")
            if cost:
                bits.append(f"${cost:.2f}")
            head = f"{RED}✗ Claude stopped with an error" if self.is_error else f"{GREEN}✓ Claude finished"
            lines = self._end_calls() + ["", f"{head}{RESET} · " + " · ".join(bits)]
            if self.is_error and ev.get("result"):
                lines.append(str(ev["result"]))
            return lines
        return []


def make_formatter(kind: str, cwd: Path | str | None = None):
    if kind == "claude-stream-json":
        return ClaudeStream(cwd)
    return None
