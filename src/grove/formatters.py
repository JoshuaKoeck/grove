"""Turn an agent's machine output into readable log lines.

What the agent writes for you (its text, in Markdown) goes in the log with MD in front of each line,
so the output tab can show it as Markdown while commands and their output stay as they are.
"""

from __future__ import annotations

import json

MD = "\x1f"  # (ASCII unit separator) the line is the agent's Markdown


def plain(line: str) -> str:
    """A log line as text: without the Markdown mark."""
    return line[1:] if line.startswith(MD) else line


def _short(value: object, limit: int = 110) -> str:
    s = " ".join(str(value).split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _tool_summary(name: str, inp: dict) -> str:
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt"):
        if key in inp and inp[key]:
            return _short(inp[key])
    for v in inp.values():
        if isinstance(v, str) and v:
            return _short(v)
    return ""


class ClaudeStream:
    """Formats `claude -p --output-format stream-json --verbose` events."""

    def __init__(self) -> None:
        self.is_error = False
        self.session_id = ""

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
        if t == "system" and ev.get("subtype") == "init":
            self.session_id = ev.get("session_id", "")
            model = ev.get("model", "")
            return [f"● Claude session {self.session_id[:8]}" + (f" · {model}" if model else "")]
        if t == "assistant":
            out: list[str] = []
            for block in (ev.get("message") or {}).get("content") or []:
                bt = block.get("type")
                if bt == "text" and block.get("text", "").strip():
                    out.append("")
                    out.extend(MD + line for line in block["text"].strip("\n").rstrip().splitlines())
                elif bt == "tool_use":
                    name = block.get("name", "tool")
                    out.append(f"⏺ {name}  {_tool_summary(name, block.get('input') or {})}")
            return out
        if t == "user":
            out = []
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    content = block.get("content")
                    if isinstance(content, list):
                        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                    mark = "✗" if block.get("is_error") else "⎿"
                    text = _short(content or "", 100)
                    if text:
                        out.append(f"  {mark} {text}")
            return out
        if t == "result":
            self.is_error = bool(ev.get("is_error")) or ev.get("subtype") not in (None, "success")
            secs = (ev.get("duration_ms") or 0) / 1000
            cost = ev.get("total_cost_usd")
            turns = ev.get("num_turns")
            bits = [f"{secs:.0f}s"]
            if turns:
                bits.append(f"{turns} turns")
            if cost:
                bits.append(f"${cost:.2f}")
            head = "✗ Claude stopped with an error" if self.is_error else "✓ Claude finished"
            lines = ["", f"{head} · " + " · ".join(bits)]
            if self.is_error and ev.get("result"):
                lines.append(str(ev["result"]))
            return lines
        return []


def make_formatter(kind: str):
    if kind == "claude-stream-json":
        return ClaudeStream()
    return None
