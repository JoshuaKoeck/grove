"""Reviews: a pull request or branch the agent reads. Nothing is committed or pushed from one."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import Client
from grove import config, git, review, runner
from grove.store import Store
from test_web import repo_id

# A stand-in agent that writes down how it was run, outside the code (a reviewer changes nothing there)
LOGGER = """
import json, os, sys
with open({calls!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd()}}) + "\\n")
print("Looks good, except cart.py:3 rounds the total too early.")
"""

# Default tasks that would commit, push and open a pull request: none of them may run in a review
PUSHY = """
[[task]]
name = "Commit"
when = "after_each"
kind = "shell"
run = "echo commit >> {log}"
[[task]]
name = "Push"
when = "at_end"
kind = "shell"
run = "echo push >> {log}"
[[task]]
name = "Setup"
when = "on_create"
kind = "shell"
run = "echo setup >> {log}"
"""


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def reviewer(env, tmp_path):
    """The repo with a remote that has a branch and a pull request, the logging agent as the
    default, and default tasks that would push."""
    calls = tmp_path / "calls.jsonl"
    (tmp_path / "logger.py").write_text(LOGGER.format(calls=str(calls)))
    py, logger = Path(sys.executable).as_posix(), (tmp_path / "logger.py").as_posix()
    with open(env.config / "config.toml", "a") as f:
        f.write(f'''
[agents.logger]
label = "Logger"
interactive = "true"
resume = "true"
run = "'{py}' '{logger}' {{prompt}} {{access}}"
run_continue = "'{py}' '{logger}' {{prompt}} {{access}}"
access_ask = "ASK"
access_auto = "AUTO"
access_all = "ALL"
access_read = "READ-ONLY"
attach = "--add-dir {{dir}}"
''')
    ran = tmp_path / "default_tasks_ran.txt"
    env.tasks(PUSHY.format(log=ran.as_posix()))

    remote = tmp_path / "remote.git"
    sh(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(remote))
    sh(env.root, "git", "remote", "add", "origin", str(remote))
    sh(env.root, "git", "push", "-q", "-u", "origin", "main")
    sh(env.root, "git", "remote", "set-head", "origin", "main")
    # someone's branch, on the remote only
    sh(env.root, "git", "switch", "-q", "-c", "cart-fix")
    (env.root / "cart.py").write_text("def total(items):\n    return round(sum(items))\n")
    sh(env.root, "git", "add", "cart.py")
    sh(env.root, "git", "commit", "-qm", "Round the cart total")
    sh(env.root, "git", "push", "-q", "origin", "cart-fix")
    # and a pull request: GitHub keeps its commits at refs/pull/<n>/head
    sh(env.root, "git", "switch", "-q", "-c", "login")
    (env.root / "login.py").write_text("PASSWORD = 'hunter2'\n")
    sh(env.root, "git", "add", "login.py")
    sh(env.root, "git", "commit", "-qm", "Log in")
    sh(env.root, "git", "push", "-q", "origin", "HEAD:refs/pull/7/head")
    sh(env.root, "git", "switch", "-q", "main")
    sh(env.root, "git", "branch", "-q", "-D", "cart-fix", "login")

    class R:
        root = env.root
        repo = git.find_repo(env.root)
        store = Store(git.find_repo(env.root).state_root)

        @staticmethod
        def calls():
            return [json.loads(x) for x in calls.read_text().splitlines()] if calls.exists() else []

        @staticmethod
        def default_tasks_ran():
            return ran.read_text().split() if ran.exists() else []

    return R


def test_a_review_of_a_branch_reads_and_pushes_nothing(reviewer, monkeypatch):
    monkeypatch.setattr(review, "_gh", lambda *a: review._NO_GH)  # no GitHub CLI here
    settings = config.load_settings()
    path = review.start(reviewer.repo, settings, "origin", "cart-fix", "logger", focus="the rounding")

    # its own folder, at the branch's commit, on no branch of its own
    assert sh(path, "git", "rev-parse", "HEAD") == sh(reviewer.root, "git", "rev-parse", "origin/cart-fix")
    assert sh(path, "git", "branch", "--show-current") == ""
    st = reviewer.store.load(path)
    assert st.title == "Review cart-fix" and st.base == "origin/main" and st.review["what"] == "cart-fix"
    assert [t.title for t in st.tasks] == ["Review cart-fix"]  # no "on create" tasks either
    assert st.tasks[0].text.startswith("Review the branch cart-fix: bugs,") and st.tasks[0].text.endswith("Look especially at: the rounding")

    runner.run(reviewer.root, path)
    st = reviewer.store.load(path)
    assert [(t.title, t.status) for t in st.tasks] == [("Review cart-fix", "done")]  # no commit, no push
    assert reviewer.default_tasks_ran() == []
    [call] = reviewer.calls()
    assert "READ-ONLY" in call["argv"] and not {"ASK", "AUTO", "ALL"} & set(call["argv"])  # it only reads
    # what changed, in a file outside the code it may read (a read-only agent can't run git)
    diff = review.diff_file(reviewer.store, path)
    assert call["argv"][call["argv"].index("--add-dir") + 1] == str(diff.parent)
    text = diff.read_text()
    assert "Round the cart total" in text and "+    return round(sum(items))" in text
    assert "don't change any files" in call["argv"][0] and str(diff) in call["argv"][0]  # it goes along, unseen

    # what you ask next is read-only too, and still nothing's committed or pushed
    from grove import actions

    actions.add_task(reviewer.repo, settings, path, "prompt", "Is the rounding tested?", start=False)
    assert not reviewer.store.load(path).hold  # no "Done adding": there are no end tasks to wait for
    runner.run(reviewer.root, path)
    assert [t.title for t in reviewer.store.load(path).tasks] == ["Review cart-fix", "Is the rounding tested?"]
    assert all("READ-ONLY" in c["argv"] for c in reviewer.calls()) and reviewer.default_tasks_ran() == []
    assert runner.access_level(reviewer.store.load(path), settings) == "read"


def test_a_review_of_a_pull_request(reviewer, monkeypatch):
    seen = []

    def gh(root, *args):
        seen.append(args[:2])
        if args[:2] == ("pr", "view"):
            return {"title": "Log in", "headRefName": "login", "baseRefName": "main", "url": "https://github.com/x/y/pull/7",
                    "author": {"login": "sam"}}
        return review._NO_GH

    monkeypatch.setattr(review, "_gh", gh)
    for what in ("#7", "7", "https://github.com/x/y/pull/7", "https://github.com/x/y/pull/7/files"):
        assert review.resolve(reviewer.repo, "origin", what).pr == 7
    path = review.start(reviewer.repo, config.load_settings(), "origin", "#7", "logger")
    st = reviewer.store.load(path)
    assert path.name == "review-pr-7" and st.title == "Review #7: Log in"
    assert st.review == {"what": "#7", "sha": sh(path, "git", "rev-parse", "HEAD"), "title": "Log in", "branch": "login",
                         "pr": 7, "url": "https://github.com/x/y/pull/7", "author": "sam"}
    assert (path / "login.py").exists() and st.base == "origin/main"
    # a second review of it gets a folder of its own
    assert review.start(reviewer.repo, config.load_settings(), "origin", "7", "logger").name == "review-pr-7-2"

    # the pull request gets another commit: "Get the latest" moves to it
    sh(reviewer.root, "git", "fetch", "-q", "origin", "pull/7/head")
    sh(reviewer.root, "git", "switch", "-q", "--detach", "FETCH_HEAD")
    sh(reviewer.root, "git", "commit", "-q", "--allow-empty", "-m", "Hash the password")
    sh(reviewer.root, "git", "push", "-q", "-f", "origin", "HEAD:refs/pull/7/head")
    sh(reviewer.root, "git", "switch", "-q", "main")
    assert review.update(reviewer.repo, "origin", path) == 1
    assert sh(path, "git", "log", "-1", "--format=%s") == "Hash the password"
    assert review.update(reviewer.repo, "origin", path) == 0


def test_what_there_is_to_review_and_what_isnt(reviewer, monkeypatch):
    monkeypatch.setattr(review, "_gh", lambda *a: review._NO_GH)
    found = review.choices(reviewer.repo, "origin")
    assert [b["what"] for b in found["branches"]] == ["cart-fix"]  # not main: what the others go into
    assert found["prs"] == [] and found["gh"] == "" and found["base"] == "main"  # not a GitHub repository
    with pytest.raises(review.ReviewError, match="no branch “nope”"):
        review.resolve(reviewer.repo, "origin", "nope")
    with pytest.raises(review.ReviewError, match="main is what branches are compared with"):
        review.resolve(reviewer.repo, "origin", "main")
    with pytest.raises(review.ReviewError, match="Couldn't get pull request #99"):
        review.resolve(reviewer.repo, "origin", "#99")
    with pytest.raises(review.ReviewError, match="Say what to review"):
        review.resolve(reviewer.repo, "origin", "  ")


def test_reviews_from_the_page(reviewer, app, monkeypatch):
    monkeypatch.setattr(review, "_gh", lambda *a: review._NO_GH)
    c = Client(app)
    rid = repo_id(c)
    assert [b["what"] for b in c.get("review", repo=rid)["branches"]] == ["cart-fix"]
    made = c.post("feature/new", repo=rid, kind="review", what="cart-fix", agent="logger")
    f = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["key"] == made["wt"])
    assert f["review"]["what"] == "cart-fix" and f["access"] == "read" and f["branch"] == ""
    # a review is never pushed, and its agent stays read-only
    status, out = c.post("feature/publish", ok=False, repo=rid, wt=f["key"])
    assert status == 400 and "never pushed" in out["error"]
    status, out = c.post("feature/access", ok=False, repo=rid, wt=f["key"], access="all")
    assert status == 400 and "only reads" in out["error"]
    assert c.post("review/update", repo=rid, wt=f["key"]) == {"new": 0}
    status, out = c.post("feature/new", ok=False, repo=rid, kind="review", what="nope")
    assert status == 400 and "no branch" in out["error"]
    # removing it takes only its folder
    c.post("feature/remove", repo=rid, wt=f["key"], delete_branch=True)
    assert sh(reviewer.root, "git", "rev-parse", "origin/cart-fix")
