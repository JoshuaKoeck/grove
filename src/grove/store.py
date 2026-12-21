"""Per-worktree queue state, shared between the TUI and the background runner.

Layout (inside the repo's shared .git dir, so it is never committed):
    .git/grove/tasks.toml                     repo-scope default tasks
    .git/grove/worktrees/<key>/state.json     queue + flags
    .git/grove/worktrees/<key>/state.lock     flock for read-modify-write
    .git/grove/worktrees/<key>/runner.lock    held by the runner while alive
    .git/grove/worktrees/<key>/logs/<id>.log  task output
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Iterator

from . import compat
from .git import slugify

PENDING, RUNNING, DONE, FAILED, SKIPPED = "pending", "running", "done", "failed", "skipped"
FINISHED = (DONE, FAILED, SKIPPED)


@dataclass
class Task:
    id: str
    kind: str  # "prompt" | "shell"
    text: str
    title: str
    group: str = "user"  # user | fix | on_create | before_each | after_each | at_end
    status: str = PENDING
    on_fail: str = "stop"
    max_fixes: int = 3
    created: float = 0.0
    started: float | None = None
    finished: float | None = None
    exit_code: int | None = None
    pgid: int | None = None
    expanded: bool = False  # before/after-each tasks already inserted around it
    note: str = ""
    parent: str = ""  # for before/after-each and fix tasks: the task they belong to
    before: str = ""  # your task: the worktree when it started (git.snapshot), for the Changes tab
    images: list[str] = field(default_factory=list)  # a prompt's attached images (paths in the state folder)

    @property
    def is_auto(self) -> bool:
        return self.group not in ("user",)

    @property
    def duration(self) -> float | None:
        if self.started is None:
            return None
        return (self.finished or time.time()) - self.started


def image_name(path: str) -> str:
    """An attached image's name as you'd know it: its file is <task>-<n>-<name>."""
    return Path(path).name.split("-", 2)[-1]


def title_of(text: str, limit: int = 80) -> str:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "(empty)")
    return line if len(line) <= limit else line[: limit - 1] + "…"


def new_task(
    kind: str,
    text: str,
    group: str = "user",
    title: str | None = None,
    on_fail: str = "stop",
    max_fixes: int = 3,
    parent: str = "",
) -> Task:
    return Task(
        id=uuid.uuid4().hex[:10],
        kind=kind,
        text=text,
        title=title or title_of(text),
        group=group,
        on_fail=on_fail,
        max_fixes=max_fixes,
        created=time.time(),
        parent=parent,
    )


@dataclass
class WtState:
    path: str = ""
    title: str = ""  # the feature's name as you typed it (the folder and branch are made from it)
    agent: str = ""
    base: str = ""
    created: float = 0.0
    paused: bool = False
    pinned: float = 0.0  # time it was pinned; 0 = not pinned
    session: bool = False  # the agent has a conversation in this worktree to continue
    needs_at_end: bool = False
    stop_requested: bool = False
    fixes: dict[str, int] = field(default_factory=dict)
    last_event: str = ""
    access: str = ""  # "" = the default_access setting
    model: str = ""  # "" = the agent's own default
    effort: str = ""  # "" = the model's own
    hold: bool = False  # end tasks wait for "Done adding"
    fails_in_row: int = 0  # failures with nothing done in between: 3 pause the queue, even when it keeps going
    base_seen: str = ""  # the base branch's commit grove last checked this feature against
    asks: list[dict] = field(default_factory=list)  # the agent's open questions and permission prompts
    allow: list[dict] = field(default_factory=list)  # "always allow" answers, for this worktree
    review: dict = field(default_factory=dict)  # a review (review.py): what it's of. Empty: building something
    tasks: list[Task] = field(default_factory=list)

    def task(self, task_id: str) -> Task | None:
        return next((t for t in self.tasks if t.id == task_id), None)

    def index(self, task_id: str) -> int:
        return next((i for i, t in enumerate(self.tasks) if t.id == task_id), -1)

    def next_pending(self) -> Task | None:
        return next((t for t in self.tasks if t.status == PENDING), None)

    def running(self) -> Task | None:
        return next((t for t in self.tasks if t.status == RUNNING), None)

    def counts(self) -> tuple[int, int]:
        """(finished, total) ignoring skipped."""
        relevant = [t for t in self.tasks if t.status != SKIPPED]
        return sum(t.status == DONE for t in relevant), len(relevant)

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "WtState":
        task_keys = {f.name for f in fields(Task)}
        state_keys = {f.name for f in fields(cls)} - {"tasks"}
        st = cls(**{k: v for k, v in d.items() if k in state_keys})
        st.tasks = [Task(**{k: v for k, v in t.items() if k in task_keys}) for t in d.get("tasks", [])]
        return st


def key_for(path: Path | str) -> str:
    p = str(Path(path).resolve())
    return f"{slugify(Path(p).name)}-{hashlib.sha1(p.encode()).hexdigest()[:6]}"


class Store:
    def __init__(self, state_root: Path):
        self.root = state_root

    def dir(self, wt_path: Path | str) -> Path:
        d = self.root / "worktrees" / key_for(wt_path)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def log_path(self, wt_path: Path | str, task_id: str) -> Path:
        d = self.dir(wt_path) / "logs"
        d.mkdir(exist_ok=True)
        return d / f"{task_id}.log"

    def attachments(self, wt_path: Path | str) -> Path:
        """Where a feature's attached images are kept: grove's state folder, so no commit takes them along."""
        d = self.dir(wt_path) / "attachments"
        d.mkdir(exist_ok=True)
        return d

    def runner_log(self, wt_path: Path | str) -> Path:
        return self.dir(wt_path) / "runner.log"

    def load(self, wt_path: Path | str) -> WtState:
        f = self.dir(wt_path) / "state.json"
        for attempt in range(20):
            if not f.exists():
                return WtState(path=str(wt_path))
            try:
                text = f.read_text(encoding="utf-8")
                break
            except PermissionError:  # Windows: a writer is swapping the file in
                if attempt == 19:
                    raise
                time.sleep(0.05)
        try:
            return WtState.from_json(json.loads(text))
        except (json.JSONDecodeError, TypeError, ValueError):
            f.replace(f.with_suffix(f".corrupt-{int(time.time())}"))
            return WtState(path=str(wt_path))

    def _save(self, wt_path: Path | str, st: WtState) -> None:
        f = self.dir(wt_path) / "state.json"
        tmp = f.with_name(f"state.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(st.to_json(), indent=1), encoding="utf-8")
        compat.replace_file(tmp, f)

    @contextmanager
    def edit(self, wt_path: Path | str) -> Iterator[WtState]:
        lock = self.dir(wt_path) / "state.lock"
        with open(lock, "a+") as fh:
            compat.lock(fh)
            try:
                st = self.load(wt_path)
                st.path = str(wt_path)
                yield st
                self._save(wt_path, st)
            finally:
                compat.unlock(fh)

    @contextmanager
    def runner_lock(self, wt_path: Path | str) -> Iterator[bool]:
        """Held by the runner for its whole life. Yields False if another runner holds it."""
        fh = open(self.dir(wt_path) / "runner.lock", "a+")
        try:
            try:
                compat.lock(fh, blocking=False)
            except OSError:
                yield False
                return
            fh.seek(0)
            fh.truncate()
            fh.write(str(os.getpid()))
            fh.flush()
            try:
                yield True
            finally:
                compat.unlock(fh)
        finally:
            fh.close()

    def runner_alive(self, wt_path: Path | str) -> bool:
        lock = self.dir(wt_path) / "runner.lock"
        if not lock.exists():
            return False
        with open(lock, "a+") as fh:
            try:
                compat.lock(fh, blocking=False)
            except OSError:
                return True
            compat.unlock(fh)
            return False

    def runner_pid(self, wt_path: Path | str) -> int | None:
        try:
            return int((self.dir(wt_path) / "runner.lock").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def forget(self, wt_path: Path | str) -> None:
        shutil.rmtree(self.root / "worktrees" / key_for(wt_path), ignore_errors=True)
