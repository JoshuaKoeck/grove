import json
import subprocess
import sys
import threading
import time

from grove import actions, approvals, config, git, runner
from grove.store import RUNNING, Store, new_task
from grove.tui.app import GroveApp
from grove.tui.asks import AskCard
from textual.widgets import Input


async def wait_for(pilot, cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        if cond():
            return True
    return False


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


def test_permission_waits_for_grove_then_remembers(env):
    repo, store, path, task = running_task(env)
    args = {"tool_name": "Bash", "input": {"command": "npm install left-pad"}}
    t, out = ask_in_thread(store, path, task, args)
    [ask] = store.load(path).asks
    assert ask["kind"] == "permission" and ask["tool"] == "Bash" and t.is_alive()
    approvals.answer(store, path, ask["id"], {"allow": True, "always": True})
    t.join(5)
    assert out["reply"] == {"behavior": "allow", "updatedInput": args["input"]}
    st = store.load(path)
    assert st.asks == [] and st.allow == [{"tool": "Bash", "prefix": "npm install"}]
    # the next one like it doesn't ask
    again = approvals.handle(store, path, task.id, {"tool_name": "Bash", "input": {"command": "npm install react"}})
    assert again["behavior"] == "allow" and store.load(path).asks == []
    assert "Waiting for you" in store.log_path(path, task.id).read_text()


def test_declined_with_what_to_do_instead(env):
    repo, store, path, task = running_task(env)
    t, out = ask_in_thread(store, path, task, {"tool_name": "Bash", "input": {"command": "rm -rf build"}})
    approvals.answer(store, path, store.load(path).asks[0]["id"], {"allow": False, "message": "use make clean"})
    t.join(5)
    assert out["reply"]["behavior"] == "deny" and "use make clean" in out["reply"]["message"]


def test_a_question_gets_its_answers(env):
    repo, store, path, task = running_task(env)
    q = {"question": "Tabs or spaces?", "header": "Indent", "options": [{"label": "Tabs"}, {"label": "Spaces"}]}
    t, out = ask_in_thread(store, path, task, {"tool_name": "AskUserQuestion", "input": {"questions": [q]}})
    ask = store.load(path).asks[0]
    assert ask["kind"] == "question"
    approvals.answer(store, path, ask["id"], {"answers": {"Tabs or spaces?": "Spaces"}})
    t.join(5)
    assert out["reply"] == {"behavior": "allow", "updatedInput": {"questions": [q], "answers": {"Tabs or spaces?": "Spaces"}}}


def test_stopping_the_task_ends_the_wait(env):
    repo, store, path, task = running_task(env)
    t, out = ask_in_thread(store, path, task, {"tool_name": "Bash", "input": {"command": "make"}})
    with store.edit(path) as st:
        st.stop_requested = True
    t.join(5)
    assert out["reply"]["behavior"] == "deny" and store.load(path).asks == []


def test_the_mcp_server_claude_code_talks_to(env):
    repo, store, path, task = running_task(env)
    proc = subprocess.Popen(
        [sys.executable, "-m", "grove", "_approve", str(repo.root), str(path), task.id],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )

    def call(i, method, params=None):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}) + "\n")
        proc.stdin.flush()

    call(1, "initialize", {"protocolVersion": "2025-06-18"})
    assert json.loads(proc.stdout.readline())["result"]["protocolVersion"] == "2025-06-18"
    call(2, "tools/list")
    assert [t["name"] for t in json.loads(proc.stdout.readline())["result"]["tools"]] == ["approve", "settings", "suggest_settings", "show"]
    call(3, "tools/call", {"name": "approve", "arguments": {"tool_name": "WebFetch", "input": {"url": "https://x.dev"}}})
    deadline = time.time() + 10
    while not store.load(path).asks and time.time() < deadline:
        time.sleep(0.05)
    approvals.answer(store, path, store.load(path).asks[0]["id"], {"allow": True})
    reply = json.loads(json.loads(proc.stdout.readline())["result"]["content"][0]["text"])
    assert reply == {"behavior": "allow", "updatedInput": {"url": "https://x.dev"}}
    # once the task is over it goes, even with its stdin still open
    with store.edit(path) as st:
        st.task(task.id).status = "done"
    try:
        assert proc.wait(10) == 0
    finally:
        proc.stdin.close()
        proc.kill()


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


async def test_the_card_answers_in_grove(env):
    repo, store, path, task = running_task(env)
    with store.edit(path) as st:
        st.asks.append({"id": "a1", "task": task.id, "kind": "permission", "tool": "Bash",
                        "input": {"command": "npm test"}, "created": 0, "answer": None})
        st.asks.append({"id": "q1", "task": task.id, "kind": "question", "tool": "AskUserQuestion", "created": 0,
                        "answer": None, "input": {"questions": [{"question": "Which db?", "options": [
                            {"label": "Postgres", "description": "the usual"}, {"label": "SQLite"}]}]}})
    app = GroveApp(repo)
    async with app.run_test(size=(140, 44)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(path)
        await pilot.pause(0.5)
        assert len(app.query(AskCard)) == 2
        await pilot.click("#other-0")  # half-typed in the question card…
        await pilot.press(*"Mar")
        await pilot.click("#ask-always")  # …while the other one's answered
        assert await wait_for(pilot, lambda: len(app.query(AskCard)) == 1)
        assert app.query_one("#other-0", Input).value == "Mar"
        await pilot.click("#opt-0-1")
        assert await wait_for(pilot, lambda: len(app.query(AskCard)) == 0)
    answers = {a["id"]: a["answer"] for a in store.load(path).asks}
    assert answers == {"a1": {"allow": True, "always": True}, "q1": {"answers": {"Which db?": "SQLite"}}}
    assert store.load(path).allow == [{"tool": "Bash", "prefix": "npm test"}]


async def test_done_adding_lets_the_end_tasks_run(env, monkeypatch):
    env.tasks('[[task]]\nname = "push"\nwhen = "at_end"\nkind = "shell"\nrun = "echo push"\n')
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    path = actions.create_worktree(repo, settings, "feat", base="main", agent="fake")
    actions.add_task(repo, settings, path, "prompt", "build it", start=False)
    store = Store(repo.state_root)
    assert store.load(path).hold
    started = []
    monkeypatch.setattr(runner, "start", lambda r, p: started.append(p))
    app = GroveApp(repo)
    async with app.run_test(size=(140, 44)) as pilot:
        await pilot.pause(0.5)
        app.open_worktree(path)
        await pilot.pause(0.5)
        assert app.query_one("#hold-bar").display
        await pilot.click("#btn-done")
        await pilot.pause(0.3)
        assert not store.load(path).hold and started == [path]
        assert not app.query_one("#hold-bar").display
