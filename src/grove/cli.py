"""grove: features (git worktrees, on branches of their own) + queues of coding-agent tasks, in your browser.

Usage:
  grove [PATH] [--port N] [--no-open]
                                    start grove (or find it running) and add the repository at PATH
                                    (default: here, when it's one); prints the link to open
  grove url [--wait]                print grove's link (--wait: until it's up, and shared on Alf)
  grove stop                        stop the grove running on this computer
  grove add [-w WORKTREE] [--shell] TEXT
                                    queue a task (default: the worktree you're in)
  grove done [-w WORKTREE]          that's all the tasks: run the end tasks once the queue is empty
  grove ls                          list worktrees and their queues
  grove ci-wait                     wait for GitHub Actions on HEAD (used as a task)
  grove bring-in-base [BRANCH]      merge the base branch (or BRANCH) into this one; conflicts are for
                                    the agent to resolve (used as a task, when the base moves on)
  grove config                      show where the config files are
  grove update [--check]            install the newest grove (--check: only look)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _repo(path: str = "."):
    from . import git

    try:
        return git.find_repo(path)
    except git.GitError as e:
        sys.exit(f"grove: {e}")


def _worktree(repo, name: str | None):
    from . import git

    wts = git.list_worktrees(repo)
    if name:
        wt = next((w for w in wts if w.name == name or str(w.path) == str(Path(name).resolve())), None)
        if not wt:
            sys.exit(f"grove: no worktree named {name}")
        return wt
    here = Path.cwd().resolve()
    wt = next((w for w in wts if here == w.path or w.path in here.parents), None)
    if not wt:
        sys.exit("grove: not inside a worktree; pass -w NAME")
    return wt


def cmd_add(argv: list[str]) -> int:
    from . import actions, runner
    from .config import load_settings
    from .store import Store, new_task

    ap = argparse.ArgumentParser(prog="grove add")
    ap.add_argument("-w", "--worktree", help="worktree name or path (default: current)")
    ap.add_argument("--shell", action="store_true", help="a shell command instead of an agent prompt")
    ap.add_argument("--no-start", action="store_true", help="don't start the queue")
    ap.add_argument("text", nargs="+")
    a = ap.parse_args(argv)
    repo = _repo()
    wt = _worktree(repo, a.worktree)
    store = Store(repo.state_root)
    task = new_task("shell" if a.shell else "prompt", " ".join(a.text))
    hold = actions.holds_end_tasks(repo, load_settings())
    with store.edit(wt.path) as st:
        st.tasks.append(task)
        st.hold = (st.hold or hold) and not st.review  # a review has no end tasks to hold
        paused = st.paused
    print(f"queued in {wt.name}: {task.title}")
    if not a.no_start and load_settings().autostart and not paused:
        runner.spawn(repo, wt.path)
    return 0


def cmd_ls() -> int:
    from . import git
    from .store import Store

    repo = _repo()
    store = Store(repo.state_root)
    for w in git.list_worktrees(repo):
        st = store.load(w.path)
        done, total = st.counts()
        state = "running" if store.runner_alive(w.path) else ("paused" if st.paused else "idle")
        pin = "📌 " if st.pinned else ""
        print(f"{pin}{w.name:<28} {w.branch or '(detached)':<30} {state:<8} {done}/{total}")
        for t in st.tasks:
            if t.status in ("pending", "running", "failed"):
                print(f"    {t.status:<8} {t.title}")
    return 0


def cmd_config() -> int:
    from .config import config_dir, ensure_user_files

    ensure_user_files()
    repo = None
    try:
        from . import git

        repo = git.find_repo(".")
    except Exception:
        pass
    print(f"settings + agents: {config_dir() / 'config.toml'}")
    print(f"global default tasks: {config_dir() / 'tasks.toml'}")
    if repo:
        print(f"this repo's default tasks: {repo.state_root / 'tasks.toml'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    if cmd == "_runner":
        from . import runner

        return runner.run(Path(argv[1]), Path(argv[2]))
    if cmd == "ci-wait":
        from . import ci

        return ci.main(argv[1:])
    if cmd == "bring-in-base":
        from . import basemerge

        return basemerge.main(argv[1:])
    if cmd == "_computer":
        from . import computer

        return computer.main(argv[1:])
    if cmd == "_computer-start":
        from . import computer

        return computer.start(argv[1:])
    if cmd == "_approve":
        from . import approvals

        return approvals.serve(argv[1], argv[2], argv[3] if len(argv) > 3 else "")
    if cmd == "add":
        return cmd_add(argv[1:])
    if cmd == "done":
        from . import actions

        ap = argparse.ArgumentParser(prog="grove done")
        ap.add_argument("-w", "--worktree", help="worktree name or path (default: current)")
        repo = _repo()
        wt = _worktree(repo, ap.parse_args(argv[1:]).worktree)
        actions.done_adding(repo, wt.path)
        print(f"{wt.name}: the end tasks run once the queue is empty")
        return 0
    if cmd == "ls":
        return cmd_ls()
    if cmd == "config":
        return cmd_config()
    if cmd == "update":
        from . import update

        return update.main(argv[1:])
    if cmd == "url":
        return cmd_url(argv[1:])
    if cmd == "stop":
        return cmd_stop()
    return cmd_start(argv)


def cmd_start(argv: list[str]) -> int:
    """grove [PATH]: the repository added, and the server started (or the running one's link)."""
    from . import git
    from .config import ensure_user_files, offer_new_tasks
    from .web import api, server

    ap = argparse.ArgumentParser(prog="grove", description="grove, in your browser")
    ap.add_argument("path", nargs="?", default="")
    ap.add_argument("--port", type=int, default=0, help="the app's port (default 7300; previews use the next)")
    ap.add_argument("--host", default="127.0.0.1", help=argparse.SUPPRESS)
    ap.add_argument("--no-open", action="store_true", help="don't open a browser")
    a = ap.parse_args(argv)
    ensure_user_files()
    offer_new_tasks()  # built-in tasks newer than your tasks.toml, once
    try:
        repo = git.find_repo(a.path or ".")
        api.register(repo.root)
        added = repo.name
    except git.GitError as e:
        if a.path:
            sys.exit(f"grove: {e}")
        added = ""
    up = server.running()
    if up:
        url = up.get("url", "")
        print(f"grove is running{f' (with {added})' if added else ''}: {url}")
        from . import compat

        if not a.no_open and not up.get("shared") and compat.can_open_browser():
            compat.open_url(url)
        return 0
    return server.run(a.port, a.host, open_browser=not a.no_open)


def cmd_url(argv: list[str]) -> int:
    import time

    from .web import preview, server

    wait = "--wait" in argv
    deadline = time.time() + (90 if wait else 0)
    while True:
        up = server.running()
        if up and (up.get("shared") or not preview.on_alf() or not wait):
            print(up.get("url", ""))
            return 0
        if time.time() >= deadline:
            break
        time.sleep(1)
    if up:
        print(up.get("url", ""))
        return 0
    print("grove isn't running on this computer: start it with grove", file=sys.stderr)
    return 1


def cmd_stop() -> int:
    import os
    import signal

    from .web import server

    up = server.running()
    if not up:
        print("grove isn't running on this computer.")
        return 0
    try:
        os.kill(int(up["pid"]), signal.SIGINT if os.name != "nt" else signal.SIGTERM)
    except OSError as e:
        print(f"grove: couldn't stop it: {e}")
        return 1
    print("grove stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
