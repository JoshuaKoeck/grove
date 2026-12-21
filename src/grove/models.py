"""The models an agent offers, and its efforts (how hard it thinks): from config.toml (`models`,
`efforts`), or asked of the agent's own CLI (`catalog`):

- "opencode": `opencode models --verbose`, every model of the providers you're signed in to, each
  with its variants (OpenCode's word for effort: low, high, max…, different per model);
- "codex": `codex debug models`, the models Codex lists, each with its reasoning efforts.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field

from . import compat
from .config import Agent

KEEP = 15 * 60  # seconds a CLI's answer is kept before grove asks it again


@dataclass
class Model:
    id: str  # what the CLI takes: opus, gpt-6-luna, opencode/big-pickle
    name: str = ""  # what people call it: GPT-6-Luna
    efforts: list[str] = field(default_factory=list)


def offered(agent: Agent) -> tuple[list[Model], str]:
    """(its models, why there are none when it couldn't say)."""
    if agent.catalog == "opencode":
        return _ask(agent, ["models", "--verbose"], parse_opencode)
    if agent.catalog == "codex":
        return _ask(agent, ["debug", "models"], parse_codex)
    return [Model(m, m, list(agent.efforts)) for m in agent.models], ""


def efforts_for(agent: Agent, models: list[Model], model: str) -> list[str]:
    """The efforts there are to pick: the chosen model's, or (on the agent's own default model) the
    agent's from config.toml."""
    if "{effort}" not in agent.effort:
        return []
    if model:
        m = next((m for m in models if m.id == model), None)
        return list(m.efforts) if m else []
    return list(agent.efforts)


class Catalogs:
    """What each agent offers, asked once and kept a while (a CLI takes a second or two to say)."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[float, list[Model], str]] = {}
        self._lock = threading.Lock()

    def get(self, agent: Agent, refresh: bool = False) -> tuple[list[Model], str]:
        if not agent.catalog:
            return offered(agent)
        with self._lock:  # one at a time: two pages opening the menu ask the CLI once
            kept = self._kept.get(agent.key)
            if kept and not refresh and time.time() - kept[0] < KEEP and not kept[2]:
                return kept[1], kept[2]
            models, error = offered(agent)
            self._kept[agent.key] = (time.time(), models, error)
            return models, error

    def as_json(self, agent: Agent, refresh: bool = False) -> dict:
        models, error = self.get(agent, refresh)
        return {"models": [asdict(m) for m in models], "efforts": list(agent.efforts) if "{effort}" in agent.effort else [],
                "error": error}


# ---------------------------------------------------------------- asking the CLIs


def _ask(agent: Agent, args: list[str], parse) -> tuple[list[Model], str]:
    """Its `interactive` command (`opencode`) with these arguments: `opencode models --verbose`."""
    try:
        cmd = shlex.split(agent.interactive)
    except ValueError:
        cmd = []
    if not cmd:
        return [], "its interactive command in config.toml can't be read"
    exe = cmd[0]
    try:
        r = subprocess.run(compat.resolve_exe([*cmd, *args]), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return [], f"{agent.label} isn't installed"
    except (OSError, subprocess.SubprocessError) as e:
        return [], str(e)
    if r.returncode != 0:
        lines = [x.strip() for x in _plain(r.stderr or r.stdout).splitlines() if x.strip()]
        return [], lines[-1] if lines else f"{exe} {' '.join(args)} failed"
    try:
        return parse(r.stdout), ""
    except (ValueError, KeyError, TypeError) as e:
        return [], f"grove couldn't read what {exe} listed ({e})"


def parse_opencode(text: str) -> list[Model]:
    """`opencode models --verbose`: each model's provider/id on a line, then its details as JSON.
    (Without --verbose, or from an older OpenCode: just the lines.)"""
    out, dec, i = [], json.JSONDecoder(), 0
    line = re.compile(r"[ \t]*(\S+)[ \t]*\r?\n?")
    while i < len(text):
        m = line.match(text, i)
        if not m or not m.group(1):
            i = text.find("\n", i) + 1 or len(text)
            continue
        ident, i = m.group(1), m.end()
        while i < len(text) and text[i] in " \t\r\n":
            i += 1
        info = {}
        if text.startswith("{", i):
            info, i = dec.raw_decode(text, i)
        if "/" in ident:
            variants = info.get("variants") or {}
            out.append(Model(ident, str(info.get("name") or ident), [str(v) for v in variants]))
    return out


def parse_codex(text: str) -> list[Model]:
    """`codex debug models`: Codex's catalog, as JSON. The ones it hides aren't offered."""
    out = []
    for m in json.loads(text).get("models", []):
        if m.get("visibility", "list") != "list" or not m.get("slug"):
            continue
        efforts = [str(r["effort"]) for r in m.get("supported_reasoning_levels") or [] if r.get("effort")]
        out.append(Model(str(m["slug"]), str(m.get("display_name") or m["slug"]), efforts))
    return out


def _plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)  # colours, as `opencode models` prints its errors
