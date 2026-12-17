"""Recommendations: your coding agent suggests grove's default tasks and settings for a repository.

Two ways in, one review. The ✨ Recommend button runs the agent once, read-only, in the main checkout
and asks what this repository needs (its install, test and lint commands, its CI). And an agent
grove runs (a chat or a queued task, Claude Code) can suggest a change itself through grove's MCP
server, when you ask it to. Either way the suggestions wait for you in grove, and nothing changes
until you tick and apply them.

That's on purpose: a default task runs commands in every worktree without asking, and the agent's
access level is a setting. An agent that could change those itself could give itself more than you
did. So it can't suggest its access level, its command lines or which agent runs at all.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import compat, config, git
from .config import (
    KIND_CHOICES,
    ON_FAIL_CHOICES,
    ON_FAIL_LABELS,
    WHEN_CHOICES,
    Agent,
    DefaultTask,
    Settings,
    load_default_tasks,
    read_tasks,
    repo_tasks_path,
    write_tasks,
)

# The settings an agent may suggest: (type, what it is). Left out on purpose: default_access, the
# agents' command lines and default_agent (see above), and the ones about you rather than the repo.
SETTINGS: dict[str, tuple[type, str]] = {
    "branch_prefix": (str, 'prefix for the branches grove creates, e.g. "grove/" (empty: none)'),
    "autostart": (bool, "start a worktree's queue as soon as a task is added to it"),
    "wait_for_done": (bool, 'the "at_end" tasks wait until the person presses "Done adding"'),
}

WHEN_SHORT = {
    "on_create": "When a worktree is made",
    "before_each": "Before each task",
    "after_each": "After each task",
    "at_end": "When the queue is done",
}

MAX = 12  # more than this is noise: the first ones are kept


@dataclass
class Suggestion:
    kind: str  # "task" or "setting"
    why: str = ""
    task: DefaultTask | None = None
    name: str = ""  # a setting's name
    value: str | bool = ""
    was: str | bool | None = None  # the setting's value now
    replaces: DefaultTask | None = None  # the task of the same name it takes the place of

    def title(self) -> str:
        if self.task:
            t = self.task
            head = f"{WHEN_SHORT.get(t.when, t.when)}: {t.name}"
            if not t.enabled:
                return f"Turn off: {t.name}"
            return head + ("  (replaces yours)" if self.replaces else "")
        shown = json.dumps(self.value) if isinstance(self.value, str) else ("on" if self.value else "off")
        return f"Setting: {self.name} = {shown}"

    def detail(self) -> str:
        if self.task:
            t = self.task
            what = f"$ {t.run}" if t.kind == "shell" else f"Prompt: {t.run}"
            if t.enabled and t.on_fail != "stop":
                what += f"  ·  if it fails: {ON_FAIL_LABELS[t.on_fail].lower()}"
            return what
        was = json.dumps(self.was) if isinstance(self.was, str) else ("on" if self.was else "off")
        return f"now {was}: {SETTINGS[self.name][1]}"

    def to_json(self) -> dict:
        if self.task:
            t = self.task
            d = {"type": "task", "name": t.name, "when": t.when, "kind": t.kind, "run": t.run,
                 "on_fail": t.on_fail, "enabled": t.enabled, "why": self.why}
            if t.on_fail == "fix":
                d["max_fixes"] = t.max_fixes
            return d
        return {"type": "setting", "name": self.name, "value": self.value, "why": self.why}


# ---------------------------------------------------------------- what grove has now, in words


def describe(repo: git.Repo, settings: Settings) -> str:
    """grove's settings and default tasks for this repository, for an agent to read."""
    lines = [f"Repository: {repo.root}", f"Agent that runs the prompts: {settings.agent(None).label}", "", "Settings:"]
    for name, (_, what) in SETTINGS.items():
        lines.append(f"- {name} = {json.dumps(getattr(settings, name))}: {what}")
    lines += ["", "Default tasks, in the order they run (a repo task replaces the global one of its name):"]
    tasks = load_default_tasks(repo.state_root)
    if not tasks:
        lines.append("- (none)")
    for t in tasks:
        bits = [t.when, t.kind, "on" if t.enabled else "off", f"if it fails: {t.on_fail}", t.scope]
        lines.append(f'- "{t.name}" ({", ".join(bits)}): {t.run}')
    return "\n".join(lines)


ABOUT = """\
grove runs coding agents in git worktrees, each with a queue of tasks. Around a worktree's tasks it \
runs default tasks:
- on_create: once, when a worktree is made (install dependencies, copy .env files)
- before_each: before each task
- after_each: after each task (run the tests or the linter, commit)
- at_end: when the queue is done (push, open a pull request, watch CI)
A default task is a shell command (kind "shell": run with bash in the worktree; $GROVE_REPO is the main \
checkout, $GROVE_TASK the task's title) or a prompt for the agent (kind "prompt"). When one fails, \
on_fail says what happens: "stop" the queue, "continue", or "fix" (the agent is asked to fix it, then \
it runs again, at most max_fixes times)."""

SHAPE = """\
{"suggestions": [
  {"type": "task", "name": "Test", "when": "after_each", "kind": "shell", "run": "pnpm test", "on_fail": "fix", "why": "..."},
  {"type": "setting", "name": "branch_prefix", "value": "feature/", "why": "..."}
]}"""

RULES = f"""\
"why" is one short sentence the person reads to decide, naming what in the repository it's based on. \
A task with the same name as one above takes its place in this repository; to turn one off, suggest it \
with "enabled": false. Settings you may suggest: {", ".join(SETTINGS)}. Nothing else: not the agent, its \
access level or its commands."""


def prompt(repo: git.Repo, settings: Settings) -> str:
    """What the ✨ Recommend button asks the agent."""
    return f"""You're helping set up grove for this repository. {ABOUT}

grove's settings and default tasks now:
{describe(repo, settings)}

Look at this repository, reading files only (don't change, install or run anything): its lockfiles and \
package manager, its scripts (package.json, Makefile, justfile, pyproject.toml and the like), tests and \
linters, CI workflows, .env examples and contributing notes. Then suggest what would make grove work well \
here: default tasks this repository needs and doesn't have, changes to the ones above that are wrong for \
it, and settings. Only what the repository shows a need for, with commands it really has. A few right \
ones beat many; leave out what's fine as it is.

End your answer with the suggestions as a JSON block in this shape (an empty list if there's nothing to add):
```json
{SHAPE}
```
{RULES}"""


# ---------------------------------------------------------------- reading and checking suggestions


def parse(text: str) -> list[dict] | None:
    """The suggestions in an agent's answer: its last JSON block (fenced or not). None if there's none."""
    candidates = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    decoder = json.JSONDecoder()
    if not candidates:  # unfenced: each '{' that starts an object with "suggestions"
        for m in re.finditer(r"\{\s*\"suggestions\"", text):
            try:
                obj, _ = decoder.raw_decode(text, m.start())
                candidates.append(json.dumps(obj))
            except ValueError:
                continue
    for raw in reversed(candidates):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("suggestions"), list):
            return [s for s in data["suggestions"] if isinstance(s, dict)]
    return None


def check(items: list[dict], repo: git.Repo, settings: Settings) -> tuple[list[Suggestion], list[str]]:
    """The suggestions grove can show, and why each other one was left out."""
    existing = {t.name: t for t in load_default_tasks(repo.state_root)}
    out: list[Suggestion] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for item in items:
        kind = item.get("type") or ("setting" if "value" in item else "task")
        why = " ".join(str(item.get("why", "")).split())[:300]
        name = str(item.get("name", "")).strip()
        if kind == "setting":
            if name not in SETTINGS:
                skipped.append(f"{name or '(no name)'}: not a setting an agent may suggest")
                continue
            typ = SETTINGS[name][0]
            value = item.get("value")
            if typ is bool and isinstance(value, str) and value.lower() in ("true", "false"):
                value = value.lower() == "true"
            if not isinstance(value, typ) or (typ is str and (len(value) > 60 or "\n" in value)):
                skipped.append(f"{name}: {json.dumps(value)} isn't a {typ.__name__} grove takes here")
                continue
            now = getattr(settings, name)
            if value == now or f"setting:{name}" in seen:
                continue
            seen.add(f"setting:{name}")
            out.append(Suggestion("setting", why, name=name, value=value, was=now))
            continue
        if kind != "task":
            skipped.append(f"{name or kind}: neither a task nor a setting")
            continue
        when, tkind = item.get("when", "at_end"), item.get("kind", "shell")
        on_fail = item.get("on_fail", "stop")
        run = str(item.get("run", "")).strip()
        enabled = item.get("enabled", True)
        problem = (
            "no name" if not name or len(name) > 60 else
            f"when must be one of {', '.join(WHEN_CHOICES)}" if when not in WHEN_CHOICES else
            f"kind must be one of {', '.join(KIND_CHOICES)}" if tkind not in KIND_CHOICES else
            f"on_fail must be one of {', '.join(ON_FAIL_CHOICES)}" if on_fail not in ON_FAIL_CHOICES else
            "nothing to run" if not run and enabled is not False else
            "enabled must be true or false" if not isinstance(enabled, bool) else ""
        )
        if problem:
            skipped.append(f"{name or '(task)'}: {problem}")
            continue
        old = existing.get(name)
        try:
            fixes = max(1, min(10, int(item.get("max_fixes", 3))))
        except (TypeError, ValueError):
            fixes = 3
        task = DefaultTask(name=name, when=when, kind=tkind, run=run or (old.run if old else ""),
                           enabled=enabled, on_fail=on_fail, max_fixes=fixes, scope="repo")
        if old and (old.when, old.kind, old.run, old.enabled, old.on_fail) == (
            task.when, task.kind, task.run, task.enabled, task.on_fail
        ):
            continue  # that's how it is already
        if old is None and not enabled:
            continue  # turning off one there isn't
        if f"task:{name}" in seen:
            continue
        seen.add(f"task:{name}")
        out.append(Suggestion("task", why, task=task, replaces=old))
    return out[:MAX], skipped


def apply(repo: git.Repo, suggestions: list[Suggestion]) -> None:
    """Make them so: tasks into this repository's tasks.toml, settings into config.toml."""
    path = repo_tasks_path(repo.state_root)
    tasks = read_tasks(path, "repo")
    for s in suggestions:
        if s.task is None:
            continue
        for i, t in enumerate(tasks):
            if t.name == s.task.name:
                tasks[i] = s.task
                break
        else:
            tasks.append(s.task)
    if any(s.task for s in suggestions):
        write_tasks(path, tasks)
    for s in suggestions:
        if s.kind == "setting":
            config.set_setting(s.name, s.value)


# ---------------------------------------------------------------- asking the agent (the button)


def command(agent: Agent, text: str) -> tuple[list[str], str | None] | None:
    """How to run the agent once, read-only, with this prompt: (argv, what goes on stdin). None when
    grove can't keep it read-only (a run line of your own without {access}, or no access_read)."""
    from .runner import build_argv

    if not agent.read_only or "{access}" not in agent.run:
        return None
    access = shlex.split(agent.read_only)
    argv = compat.resolve_exe(build_argv(agent.run, text, access=access))
    if compat.is_batch_file(argv[0]):  # cmd.exe would read & | < > in the prompt: it goes on stdin
        if agent.stdin_prompt is None:
            return None
        return compat.resolve_exe(build_argv(agent.run, text, agent.stdin_prompt, access)), text
    return argv, None


@dataclass
class Asking:
    """One run of the agent for the ✨ Recommend button."""

    repo: git.Repo
    settings: Settings
    on_line: Callable[[str], None] = lambda line: None  # what it's doing, as it goes
    proc: subprocess.Popen | None = None
    output: list[str] = field(default_factory=list)
    cancelled: bool = False

    def run(self) -> tuple[list[Suggestion], list[str], str]:
        """(suggestions, what was left out, an error). Blocks until the agent is done."""
        from .formatters import make_formatter, plain

        agent = self.settings.agent(None)
        if not config.agent_installed(agent):
            return [], [], f"{agent.label} isn't installed (or isn't on your PATH)."
        cmd = command(agent, prompt(self.repo, self.settings))
        if cmd is None:
            return [], [], (
                f"grove can't keep {agent.label} read-only: its run line in config.toml needs {{access}}, "
                f"and its table an access_read line."
            )
        argv, stdin_text = cmd
        env = dict(os.environ, GROVE_REPO=str(self.repo.root))
        try:
            self.proc = subprocess.Popen(
                argv, cwd=str(self.repo.root), env=env, text=True, encoding="utf-8", errors="replace",
                stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1, **compat.popen_group_kwargs(),
            )
        except OSError as e:
            return [], [], f"Couldn't start {agent.label}: {e}"
        if stdin_text is not None:
            threading.Thread(target=self._feed, args=(stdin_text,), daemon=True).start()
        formatter = make_formatter(agent.output, self.repo.root)
        answer = ""
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.output.append(line.rstrip("\n"))
            if formatter is None:
                if line.strip():
                    self.on_line(line.strip())
                continue
            try:
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "result":
                    answer = str(ev.get("result") or "")
            except ValueError:
                pass
            for shown in formatter.feed(line):
                if plain(shown).strip():
                    self.on_line(plain(shown).strip())
        code = self.proc.wait()
        if self.cancelled:
            return [], [], "Stopped."
        text = answer or "\n".join(self.output)
        items = parse(text)
        if items is None:
            why = f"{agent.label} stopped (exit code {code})" if code else f"{agent.label}'s answer had no suggestions in it"
            return [], [], why + ". The end of what it said:\n" + "\n".join(self.output[-15:])
        found, skipped = check(items, self.repo, self.settings)
        return found, skipped, ""

    def _feed(self, text: str) -> None:
        try:
            assert self.proc and self.proc.stdin
            self.proc.stdin.write(text)
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass

    def cancel(self) -> None:
        self.cancelled = True
        if self.proc and self.proc.poll() is None:
            threading.Thread(target=compat.kill_tree, args=(self.proc.pid,), daemon=True).start()


# ---------------------------------------------------------------- suggestions an agent sent (MCP)


def pending_dir(repo: git.Repo) -> Path:
    return repo.state_root / "suggestions"


def save_pending(repo: git.Repo, agent: str, where: str, suggestions: list[Suggestion]) -> Path:
    d = pending_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{int(time.time())}-{uuid.uuid4().hex[:8]}.json"
    data = {"agent": agent, "where": where, "suggestions": [s.to_json() for s in suggestions]}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path


@dataclass
class Pending:
    paths: list[Path]
    agents: list[str]
    suggestions: list[Suggestion]


def load_pending(repo: git.Repo, settings: Settings) -> Pending:
    """Every suggestion agents sent that's still waiting, checked against how things are now."""
    paths, agents, items = [], [], []
    d = pending_dir(repo)
    for path in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        paths.append(path)
        if data.get("agent") and data["agent"] not in agents:
            agents.append(str(data["agent"]))
        items.extend(s for s in data.get("suggestions", []) if isinstance(s, dict))
    found, _ = check(items, repo, settings)
    return Pending(paths, agents, found)


def pending_count(repo: git.Repo) -> int:
    d = pending_dir(repo)
    try:
        return sum(1 for p in d.iterdir() if p.suffix == ".json")
    except OSError:
        return 0


def done(paths: list[Path]) -> None:
    for p in paths:
        try:
            p.unlink()
        except OSError:
            pass
