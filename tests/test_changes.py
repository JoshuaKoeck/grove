"""The Changes tab: since before your tasks (also once they're committed and pushed), each task's own
changes, the file tree and the full-screen view. And the queue's icons."""

import subprocess

from grove import actions, config, git, runner
from grove.store import Store

COMMIT = """
[[task]]
name = "Commit"
when = "after_each"
kind = "shell"
run = 'git add -A && { git diff --cached --quiet || git commit -qm "$GROVE_TASK"; }'
"""


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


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


def run_two(env, path):
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    actions.add_task(repo, settings, path, "prompt", "first job", start=False)
    actions.add_task(repo, settings, path, "prompt", "second job", start=False)
    runner.run(repo.root, path)
    return repo, Store(repo.state_root)


