"""Thin wrappers around the git CLI."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class GitError(Exception):
    pass


def git(*args: str, cwd: Path | str, check: bool = True, timeout: float = 60) -> str:
    p = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and p.returncode != 0:
        raise GitError((p.stderr or p.stdout).strip() or f"git {' '.join(args)} failed")
    return p.stdout


@dataclass
class Repo:
    root: Path  # main worktree
    common_dir: Path  # the shared .git directory

    @property
    def name(self) -> str:
        return self.root.name

    @property
    def state_root(self) -> Path:
        return self.common_dir / "grove"


def find_repo(path: Path | str) -> Repo:
    path = Path(path).resolve()
    try:
        common = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=path).strip()
    except (GitError, FileNotFoundError, NotADirectoryError) as e:
        raise GitError(f"{path} is not inside a git repository") from e
    common_dir = Path(common).resolve()
    wts = list_worktrees_at(path)
    root = next((w.path for w in wts if not w.bare), None)
    if root is None:
        raise GitError("bare repositories without a checkout are not supported")
    return Repo(root=root, common_dir=common_dir)


@dataclass
class Worktree:
    path: Path
    head: str = ""
    branch: str = ""  # short name, "" when detached
    bare: bool = False
    detached: bool = False
    locked: bool = False
    prunable: bool = False
    is_main: bool = False

    @property
    def name(self) -> str:
        return self.path.name


def list_worktrees_at(path: Path) -> list[Worktree]:
    out = git("worktree", "list", "--porcelain", cwd=path)
    wts: list[Worktree] = []
    cur: Worktree | None = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            cur = Worktree(path=Path(line[9:]).resolve())
            wts.append(cur)
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur.head = line[5:]
        elif line.startswith("branch "):
            cur.branch = line[7:].removeprefix("refs/heads/")
        elif line == "bare":
            cur.bare = True
        elif line == "detached":
            cur.detached = True
        elif line.startswith("locked"):
            cur.locked = True
        elif line.startswith("prunable"):
            cur.prunable = True
    for w in wts:
        if not w.bare:
            w.is_main = True
            break
    return [w for w in wts if not w.bare]


def list_worktrees(repo: Repo) -> list[Worktree]:
    return list_worktrees_at(repo.root)


def local_branches(repo: Repo) -> list[str]:
    out = git("for-each-ref", "--format=%(refname:short)", "--sort=-committerdate", "refs/heads", cwd=repo.root)
    return [b for b in out.splitlines() if b]


def current_branch(path: Path) -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD", cwd=path, check=False).strip()


def branch_exists(repo: Repo, branch: str) -> bool:
    p = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=repo.root
    )
    return p.returncode == 0


_BAD_REF = re.compile(r"[\s~^:?*\[\\]|\.\.|@\{|//|^/|/$|\.lock$|^\.|\.$")


def valid_branch_name(name: str) -> bool:
    return bool(name) and not _BAD_REF.search(name)


def slugify(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip("-.")
    return s[:60] or "worktree"


def add_worktree(repo: Repo, path: Path, branch: str, base: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if branch_exists(repo, branch):
        git("worktree", "add", str(path), branch, cwd=repo.root)
    else:
        git("worktree", "add", "-b", branch, str(path), base, cwd=repo.root)


def remove_worktree(repo: Repo, wt: Worktree, force: bool, delete_branch: bool) -> None:
    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    git(*args, str(wt.path), cwd=repo.root)
    if delete_branch and wt.branch:
        git("branch", "-D" if force else "-d", wt.branch, cwd=repo.root)


@dataclass
class Status:
    changed: int = 0
    ahead: int = 0
    behind: int = 0
    upstream: str = ""


def status(path: Path) -> Status:
    out = git("status", "--porcelain=v1", "--branch", cwd=path, check=False, timeout=15)
    st = Status()
    for line in out.splitlines():
        if line.startswith("## "):
            m = re.search(r"\.\.\.(\S+)", line)
            if m:
                st.upstream = m.group(1)
            if m := re.search(r"ahead (\d+)", line):
                st.ahead = int(m.group(1))
            if m := re.search(r"behind (\d+)", line):
                st.behind = int(m.group(1))
        elif line.strip():
            st.changed += 1
    return st


def diff_against(path: Path, base: str, max_lines: int = 4000) -> str:
    """Everything this worktree changed since it split from `base`, committed or not."""
    mb = git("merge-base", base, "HEAD", cwd=path, check=False).strip()
    ref = mb or "HEAD"
    stat = git("diff", "--stat", ref, cwd=path, check=False)
    body = git("diff", ref, cwd=path, check=False)
    untracked = git("ls-files", "--others", "--exclude-standard", cwd=path, check=False).split()
    parts = []
    if stat.strip():
        parts.append(stat.rstrip())
    if untracked:
        parts.append("Untracked:\n" + "\n".join(f"  {u}" for u in untracked[:200]))
    if body.strip():
        lines = body.splitlines()
        if len(lines) > max_lines:
            lines = lines[:max_lines] + [f"… {len(lines) - max_lines} more lines"]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)
