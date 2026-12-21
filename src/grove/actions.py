"""Operations behind grove's buttons, kept free of UI code so they are easy to test."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from . import git, runner
from .config import DefaultTask, Settings, load_default_tasks
from .store import DONE, FAILED, FINISHED, PENDING, RUNNING, SKIPPED, Store, Task, new_task

# What a prompt can have attached: the pictures agents can look at (and SVG, which they read as text).
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
MAX_IMAGE = 15 * 1024 * 1024
MAX_IMAGES = 10


class ActionError(Exception):
    pass


def worktree_path_for(repo: git.Repo, settings: Settings, name: str) -> Path:
    rel = settings.worktree_dir.format(repo=repo.name, name=name)
    return (repo.root / rel).resolve()


def create_worktree(
    repo: git.Repo,
    settings: Settings,
    name: str,
    base: str,
    agent: str,
    first_tasks: list[str] | None = None,
    branch: str | None = None,
    title: str = "",
) -> Path:
    name = git.slugify(name)
    branch = branch or f"{settings.branch_prefix}{name}"
    if not git.valid_branch_name(branch):
        raise ActionError(f"“{branch}” isn't a valid branch name")
    path = worktree_path_for(repo, settings, name)
    if path.exists():
        raise ActionError(f"{path} already exists")
    try:
        git.add_worktree(repo, path, branch, base)
    except git.GitError as e:
        raise ActionError(str(e)) from e
    store = Store(repo.state_root)
    defaults = load_default_tasks(repo.state_root)
    with store.edit(path) as st:
        st.agent = agent
        st.base = base
        st.title = title
        st.created = time.time()
        st.tasks = [runner.from_default(d) for d in defaults if d.enabled and d.when == "on_create"]
        for text in first_tasks or []:
            if text.strip():
                st.tasks.append(new_task(*task_from_text(text)))
                st.hold = holds_end_tasks(repo, settings)
        has_work = bool(st.tasks)
    if has_work and settings.autostart:
        runner.spawn(repo, path)
    return path


def remove_worktree(repo: git.Repo, wt: git.Worktree, force: bool, delete_branch: bool) -> None:
    if wt.is_main:
        raise ActionError("The main checkout can't be removed")
    store = Store(repo.state_root)
    if store.runner_alive(wt.path):
        runner.stop(repo, wt.path)
    try:
        git.remove_worktree(repo, wt, force=force, delete_branch=delete_branch)
    except git.GitError as e:
        raise ActionError(str(e)) from e
    store.forget(wt.path)


def ensure_agent(store: Store, wt_path: Path, settings: Settings) -> str:
    with store.edit(wt_path) as st:
        if st.agent not in settings.agents:
            st.agent = settings.agent(None).key
        return st.agent


def holds_end_tasks(repo: git.Repo, settings: Settings) -> bool:
    """Do end tasks wait for "Done adding"? Only when that's on and there are end tasks."""
    if not settings.wait_for_done:
        return False
    try:
        return any(d.enabled and d.when == "at_end" for d in load_default_tasks(repo.state_root))
    except Exception:
        return False


def base_tip(repo: git.Repo, base: str) -> str:
    """The base branch's latest commit: the remote's (origin/<base>) when there is one, else the local branch's."""
    for ref in (f"refs/remotes/origin/{base}", f"refs/heads/{base}"):
        try:
            return git.git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", cwd=repo.root).strip()
        except git.GitError:
            continue
    return ""


def bring_in_base(repo: git.Repo, settings: Settings, fetch: bool = True) -> list[str]:
    """When a feature's base branch has moved on (another feature merged into main, say): its
    "When its base branch moves on" tasks go into its queue, once for each new commit there.
    Returns the features they went to."""
    defaults = [d for d in load_default_tasks(repo.state_root) if d.enabled and d.when == "base_moved"]
    if not defaults:
        return []
    if fetch:
        try:
            if git.git("remote", cwd=repo.root).split():
                git.git("fetch", "-q", "--prune", "origin", cwd=repo.root, timeout=90)
        except (git.GitError, subprocess.TimeoutExpired):
            pass  # offline: what's known here
    store = Store(repo.state_root)
    queued = []
    for wt in git.list_worktrees(repo):
        if wt.is_main or not wt.branch:
            continue
        st = store.load(wt.path)
        if not st.base or st.base in ("HEAD", wt.branch):
            continue
        tip = base_tip(repo, st.base)
        if not tip or tip == st.base_seen:
            continue
        behind = not is_ancestor(repo, tip, f"refs/heads/{wt.branch}")
        added = False
        with store.edit(wt.path) as s:
            s.base_seen = tip
            # one at a time: a later commit on the base comes in with the one that's queued (or stuck)
            waiting = any(t.group == "base_moved" and (t.status in (PENDING, RUNNING) or (t.status == FAILED and s.paused))
                          for t in s.tasks)
            if behind and not waiting:
                s.tasks.extend(runner.from_default(d) for d in defaults)
                added = True
            paused = s.paused
        if added:
            queued.append(st.title or wt.name)
            if settings.autostart and not paused:
                runner.spawn(repo, wt.path)
    return queued


def is_ancestor(repo: git.Repo, commit: str, ref: str) -> bool:
    """Is commit in ref's history already?"""
    return subprocess.run(["git", "merge-base", "--is-ancestor", commit, ref], cwd=repo.root, capture_output=True).returncode == 0


def done_adding(repo: git.Repo, wt_path: Path) -> None:
    """That's all the tasks for now: the end tasks run once the queue is empty."""
    store = Store(repo.state_root)
    with store.edit(wt_path) as st:
        st.hold = False
        work = st.needs_at_end or st.next_pending() is not None
    if work:
        runner.start(repo, wt_path)


def task_from_text(text: str) -> tuple[str, str]:
    """What you typed, as a task: a prompt for the agent, or with ! in front a shell command (as in
    Claude Code)."""
    text = text.strip()
    if text.startswith("!") and text[1:].strip():
        return "shell", text[1:].strip()
    return "prompt", text


def add_task(
    repo: git.Repo,
    settings: Settings,
    wt_path: Path,
    kind: str,
    text: str,
    start: bool | None = None,
    images: list[tuple[str, bytes]] | None = None,
) -> Task:
    """A task at the end of the queue. A prompt can have images along (name, bytes): a diagram, a screenshot."""
    store = Store(repo.state_root)
    ensure_agent(store, wt_path, settings)
    task = new_task(kind, text.strip())
    if kind == "prompt" and images:
        task.images = save_images(store, wt_path, task.id, images)
    hold = holds_end_tasks(repo, settings)
    with store.edit(wt_path) as st:
        st.tasks.append(task)
        st.hold = (st.hold or hold) and not st.review  # a review has no end tasks to hold
        paused = st.paused
    should_start = settings.autostart and not paused if start is None else start
    if should_start:
        runner.start(repo, wt_path)
    return task


def queue_default(repo: git.Repo, settings: Settings, wt_path: Path, d: DefaultTask) -> Task:
    store = Store(repo.state_root)
    task = new_task(d.kind, d.run, title=d.name, on_fail=d.on_fail, max_fixes=d.max_fixes)
    with store.edit(wt_path) as st:
        st.tasks.append(task)
        paused = st.paused
    if settings.autostart and not paused:
        runner.start(repo, wt_path)
    return task


def retry(repo: git.Repo, wt_path: Path, task_id: str) -> None:
    store = Store(repo.state_root)
    with store.edit(wt_path) as st:
        t = st.task(task_id)
        if not t or t.status == RUNNING:
            return
        t.status = PENDING
        t.note = ""
        t.exit_code = None
        t.started = t.finished = None
        st.fixes.pop(t.title, None)
    runner.start(repo, wt_path)


def skip(store: Store, wt_path: Path, task_id: str) -> None:
    with store.edit(wt_path) as st:
        t = st.task(task_id)
        if t and t.status in (PENDING, FAILED):
            t.status = SKIPPED
            t.note = "skipped"


def save_images(store: Store, wt_path: Path, task_id: str, images: list[tuple[str, bytes]]) -> list[str]:
    """Keep a prompt's images in the feature's state folder, named after the task (and what they were called)."""
    if len(images) > MAX_IMAGES:
        raise ValueError(f"at most {MAX_IMAGES} images for one prompt")
    folder = store.attachments(wt_path)
    paths = []
    for i, (name, data) in enumerate(images, 1):
        ext = Path(name).suffix.lower()
        if ext not in IMAGE_TYPES:
            raise ValueError(f"{name}: only images can be attached ({', '.join(sorted(IMAGE_TYPES))})")
        if len(data) > MAX_IMAGE:
            raise ValueError(f"{name} is bigger than {MAX_IMAGE // (1024 * 1024)} MB")
        stem = git.slugify(Path(name).stem)[:40] or "image"
        path = folder / f"{task_id}-{i}-{stem}{ext}"
        path.write_bytes(data)
        paths.append(str(path))
    return paths


def drop_images(tasks: list[Task]) -> None:
    for t in tasks:
        for p in t.images:
            Path(p).unlink(missing_ok=True)


def remove_task(store: Store, wt_path: Path, task_id: str) -> bool:
    with store.edit(wt_path) as st:
        t = st.task(task_id)
        if not t or t.status == RUNNING:
            return False
        st.tasks.remove(t)
    drop_images([t])
    return True


def move_task(store: Store, wt_path: Path, task_id: str, delta: int) -> None:
    """Move a pending task up or down among the pending tasks."""
    with store.edit(wt_path) as st:
        i = st.index(task_id)
        if i < 0 or st.tasks[i].status != PENDING:
            return
        j = i + delta
        while 0 <= j < len(st.tasks) and st.tasks[j].status != PENDING:
            j += delta
        if 0 <= j < len(st.tasks):
            st.tasks[i], st.tasks[j] = st.tasks[j], st.tasks[i]


def edit_task(store: Store, wt_path: Path, task_id: str, kind: str, text: str) -> None:
    from .store import title_of

    with store.edit(wt_path) as st:
        t = st.task(task_id)
        if t and t.status != RUNNING:
            t.kind = kind
            t.text = text.strip()
            if t.group == "user":
                t.title = title_of(t.text)


def clear_finished(store: Store, wt_path: Path) -> int:
    with store.edit(wt_path) as st:
        gone = [t for t in st.tasks if t.status in (DONE, SKIPPED)]
        st.tasks = [t for t in st.tasks if t.status not in (DONE, SKIPPED)]
    drop_images(gone)
    return len(gone)


def toggle_pin(store: Store, wt_path: Path) -> bool:
    with store.edit(wt_path) as st:
        st.pinned = 0.0 if st.pinned else time.time()
        return bool(st.pinned)


def set_agent(store: Store, wt_path: Path, key: str) -> None:
    with store.edit(wt_path) as st:
        if st.agent != key:
            st.agent = key
            st.session = False  # a different agent can't continue the old conversation
            st.model = st.effort = ""  # nor take the old one's model


def new_conversation(store: Store, wt_path: Path) -> None:
    with store.edit(wt_path) as st:
        st.session = False


__all__ = [
    "ActionError",
    "FINISHED",
    "add_task",
    "clear_finished",
    "create_worktree",
    "edit_task",
    "move_task",
    "new_conversation",
    "queue_default",
    "remove_task",
    "remove_worktree",
    "retry",
    "set_agent",
    "skip",
    "toggle_pin",
    "worktree_path_for",
]
