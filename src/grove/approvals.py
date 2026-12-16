"""Claude Code's permission prompts and questions, answered in grove.

The queue runs Claude Code with `--permission-prompt-tool`. When it wants to do something its
permission mode doesn't allow on its own, or asks a question (its AskUserQuestion tool), it calls
the small MCP server here (`grove _approve`). That puts the request in the worktree's state, where
grove shows it, and waits for the answer grove writes back.

The same server, in chats too, lets Claude Code read grove's settings and default tasks and suggest
changes (`settings`, `suggest_settings`): those wait in grove until you apply them (recommend.py).
And `show` puts a page or a file in front of you, in grove's panel in your browser (panel.py).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from .store import RUNNING, Store

TOOL = "mcp__grove__approve"  # what --permission-prompt-tool names: server "grove", tool "approve"
SETTINGS_TOOLS = ["mcp__grove__settings", "mcp__grove__suggest_settings"]  # only suggest: no need to ask
ALLOWED = [*SETTINGS_TOOLS, "mcp__grove__show"]  # showing you something changes nothing either
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
QUESTION = "AskUserQuestion"


def mcp_config(repo_root: Path, wt_path: Path, task_id: str = "") -> str:
    args = ["-m", "grove", "_approve", str(repo_root), str(wt_path)] + ([task_id] if task_id else [])
    return json.dumps({"mcpServers": {"grove": {"command": sys.executable, "args": args}}})


def claude_args(repo_root: Path, wt_path: Path, task_id: str) -> list[str]:
    """Added at the end of a queued Claude Code run."""
    return [
        "--permission-prompt-tool", TOOL, "--mcp-config", mcp_config(repo_root, wt_path, task_id),
        "--allowedTools", *ALLOWED,
    ]


def chat_args(repo_root: Path, wt_path: Path) -> list[str]:
    """Added at the end of a Claude Code chat grove opens: grove's settings tools and show, no approvals."""
    return ["--mcp-config", mcp_config(repo_root, wt_path), "--allowedTools", *ALLOWED]


# ---------------------------------------------------------------- what's asked, in words


def _short(value: object, limit: int = 400) -> str:
    s = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def describe(tool: str, inp: dict) -> tuple[str, str]:
    """(what it wants to do, the detail) for a permission prompt."""
    if tool == "Bash":
        return "run a command", str(inp.get("command", ""))
    if tool in EDITS:
        return "edit a file", str(inp.get("file_path") or inp.get("notebook_path") or "")
    if tool == "WebFetch":
        return "fetch a page", str(inp.get("url", ""))
    if tool == "WebSearch":
        return "search the web", str(inp.get("query", ""))
    if tool in ("Read", "Glob", "Grep"):
        return "read files", str(inp.get("file_path") or inp.get("path") or inp.get("pattern") or "")
    if tool.startswith("mcp__"):
        _, server, name = (tool.split("__", 2) + ["", ""])[:3]
        return f"use {server}'s {name}", _short(inp)
    return f"use {tool}", _short(inp)


def rule_for(tool: str, inp: dict) -> tuple[dict, str]:
    """The "always allow" rule an answer can add, and how to say it."""
    if tool == "Bash":
        words = str(inp.get("command", "")).split()
        prefix = words[:1]
        if len(words) > 1 and words[1][:1].isalpha() and "/" not in words[1]:
            prefix = words[:2]  # a subcommand: npm install, git push
        text = " ".join(prefix)
        return {"tool": "Bash", "prefix": text}, f"{text} …"
    if tool in EDITS:
        return {"tool": "edits"}, "file edits"
    if tool == "WebFetch":
        host = urlparse(str(inp.get("url", ""))).hostname or ""
        return {"tool": "WebFetch", "prefix": host}, host or "pages"
    return {"tool": tool}, tool


def allowed(rules: list[dict], tool: str, inp: dict) -> bool:
    for r in rules:
        if r.get("tool") == "edits" and tool in EDITS:
            return True
        if r.get("tool") != tool:
            continue
        prefix = r.get("prefix")
        if prefix is None:
            return True
        if tool == "Bash":
            command = str(inp.get("command", "")).strip()
            if command == prefix or command.startswith(prefix + " "):
                if not any(c in command for c in ";&|`$<>\n"):  # one plain command, nothing chained on
                    return True
        elif tool == "WebFetch" and urlparse(str(inp.get("url", ""))).hostname == prefix:
            return True
    return False


# ---------------------------------------------------------------- grove's side


def answer(store: Store, wt_path: Path, ask_id: str, reply: dict) -> None:
    """Answer an open request. reply: {"allow": True}, {"allow": True, "always": True},
    {"allow": False, "message": "..."}, or for a question {"answers": {question: answer}}."""
    with store.edit(wt_path) as st:
        ask = next((a for a in st.asks if a.get("id") == ask_id), None)
        if ask is None or ask.get("answer") is not None:
            return
        ask["answer"] = reply
        if reply.get("allow") and reply.get("always"):
            rule, _ = rule_for(ask["tool"], ask.get("input") or {})
            if rule not in st.allow:
                st.allow.append(rule)


# ---------------------------------------------------------------- the agent's side


def _log(store: Store, wt_path: Path, task_id: str, line: str) -> None:
    try:
        with open(store.log_path(wt_path, task_id), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _allow(inp: dict) -> dict:
    return {"behavior": "allow", "updatedInput": inp}


def _deny(message: str) -> dict:
    return {"behavior": "deny", "message": message}


def handle(store: Store, wt_path: Path, task_id: str, args: dict, poll: float = 0.3) -> dict:
    """One request from Claude Code: answered by a rule, or by the person in grove."""
    tool = str(args.get("tool_name", ""))
    inp = args.get("input") or {}
    if not isinstance(inp, dict):
        inp = {}
    kind = "question" if tool == QUESTION else "permission"
    ask_id = uuid.uuid4().hex[:10]
    with store.edit(wt_path) as st:
        if kind == "permission" and allowed(st.allow, tool, inp):
            return _allow(inp)
        st.asks.append(
            {"id": ask_id, "task": task_id, "kind": kind, "tool": tool, "input": inp, "created": time.time(), "answer": None}
        )
        agent = st.agent
    if kind == "question":
        first = (inp.get("questions") or [{}])[0]
        _log(store, wt_path, task_id, f"\n? Waiting for you: {first.get('question', 'a question')}")
    else:
        what, detail = describe(tool, inp)
        _log(store, wt_path, task_id, f"\n? Waiting for you: may it {what}?  {detail}")
    _notify(wt_path, agent)

    while True:
        time.sleep(poll)
        try:
            st = store.load(wt_path)
        except OSError:
            continue
        ask = next((a for a in st.asks if a.get("id") == ask_id), None)
        task = st.task(task_id)
        stopped = ask is None or st.stop_requested or task is None or task.status != RUNNING
        reply = None if ask is None else ask.get("answer")
        if reply is None and not stopped:
            continue
        with store.edit(wt_path) as st:
            st.asks = [a for a in st.asks if a.get("id") != ask_id]
        if reply is None:
            return _deny("The task was stopped.")
        if "answers" in reply:
            _log(store, wt_path, task_id, "→ " + "; ".join(f"{v}" for v in reply["answers"].values()))
            return _allow({**inp, "answers": reply["answers"]})
        if reply.get("allow"):
            _log(store, wt_path, task_id, "✓ allowed" + (" (always, in this worktree)" if reply.get("always") else ""))
            return _allow(inp)
        message = str(reply.get("message") or "").strip()
        _log(store, wt_path, task_id, "✗ declined" + (f": {message}" if message else ""))
        if kind == "question":
            return _deny(f"The person chose not to answer. {message}".strip())
        return _deny(
            f"The person running grove didn't allow this. They said: {message}" if message
            else "The person running grove didn't allow this. Find another way, or say what you need and why."
        )


def _notify(wt_path: Path, agent: str) -> None:
    try:
        from . import compat
        from .config import load_settings

        settings = load_settings()
        if settings.notify:
            compat.notify("grove", f"? {wt_path.name}: {settings.agent(agent).label} needs you")
    except Exception:
        pass


SUGGESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["task", "setting"]},
                    "name": {"type": "string", "description": "The task's name (one of the same name is replaced), or the setting's"},
                    "when": {"type": "string", "enum": ["on_create", "before_each", "after_each", "at_end"]},
                    "kind": {"type": "string", "enum": ["shell", "prompt"]},
                    "run": {"type": "string", "description": "The shell command, or the prompt"},
                    "on_fail": {"type": "string", "enum": ["stop", "continue", "fix"]},
                    "max_fixes": {"type": "integer"},
                    "enabled": {"type": "boolean", "description": "false turns the task of this name off"},
                    "value": {"description": "A setting's new value"},
                    "why": {"type": "string", "description": "One short sentence the person reads to decide"},
                },
                "required": ["type", "name", "why"],
            },
        }
    },
    "required": ["suggestions"],
}


def settings_tools() -> list[dict]:
    from .recommend import ABOUT, RULES

    return [
        {
            "name": "settings",
            "description": (
                "grove's settings and default tasks for this repository. grove is the app running you: "
                + ABOUT + " Read these before suggesting a change."
            ),
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "suggest_settings",
            "description": (
                "Suggest default tasks or settings for grove (the app running you), e.g. when the person asks "
                "you to run the tests after each task, or to set grove up for this repository. grove shows "
                "them to the person, who picks which to apply: nothing changes until they do. " + RULES
            ),
            "inputSchema": SUGGESTION_SCHEMA,
        },
    ]


def call_settings_tool(name: str, args: dict, repo_root: str, wt_path: str) -> str:
    from . import git, recommend
    from .config import load_settings

    repo = git.find_repo(repo_root)
    settings = load_settings()
    if name == "settings":
        return recommend.describe(repo, settings)
    items = args.get("suggestions")
    if not isinstance(items, list) or not items:
        return "Nothing suggested: pass suggestions, a list of tasks and settings."
    found, skipped = recommend.check([i for i in items if isinstance(i, dict)], repo, settings)
    lines = []
    if found:
        where = Path(wt_path).name
        label = next((a.label for a in settings.agents.values() if a.grove_prompts), "Your agent")
        recommend.save_pending(repo, label, where, found)
        lines.append(
            f"grove shows the person {len(found)} suggestion{'s' if len(found) != 1 else ''} "
            "(✨ Suggestions, top right). Nothing changes until they apply them: tell them so."
        )
    else:
        lines.append("Nothing new to suggest: that's how grove is set up already, or it can't take it.")
    lines += [f"Left out: {s}" for s in skipped]
    return "\n".join(lines)


SHOW_TOOL = {
    "name": "show",
    "description": (
        "Show the person something in grove's panel, a page in their browser beside grove (the app running "
        "you) that follows this worktree: a page of an app you're running (a localhost address like "
        "http://localhost:5173/login, or just the port), or a file (an image, a screenshot, an HTML page, a PDF, "
        "Markdown, code; a path in this worktree, or anywhere on this machine). The panel goes to it by itself. "
        "Use it when you've started a dev server, changed how something looks, made an image or taken a screenshot: "
        "the person can't see your screen otherwise. It answers with the panel's address, for the person."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "what": {"type": "string", "description": "A file path, a localhost address or a port"},
            "caption": {"type": "string", "description": "A few words on what it is, e.g. 'The new sign-in page'"},
        },
        "required": ["what"],
    },
}


def call_show(args: dict, repo_root: str, wt_path: str) -> str:
    from . import git, panel
    from .config import load_settings

    repo = git.find_repo(repo_root)
    what, caption = str(args.get("what") or ""), str(args.get("caption") or "")
    by = next((a.label for a in load_settings().agents.values() if a.grove_prompts), "")
    item = panel.add_shown(repo.state_root, Path(wt_path), what, caption, by)
    lines = []
    found = panel.listening() if item["kind"] == "page" else {}
    if found and item["port"] not in found:
        lines.append(f"Nothing listens on port {item['port']} yet: start the server, and the panel shows it then.")
    url = panel.link(repo.state_root)
    info = panel.read_info(repo.state_root)
    if url and (info.get("shared") or not panel.on_alf()):
        lines.insert(0, f"Shown in grove's panel. The person opens it in their browser (it goes there by itself "
                        f"if it's open): {url}")
    else:
        lines.insert(0, "Shown in grove's panel. The person opens it with Browser ↗, top right in grove; "
                        "it shows there by itself once it's open.")
    return "\n".join(lines)


def serve(repo_root: str, wt_path: str, task_id: str = "") -> int:
    """A minimal MCP server on stdin/stdout: `approve` for a queued task (task_id), and grove's
    settings tools, for a queued task or a chat."""
    from . import git

    store = Store(git.find_repo(repo_root).state_root)
    path = Path(wt_path)

    def watch() -> None:
        """Go once the task has ended, even if something Claude Code started keeps stdin open."""
        while True:
            time.sleep(2)
            try:
                task = store.load(path).task(task_id)
            except OSError:
                continue
            if task is None or task.status != RUNNING:
                os._exit(0)

    if task_id:
        threading.Thread(target=watch, daemon=True).start()

    def send(msg: dict) -> None:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    schema = {
        "type": "object",
        "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"}, "tool_use_id": {"type": "string"}},
        "required": ["tool_name", "input"],
    }
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        rid, method = req.get("id"), req.get("method")
        if rid is None:
            continue  # a notification
        if method == "initialize":
            version = (req.get("params") or {}).get("protocolVersion", "2024-11-05")
            result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": "grove", "version": "1"}}
        elif method == "tools/list":
            tools = settings_tools() + [SHOW_TOOL]
            if task_id:
                tools.insert(0, {"name": "approve", "description": "Ask the person running grove", "inputSchema": schema})
            result = {"tools": tools}
        elif method == "tools/call":
            params = req.get("params") or {}
            name, args = params.get("name"), params.get("arguments") or {}
            if name in ("settings", "suggest_settings", "show"):
                try:
                    if name == "show":
                        text, failed = call_show(args, repo_root, wt_path), False
                    else:
                        text, failed = call_settings_tool(name, args, repo_root, wt_path), False
                except Exception as e:  # the agent should hear what went wrong, not lose the server
                    text, failed = f"grove couldn't do that: {e}", True
                result = {"content": [{"type": "text", "text": text}], "isError": failed}
            elif task_id:
                reply = handle(store, path, task_id, args)
                result = {"content": [{"type": "text", "text": json.dumps(reply)}]}
            else:
                send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"no tool {name}"}})
                continue
        elif method == "ping":
            result = {}
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"no method {method}"}})
            continue
        send({"jsonrpc": "2.0", "id": rid, "result": result})
    return 0
