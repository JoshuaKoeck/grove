import threading
import time

from grove import actions, approvals, config, git, runner
from grove.store import RUNNING, Store, new_task


def running_task(env, name="feat"):
    repo = git.find_repo(env.root)
    path = actions.create_worktree(repo, config.load_settings(), name, base="main", agent="fake")
    store = Store(repo.state_root)
    task = new_task("prompt", "do it")
    task.status = RUNNING
    with store.edit(path) as st:
        st.tasks.append(task)
    return repo, store, path, task


def ask_in_thread(store, path, task, args):
    out = {}
    t = threading.Thread(target=lambda: out.update(reply=approvals.handle(store, path, task.id, args, poll=0.02)))
    t.start()
    deadline = time.time() + 5
    while not store.load(path).asks and time.time() < deadline:
        time.sleep(0.02)
    return t, out


def test_what_is_asked_in_words():
    assert approvals.describe("Bash", {"command": "npm install"}) == ("run a command", "npm install")
    assert approvals.describe("Write", {"file_path": "a.py"}) == ("edit a file", "a.py")
    assert approvals.describe("mcp__github__create_pr", {})[0] == "use github's create_pr"
    assert approvals.rule_for("Bash", {"command": "npm install left-pad"}) == ({"tool": "Bash", "prefix": "npm install"}, "npm install …")
    assert approvals.rule_for("Bash", {"command": "./build.sh --fast"})[0] == {"tool": "Bash", "prefix": "./build.sh"}
    assert approvals.rule_for("WebFetch", {"url": "https://docs.x.dev/a"})[0] == {"tool": "WebFetch", "prefix": "docs.x.dev"}


def test_always_allow_rules():
    rules = [{"tool": "Bash", "prefix": "npm install"}, {"tool": "edits"}]
    assert approvals.allowed(rules, "Bash", {"command": "npm install left-pad"})
    assert not approvals.allowed(rules, "Bash", {"command": "npm installer"})
    assert not approvals.allowed(rules, "Bash", {"command": "npm install x && rm -rf ~"})  # nothing chained on
    assert approvals.allowed(rules, "MultiEdit", {})
    assert not approvals.allowed(rules, "WebFetch", {"url": "https://a.b"})


def test_declined_with_what_to_do_instead(env):
    repo, store, path, task = running_task(env)
    t, out = ask_in_thread(store, path, task, {"tool_name": "Bash", "input": {"command": "rm -rf build"}})
    approvals.answer(store, path, store.load(path).asks[0]["id"], {"allow": False, "message": "use make clean"})
    t.join(5)
    assert out["reply"]["behavior"] == "deny" and "use make clean" in out["reply"]["message"]


def test_stopping_the_task_ends_the_wait(env):
    repo, store, path, task = running_task(env)
    t, out = ask_in_thread(store, path, task, {"tool_name": "Bash", "input": {"command": "make"}})
    with store.edit(path) as st:
        st.stop_requested = True
    t.join(5)
    assert out["reply"]["behavior"] == "deny" and store.load(path).asks == []


def test_old_default_run_lines_take_the_access_level(env):
    cfg = env.config / "config.toml"
    old = config.OLD_DEFAULTS["claude"]
    cfg.write_text(cfg.read_text() + f'\n[agents.claude]\nrun = "{old["run"]}"\nrun_continue = "{old["run_continue"]}"\n'
                   '\n[agents.codex]\nrun = "codex exec --my-flag {prompt}"\n')
    s = config.load_settings()
    claude, codex = s.agents["claude"], s.agents["codex"]
    assert claude.has_access and claude.grove_prompts
    assert not codex.has_access  # a run line of your own stays yours
    argv = runner.build_argv(claude.run, "hi", access=claude.access["ask"].split())
    assert argv[:2] == ["claude", "-p"] and argv[2] == "hi" and argv[3:5] == ["--permission-mode", "acceptEdits"]
    assert runner.build_argv("codex exec {access} {prompt}", "x", access=[]) == ["codex", "exec", "x"]


