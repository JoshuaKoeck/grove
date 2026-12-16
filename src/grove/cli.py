"""grove: git worktrees + queues of coding-agent tasks.

Usage:
  grove [PATH]                      open the app for the repo at PATH (default: here)
  grove add [-w WORKTREE] [--shell] TEXT
                                    queue a task (default: the worktree you're in)
  grove ls                          list worktrees and their queues
  grove ci-wait                     wait for GitHub Actions on HEAD (used as a task)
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


def cmd_add(argv: list[str]) -> int:
    from . import git, runner
    from .config import load_settings
    from .store import Store, new_task

    ap = argparse.ArgumentParser(prog="grove add")
    ap.add_argument("-w", "--worktree", help="worktree name or path (default: current)")
    ap.add_argument("--shell", action="store_true", help="a shell command instead of an agent prompt")
    ap.add_argument("--no-start", action="store_true", help="don't start the queue")
    ap.add_argument("text", nargs="+")
    a = ap.parse_args(argv)
    repo = _repo()
    wts = git.list_worktrees(repo)
    if a.worktree:
        wt = next((w for w in wts if w.name == a.worktree or str(w.path) == str(Path(a.worktree).resolve())), None)
        if not wt:
            sys.exit(f"grove: no worktree named {a.worktree}")
    else:
        here = Path.cwd().resolve()
        wt = next((w for w in wts if here == w.path or w.path in here.parents), None)
        if not wt:
            sys.exit("grove: not inside a worktree; pass -w NAME")
    store = Store(repo.state_root)
    task = new_task("shell" if a.shell else "prompt", " ".join(a.text))
    with store.edit(wt.path) as st:
        st.tasks.append(task)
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
    if cmd == "add":
        return cmd_add(argv[1:])
    if cmd == "ls":
        return cmd_ls()
    if cmd == "config":
        return cmd_config()
    if cmd == "update":
        from . import update

        return update.main(argv[1:])

    from .config import ConfigError, ensure_user_files, load_settings

    repo = _repo(cmd or ".")
    ensure_user_files()
    try:
        load_settings()
    except ConfigError as e:
        sys.exit(f"grove: config error: {e}")
    from .tui.app import GroveApp

    if GroveApp(repo).run() == "restart":
        from . import update

        update.restart()  # the updated grove takes this process's place
    return 0


if __name__ == "__main__":
    sys.exit(main())
