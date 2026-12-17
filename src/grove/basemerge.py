"""`grove bring-in-base`: merge the feature's base branch into it (used as a task).

When another feature is merged into main, the others are behind it, and their pull requests may
conflict with it. This brings main (the base branch, $GROVE_BASE) into the feature you're in:
the remote's when there is one, else the local branch. A clean merge is pushed (when the branch has
an upstream). A conflict exits 1 with the files and what to do, for the agent to resolve (the
task's on_fail = "fix"); run again, it concludes a merge the agent left resolved but uncommitted,
or finds it done.

Exit 0: up to date, merged, or nothing to do here (no base known, uncommitted changes).
"""

from __future__ import annotations

import os
import subprocess
import sys


def _git(*args: str, quiet: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=quiet, text=True, encoding="utf-8", errors="replace")


def _ok(*args: str) -> bool:
    return _git(*args).returncode == 0


def _out(*args: str) -> str:
    return _git(*args).stdout.strip()


def conflicted() -> list[str]:
    return [f for f in _out("diff", "--name-only", "--diff-filter=U").splitlines() if f]


def main(argv: list[str]) -> int:
    base = (argv[0] if argv else "") or os.environ.get("GROVE_BASE", "")
    if not base:
        print("No base branch known for this feature: nothing to bring in.")
        return 0
    if _out("remote"):
        _git("fetch", "-q", "origin", base)
    ref = f"origin/{base}" if _ok("rev-parse", "-q", "--verify", f"refs/remotes/origin/{base}") else base
    if not _ok("rev-parse", "-q", "--verify", f"{ref}^{{commit}}"):
        print(f"There's no branch {base} here: nothing to bring in.")
        return 0

    if _ok("rev-parse", "-q", "--verify", "MERGE_HEAD"):
        left = conflicted()
        if left:
            print(f"A merge of {ref} is half done. These files still have conflicts:")
            print("".join(f"  {f}\n" for f in left), end="")
            print("Resolve them, git add them and commit the merge (git commit --no-edit).")
            return 1
        r = _git("commit", "-q", "--no-edit")
        if r.returncode:
            print(r.stdout + r.stderr)
            return 1
        print(f"Concluded the merge of {ref}.")
    elif _ok("merge-base", "--is-ancestor", ref, "HEAD"):
        print(f"{ref} is in already: up to date.")
        return 0
    elif _out("status", "--porcelain", "--untracked-files=no"):
        print(f"Uncommitted changes here: {ref} comes in once they're committed (the next time it moves on).")
        return 0
    else:
        print(f"Bringing {ref} into {_out('branch', '--show-current') or 'HEAD'}…", flush=True)
        r = _git("merge", "--no-edit", ref)
        print((r.stdout + r.stderr).strip())
        if r.returncode:
            files = conflicted()
            if not files:
                return 1  # the merge failed some other way: its output says how
            print(f"\nMerge conflicts with {ref} in:")
            print("".join(f"  {f}\n" for f in files), end="")
            print("Resolve each file: keep what both sides meant (this branch's change and the one from "
                  f"{base}), then git add them and commit the merge (git commit --no-edit).")
            return 1
    if _ok("rev-parse", "-q", "--verify", "@{upstream}"):
        r = _git("push", "-q")
        print("Pushed." if r.returncode == 0 else f"Couldn't push: {(r.stderr or r.stdout).strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
