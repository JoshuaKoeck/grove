"""grove's state and actions, for the browser app: every repository you added, their features
(a feature is a worktree on a branch of its own), queues, chats and terminals.

The page reads state() whenever the version goes up (server-sent events say when), and calls an
action (POST /api/<name>) for each button. Actions are thin: the work is in actions.py, runner.py,
chats.py and the rest, as it was for the TUI.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from .. import actions, alf, approvals, chats, compat, computer, config, git, models, recommend, review, runner, tools, update
from ..config import ACCESS, DefaultTask, load_default_tasks, load_settings
from ..store import DONE, FAILED, PENDING, RUNNING, Store, image_name, key_for
from . import preview
from .render import last_line, log_chunk
from .terms import Terms

GUI_EDITORS = {"cursor", "code", "code-insiders", "zed", "subl", "windsurf", "idea", "webstorm", "pycharm", "fleet", "mate"}
ACCESS_HELP = {
    "ask": {
        "grove_prompts": "Edits in the feature's folder are fine; anything else, it asks you here first.",
        "": "Keeps to the feature's folder: what it can't do there fails, and it works around it.",
    },
    "auto": {
        "grove_prompts": "Its auto mode decides what's safe. When it isn't sure, it asks you here.",
        "": "Its own judgement decides what's safe to do.",
    },
    "all": {
        "grove_prompts": "It may do anything on this computer, without asking.",
        "": "It may do anything on this computer, without asking.",
    },
}
SETTABLE = {
    "default_agent": str, "branch_prefix": str, "worktree_dir": str, "autostart": bool, "notify": bool,
    "check_updates": bool, "editor": str, "default_access": str, "wait_for_done": bool, "check_tools": bool,
    "alf_ad": bool, "fix_prompt": str, "keep_going": bool, "close_unused_ports": bool,
}


class Problem(Exception):
    """An action that can't be done: the page shows the message."""


# ---------------------------------------------------------------- the repositories you added


def registry_path() -> Path:
    return config.config_dir() / "repos.json"


def read_registry() -> list[str]:
    try:
        data = json.loads(registry_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(p) for p in data.get("repos", []) if isinstance(p, str)]


def write_registry(paths: list[str]) -> None:
    f = registry_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"repos": paths}, indent=1), encoding="utf-8")
    tmp.replace(f)


def register(path: Path) -> git.Repo:
    """Add a repository (any folder inside it) to grove. Its main checkout is what's kept."""
    repo = git.find_repo(path)
    paths = read_registry()
    if str(repo.root) not in paths:
        write_registry(paths + [str(repo.root)])
    return repo


def unregister(root: Path) -> None:
    write_registry([p for p in read_registry() if Path(p) != root])


def unresolved_failures(st) -> list:
    """The failed tasks still to look at: not those that may fail ("Keep going" ones), nor those that ran
    again and passed (a fix's retry, the end tasks after a fix)."""
    out = []
    for i, t in enumerate(st.tasks):
        if t.status != FAILED or t.on_fail == "continue":
            continue
        if any(o.title == t.title and o.status == DONE for o in st.tasks[i + 1:]):
            continue
        out.append(t)
    return out


@dataclass
class Ctx:
    """One repository grove has."""

    repo: git.Repo
    id: str
    store: Store
    chats: chats.Chats
    wts: list[git.Worktree] = field(default_factory=list)
    wts_at: float = 0.0
    remote: str = ""
    error: str = ""

    def worktrees(self, fresh: bool = False) -> list[git.Worktree]:
        if fresh or time.monotonic() - self.wts_at > 2:
            try:
                self.wts = git.list_worktrees(self.repo)
                self.remote = _remote(self.repo.root)  # (one added since is seen too)
                self.error = ""
            except (git.GitError, OSError) as e:
                self.error = str(e)
            self.wts_at = time.monotonic()
        return self.wts

    def wt(self, key: str) -> git.Worktree:
        w = next((w for w in self.worktrees() if key_for(w.path) == key), None) or next(
            (w for w in self.worktrees(fresh=True) if key_for(w.path) == key), None)
        if w is None:
            raise Problem("That feature isn't there any more.")
        return w


def _remote(root: Path) -> str:
    names = git.git("remote", cwd=root, check=False, timeout=10).split()
    return "origin" if "origin" in names else (names[0] if names else "")


# ---------------------------------------------------------------- grove


@dataclass
class Notice:
    id: str
    time: float
    level: str  # info, warn, error
    text: str
    action: dict | None = None  # {"label": ..., "call": action name, "args": {...}} for a button

    def to_json(self) -> dict:
        return {"id": self.id, "time": self.time, "level": self.level, "text": self.text, "action": self.action}


@dataclass
class Asking:
    """A ✨ Recommend run, or suggestions agents sent, waiting for you to pick."""

    source: str  # recommend, pending
    running: bool = False
    lines: list[str] = field(default_factory=list)
    suggestions: list = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    error: str = ""
    run: object = None
    paths: list[Path] = field(default_factory=list)


class Grove:
    def __init__(self, own_ports: Callable[[], set[int]] = set, restart: Callable[[], None] = lambda: None) -> None:
        self.version = 1
        self.cond = threading.Condition()
        self.clients = 0
        self.closing = False
        self.boot = uuid.uuid4().hex[:8]
        self.terms = Terms(on_change=self.bump)
        self.ctxs: dict[str, Ctx] = {}
        self._registry_sig: object = None
        self.notices: list[Notice] = []
        self.catalogs = models.Catalogs()  # the models (and efforts) each agent's CLI offers
        self.own_ports = own_ports
        self.restart = restart
        self.asking: dict[str, Asking] = {}
        self.updates: list[update.Change] = []
        self._status: dict[Path, git.Status] = {}
        self._commits: dict[Path, int] = {}  # a feature's commits since its base
        self._images: dict[Path, int] = {}  # images changed lately (the Files tab)
        self._ports: dict[int, tuple[str, str]] = {}
        self._settings: tuple[object, config.Settings | None, str] = (None, None, "")
        self.links: dict = {}  # filled by the server: url, preview, shared…
        self.load_repos()

    # -------------------------------------------------- telling the page

    def bump(self) -> None:
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def notice(self, text: str, level: str = "info", action: dict | None = None) -> None:
        self.notices.append(Notice(uuid.uuid4().hex[:8], time.time(), level, text, action))
        self.notices = self.notices[-30:]
        self.bump()

    # -------------------------------------------------- settings

    def settings(self) -> config.Settings:
        f = config.config_dir() / "config.toml"
        try:
            sig = f.stat().st_mtime_ns
        except OSError:
            sig = None
        cached_sig, cached, _ = self._settings
        if cached is not None and sig == cached_sig:
            return cached
        try:
            s = load_settings()
            self._settings = (sig, s, "")
        except config.ConfigError as e:
            if cached is None:
                cached = load_settings(user_config=False)
            self._settings = (sig, cached, str(e))
        return self._settings[1]  # type: ignore[return-value]

    @property
    def config_error(self) -> str:
        self.settings()
        return self._settings[2]

    # -------------------------------------------------- repositories

    def load_repos(self) -> None:
        try:
            sig = registry_path().stat().st_mtime_ns
        except OSError:
            sig = 0
        if sig == self._registry_sig:
            return
        self._registry_sig = sig
        wanted = {}
        for p in read_registry():
            rid = key_for(p)
            if rid in self.ctxs:
                wanted[rid] = self.ctxs[rid]
                continue
            try:
                repo = git.find_repo(p)
            except (git.GitError, OSError):
                continue  # moved or deleted: it's listed when it's back
            wanted[rid] = Ctx(repo, rid, Store(repo.state_root), chats.Chats(repo.state_root), remote=_remote(repo.root))
        self.ctxs = wanted
        self.bump()

    def ctx(self, rid: str) -> Ctx:
        self.load_repos()
        c = self.ctxs.get(rid)
        if c is None:
            raise Problem("grove doesn't have that repository (any more).")
        return c

    # -------------------------------------------------- what the page shows

    def state(self, rid: str = "") -> dict:
        self.load_repos()
        settings = self.settings()
        agents = [
            {"key": a.key, "label": a.label, "installed": config.agent_installed(a), "grove_prompts": a.grove_prompts,
             "has_access": a.has_access,
             # what the agent menu offers to pick (GET models lists them)
             "pick_model": "{model}" in a.model and bool(a.models or a.catalog), "pick_effort": "{effort}" in a.effort}
            for a in settings.agents.values()
        ]
        repos = []
        for c in self.ctxs.values():
            wts = c.worktrees()
            busy = sum(1 for w in wts if c.store.runner_alive(w.path))
            asking = sum(1 for w in wts for a in c.store.load(w.path).asks if a.get("answer") is None)
            repos.append({"id": c.id, "name": c.repo.name, "path": str(c.repo.root), "features": max(0, len(wts) - 1),
                          "running": busy, "asking": asking})
        out: dict = {
            "version": self.version,
            "boot": self.boot,
            "host": {"name": os.uname().nodename if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", ""),
                     "on_alf": preview.on_alf(), "remote": compat.is_remote(), "os": sys.platform},
            "links": self.links,
            "repos": repos,
            "agents": agents,
            "default_agent": settings.agent(None).key if settings.agents else "",
            "needs_agent_choice": settings.needs_agent_choice,
            "access": [{"key": k, "label": v, "help": ACCESS_HELP[k]} for k, v in ACCESS.items()],
            "terms": self.terms.list(),
            "notices": [n.to_json() for n in self.notices],
            "updates": [{"title": c.title, "date": c.date} for c in self.updates],
            "restart_needed": update.restart_needed(),
            "config_error": self.config_error,
            "alf_ad": settings.alf_ad and not os.environ.get("GROVE_ON_ALF") and not preview.on_alf(),
            "settings": {k: getattr(settings, k) for k in SETTABLE},
        }
        c = self.ctxs.get(rid) or next(iter(self.ctxs.values()), None)
        if c is not None:
            out["repo"] = self.repo_state(c, settings)
        return out

    def repo_state(self, c: Ctx, settings: config.Settings) -> dict:
        wts = c.worktrees()
        features = [self.feature(c, w, settings) for w in wts]
        features.sort(key=lambda f: (not f["main"], not f["pinned"], f["pinned"] or 0, f["created"] or 0))
        try:
            defaults = [d for d in load_default_tasks(c.repo.state_root) if d.enabled]
        except config.ConfigError:
            defaults = []
        asking = self.asking.get(c.id)
        return {
            "id": c.id,
            "name": c.repo.name,
            "path": str(c.repo.root),
            "remote": c.remote,
            "error": c.error,
            "branch": git.current_branch(c.repo.root) if wts else "",
            "features": features,
            "chats": [
                {"id": ch.id, "name": ch.name, "agent": ch.agent, "opened": ch.opened, "created": ch.created,
                 "term": (t.id if (t := self.terms.by_key(f"chat:{c.id}:{ch.id}")) and t.alive else "")}
                for ch in c.chats.list()
            ],
            "after_each": [d.name for d in defaults if d.when == "after_each"],
            "at_end": [d.name for d in defaults if d.when == "at_end"],
            "base_moved": [d.name for d in defaults if d.when == "base_moved"],
            "suggestions": recommend.pending_count(c.repo),
            "asking": self._asking_json(asking) if asking else None,
        }

    def feature(self, c: Ctx, w: git.Worktree, settings: config.Settings) -> dict:
        st = c.store.load(w.path)
        alive = c.store.runner_alive(w.path)
        running = st.running()
        pending = sum(t.status == PENDING for t in st.tasks)
        failed = not alive and bool(unresolved_failures(st))
        open_asks = [a for a in st.asks if a.get("answer") is None] if alive else []
        if open_asks:
            a = open_asks[0]
            if a.get("kind") == "question":
                q = ((a.get("input") or {}).get("questions") or [{}])[0]
                activity = f"? {q.get('question', 'it asks you something')}"
            else:
                what, detail = approvals.describe(a.get("tool", ""), a.get("input") or {})
                activity = f"? may it {what}: {detail}"
        elif running and alive:
            activity = last_line(c.store.log_path(w.path, running.id)) or running.title
        elif running:
            activity = "⚠ interrupted: Run picks it up again"
        elif failed:
            bad = unresolved_failures(st)
            activity = f"✗ {bad[-1].title} failed" + (f" (+{len(bad) - 1} more)" if len(bad) > 1 else "")
        elif st.paused and pending:
            activity = f"‖ paused · {pending} queued"
        elif pending:
            activity = f"{pending} queued"
        else:
            activity = ""
        done, total = st.counts()
        gs = self._status.get(w.path) or git.Status()
        agent = settings.agents.get(st.agent) or settings.agent(None)
        key = key_for(w.path)
        terms = {k: (t.id if (t := self.terms.by_key(f"{k}:{w.path}")) and (t.alive or k == "agent") else "")
                 for k in ("agent", "shell")}
        shown = preview.load_shown(c.repo.state_root, w.path)
        pages = sum(1 for i in shown if i.get("kind") == "page")
        return {
            "key": key,
            "path": str(w.path),
            "name": st.title or (w.branch if w.is_main else w.name) or w.name,
            "folder": w.name,
            "branch": w.branch or "",
            "main": w.is_main,
            "pinned": st.pinned,
            "created": st.created,
            "agent": agent.key,
            "agent_label": agent.label,
            "has_access": agent.has_access,
            "grove_prompts": agent.grove_prompts,
            "access": runner.access_level(st, settings),
            "model": st.model if agent.model_argv(st.model) else "",
            "effort": st.effort if agent.effort_argv(st.effort) else "",
            "session": st.session,
            "alive": alive,
            "running": alive and running is not None,
            "paused": st.paused,
            "failed": failed,
            "interrupted": bool(running) and not alive,
            "pending": pending,
            "done": done,
            "total": total,
            "hold": st.hold,
            "waiting": st.hold and st.needs_at_end and not alive and not pending and not failed,
            "activity": activity,
            "changed": gs.changed,
            "ahead": gs.ahead,
            "behind": gs.behind,
            "upstream": gs.upstream,
            "tasks": [self._task(t) for t in st.tasks],
            "asks": [self._ask(a) for a in open_asks],
            "ports": preview.ports_in(w.path, self._ports, skip=0) if self._ports else [],
            "terms": terms,
            # what the tabs beside the conversation have (they show once they have something)
            "commits": self._commits.get(w.path, 0),
            "review": st.review or None,  # a review: what it's of (nothing's committed or pushed there)
            "pages": pages,
            "files": len(shown) - pages + self._images.get(w.path, 0),
        }

    @staticmethod
    def _task(t) -> dict:
        return {
            "id": t.id, "kind": t.kind, "text": t.text, "title": t.title, "group": t.group, "status": t.status,
            "on_fail": t.on_fail, "created": t.created, "started": t.started, "finished": t.finished,
            "exit_code": t.exit_code, "note": t.note, "parent": t.parent, "auto": t.is_auto,
            "images": [image_name(p) for p in t.images],
        }

    @staticmethod
    def _ask(a: dict) -> dict:
        out = {"id": a.get("id"), "kind": a.get("kind"), "tool": a.get("tool", ""), "input": a.get("input") or {}}
        if a.get("kind") != "question":
            what, detail = approvals.describe(a.get("tool", ""), a.get("input") or {})
            _, rule = approvals.rule_for(a.get("tool", ""), a.get("input") or {})
            out.update(what=what, detail=detail, rule=rule)
        else:
            qs = (a.get("input") or {}).get("questions") or []
            out["questions"] = [q for q in qs if isinstance(q, dict)]
        return out

    # -------------------------------------------------- watching for changes

    def watch(self) -> None:
        """Notice what changes on its own (queues moving on, files changing, dev servers starting)
        and tell the pages."""
        sig: object = None
        n = 0
        while not self.closing:
            try:
                self.load_repos()
                parts: list = []
                for c in list(self.ctxs.values()):
                    wts = c.worktrees()
                    parts.append(tuple(str(w.path) for w in wts))
                    for f in (c.chats.file, recommend.pending_dir(c.repo)):
                        parts.append(_mtime(f))
                    for w in wts:
                        parts.append(_mtime(c.store.dir(w.path) / "state.json"))
                        parts.append(_mtime(preview.feed_path(c.repo.state_root, w.path)))
                    if n % 4 == 0 and self.clients:  # git status costs a little: every few seconds
                        for w in wts:
                            if w.path.exists():
                                self._status[w.path] = git.status(w.path)
                                if not w.is_main:
                                    self._commits[w.path] = commits_since(w.path, c.store.load(w.path).base)
                    if n % 8 == 0 and self.clients:
                        for w in wts:
                            if w.path.exists():
                                self._images[w.path] = len(preview.recent_images(w.path))
                parts.append(tuple(sorted((p, s.changed, s.ahead, s.behind) for p, s in self._status.items())))
                parts.append(tuple(sorted(self._commits.items())))
                parts.append(tuple(sorted(self._images.items())))
                if n % 2 == 0 and self.clients:
                    own = self.own_ports()
                    self._ports = {p: v for p, v in preview.listening().items() if p not in own}
                parts.append(tuple(sorted(self._ports)))
                parts.append(_mtime(config.config_dir() / "config.toml"))
                parts.append(_mtime(config.global_tasks_path()))
                new = tuple(parts)
            except Exception:
                new = sig
            if sig is not None and new != sig:
                self.bump()
            sig = new
            n += 1
            time.sleep(1.0)

    BASE_EVERY = 180  # seconds between looks at the features' base branches

    def watch_bases(self) -> None:
        """Every few minutes: has a feature's base branch moved on (another feature merged)? Then its
        "When its base branch moves on" tasks (Bring in the base branch) go into its queue."""
        time.sleep(20)
        while not self.closing:
            for c in list(self.ctxs.values()):
                try:
                    names = actions.bring_in_base(c.repo, self.settings())
                except Exception:
                    continue
                if names:
                    self.notice(f"{c.repo.name}: the base branch moved on. Bringing it into {', '.join(names)}.")
                    self.bump()
            for _ in range(self.BASE_EVERY):
                if self.closing:
                    return
                time.sleep(1)

    def check_updates(self) -> None:
        """Now and then: is there a newer grove?"""
        while not self.closing:
            if self.settings().check_updates:
                try:
                    changes = update.check() or []
                except Exception:
                    changes = []
                if [c.title for c in changes] != [c.title for c in self.updates]:
                    self.updates = changes
                    self.bump()
            time.sleep(3600)

    # -------------------------------------------------- a task's output, changes, files

    def log(self, rid: str, wkey: str, task_id: str, offset: int) -> dict:
        c = self.ctx(rid)
        w = c.wt(wkey)
        st = c.store.load(w.path)
        t = st.task(task_id)
        if t is None:
            raise Problem("That task isn't in the queue any more.")
        finished = t.status != RUNNING or not c.store.runner_alive(w.path)
        return log_chunk(c.store.log_path(w.path, t.id), offset, finished)

    def diff_ranges(self, c: Ctx, w: git.Worktree) -> list[dict]:
        """The changes there are to see: this branch's (a feature), since before your tasks, and each
        task's own (from where it started to where the next one did, or to now)."""
        st = c.store.load(w.path)
        ranges: list[dict] = []
        if not w.is_main:
            base = st.base or git.current_branch(c.repo.root)
            split = git.git("merge-base", base, "HEAD", cwd=w.path, check=False).strip() if base else ""
            if split:
                ranges.append({"key": "branch", "label": f"This branch, since {base}", "start": split, "end": "",
                               "title": f"Changes since {base}"})
        mine = sorted((t for t in st.tasks if t.group == "user" and t.before and t.started), key=lambda t: t.started or 0)
        if len(mine) > 1:
            ranges.append({"key": "all", "label": f"Your {len(mine)} tasks here", "start": mine[0].before, "end": "",
                           "title": f"Changes since before “{mine[0].title}”"})
        for i in reversed(range(len(mine))):
            t = mine[i]
            end = mine[i + 1].before if i + 1 < len(mine) else ""
            ranges.append({"key": f"task:{t.id}", "label": t.title, "kind": t.kind, "start": t.before, "end": end,
                           "title": f"“{t.title}”: what it changed" + ("" if end else " (and since)")})
        if not ranges:
            ranges.append({"key": "head", "label": "Not committed yet", "start": "HEAD", "end": "",
                           "title": "Changes not committed yet"})
        return ranges

    def changes(self, rid: str, wkey: str, pick: str) -> dict:
        c = self.ctx(rid)
        w = c.wt(wkey)
        ranges = self.diff_ranges(c, w)
        picked = next((r for r in ranges if r["key"] == pick), None)
        files = []
        if picked is None:  # until you pick: this branch, or (when that shows nothing: the main checkout,
            for r in ranges:  # or once it's pushed and merged) since before your tasks here
                files = git.changed_files(w.path, r["start"], r["end"])
                picked = r
                if files:
                    break
        else:
            files = git.changed_files(w.path, picked["start"], picked["end"])
        return {
            "ranges": [{k: r[k] for k in ("key", "label", "title") if k in r} | {"kind": r.get("kind", "")} for r in ranges],
            "picked": picked["key"],
            "files": [f.__dict__ for f in files],
        }

    def diff(self, rid: str, wkey: str, pick: str, path: str) -> dict:
        c = self.ctx(rid)
        w = c.wt(wkey)
        r = next((r for r in self.diff_ranges(c, w) if r["key"] == pick), None)
        if r is None:
            raise Problem("Those changes aren't there any more.")
        files = git.changed_files(w.path, r["start"], r["end"])
        if path:
            f = next((f for f in files if f.path == path), None)
            if f is None:
                raise Problem(f"{path} has no changes there.")
            return {"diff": git.file_diff(w.path, r["start"], r["end"], f)}
        parts, left = [], 4000
        for f in files:
            if left <= 0:
                parts.append("… and more files: pick one on the left")
                break
            text = git.file_diff(w.path, r["start"], r["end"], f, max_lines=left)
            parts.append(text)
            left -= text.count("\n") + 1
        return {"diff": "\n".join(parts)}

    def files(self, rid: str, wkey: str) -> dict:
        """What agents showed you here (newest first), and the pictures changed lately."""
        c = self.ctx(rid)
        w = c.wt(wkey)
        shown, same = [], set()
        for item in preview.load_shown(c.repo.state_root, w.path):
            what = (item.get("kind"), item.get("path") or item.get("copy"), item.get("port"), item.get("page"), item.get("url"))
            if what in same:
                continue  # shown again: the newest is enough
            same.add(what)
            if item.get("kind") == "file":
                name = item.get("path") or item.get("copy", "")
                item["name"] = Path(name).name
                item["type"] = preview.kind_of(name)
                item["src"] = (f"{preview.PREFIX}/file/{c.id}/{wkey}/{quote(item['path'])}" if item.get("path")
                               else f"{preview.PREFIX}/copy/{c.id}/{quote(item.get('copy', ''))}")
            shown.append(item)
        try:
            shown_paths = {i.get("path") for i in shown}
            images = [i for i in preview.recent_images(w.path) if i["path"] not in shown_paths]
        except Exception:
            images = []
        for img in images:
            img["src"] = f"{preview.PREFIX}/file/{c.id}/{wkey}/{quote(img['path'])}"
            img["name"] = Path(img["path"]).name
            img["type"] = "image"
        return {"shown": shown, "images": images}

    def file_for(self, rid: str, wkey: str, rel: str) -> Path | None:
        """A feature's file the preview may hand out: not .git's, and nothing secret-looking unless an
        agent showed that very file."""
        try:
            c = self.ctx(rid)
            w = c.wt(wkey)
        except Problem:
            return None
        root = w.path.resolve()
        p = (root / rel).resolve()
        if root not in p.parents or not p.is_file():
            return None
        relp = p.relative_to(root).as_posix()
        if relp == ".git" or relp.startswith(".git/"):
            return None
        if preview.SECRET.search(relp):
            if relp not in {i.get("path") for i in preview.load_shown(c.repo.state_root, w.path)}:
                return None
        return p

    def copy_for(self, rid: str, rel: str) -> Path | None:
        try:
            c = self.ctx(rid)
        except Problem:
            return None
        root = (c.repo.state_root / "shown" / "files").resolve()
        p = (root / rel).resolve()
        return p if root in p.parents and p.is_file() else None

    # -------------------------------------------------- dialogs' facts

    def branches(self, rid: str) -> dict:
        c = self.ctx(rid)
        return {"branches": git.local_branches(c.repo), "current": git.current_branch(c.repo.root),
                "prefix": self.settings().branch_prefix, "remote": c.remote}

    def deploy_info(self, rid: str, wkey: str) -> dict:
        c = self.ctx(rid)
        w = c.wt(wkey) if wkey else None
        folder = w.path if w else c.repo.root
        if alf.cli() is None:
            return {"state": "install", "folder": str(folder)}
        signed_in, acct = alf.whoami()
        if signed_in is False:
            return {"state": "login", "folder": str(folder)}
        acct = acct or alf.Account()
        account = {"email": acct.email, "org": acct.org_label()}  # what alf uses when alf.toml names none
        cfgs = alf.configs(folder)
        if not cfgs:
            return {"state": "launch", "folder": str(folder), "label": folder.name, "account": account}
        missing = alf.missing_projects(cfgs)
        branch = git.current_branch(folder) or "preview"

        def where(cf: alf.Config) -> str:
            try:
                return cf.path.relative_to(folder).as_posix()
            except ValueError:
                return str(cf.path)

        return {
            "state": "deploy",
            "folder": str(folder),
            "main": w is None or w.is_main,
            "account": account,
            "configs": [{"project": cf.project or "?", "where": where(cf), "missing": cf.path in missing,
                         "org": acct.org_label(cf.organization), "org_from_toml": bool(cf.organization),
                         "dashboard": alf.dashboard_url(cf)} for cf in cfgs],
            "modes": [{"key": k, "title": t, "help": h} for k, (t, h) in alf.MODES.items()],
            "preview_name": git.slugify(branch.split("/")[-1])[:30] or "preview",
        }

    def tools_info(self, rid: str) -> dict:
        c = self.ctxs.get(rid) or next(iter(self.ctxs.values()), None)
        settings = self.settings()
        tools.refresh_path()
        needed = tools.needed(settings, c.repo) if c else []
        out = []
        for t in tools.TOOLS:
            found = tools.find(t.key)
            argv = tools.install_argv(t.key)
            out.append({
                "key": t.key, "label": t.label, "why": t.why, "docs": t.docs, "installed": bool(found),
                "signed_in": tools.signed_in(t.key) if found else None, "needed": t.key in needed,
                "install": tools.install_text(argv) if argv else "", "can_login": bool(tools.login_argv(t.key)),
            })
        return {"tools": out}

    def update_info(self) -> dict:
        changes = update.check(force=True)
        if changes is not None:
            self.updates = changes
        source, _ = update.installed()
        return {
            "installed": update.describe(),
            "changes": [{"title": ch.title, "date": ch.date} for ch in (changes or [])],
            "known": changes is not None,
            "from_source": not source,
            "can_install": bool(source) and update.install_argv() is not None,
            "command": update.install_command(),
        }

    def computer_info(self, rid: str) -> dict:
        c = self.ctxs.get(rid)
        if alf.cli() is None:
            return {"state": "install"}
        if alf.signed_in() is False:
            return {"state": "login"}
        found = computer.computers() or []
        return {"state": "ready", "computers": [{"name": x.get("name", ""), "state": x.get("state", ""),
                                                 "size": x.get("size", "")} for x in found],
                "sizes": computer.SIZES, "url": computer.clone_url(c.repo.root) if c else "", "docs": computer.DOCS}

    def settings_info(self, rid: str) -> dict:
        c = self.ctxs.get(rid)
        cfg = config.config_dir() / "config.toml"
        try:
            text = cfg.read_text(encoding="utf-8")
        except OSError:
            text = ""
        tasks = config.load_task_lists(c.repo.state_root) if c else config.read_tasks(config.global_tasks_path(), "global")
        return {
            "config": text,
            "config_path": str(cfg),
            "error": self.config_error,
            "tasks": [{"name": t.name, "when": t.when, "kind": t.kind, "run": t.run, "enabled": t.enabled,
                       "on_fail": t.on_fail, "max_fixes": t.max_fixes, "scope": t.scope} for t in tasks],
            "when": [{"key": k, "label": config.WHEN_LABELS[k]} for k in config.WHEN_CHOICES],
            "on_fail": [{"key": k, "label": config.ON_FAIL_LABELS[k]} for k in config.ON_FAIL_CHOICES],
        }

    def suggestions_info(self, rid: str) -> dict:
        c = self.ctx(rid)
        pending = recommend.load_pending(c.repo, self.settings())
        if not pending.suggestions:
            recommend.done(pending.paths)  # applied by hand since, or no longer apply
            self.bump()
        self.asking[c.id] = Asking("pending", suggestions=pending.suggestions, paths=pending.paths)
        self.asking[c.id].lines = list(pending.agents)
        return self._asking_json(self.asking[c.id])

    @staticmethod
    def _asking_json(a: Asking) -> dict:
        return {
            "source": a.source, "running": a.running, "lines": a.lines[-8:], "error": a.error, "skipped": a.skipped,
            "suggestions": [{"title": s.title(), "detail": s.detail(), "why": s.why} for s in a.suggestions],
        }

    # ================================================== actions

    def act(self, name: str, body: dict) -> dict:
        fn = getattr(self, "do_" + name.replace("/", "_").replace("-", "_"), None)
        if fn is None:
            raise Problem(f"grove has no action called {name}.")
        out = fn(body) or {}
        self.bump()
        return out

    def _c_w(self, body: dict) -> tuple[Ctx, git.Worktree]:
        c = self.ctx(str(body.get("repo", "")))
        return c, c.wt(str(body.get("wt", "")))

    # -------------------------------------------------- repositories

    def do_repo_add(self, body: dict) -> dict:
        path = Path(str(body.get("path", "")).strip()).expanduser()
        if not str(path) or not path.exists():
            raise Problem(f"There's no folder at {path}.")
        try:
            repo = register(path)
        except git.GitError:
            if not body.get("init"):
                return {"confirm_init": str(path)}
            git.git("init", "-q", cwd=path)
            repo = register(path)
        self.load_repos()
        return {"repo": key_for(repo.root)}

    def do_repo_clone(self, body: dict) -> dict:
        url = computer.https_url(str(body.get("url", "")))
        if not url:
            raise Problem("Give the repository's address: https://github.com/you/app, or you/app.")
        parent = Path(str(body.get("parent") or Path.home())).expanduser()
        dest = parent / computer.repo_name(url)
        n = 2
        while dest.exists():
            dest = parent / f"{computer.repo_name(url)}-{n}"
            n += 1
        gh = tools.find("gh")
        github = re.match(r"https://github\.com/([^/]+/[^/]+?)(\.git)?$", url)
        argv = ([gh, "repo", "clone", github[1], str(dest)] if gh and github and tools.signed_in("gh")
                else ["git", "clone", url, str(dest)])

        def cloned(term, code: int) -> None:
            if code == 0 and (dest / ".git").exists():
                repo = register(dest)
                self.load_repos()
                self.notice(f"Cloned {repo.name}.", action={"label": "Open it", "select": key_for(repo.root)})

        t = self.terms.open(f"clone:{url}", argv, parent, f"Cloning {computer.repo_name(url)}", "clone", then=cloned)
        return {"term": t.id}

    def do_repo_remove(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        unregister(c.repo.root)
        self.load_repos()
        return {}

    # -------------------------------------------------- features

    def do_feature_new(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        settings = self.settings()
        if body.get("kind") == "review":
            agent = str(body.get("agent") or "") or settings.agent(None).key
            try:
                path = review.start(c.repo, settings, c.remote, str(body.get("what", "")), agent, str(body.get("focus", "")))
            except review.ReviewError as e:
                raise Problem(str(e)) from e
            c.worktrees(fresh=True)
            return {"wt": key_for(path)}
        title = str(body.get("name", "")).strip()
        if not title:
            raise Problem("Give the feature a name.")
        slug = re.sub(r"-+", "-", git.slugify(title.lower()))
        base = str(body.get("base") or "") or git.current_branch(c.repo.root) or "HEAD"
        agent = str(body.get("agent") or "") or settings.agent(None).key
        first = [str(t) for t in body.get("tasks") or [] if str(t).strip()]
        try:
            path = actions.create_worktree(c.repo, settings, slug, base, agent, first, title=title)
        except actions.ActionError as e:
            raise Problem(str(e)) from e
        c.worktrees(fresh=True)
        branch = git.current_branch(path)
        if c.remote and body.get("push", True):
            threading.Thread(target=self._publish, args=(c, path, branch, title), daemon=True).start()
        return {"wt": key_for(path), "branch": branch}

    def _publish(self, c: Ctx, path: Path, branch: str, title: str) -> None:
        """The feature's branch on the remote too, tracked, so a push from it just works."""
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        try:
            r = subprocess.run(["git", "push", "-u", c.remote, branch], cwd=path, capture_output=True, text=True,
                               timeout=90, env=env, **compat.popen_group_kwargs() if os.name == "nt" else {})
            ok, why = r.returncode == 0, (r.stderr or r.stdout).strip().splitlines()
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, why = False, [str(e)]
        if ok:
            self.notice(f"{title}: the branch {branch} is on {c.remote} too.")
        else:
            reason = next((line for line in reversed(why) if line.strip()), "")
            self.notice(f"{title}: couldn't push {branch} to {c.remote}. {reason}", "warn",
                        action={"label": "Try again", "call": "feature/publish",
                                "args": {"repo": c.id, "wt": key_for(path)}})

    def do_feature_publish(self, body: dict) -> dict:
        c, w = self._c_w(body)
        if c.store.load(w.path).review:
            raise Problem("A review is never pushed.")
        if not c.remote:
            raise Problem("This repository has no remote to push to.")
        st = c.store.load(w.path)
        threading.Thread(target=self._publish, args=(c, w.path, w.branch, st.title or w.name), daemon=True).start()
        return {}

    def do_feature_remove(self, body: dict) -> dict:
        c, w = self._c_w(body)
        st = c.store.load(w.path)
        try:
            actions.remove_worktree(c.repo, w, force=bool(body.get("force")), delete_branch=bool(body.get("delete_branch")))
        except actions.ActionError as e:
            raise Problem(str(e)) from e
        for k in ("agent", "shell"):
            if t := self.terms.by_key(f"{k}:{w.path}"):
                self.terms.close(t.id)
        if body.get("delete_remote") and c.remote and w.branch:
            def drop() -> None:
                r = subprocess.run(["git", "push", c.remote, "--delete", w.branch], cwd=c.repo.root,
                                   capture_output=True, text=True, timeout=90, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
                if r.returncode:
                    self.notice(f"Couldn't delete {w.branch} on {c.remote}: {(r.stderr or r.stdout).strip()[-200:]}", "warn")
            threading.Thread(target=drop, daemon=True).start()
        c.worktrees(fresh=True)
        self.notice(f"Removed {st.title or w.name}.")
        return {}

    def do_review_update(self, body: dict) -> dict:
        """A review's newest commits (a pull request that got more since)."""
        c, w = self._c_w(body)
        try:
            return {"new": review.update(c.repo, c.remote, w.path)}
        except review.ReviewError as e:
            raise Problem(str(e)) from e

    def review_choices(self, rid: str) -> dict:
        c = self.ctx(rid)
        return review.choices(c.repo, c.remote)

    def do_feature_info(self, body: dict) -> dict:
        """Before removing: what would be lost."""
        c, w = self._c_w(body)
        s = git.status(w.path)
        return {"changed": s.changed, "ahead": s.ahead, "upstream": s.upstream, "running": c.store.runner_alive(w.path),
                "remote": c.remote, "branch": w.branch, "only_here": git.only_here(c.repo, w.branch)}

    def do_feature_rename(self, body: dict) -> dict:
        c, w = self._c_w(body)
        with c.store.edit(w.path) as st:
            st.title = str(body.get("name", "")).strip()[:80]
        return {}

    def do_feature_pin(self, body: dict) -> dict:
        c, w = self._c_w(body)
        return {"pinned": actions.toggle_pin(c.store, w.path)}

    def do_feature_agent(self, body: dict) -> dict:
        c, w = self._c_w(body)
        key = str(body.get("agent", ""))
        if key not in self.settings().agents:
            raise Problem("grove doesn't know that agent.")
        actions.set_agent(c.store, w.path, key)
        return {}

    def do_feature_access(self, body: dict) -> dict:
        c, w = self._c_w(body)
        level = str(body.get("access", ""))
        if level not in ACCESS:
            raise Problem("No such access level.")
        if c.store.load(w.path).review:
            raise Problem("A review's agent only reads.")
        with c.store.edit(w.path) as st:
            st.access = level
        return {}

    def do_grove_restart(self, body: dict) -> dict:
        """grove was updated from outside the page: start the installed one in this one's place."""
        self.notice("grove restarts now with the installed version, and this page reloads.")
        threading.Timer(1.5, self.restart).start()
        return {}

    def models_info(self, agent_key: str, refresh: bool = False) -> dict:
        """The models an agent offers, and their efforts (asked of its CLI when it has a catalog)."""
        agent = self.settings().agents.get(agent_key)
        if agent is None:
            raise Problem("grove doesn't know that agent.")
        return self.catalogs.as_json(agent, refresh)

    def do_feature_model(self, body: dict) -> dict:
        """The model the next prompts run on. An effort the new model doesn't have goes back to its own."""
        c, w = self._c_w(body)
        model = str(body.get("model", ""))
        st = c.store.load(w.path)
        agent = self.settings().agents.get(st.agent) or self.settings().agent(None)
        offered, why = self.catalogs.get(agent)
        if model and (not agent.model_argv(model) or not any(m.id == model for m in offered)):
            raise Problem(f"{agent.label} doesn't offer that model here" + (f": {why}" if why else "."))
        with c.store.edit(w.path) as st:
            st.model = model
            if st.effort and st.effort not in models.efforts_for(agent, offered, model):
                st.effort = ""
                return {"effort_reset": True}
        return {}

    def do_feature_effort(self, body: dict) -> dict:
        c, w = self._c_w(body)
        effort = str(body.get("effort", ""))
        st = c.store.load(w.path)
        agent = self.settings().agents.get(st.agent) or self.settings().agent(None)
        if effort and effort not in models.efforts_for(agent, self.catalogs.get(agent)[0], st.model):
            raise Problem(f"{st.model or agent.label + '’s default model'} has no effort “{effort}”.")
        with c.store.edit(w.path) as st:
            st.effort = effort
        return {}

    def do_feature_fresh(self, body: dict) -> dict:
        c, w = self._c_w(body)
        actions.new_conversation(c.store, w.path)
        return {}

    def do_feature_editor(self, body: dict) -> dict:
        c, w = self._c_w(body)
        ed = self.settings().editor or next((x for x in ("cursor", "code", "zed") if shutil.which(x)), "")
        ed = ed or os.environ.get("VISUAL") or os.environ.get("EDITOR") or ""
        if not ed:
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(w.path)])
                return {}
            raise Problem("Set editor in Settings first.")
        argv = compat.resolve_exe(shlex.split(ed) + [str(w.path)])
        if Path(argv[0]).stem.lower() in GUI_EDITORS:
            try:
                subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except FileNotFoundError as e:
                raise Problem(f"Editor not found: {argv[0]}") from e
            return {}
        t = self.terms.open(f"editor:{w.path}", argv, w.path, f"{Path(argv[0]).stem} · {w.name}", "run", c.id, key_for(w.path))
        return {"term": t.id}

    # -------------------------------------------------- the queue

    def do_queue_run(self, body: dict) -> dict:
        c, w = self._c_w(body)
        runner.start(c.repo, w.path)
        return {}

    def do_queue_pause(self, body: dict) -> dict:
        c, w = self._c_w(body)
        runner.pause(c.repo, w.path)
        return {}

    def do_queue_stop(self, body: dict) -> dict:
        c, w = self._c_w(body)
        threading.Thread(target=runner.stop, args=(c.repo, w.path), daemon=True).start()
        return {}

    def do_queue_done(self, body: dict) -> dict:
        c, w = self._c_w(body)
        actions.done_adding(c.repo, w.path)
        return {}

    def do_queue_clear(self, body: dict) -> dict:
        c, w = self._c_w(body)
        return {"cleared": actions.clear_finished(c.store, w.path)}

    def do_task_add(self, body: dict) -> dict:
        c, w = self._c_w(body)
        kind, text = actions.task_from_text(str(body.get("text", "")))  # !npm test: a shell command
        if body.get("kind") == "shell":
            kind = "shell"
        images = _images(body.get("images")) if kind == "prompt" else []
        if not text and images:
            text = "Look at the attached image" + ("s." if len(images) > 1 else ".")
        if not text:
            raise Problem("Nothing to add.")
        try:
            t = actions.add_task(c.repo, self.settings(), w.path, kind, text, images=images)
        except ValueError as e:
            raise Problem(f"That image can't go along: {e}.") from e
        return {"id": t.id}

    def attachment(self, rid: str, wkey: str, task_id: str, n: int) -> tuple[str, bytes]:
        """One of a prompt's attached images, for the page to show."""
        c = self.ctx(rid)
        w = c.wt(wkey)
        t = c.store.load(w.path).task(task_id)
        if t is None or not 0 <= n < len(t.images):
            raise Problem("That image isn't here any more.")
        path = Path(t.images[n])
        if path.parent != c.store.attachments(w.path) or not path.is_file():
            raise Problem("That image isn't here any more.")
        return path.name, path.read_bytes()

    def do_task_op(self, body: dict) -> dict:
        c, w = self._c_w(body)
        tid, op = str(body.get("id", "")), str(body.get("op", ""))
        st = c.store.load(w.path)
        t = st.task(tid)
        if t is None:
            raise Problem("That task isn't in the queue any more.")
        if op == "up":
            actions.move_task(c.store, w.path, tid, -1)
        elif op == "down":
            actions.move_task(c.store, w.path, tid, 1)
        elif op == "retry":
            actions.retry(c.repo, w.path, tid)
        elif op == "skip":
            actions.skip(c.store, w.path, tid)
        elif op == "remove":
            if not actions.remove_task(c.store, w.path, tid):
                raise Problem("A running task can't be removed: stop it first.")
        elif op == "edit":
            kind = "shell" if body.get("kind") == "shell" else "prompt"
            text = str(body.get("text", "")).strip()
            if not text:
                raise Problem("A task needs some text.")
            actions.edit_task(c.store, w.path, tid, kind, text)
        else:
            raise Problem(f"No such thing to do to a task: {op}")
        return {}

    def do_ask_answer(self, body: dict) -> dict:
        c, w = self._c_w(body)
        reply = body.get("reply")
        if not isinstance(reply, dict):
            raise Problem("No answer given.")
        approvals.answer(c.store, w.path, str(body.get("id", "")), reply)
        return {}

    # -------------------------------------------------- chats

    def do_chat_new(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        settings = self.settings()
        agent = str(body.get("agent") or "") or settings.agent(None).key
        chat = c.chats.add(str(body.get("name", "")).strip(), agent)
        return self.do_term_open({"kind": "chat", "repo": c.id, "chat": chat.id}) | {"chat": chat.id}

    def do_chat_update(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        chat = c.chats.get(str(body.get("chat", "")))
        if chat is None:
            raise Problem("That chat isn't there any more.")
        agent = str(body.get("agent") or chat.agent)
        if agent != chat.agent and (t := self.terms.by_key(f"chat:{c.id}:{chat.id}")):
            self.terms.close(t.id)
        c.chats.update(chat.id, str(body.get("name", chat.name)).strip() or chat.name, agent)
        return {}

    def do_chat_remove(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        cid = str(body.get("chat", ""))
        if t := self.terms.by_key(f"chat:{c.id}:{cid}"):
            self.terms.close(t.id)
        c.chats.remove(cid)
        return {}

    def do_chat_fresh(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        cid = str(body.get("chat", ""))
        if t := self.terms.by_key(f"chat:{c.id}:{cid}"):
            self.terms.close(t.id)
        c.chats.new_conversation(cid)
        return self.do_term_open({"kind": "chat", "repo": c.id, "chat": cid})

    # -------------------------------------------------- terminals

    def do_term_open(self, body: dict) -> dict:
        kind = str(body.get("kind", ""))
        settings = self.settings()
        if kind == "chat":
            c = self.ctx(str(body.get("repo", "")))
            chat = c.chats.get(str(body.get("chat", "")))
            if chat is None:
                raise Problem("That chat isn't there any more.")
            key = f"chat:{c.id}:{chat.id}"
            if (t := self.terms.by_key(key)) and t.alive:
                return {"term": t.id}
            agent = settings.agent(chat.agent)
            if not config.agent_installed(agent):
                raise Problem(f"{agent.label} isn't installed (or isn't on grove's PATH): Tools installs it.")
            extra = approvals.chat_args(c.repo.root, c.repo.root) if agent.grove_prompts else []
            argv = chats.command(agent, chat, extra)
            c.chats.opened(chat.id)
            label = agent.label if chat.name == agent.label else f"{chat.name}"

            def unsaved(term, code: int) -> None:  # claude --resume of a chat it never saved: start it fresh, once
                if code and chats.NOT_SAVED in term.text(4000) and not body.get("again"):
                    c.chats.new_conversation(chat.id)
                    fresh = c.chats.get(chat.id)
                    if fresh is not None:
                        term.start(chats.command(agent, fresh, extra), c.repo.root)

            t = self.terms.open(key, argv, c.repo.root, label, "chat", c.id, then=unsaved, again=bool(body.get("again")))
            return {"term": t.id}
        if kind in ("agent", "shell"):
            c, w = self._c_w(body)
            key = f"{kind}:{w.path}"
            if (t := self.terms.by_key(key)) and t.alive:
                return {"term": t.id}
            name = c.store.load(w.path).title or w.name
            if kind == "shell":
                t = self.terms.open(key, compat.user_shell(), w.path, f"Shell · {name}", "shell", c.id, key_for(w.path))
                return {"term": t.id}
            st = c.store.load(w.path)
            agent = settings.agents.get(st.agent) or settings.agent(None)
            if not config.agent_installed(agent):
                raise Problem(f"{agent.label} isn't installed (or isn't on grove's PATH): Tools installs it.")
            if c.store.runner_alive(w.path):
                if body.get("queue") == "stop":
                    runner.stop(c.repo, w.path)
                elif body.get("queue") != "anyway":
                    return {"confirm_queue": True, "agent": agent.label}
            cmd = agent.resume if st.session else agent.interactive
            argv = shlex.split(cmd) + agent.model_argv(st.model) + agent.effort_argv(st.effort)
            argv += approvals.chat_args(c.repo.root, w.path) if agent.grove_prompts else []
            t = self.terms.open(key, argv, w.path, f"{agent.label} · {name}", "agent", c.id, key_for(w.path))
            return {"term": t.id}
        if kind == "tool":
            key, what = str(body.get("tool", "")), str(body.get("action", "install"))
            if key not in tools.BY_KEY:
                raise Problem("grove doesn't know that tool.")
            tool = tools.BY_KEY[key]
            argv = tools.install_argv(key) if what == "install" else tools.login_argv(key)
            if not argv:
                raise Problem(f"No way to {what} {tool.label} here that grove knows: {tool.docs}")
            then_login = what == "install" and key != "alf"  # alf's installer signs in itself

            def installed(term, code: int) -> None:
                tools.refresh_path()
                if then_login and not code and tools.find(key) and tools.signed_in(key) is not True:
                    login = tools.login_argv(key)
                    if login:
                        term.label = f"Sign in · {tool.label}"
                        term.start(login, Path.home())
                self.bump()

            label = f"Install {tool.label}" if what == "install" else f"Sign in · {tool.label}"
            t = self.terms.open(f"tool:{key}", argv, Path.home(), label, "tool", then=installed)
            return {"term": t.id}
        if kind in ("deploy", "launch"):
            c = self.ctx(str(body.get("repo", "")))
            w = c.wt(str(body.get("wt"))) if body.get("wt") else None
            folder = w.path if w else c.repo.root
            if kind == "launch":
                argv, label = alf.launch_argv(), f"alf launch · {folder.name}"
                cfg_folder = Path(str(body.get("config_folder") or folder))
            else:
                cfgs = alf.configs(folder)
                i = int(body.get("config") or 0)
                if not cfgs or not 0 <= i < len(cfgs):
                    raise Problem("There's no alf.toml there.")
                cf = cfgs[i]
                cfg_folder = cf.folder
                mode = str(body.get("mode") or "live")
                if mode not in alf.MODES:
                    raise Problem("No such way to deploy.")
                name = str(body.get("preview") or "preview").strip()
                argv = alf.deploy_argv(mode, str(body.get("message") or ""), name)
                what = {"live": "", "plan": " (plan)", "candidate": " (candidate)", "preview": f" (preview {name})"}[mode]
                where = f"{cf.organization}/" if cf.organization else ""
                label = f"alf deploy · {where}{cf.project or cf.folder.name}{what}"

            def deployed(term, code: int) -> None:
                if code and alf.MISSING in term.text(20000):
                    cfg = next((x for x in alf.configs(cfg_folder) if x.folder == cfg_folder), None)
                    name = cfg.project if cfg and cfg.project else "This project"
                    org = cfg.organization if cfg and cfg.organization else "Your organization"
                    self.notice(f"{org} has no project {name} on Alf: it was deleted, or alf.toml names another organization.",
                                "warn", action={"label": "Create it again", "call": "term/open",
                                                "args": {"kind": "launch", "repo": c.id, "wt": body.get("wt") or "",
                                                         "config_folder": str(cfg_folder)}})

            t = self.terms.open(f"alf:{cfg_folder}", argv, cfg_folder, label, "deploy", c.id, str(body.get("wt") or ""),
                                then=deployed, again=True)
            return {"term": t.id}
        if kind in ("alf-install", "alf-login"):
            argv = alf.install_argv() if kind == "alf-install" else alf.login_argv()
            t = self.terms.open("alf-setup", argv, Path.home(), "Installing alf" if kind == "alf-install" else "Sign in to Alf",
                                "tool", then=lambda term, code: self.bump())
            return {"term": t.id}
        if kind == "update":
            argv = update.install_argv()
            if argv is None:
                raise Problem(f"uv isn't on grove's PATH. Update with: {update.install_command()}")
            if update.AFTER_EXIT:  # Windows: grove.exe can't be replaced while it runs
                update.update_after_exit(argv)
                self.notice("grove updates once it has stopped: it stops now. Start it again after.", "warn")
                threading.Timer(1.5, lambda: os._exit(0)).start()
                return {}

            def updated(term, code: int) -> None:
                if code == 0:
                    self.notice("grove is updated: it restarts now, and this page reloads.")
                    threading.Timer(1.5, self.restart).start()

            t = self.terms.open("update", argv, Path.home(), "Updating grove", "update", then=updated)
            return {"term": t.id}
        if kind == "computer":
            c = self.ctx(str(body.get("repo", "")))
            name = str(body.get("name", "")).strip().lower()
            if not computer.valid_name(name):
                raise Problem("A computer's name: lowercase letters, digits and dashes, up to 40.")
            size = str(body.get("size") or "m")
            if size not in computer.SIZES:
                raise Problem("No such size.")
            argv = [sys.executable, "-m", "grove", "_computer", name, "--size", size, "--repo", str(c.repo.root)]
            if body.get("create"):
                argv.append("--create")
            t = self.terms.open(f"computer:{name}", argv, c.repo.root, f"grove on {name}", "computer", c.id)
            return {"term": t.id}
        raise Problem(f"grove can't open a terminal for {kind}.")

    def do_term_close(self, body: dict) -> dict:
        self.terms.close(str(body.get("term", "")))
        return {}

    def do_term_stop(self, body: dict) -> dict:
        t = self.terms.get(str(body.get("term", "")))
        if t is not None:
            t.terminate()
        return {}

    def do_term_restart(self, body: dict) -> dict:
        t = self.terms.get(str(body.get("term", "")))
        if t is None:
            raise Problem("That terminal isn't there any more.")
        if t.key.startswith("chat:"):
            _, rid, cid = t.key.split(":", 2)
            return self.do_term_open({"kind": "chat", "repo": rid, "chat": cid, "again": True})
        t2 = self.terms.open(t.key, t.argv, t.cwd, t.label, t.kind, t.repo, t.wt, again=True)
        return {"term": t2.id}

    # -------------------------------------------------- settings

    def do_settings_set(self, body: dict) -> dict:
        name, value = str(body.get("name", "")), body.get("value")
        kind = SETTABLE.get(name)
        if kind is None:
            raise Problem(f"{name} isn't a setting grove changes from here: it's in config.toml.")
        if not isinstance(value, kind):
            raise Problem(f"{name} takes {'on or off' if kind is bool else 'text'}.")
        if name == "default_agent" and value not in self.settings().agents:
            raise Problem("grove doesn't know that agent.")
        if name == "default_access" and value not in ACCESS:
            raise Problem("No such access level.")
        config.set_setting(name, value)
        return {}

    def do_settings_config(self, body: dict) -> dict:
        """config.toml, as you edited it: kept only if grove can read it."""
        import tomllib

        text = str(body.get("text", ""))
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            raise Problem(f"That isn't valid TOML: {e}") from e
        f = config.config_dir() / "config.toml"
        old = f.read_text(encoding="utf-8") if f.exists() else ""
        f.write_text(text, encoding="utf-8")
        try:
            load_settings()
        except config.ConfigError as e:
            f.write_text(old, encoding="utf-8")
            raise Problem(f"grove can't use that: {e}") from e
        return {}

    def do_settings_tasks(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        items = body.get("tasks")
        if not isinstance(items, list):
            raise Problem("No tasks given.")
        tasks = []
        for d in items:
            if not isinstance(d, dict) or not str(d.get("name", "")).strip() or not str(d.get("run", "")).strip():
                raise Problem("Each default task needs a name and a command or prompt.")
            scope = "repo" if d.get("scope") == "repo" else "global"
            t = DefaultTask.from_toml(d, scope)
            tasks.append(t)
        config.save_default_tasks(c.repo.state_root, tasks)
        return {}

    def do_settings_run_default(self, body: dict) -> dict:
        c, w = self._c_w(body)
        d = body.get("task") or {}
        t = DefaultTask.from_toml(d, "global")
        actions.queue_default(c.repo, self.settings(), w.path, t)
        return {}

    # -------------------------------------------------- ✨ suggestions

    def do_recommend_start(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        a = self.asking.get(c.id)
        if a is not None and a.running:
            return {}
        a = Asking("recommend", running=True)
        self.asking[c.id] = a

        def line(text: str) -> None:
            a.lines.append(text[:300])
            a.lines = a.lines[-40:]
            self.bump()

        def go() -> None:
            run = recommend.Asking(c.repo, self.settings(), on_line=line)
            a.run = run
            try:
                a.suggestions, a.skipped, a.error = run.run()
            except Exception as e:
                a.error = str(e)
            a.running = False
            self.bump()

        threading.Thread(target=go, daemon=True).start()
        return {}

    def do_recommend_cancel(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        a = self.asking.pop(c.id, None)
        if a is not None and a.run is not None and a.running:
            a.run.cancel()  # type: ignore[attr-defined]
        return {}

    def do_recommend_apply(self, body: dict) -> dict:
        c = self.ctx(str(body.get("repo", "")))
        a = self.asking.get(c.id)
        if a is None:
            raise Problem("Those suggestions aren't there any more.")
        picks = [int(i) for i in body.get("picks") or [] if str(i).isdigit()]
        chosen = [a.suggestions[i] for i in picks if 0 <= i < len(a.suggestions)]
        if chosen:
            recommend.apply(c.repo, chosen)
        if a.source == "pending":
            recommend.done(a.paths)
        self.asking.pop(c.id, None)
        if chosen:
            self.notice(f"Applied {len(chosen)} suggestion{'s' if len(chosen) != 1 else ''}.")
        return {}

    def do_notice_dismiss(self, body: dict) -> dict:
        nid = str(body.get("id", ""))
        self.notices = [n for n in self.notices if n.id != nid]
        return {}


def commits_since(path: Path, base: str) -> int:
    """How many commits the branch has that its base hasn't."""
    if not base:
        return 0
    out = git.git("rev-list", "--count", f"{base}..HEAD", cwd=path, check=False).strip()
    return int(out) if out.isdigit() else 0


def _mtime(p: Path) -> int:
    try:
        st = p.stat()
        return st.st_mtime_ns
    except OSError:
        return 0


__all__ = ["Grove", "Problem", "register", "read_registry"]


def _images(raw: object) -> list[tuple[str, bytes]]:
    """The page's images ({name, data: a data: URL}) as (name, bytes)."""
    if not raw:
        return []
    if not isinstance(raw, list):
        raise Problem("Images come as a list.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise Problem("An image without its data.")
        name = Path(str(item.get("name") or "image.png")).name
        data = str(item.get("data") or "")
        head, _, b64 = data.partition(",")
        if not head.startswith("data:image/") or ";base64" not in head:
            raise Problem(f"{name} isn't an image.")
        if not Path(name).suffix:  # a pasted screenshot: named after its type
            name += "." + head[11:].split(";")[0].replace("jpeg", "jpg").replace("svg+xml", "svg")
        try:
            out.append((name, base64.b64decode(b64, validate=True)))
        except (binascii.Error, ValueError) as e:
            raise Problem(f"{name} didn't arrive whole.") from e
    return out
