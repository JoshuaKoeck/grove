"""Chats: plain interactive agent sessions in the main checkout, listed above the worktrees.

grove only keeps the list (.git/grove/chats.json, never committed). The conversation lives in the
agent: opening a chat hands the terminal to it as if you had started it yourself, so all of its own
commands work (/mcp, ! shell commands, /model, ...).

Agents that let grove pick a session id (Claude Code: --session-id / --resume) get one conversation
per chat. The others start fresh the first time and then continue the latest conversation in the
main checkout, the same as "Open agent" in a worktree.
"""

from __future__ import annotations

import json
import os
import shlex
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Iterator

from . import compat
from .config import Agent


@dataclass
class Chat:
    id: str
    name: str
    agent: str
    session: str = ""  # the id grove gives the agent's session, for agents that take one
    created: float = 0.0
    opened: float = 0.0  # 0 until it's first opened

    @classmethod
    def from_json(cls, d: dict) -> "Chat":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


class Chats:
    def __init__(self, state_root: Path):
        self.root = state_root
        self.file = state_root / "chats.json"

    def list(self) -> list[Chat]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError, TypeError):
            return []
        out = []
        for d in data.get("chats", []):
            try:
                out.append(Chat.from_json(d))
            except TypeError:
                continue
        return out

    def get(self, chat_id: str) -> Chat | None:
        return next((c for c in self.list() if c.id == chat_id), None)

    @contextmanager
    def edit(self) -> Iterator[list[Chat]]:
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / "chats.lock", "a+") as fh:
            compat.lock(fh)
            try:
                chats = self.list()
                yield chats
                tmp = self.file.with_name(f"chats.{os.getpid()}.tmp")
                tmp.write_text(json.dumps({"chats": [asdict(c) for c in chats]}, indent=1), encoding="utf-8")
                compat.replace_file(tmp, self.file)
            finally:
                compat.unlock(fh)

    def add(self, name: str, agent: str, fallback: str = "Chat") -> Chat:
        """fallback: what to call it if name is empty (the agent's name, numbered if taken)."""
        with self.edit() as chats:
            name = name.strip() or _next_name(chats, fallback)
            chat = Chat(id=uuid.uuid4().hex[:8], name=name, agent=agent, session=str(uuid.uuid4()), created=time.time())
            chats.append(chat)
        return chat

    def remove(self, chat_id: str) -> None:
        with self.edit() as chats:
            chats[:] = [c for c in chats if c.id != chat_id]

    def update(self, chat_id: str, name: str, agent: str) -> None:
        """Rename it, or move it to another agent (which starts a new conversation)."""
        with self.edit() as chats:
            for c in chats:
                if c.id != chat_id:
                    continue
                if name.strip():
                    c.name = name.strip()
                if agent and agent != c.agent:
                    c.agent = agent
                    c.session = str(uuid.uuid4())
                    c.opened = 0.0

    def opened(self, chat_id: str) -> None:
        with self.edit() as chats:
            for c in chats:
                if c.id == chat_id:
                    c.opened = time.time()

    def new_conversation(self, chat_id: str) -> None:
        """The next open starts a fresh session instead of reopening the last one."""
        with self.edit() as chats:
            for c in chats:
                if c.id == chat_id:
                    c.session = str(uuid.uuid4())
                    c.opened = 0.0


def _next_name(chats: list[Chat], base: str) -> str:
    names = {c.name for c in chats}
    if base not in names:
        return base
    n = 2
    while f"{base} {n}" in names:
        n += 1
    return f"{base} {n}"


def _args(template: str, session: str) -> list[str]:
    return [a.replace("{session}", session) for a in shlex.split(template)]


NOT_SAVED = "No conversation found with session ID"  # what claude --resume says about one it never saved


def claude_session_saved(session: str) -> bool:
    """Whether Claude Code saved a conversation under this id.

    It saves one only once something is said, so a chat opened just to sign in, trust the folder or
    run /mcp has none yet. No projects folder at all (a new machine) means nothing's saved either."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    homes = [Path(configured)] if configured else [Path.home() / ".claude", Path.home() / ".config" / "claude"]
    return any(any((h / "projects").glob(f"*/{session}.jsonl")) for h in homes if (h / "projects").is_dir())


def command(agent: Agent, chat: Chat, extra: list[str] | None = None) -> list[str]:
    """What to run to open the chat: start its conversation, or pick it up again. extra goes at the end
    (grove's MCP server, for Claude Code)."""
    return _command(agent, chat) + (extra or [])


def _command(agent: Agent, chat: Chat) -> list[str]:
    base = shlex.split(agent.interactive)
    if agent.chat_start and "{session}" in agent.chat_start and chat.session:
        claude = Path(base[0]).stem.lower() == "claude"
        started = claude_session_saved(chat.session) if claude else chat.opened > 0
        if started and agent.chat_resume:
            return base + _args(agent.chat_resume, chat.session)
        return base + _args(agent.chat_start, chat.session)
    if chat.opened > 0:
        return shlex.split(agent.resume)
    return base
