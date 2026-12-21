"""Reviews: a pull request or a branch in a folder of its own, for the agent to read and say what it
thinks. grove's other kind of feature, next to building one:

- its folder is at that commit (no branch of its own), so there's nothing to push;
- none of the default tasks run in it (no commit, push, pull request or CI);
- the agent only reads (its access_read line), and before each prompt grove writes what changed to a
  file the agent reads (a read-only agent can't run git itself).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from . import git
from .config import Settings
from .store import Store, new_task

PR_NUMBER = re.compile(r"^(?:#|pr\s*#?|pull/)?(\d+)$", re.I)
PR_URL = re.compile(r"/pull/(\d+)(?:[/?#]|$)")
MAX_DIFF = 2_000_000  # characters of the diff the agent is given; the rest it reads in the code


class ReviewError(Exception):
    pass


@dataclass
class Target:
    what: str  # what you call it: "#12", or the branch's name
    sha: str  # the commit reviewed
    base: str  # what it's compared with, e.g. origin/main
    title: str = ""  # a pull request's
    branch: str = ""  # the branch it's on
    pr: int = 0
    url: str = ""
    author: str = ""

    def to_state(self) -> dict:
        return {"what": self.what, "sha": self.sha, "title": self.title, "branch": self.branch, "pr": self.pr,
                "url": self.url, "author": self.author}


# ---------------------------------------------------------------- what there is to review


def choices(repo: git.Repo, remote: str) -> dict:
    """Open pull requests (with the GitHub CLI), then branches, newest first. "gh" says what the page
    can say about pull requests: "ok", "missing" (no GitHub CLI), "error" (it couldn't list them:
    signed out, say) or "" (not a GitHub repository)."""
    if remote:
        _fetch(repo.root, remote, "--prune")
    github = bool(remote) and "github.com" in git.git("remote", "get-url", remote, cwd=repo.root, check=False)
    prs, gh = [], ""
    if github:
        listed = _gh(repo.root, "pr", "list", "--state", "open", "--limit", "30",
                     "--json", "number,title,headRefName,baseRefName,author,url,isDraft")
        gh = "missing" if listed is _NO_GH else "error" if listed is None else "ok"
        for p in listed if isinstance(listed, list) else []:
            prs.append({"what": f"#{p['number']}", "number": p["number"], "title": p.get("title", ""),
                        "branch": p.get("headRefName", ""), "base": p.get("baseRefName", ""),
                        "author": (p.get("author") or {}).get("login", ""), "draft": bool(p.get("isDraft"))})
    default = default_branch(repo, remote)
    skip = {default, "HEAD"} | {p["branch"] for p in prs}
    branches, seen = [], set()
    fmt = "%(refname)%09%(committerdate:relative)%09%(authorname)"
    for ref in ([f"refs/remotes/{remote}"] if remote else []) + ["refs/heads"]:
        out = git.git("for-each-ref", "--sort=-committerdate", f"--format={fmt}", ref, cwd=repo.root, check=False)
        for line in out.splitlines():
            full, when, who = (line.split("\t") + ["", ""])[:3]
            name = full.removeprefix(ref + "/")
            if name in skip or name in seen or full.endswith("/HEAD"):
                continue
            seen.add(name)
            branches.append({"what": name, "when": when, "who": who, "local": ref == "refs/heads"})
    return {"prs": prs, "branches": branches[:40], "gh": gh, "base": default}


def resolve(repo: git.Repo, remote: str, what: str) -> Target:
    """A pull request ("#12", "12", its link) or a branch (yours or the remote's), fetched."""
    what = what.strip()
    if not what:
        raise ReviewError("Say what to review: a pull request (#12, or its link) or a branch.")
    m = PR_URL.search(what) or PR_NUMBER.match(what)
    return _pull_request(repo, remote, int(m[1])) if m else _branch(repo, remote, what)


def _pull_request(repo: git.Repo, remote: str, n: int) -> Target:
    if not remote:
        raise ReviewError("Pull requests come from a remote, and this repository has none.")
    ok, why = _fetch(repo.root, remote, f"pull/{n}/head")
    if not ok:
        raise ReviewError(f"Couldn't get pull request #{n} from {remote}: {why or 'is it there?'}")
    sha = git.git("rev-parse", "FETCH_HEAD", cwd=repo.root).strip()
    info = _gh(repo.root, "pr", "view", str(n), "--json", "title,headRefName,baseRefName,url,author")
    info = info if isinstance(info, dict) else {}
    base = _base_ref(repo, remote, info.get("baseRefName") or default_branch(repo, remote))
    return Target(f"#{n}", sha, base, title=info.get("title", ""), branch=info.get("headRefName", ""), pr=n,
                  url=info.get("url", ""), author=(info.get("author") or {}).get("login", ""))


def _branch(repo: git.Repo, remote: str, what: str) -> Target:
    name = what.removeprefix(f"{remote}/") if remote else what
    if not git.valid_branch_name(name):
        raise ReviewError(f"“{what}” isn't a pull request or a branch name.")
    if remote:
        _fetch(repo.root, remote, name)  # not there, or offline: what's known here
    sha = _verify(repo.root, f"refs/remotes/{remote}/{name}") if remote else ""
    sha = sha or _verify(repo.root, f"refs/heads/{name}")
    if not sha:
        raise ReviewError(f"There's no branch “{name}”" + (f" here or on {remote}." if remote else " here."))
    default = default_branch(repo, remote)
    if name == default:
        raise ReviewError(f"{name} is what branches are compared with: pick a branch or pull request that changes it.")
    return Target(name, sha, _base_ref(repo, remote, default), branch=name)


def default_branch(repo: git.Repo, remote: str) -> str:
    """The branch the others go into: the remote's HEAD (main, usually)."""
    if remote:
        out = git.git("symbolic-ref", "-q", "--short", f"refs/remotes/{remote}/HEAD", cwd=repo.root, check=False).strip()
        if "/" in out:
            return out.split("/", 1)[1]
    for b in ("main", "master"):
        if (remote and _verify(repo.root, f"refs/remotes/{remote}/{b}")) or _verify(repo.root, f"refs/heads/{b}"):
            return b
    return git.current_branch(repo.root) or "main"


def _base_ref(repo: git.Repo, remote: str, branch: str) -> str:
    if remote and _verify(repo.root, f"refs/remotes/{remote}/{branch}"):
        return f"{remote}/{branch}"
    return branch if _verify(repo.root, f"refs/heads/{branch}") else ""


# ---------------------------------------------------------------- starting one, and keeping it current


def start(repo: git.Repo, settings: Settings, remote: str, what: str, agent: str, focus: str = "") -> Path:
    """A folder at what's reviewed, and the review as its first prompt (it starts at once, unless
    autostart is off)."""
    from . import runner
    from .actions import worktree_path_for

    t = resolve(repo, remote, what)
    slug = "review-" + (f"pr-{t.pr}" if t.pr else git.slugify(t.what.lower().replace("/", "-")))
    path, n = worktree_path_for(repo, settings, slug), 2
    while path.exists():
        path, n = worktree_path_for(repo, settings, f"{slug}-{n}"), n + 1
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        git.git("worktree", "add", "--detach", str(path), t.sha, cwd=repo.root)
    except git.GitError as e:
        raise ReviewError(str(e)) from e
    store = Store(repo.state_root)
    with store.edit(path) as st:
        st.agent = agent
        st.base = t.base
        st.title = f"Review {t.what}" + (f": {t.title}" if t.title else "")
        st.created = time.time()
        st.review = t.to_state()
        st.tasks = [new_task("prompt", prompt(t, focus), title=f"Review {t.what}")]
    if settings.autostart:
        runner.spawn(repo, path)
    return path


def update(repo: git.Repo, remote: str, wt_path: Path) -> int:
    """The newest commits of what's reviewed (a pull request that got more, say). Returns how many
    commits are new."""
    store = Store(repo.state_root)
    st = store.load(wt_path)
    if not st.review:
        raise ReviewError("That's not a review.")
    t = resolve(repo, remote, st.review.get("what", ""))
    head = git.git("rev-parse", "HEAD", cwd=wt_path).strip()
    if t.sha == head:
        return 0
    new = git.git("rev-list", "--count", t.sha, f"^{head}", cwd=wt_path, check=False).strip()
    try:
        git.git("checkout", "-q", "--detach", t.sha, cwd=wt_path)
    except git.GitError as e:
        raise ReviewError(f"Couldn't move to the newest commit: {e}") from e
    with store.edit(wt_path) as s:
        s.review = {**s.review, **t.to_state()}
        s.base = t.base or s.base
    return int(new) if new.isdigit() else 1


def prompt(t: Target, focus: str = "") -> str:
    """The review, as you see it in the conversation (where the changes are goes along when it runs)."""
    what = (f"pull request {t.what}" + (f" (“{t.title}”)" if t.title else "")) if t.pr else f"the branch {t.what}"
    text = (f"Review {what}: bugs, things that break for some inputs, security problems, missing tests, and what's "
            "hard to follow. For each: where (file:line), what goes wrong, and what you'd do instead, most important "
            "first. If it looks good, say so.")
    if focus.strip():
        text += f"\n\nLook especially at: {focus.strip()}"
    return text


def context(diff: Path, base: str) -> str:
    """What goes along with every prompt in a review."""
    return (f"\n\n(This is a review: don't change any files. What changed compared with {base or 'its base'}, "
            f"its commits, files and diff, is in {diff}: read it first, then the code around it as you need.)")


def diff_file(store: Store, wt_path: Path) -> Path:
    """Where a review's changes are written for the agent: grove's state folder, outside the code."""
    d = store.dir(wt_path) / "review"
    d.mkdir(exist_ok=True)
    return d / "changes.diff"


def write_diff(wt_path: Path, base: str, out: Path) -> None:
    """The commits since the base, the files they change, and the changes themselves."""
    split = git.git("merge-base", base, "HEAD", cwd=wt_path, check=False).strip() if base else ""
    if not split:
        text = f"(grove couldn't tell where this starts from {base or 'its base'}: look at the recent commits yourself)\n"
    else:
        log = git.git("log", "--format=%h %s (%an)", f"{split}..HEAD", cwd=wt_path, check=False)
        stat = git.git("diff", "--stat", split, "HEAD", cwd=wt_path, check=False)
        diff = git.git("diff", split, "HEAD", cwd=wt_path, check=False, timeout=120)
        if len(diff) > MAX_DIFF:
            diff = diff[:MAX_DIFF] + "\n… (cut here: read the rest of the files in the code)\n"
        text = f"# Commits since {base}\n{log}\n# Files\n{stat}\n# Changes\n{diff}"
    out.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- git and gh


_NO_GH = object()


def _gh(root: Path, *args: str) -> object:
    """gh's JSON answer; None when it fails, _NO_GH when it isn't installed."""
    exe = shutil.which("gh")
    if not exe:
        return _NO_GH
    try:
        r = subprocess.run([exe, *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=20, env=dict(os.environ, GH_PROMPT_DISABLED="1"))
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _fetch(root: Path, remote: str, *what: str) -> tuple[bool, str]:
    try:
        r = subprocess.run(["git", "fetch", "-q", remote, *what], cwd=root, capture_output=True, text=True,
                           timeout=90, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    lines = [x for x in (r.stderr or r.stdout).strip().splitlines() if x.strip()]
    return r.returncode == 0, lines[-1] if lines else ""


def _verify(root: Path, ref: str) -> str:
    return git.git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", cwd=root, check=False).strip()
