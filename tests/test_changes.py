"""The Changes tab: since before your tasks (also once they're committed and pushed), each task's own
changes, the file tree and the full-screen view. And the queue's icons."""

import subprocess
import time

from grove import actions, config, git, runner
from grove.store import DONE, Store, new_task
from grove.tui.app import GroveApp
from grove.tui.diffview import DiffScreen, DiffView, render_diff
from grove.tui.widgets import task_text

COMMIT = """
[[task]]
name = "Commit"
when = "after_each"
kind = "shell"
run = 'git add -A && { git diff --cached --quiet || git commit -qm "$GROVE_TASK"; }'
"""


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


async def wait_for(pilot, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        try:
            if cond():
                return True
        except Exception:
            pass
    return False


def test_changes_file_by_file_and_snapshots_that_change_nothing(env):
    root = env.root
    (root / "a.txt").write_text("1\n2\n")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('hi')\n")
    sh(root, "git", "add", ".")
    sh(root, "git", "commit", "-qm", "two files")
    clean = git.snapshot(root)
    assert clean == sh(root, "git", "rev-parse", "HEAD").strip()

    (root / "README.md").write_text("hi\nmore\n")
    dirty = git.snapshot(root)
    assert dirty != clean and git.has_commit(root, dirty)
    assert sh(root, "git", "stash", "list") == "" and (root / "README.md").read_text() == "hi\nmore\n"
    assert "README.md" in sh(root, "git", "status", "--porcelain")  # left as it was

    (root / "new.txt").write_text("x\ny\n")
    (root / "a.txt").unlink()
    sh(root, "git", "mv", "src/app.py", "src/main.py")
    found = {c.path: (c.status, c.added, c.removed, c.old_path) for c in git.changed_files(root, clean)}
    assert found == {
        "README.md": ("M", 1, 0, ""),
        "a.txt": ("D", 0, 2, ""),
        "new.txt": ("?", 2, 0, ""),
        "src/main.py": ("R", 0, 0, "src/app.py"),
    }
    # from the snapshot, README's change was there already
    assert "README.md" not in {c.path for c in git.changed_files(root, dirty)}
    # commit to commit: no untracked files
    assert [c.path for c in git.changed_files(root, clean, dirty)] == ["README.md"]
    untracked = next(c for c in git.changed_files(root, clean) if c.status == "?")
    assert "+x" in git.file_diff(root, clean, "", untracked)


def test_a_diff_drawn_with_line_numbers():
    text = (
        "diff --git a/app.py b/app.py\nindex 1..2 100644\n--- a/app.py\n+++ b/app.py\n"
        "@@ -3,3 +3,3 @@ def main():\n     keep()\n-    old()\n+    new()\n"
    )
    lines = [line.plain for line in render_diff(text)]
    assert lines[0] == "━━ app.py"
    assert "def main():" in lines[1]
    assert lines[2].split()[:3] == ["3", "3", "keep()"]
    assert lines[3].split()[:3] == ["4", "−", "old()"] and lines[4].split()[:3] == ["4", "+", "new()"]


def test_prompts_and_commands_look_different():
    assert task_text(new_task("prompt", "build it"), 0, False).columns[1]._cells[0].plain.startswith("✦ ")
    assert task_text(new_task("shell", "npm test"), 0, False).columns[1]._cells[0].plain.startswith("$ ")


def run_two(env, path):
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    actions.add_task(repo, settings, path, "prompt", "first job", start=False)
    actions.add_task(repo, settings, path, "prompt", "second job", start=False)
    runner.run(repo.root, path)
    return repo, Store(repo.state_root)


async def test_the_main_checkout_shows_what_your_tasks_changed_once_committed(env):
    env.tasks(COMMIT)
    before = sh(env.root, "git", "rev-parse", "HEAD").strip()
    repo, store = run_two(env, env.root)
    mine = [t for t in store.load(env.root).tasks if t.group == "user"]
    assert [t.status for t in mine] == [DONE, DONE] and mine[0].before == before
    assert mine[1].before == sh(env.root, "git", "rev-parse", "HEAD~1").strip()  # after the first commit
    assert sh(env.root, "git", "status", "--porcelain") == ""  # all committed: the old tab showed nothing

    app = GroveApp(repo)
    async with app.run_test(size=(170, 45)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(env.root)
        app.query_one("#right").active = "tab-diff"
        assert await wait_for(pilot, lambda: app._diff_changes is not None)
        assert [label for label, _ in app._diff_options] == ["Your 2 tasks here", "✦ second job", "✦ first job"]
        assert app.query_one("#diff-since").value == "all"
        changes = app._diff_changes
        assert [(f.path, f.added) for f in changes.files] == [("agent_calls.txt", 2)]

        app.query_one("#diff-since").value = f"task:{mine[0].id}"  # just the first one's
        assert await wait_for(pilot, lambda: app._diff_changes is not changes and app._diff_key_shown.startswith("task:"))
        assert [(f.path, f.added) for f in app._diff_changes.files] == [("agent_calls.txt", 1)]
        assert "fresh: first job" in app._diff_changes.everything


async def test_a_worktree_merged_and_pushed_falls_back_to_your_tasks(env):
    env.tasks(COMMIT)
    repo = git.find_repo(env.root)
    path = actions.create_worktree(repo, config.load_settings(), "feat", base="main", agent="fake")
    run_two(env, path)
    sh(env.root, "git", "merge", "-q", "--ff-only", "feat")  # it's in main now: the branch shows nothing

    app = GroveApp(repo)
    async with app.run_test(size=(170, 45)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(path)
        app.query_one("#right").active = "tab-diff"
        assert await wait_for(pilot, lambda: app._diff_changes is not None)
        assert app._diff_options[0] == ("This branch, since main", "branch")
        assert app.query_one("#diff-since").value == "all"
        assert [f.path for f in app._diff_changes.files] == ["agent_calls.txt"]


async def test_the_file_tree_and_full_screen(env):
    root = env.root
    (root / "README.md").write_text("hi\nthere\n")
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("# Guide\n")
    app = GroveApp(git.find_repo(root))
    async with app.run_test(size=(170, 45)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(root)
        app.query_one("#right").active = "tab-diff"
        assert await wait_for(pilot, lambda: app._diff_changes is not None and len(app._diff_changes.files) == 2)
        view = app.query_one("#diff", DiffView)
        labels = [str(n.label) for n in view.query_one("Tree").root.children]
        assert labels[0].startswith("docs/") and "README.md" in labels[1]

        await pilot.click("#btn-diff-large")
        assert await wait_for(pilot, lambda: isinstance(app.screen, DiffScreen))
        big = app.screen.query_one(DiffView)
        assert await wait_for(pilot, lambda: big.changes is not None)
        await pilot.press("n")
        assert await wait_for(pilot, lambda: big.picked == "README.md")

        def shown():
            return "\n".join(s.text for s in big.query_one("RichLog").lines)

        assert await wait_for(pilot, lambda: "there" in shown() and "Guide" not in shown())
        await pilot.press("escape")
        assert await wait_for(pilot, lambda: not isinstance(app.screen, DiffScreen))


async def test_output_written_with_windows_line_ends_shows(env):
    """Windows writes the log's lines with \\r\\n: they used to show empty."""
    repo = git.find_repo(env.root)
    store = Store(repo.state_root)
    task = new_task("shell", "echo hi")
    task.status, task.started, task.finished = DONE, time.time(), time.time()
    with store.edit(env.root) as st:
        st.tasks.append(task)
    store.log_path(env.root, task.id).write_bytes(b"$ echo hi\r\n\r\nhello from windows\r\n")
    app = GroveApp(repo)
    async with app.run_test(size=(170, 45)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(env.root)
        assert await wait_for(pilot, lambda: any("hello from windows" in s.text for s in app.query_one("#log").lines))
