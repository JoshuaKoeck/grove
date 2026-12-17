import dataclasses
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from grove import actions, config, git, runner
from grove.formatters import ClaudeStream, plain
from grove.store import Store


def setup(env, name="feat"):
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    path = actions.create_worktree(repo, settings, name, base="main", agent="fake")
    return repo, settings, path, Store(repo.state_root)


def statuses(store, path):
    return [(t.title, t.status) for t in store.load(path).tasks]


def done_adding(store, path):
    """What the Done adding button does, minus starting a runner in the background."""
    with store.edit(path) as st:
        st.hold = False


def test_defaults_wrap_each_prompt_and_run_at_end(env):
    env.tasks(
        """
        [[task]]
        name = "setup"
        when = "on_create"
        kind = "shell"
        run = "echo setup > setup.txt"
        [[task]]
        name = "before"
        when = "before_each"
        kind = "shell"
        run = "echo before"
        [[task]]
        name = "commit"
        when = "after_each"
        kind = "shell"
        run = "echo \\"$GROVE_TASK\\" >> commits.txt"
        [[task]]
        name = "push"
        when = "at_end"
        kind = "shell"
        run = "echo pushed > pushed.txt"
        [[task]]
        name = "disabled"
        when = "at_end"
        kind = "shell"
        run = "exit 1"
        enabled = false
        """
    )
    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "prompt", "first job", start=False)
    actions.add_task(repo, settings, path, "prompt", "second job", start=False)
    runner.run(repo.root, path)

    # the end tasks wait while you may still be adding tasks
    st = store.load(path)
    assert st.hold and st.needs_at_end and st.last_event == "waiting"
    assert [t for t, _ in statuses(store, path)][-1] == "commit"
    done_adding(store, path)
    runner.run(repo.root, path)

    assert statuses(store, path) == [
        ("setup", "done"),
        ("before", "done"),
        ("first job", "done"),
        ("commit", "done"),
        ("before", "done"),
        ("second job", "done"),
        ("commit", "done"),
        ("push", "done"),
    ]
    calls = (path / "agent_calls.txt").read_text().splitlines()
    assert calls == ["fresh: first job", "continue: second job"]
    assert (path / "commits.txt").read_text().splitlines() == ["first job", "second job"]
    st = store.load(path)
    assert st.session and not st.needs_at_end and st.last_event == "done"

    # adding more work later holds them again, and Done adding runs them again
    actions.add_task(repo, settings, path, "prompt", "third job", start=False)
    runner.run(repo.root, path)
    assert [t for t, _ in statuses(store, path)][-3:] == ["before", "third job", "commit"]
    done_adding(store, path)
    runner.run(repo.root, path)
    assert [t for t, _ in statuses(store, path)][-4:] == ["before", "third job", "commit", "push"]


def test_without_wait_for_done_end_tasks_run_straight_away(env):
    env.tasks(
        """
        [[task]]
        name = "push"
        when = "at_end"
        kind = "shell"
        run = "echo push"
        """
    )
    (env.config / "config.toml").write_text('wait_for_done = false\n' + (env.config / "config.toml").read_text())
    repo, settings, path, store = setup(env)
    assert not settings.wait_for_done
    actions.add_task(repo, settings, path, "prompt", "build it", start=False)
    runner.run(repo.root, path)
    assert statuses(store, path) == [("build it", "done"), ("push", "done")]


def stop_on_failure(env):
    """keep_going = false: a failure stops the queue (as grove did before it kept going by default)."""
    cfg = env.config / "config.toml"
    cfg.write_text("keep_going = false\n" + cfg.read_text())  # at the top: below, it would be [agents.fake]'s


def test_failure_stops_queue(env):
    stop_on_failure(env)
    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "shell", "exit 3", start=False)
    actions.add_task(repo, settings, path, "prompt", "never runs", start=False)
    runner.run(repo.root, path)
    st = store.load(path)
    assert [t.status for t in st.tasks] == ["failed", "pending"]
    assert st.tasks[0].exit_code == 3
    assert st.paused and st.last_event == "failed"
    assert "exit code 3" in store.log_path(path, st.tasks[0].id).read_text(encoding="utf-8")

    # retry clears the pause and runs it again (it still fails)
    actions.skip(store, path, st.tasks[0].id)
    with store.edit(path) as s:
        s.paused = False
    runner.run(repo.root, path)
    assert [t.status for t in store.load(path).tasks] == ["skipped", "done"]


def test_fix_loop_reruns_end_tasks_until_green(env):
    env.tasks(
        """
        [[task]]
        name = "push"
        when = "at_end"
        kind = "shell"
        run = "echo push"
        [[task]]
        name = "ci"
        when = "at_end"
        kind = "shell"
        run = "test -f fixed.txt || { echo 'tests failed: boom'; exit 1; }"
        on_fail = "fix"
        max_fixes = 2
        """
    )
    repo, settings, path, store = setup(env)
    (path / ".can_fix").write_text("")
    actions.add_task(repo, settings, path, "prompt", "build it", start=False)
    done_adding(store, path)
    runner.run(repo.root, path)
    st = store.load(path)
    assert [(t.title, t.status) for t in st.tasks] == [
        ("build it", "done"),
        ("push", "done"),
        ("ci", "failed"),
        ("Fix: ci", "done"),
        ("push", "done"),
        ("ci", "done"),
    ]
    fix = st.tasks[3]
    assert "tests failed: boom" in fix.text and fix.group == "fix"
    assert not st.paused


def test_fix_gives_up_after_max(env):
    env.tasks(
        """
        [[task]]
        name = "ci"
        when = "at_end"
        kind = "shell"
        run = "exit 1"
        on_fail = "fix"
        max_fixes = 2
        """
    )
    stop_on_failure(env)
    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "prompt", "build it", start=False)
    done_adding(store, path)
    runner.run(repo.root, path)
    st = store.load(path)
    assert [t.title for t in st.tasks] == ["build it", "ci", "Fix: ci", "ci", "Fix: ci", "ci"]
    assert st.tasks[-1].status == "failed" and "after 2 fixes" in st.tasks[-1].note
    assert st.paused


def test_agent_failure_and_new_conversation(env):
    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "prompt", "AGENT_FAIL please", start=False)
    runner.run(repo.root, path)
    assert store.load(path).tasks[0].status == "failed"
    actions.new_conversation(store, path)
    actions.skip(store, path, store.load(path).tasks[0].id)
    actions.add_task(repo, settings, path, "prompt", "again", start=False)
    with store.edit(path) as s:
        s.paused = False
    runner.run(repo.root, path)
    assert (path / "agent_calls.txt").read_text().splitlines()[-1] == "fresh: again"


def test_background_runner_and_stop(env):
    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "shell", "sleep 30", start=False)
    actions.add_task(repo, settings, path, "shell", "echo after", start=False)
    runner.start(repo, path)
    deadline = time.time() + 10
    while time.time() < deadline and store.load(path).running() is None:
        time.sleep(0.1)
    assert store.runner_alive(path)
    assert store.load(path).running().title == "sleep 30"
    runner.stop(repo, path)
    deadline = time.time() + 10
    while time.time() < deadline and store.runner_alive(path):
        time.sleep(0.1)
    assert not store.runner_alive(path)
    st = store.load(path)
    assert [(t.status, t.note) for t in st.tasks] == [("pending", "stopped"), ("pending", "")]
    assert st.paused


def test_reorder_pin_and_remove(env):
    repo, settings, path, store = setup(env)
    a = actions.add_task(repo, settings, path, "prompt", "a", start=False)
    b = actions.add_task(repo, settings, path, "prompt", "b", start=False)
    actions.move_task(store, path, b.id, -1)
    assert [t.title for t in store.load(path).tasks] == ["b", "a"]
    assert actions.toggle_pin(store, path) is True
    assert store.load(path).pinned > 0
    assert actions.toggle_pin(store, path) is False
    actions.remove_task(store, path, a.id)
    assert [t.title for t in store.load(path).tasks] == ["b"]

    wt = next(w for w in git.list_worktrees(repo) if w.path == path)
    actions.remove_worktree(repo, wt, force=True, delete_branch=True)
    assert not path.exists()
    assert "feat" not in git.local_branches(repo)


def test_set_default_agent_keeps_comments(env):
    cfg = env.config / "config.toml"
    cfg.write_text("# my notes\ndefault_agent = \"\"\n" + cfg.read_text().replace('default_agent = "fake"\n', ""))
    assert config.load_settings().needs_agent_choice
    config.set_default_agent("fake")
    text = cfg.read_text()
    assert text.startswith("# my notes\ndefault_agent = \"fake\"\n")
    assert not config.load_settings().needs_agent_choice


def test_build_argv_keeps_prompt_as_one_argument():
    argv = runner.build_argv("claude -p {prompt} --continue", "fix the 'quoted' \"thing\"; rm -rf /")
    assert argv == ["claude", "-p", "fix the 'quoted' \"thing\"; rm -rf /", "--continue"]


def test_claude_stream_formatter():
    f = ClaudeStream()
    out = []
    for ev in [
        '{"type":"system","subtype":"init","session_id":"abcdef1234","model":"claude-x"}',
        '{"type":"assistant","message":{"content":[{"type":"text","text":"Looking."},'
        '{"type":"tool_use","name":"Bash","input":{"command":"npm test"}}]}}',
        '{"type":"user","message":{"content":[{"type":"tool_result","content":"3 passed","is_error":false}]}}',
        '{"type":"result","subtype":"success","is_error":false,"duration_ms":4200,"num_turns":3,"total_cost_usd":0.12}',
    ]:
        out += f.feed(ev)
    text = "\n".join(plain(x) for x in out)
    assert "Claude session abcdef12" in text
    assert "⏺ Bash  npm test" in text and "│ 3 passed" in text
    assert "✓ Claude finished · 4s · 3 turns · $0.12" in text
    assert not f.is_error


def test_build_argv_stdin_mode_for_windows_batch_shims():
    t = "claude -p {prompt} --continue"
    assert runner.build_argv(t, "a & b | c", stdin_token="") == ["claude", "-p", "--continue"]
    assert runner.build_argv("codex exec {prompt}", "x & y", stdin_token="-") == ["codex", "exec", "-"]
    assert runner.build_argv("opencode run", "hi") == ["opencode", "run", "hi"]


def test_default_agents_send_prompts_safely_on_windows():
    from importlib import resources
    import tomllib

    data = tomllib.loads(resources.files("grove").joinpath("default_config.toml").read_text(encoding="utf-8"))
    assert data["agents"]["claude"]["stdin_prompt"] == ""
    assert data["agents"]["codex"]["stdin_prompt"] == "-"


def _stream(events: list[dict], cwd: str = "/w") -> list[str]:
    import json

    f = ClaudeStream(cwd)
    out: list[str] = []
    for ev in events:
        out += f.feed(json.dumps(ev))
    return [plain(x) for x in out]


def _call(tid: str, name: str, **inp) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def _result(tid: str, content, is_error: bool = False) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": content,
                                                     "is_error": is_error}]}}


def test_claude_stream_keeps_a_results_lines():
    out = _stream([_call("a", "Bash", command="alf services"),
                   _result("a", "NAME   STATE\nweb    running\napi    sleeping\ndb     running\nq      running\nx      running")])
    assert out == ["⏺ Bash  alf services", "  │ NAME   STATE", "  │ web    running", "  │ api    sleeping",
                   "  │ db     running", "  │ … +2 lines"]


def test_claude_stream_puts_each_result_under_its_call():
    """Calls side by side: the second waits for the first's result, whichever finishes first."""
    out = _stream([_call("a", "Bash", command="sed -n 1,5p a.py"), _call("b", "Bash", command="grep -n x b.py"),
                   _result("b", "3: x = 1"), _result("a", "import os")])
    assert out == ["⏺ Bash  sed -n 1,5p a.py", "  │ import os", "⏺ Bash  grep -n x b.py", "  │ 3: x = 1"]


def test_claude_stream_says_little_where_a_result_says_little():
    out = _stream([
        _call("r", "Read", file_path="/w/src/app.py"), _result("r", "     1\timport os\n     2\t\n     3\tx = 1"),
        _call("e", "Edit", file_path="/w/src/app.py", old_string="x = 1", new_string="x = 2\ny = 3"),
        _result("e", "The file /w/src/app.py has been updated successfully."),
        _call("t", "TodoWrite", todos=[{"content": "Fix it", "status": "completed"}, {"content": "Test it", "status": "in_progress"}]),
        _result("t", "Todos have been modified successfully."),
        _call("m", "mcp__claude_ai_Alf__deploy", project="shop"), _result("m", [{"type": "text", "text": "deployed"}]),
        _call("x", "Bash", command="false"), _result("x", "Exit code 1\nboom", is_error=True),
    ])
    assert out == ["⏺ Read  src/app.py", "  │ Read 3 lines",
                   "⏺ Edit  src/app.py", "  │ +2 −1 lines",
                   "⏺ TodoWrite", "  │ ☒ Fix it", "  │ ◼ Test it",
                   "⏺ Alf · deploy  shop", "  │ deployed",
                   "⏺ Bash  false", "  │ ✗ Exit code 1", "  │ boom"]


def test_claude_stream_leaves_a_subagents_steps_out():
    sub = _call("s1", "Bash", command="ls")
    sub["parent_tool_use_id"] = "ag"
    out = _stream([_call("ag", "Agent", description="Look around", prompt="..."), sub, _result("ag", "Found it.")])
    assert out == ["⏺ Agent  Look around", "  │ Found it."]


def test_a_log_line_as_text_has_no_colours():
    assert plain("\x1b[32m⏺\x1b[0m \x1b[1mBash\x1b[0m  ls") == "⏺ Bash  ls"
    assert plain("\x1fsome **markdown**") == "some **markdown**"


def test_a_prompt_takes_images_along_and_the_agent_is_told_where_they_are(env):
    """An infrastructure diagram with the prompt: kept in grove's state folder (no commit takes it along),
    its path in the prompt, and the agent allowed to read that folder (attach = ...)."""
    script = env.root.parent / "argv_agent.py"
    script.write_text("import sys; print('ARGS', repr(sys.argv[1:]))\n")
    py, agent = Path(sys.executable).as_posix(), script.as_posix()
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text() + textwrap.dedent(f"""
        [agents.argv]
        label = "Argv"
        run = "'{py}' '{agent}' {{prompt}}"
        attach = "--add-dir {{dir}}"
        """))
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    assert settings.agents["claude"].attach_argv("/x") == ["--add-dir", "/x"]  # grove's own default
    path = actions.create_worktree(repo, settings, "infra", base="main", agent="argv")
    store = Store(repo.state_root)
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
    task = actions.add_task(repo, settings, path, "prompt", "Make it look like this", start=False,
                            images=[("Infra Diagram.png", png)])
    [img] = task.images
    assert Path(img).read_bytes() == png and Path(img).parent == store.attachments(path)
    assert not Path(img).is_relative_to(path)  # outside the worktree: a commit task can't pick it up
    runner.run(repo.root, path)
    log = store.log_path(path, task.id).read_text(encoding="utf-8")
    assert "📎 Infra-Diagram.png\n" in log
    args = log.split("ARGS ", 1)[1]
    assert "Make it look like this" in args and img.replace("\\", "\\\\") in args
    assert f"'--add-dir', {str(Path(img).parent)!r}" in args

    with pytest.raises(ValueError):  # only images
        actions.add_task(repo, settings, path, "prompt", "x", start=False, images=[("notes.txt", b"hi")])
    assert actions.remove_task(store, path, task.id) and not Path(img).exists()  # the image goes with its task


def test_a_feature_runs_on_the_model_you_picked(env):
    """The Model toggle: the agent's own default until you pick one, then its CLI is told (model = ...)."""
    script = env.root.parent / "argv_agent.py"
    script.write_text("import sys; print('ARGS', ' '.join(sys.argv[1:]))\n")
    py, agent = Path(sys.executable).as_posix(), script.as_posix()
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text() + textwrap.dedent(f"""
        [agents.argv]
        label = "Argv"
        run = "'{py}' '{agent}' {{prompt}}"
        models = ["big", "small"]
        model = "--model {{model}}"
        """))
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    a = settings.agents["argv"]
    assert a.model_argv("big") == ["--model", "big"]
    assert a.model_argv("") == [] and a.model_argv("huge") == []  # the default, and one it doesn't offer
    assert settings.agents["claude"].model_argv("opus") == ["--model", "opus"]  # grove's own default list

    path = actions.create_worktree(repo, settings, "feat", base="main", agent="argv")
    store = Store(repo.state_root)
    task = actions.add_task(repo, settings, path, "prompt", "one", start=False)
    runner.run(repo.root, path)
    assert "ARGS one\n" in store.log_path(path, task.id).read_text(encoding="utf-8")  # no model: the agent's default

    with store.edit(path) as st:
        st.model = "small"
    task = actions.add_task(repo, settings, path, "prompt", "two", start=False)
    runner.run(repo.root, path)
    log = store.log_path(path, task.id).read_text(encoding="utf-8")
    assert "▶ Argv · small" in log and "ARGS two --model small" in log


FAKE_GH = """#!/bin/sh
echo "gh $*" >> "$FAKE_LOG"
case "$1 $2" in
  "pr view") [ -f "$FAKE_LOG.pr" ] && echo https://github.com/you/app/pull/1 && exit 0; exit 1;;
  "pr create") touch "$FAKE_LOG.pr"; echo https://github.com/you/app/pull/1;;
esac
"""
FAKE_GROVE = """#!/bin/sh
echo "grove $*" >> "$FAKE_LOG"
test -f fixed.txt || { echo 'CI: completed (failure)'; exit 1; }
echo 'CI: completed (success)'
"""


@pytest.mark.skipif(sys.platform == "win32", reason="shell scripts stand in for gh and grove")
def test_the_built_in_flow_from_branch_to_green_ci(env, monkeypatch):
    """grove's own default tasks: an up-to-date branch, commit and push after each prompt, then a pull
    request and CI, with the agent fixing CI (pushed like any prompt) until it's green."""
    remote = env.root.parent / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "remote", "add", "origin", str(remote)], cwd=env.root, check=True)
    subprocess.run(["git", "push", "-q", "origin", "main"], cwd=env.root, check=True)
    bin_dir = env.root.parent / "fakebin"
    bin_dir.mkdir()
    for name, text in (("gh", FAKE_GH), ("grove", FAKE_GROVE)):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    log = env.root.parent / "calls.log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    # grove runs its own grove first on a task's PATH: CI is the stand-in, the rest grove's defaults as they are
    fake_ci = f"'{(bin_dir / 'grove').as_posix()}' ci-wait"
    tasks = [dataclasses.replace(t, run=fake_ci) if t.name == "Watch CI" else t for t in config.BUILTIN_TASKS]
    assert [t.run for t in config.BUILTIN_TASKS if t.name == "Watch CI"] == ["grove ci-wait"]
    config.write_tasks(env.config / "tasks.toml", tasks)

    repo, settings, path, store = setup(env)
    (path / ".can_fix").write_text("")
    (path / "feature.txt").write_text("new\n")
    actions.add_task(repo, settings, path, "prompt", "build it", start=False)
    done_adding(store, path)
    runner.run(repo.root, path)

    st = store.load(path)
    assert [(t.title, t.status) for t in st.tasks] == [
        ("Switch to the branch, up to date", "done"),
        ("build it", "done"), ("Commit", "done"), ("Push", "done"),
        ("Open pull request", "done"), ("Watch CI", "failed"),
        ("Fix: Watch CI", "done"), ("Commit", "done"), ("Push", "done"),
        ("Open pull request", "done"), ("Watch CI", "done"),
    ]
    assert not st.paused
    calls = log.read_text()
    assert calls.count("gh pr create") == 1 and "--base main" in calls  # once: the second time it's open
    assert calls.count("grove ci-wait") == 2
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True).stdout.strip()
    pushed = subprocess.run(["git", "ls-remote", str(remote), "feat"], capture_output=True, text=True).stdout
    assert pushed.startswith(head)  # the fix is pushed, so CI ran on it
    assert (path / "fixed.txt").exists()


STREAM_AGENT = """import json, os, signal, sys
ok = "AGENT_ERROR" not in sys.argv[1]
print(json.dumps({"type": "result", "subtype": "success" if ok else "error_during_execution", "is_error": not ok,
                  "duration_ms": 1000, "num_turns": 1, "result": "done" if ok else "it broke"}), flush=True)
if hasattr(signal, "SIGTERM") and os.name != "nt":
    os.kill(os.getpid(), signal.SIGTERM)  # ended after its result, like a session waiting on a background job
sys.exit(143)
"""


def test_a_prompt_claude_finished_is_done_even_if_it_was_ended_after(env):
    script = env.root.parent / "stream_agent.py"
    script.write_text(STREAM_AGENT)
    py, agent = Path(sys.executable).as_posix(), script.as_posix()
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text() + textwrap.dedent(f"""
        [agents.stream]
        label = "Stream"
        run = "'{py}' '{agent}' {{prompt}}"
        output = "claude-stream-json"
        """))
    repo = git.find_repo(env.root)
    settings = config.load_settings()
    path = actions.create_worktree(repo, settings, "feat", base="main", agent="stream")
    store = Store(repo.state_root)
    done = actions.add_task(repo, settings, path, "prompt", "do it", start=False)
    runner.run(repo.root, path)
    st = store.load(path)
    assert st.task(done.id).status == "done" and not st.paused
    log = store.log_path(path, done.id).read_text(encoding="utf-8")
    assert "✓ Claude finished" in log and "after Claude had finished: counted as done" in log

    broke = actions.add_task(repo, settings, path, "prompt", "AGENT_ERROR please", start=False)
    runner.run(repo.root, path)
    st = store.load(path)
    assert st.task(broke.id).status == "failed" and "went on" in st.task(broke.id).note  # an error it reported still fails


def test_the_queue_keeps_going_after_a_failure(env):
    """By default a failure doesn't stop the queue: you come back to all it could do, the failures marked."""
    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "shell", "exit 3", start=False)
    actions.add_task(repo, settings, path, "prompt", "the next job", start=False)
    actions.add_task(repo, settings, path, "shell", "echo fine", start=False)
    runner.run(repo.root, path)
    st = store.load(path)
    assert [t.status for t in st.tasks] == ["failed", "done", "done"]
    assert "went on with the next task" in st.tasks[0].note and not st.paused and st.fails_in_row == 0


def test_three_failures_in_a_row_pause_it(env):
    """Then something's wrong for every task (the agent signed out, offline): it doesn't run through them all."""
    repo, settings, path, store = setup(env)
    for i in range(5):
        actions.add_task(repo, settings, path, "shell", f"exit {i + 1}", start=False)
    runner.run(repo.root, path)
    st = store.load(path)
    assert [t.status for t in st.tasks] == ["failed", "failed", "failed", "pending", "pending"]
    assert st.paused and "3 failures in a row" in st.tasks[2].note


def test_a_queue_that_went_on_still_shows_its_failure(env, monkeypatch):
    from grove.web import api

    repo, settings, path, store = setup(env)
    actions.add_task(repo, settings, path, "shell", "exit 3", start=False)
    actions.add_task(repo, settings, path, "shell", "echo fine", start=False)
    runner.run(repo.root, path)
    assert [t.title for t in api.unresolved_failures(store.load(path))] == ["exit 3"]


# ---------------------------------------------------------------- the base branch moves on


def base_moved_tasks(env):
    bring = next(t for t in config.BUILTIN_TASKS if t.when == "base_moved")
    env.tasks(
        f"""
        [[task]]
        name = "commit"
        when = "after_each"
        kind = "shell"
        run = "git add -A && git commit -qm fix || true"
        [[task]]
        name = "{bring.name}"
        when = "base_moved"
        kind = "shell"
        run = '''{bring.run}'''
        on_fail = "fix"
        max_fixes = 2
        """
    )
    return bring.name


def commit(where, name, text, msg):
    (Path(where) / name).write_text(text)
    subprocess.run(["git", "add", name], cwd=where, check=True)
    subprocess.run(["git", "commit", "-qm", msg], cwd=where, check=True)


def head(where, ref="HEAD"):
    return subprocess.run(["git", "rev-parse", ref], cwd=where, check=True, capture_output=True, text=True).stdout.strip()


def test_another_merge_into_main_comes_into_the_feature(env):
    name = base_moved_tasks(env)
    repo, settings, path, store = setup(env, "search")
    commit(path, "search.txt", "search\n", "search")
    assert actions.bring_in_base(repo, settings, fetch=False) == []  # main hasn't moved: nothing to do

    commit(env.root, "login.txt", "login\n", "the login feature, merged")
    assert actions.bring_in_base(repo, settings, fetch=False) == ["search"]
    assert actions.bring_in_base(repo, settings, fetch=False) == []  # once for each new commit on main
    runner.run(repo.root, path)
    assert statuses(store, path) == [(name, "done")]
    assert actions.is_ancestor(repo, head(env.root), "refs/heads/search")
    assert (path / "login.txt").exists() and (path / "search.txt").exists()

    # a feature that has main's commits already gets nothing
    other = actions.create_worktree(repo, settings, "fresh", base="main", agent="fake")
    commit(env.root, "more.txt", "more\n", "more on main")
    subprocess.run(["git", "merge", "-q", "main"], cwd=other, check=True)
    assert actions.bring_in_base(repo, settings, fetch=False) == ["search"]


def test_merge_conflicts_go_to_the_agent(env):
    name = base_moved_tasks(env)
    commit(env.root, "page.txt", "start\n", "a page")
    repo, settings, path, store = setup(env, "redesign")
    commit(path, "page.txt", "redesigned\n", "redesign")
    commit(env.root, "page.txt", "fixed on main\n", "a fix on main")
    # the agent, as far as this test goes: keeps both sides and marks the file resolved
    (path / ".fix.sh").write_text("printf 'redesigned, with the fix\\n' > page.txt && git add page.txt\n")

    assert actions.bring_in_base(repo, settings, fetch=False) == ["redesign"]
    runner.run(repo.root, path)
    st = store.load(path)
    assert [(t.title, t.status) for t in st.tasks] == [
        (name, "failed"),
        (f"Fix: {name}", "done"),
        ("commit", "done"),  # concludes the merge
        (name, "done"),  # and bringing it in again finds it done
    ]
    assert "Merge conflicts with main" in st.tasks[1].text and "page.txt" in st.tasks[1].text
    assert (path / "page.txt").read_text() == "redesigned, with the fix\n"
    assert actions.is_ancestor(repo, head(env.root), "refs/heads/redesign")
    assert not st.paused


def test_a_new_builtin_task_is_offered_once(env):
    env.tasks(
        """
        [[task]]
        name = "mine"
        when = "at_end"
        kind = "shell"
        run = "echo mine"
        """
    )
    config.ensure_user_files()
    config.offer_new_tasks()
    names = [t.name for t in config.load_default_tasks(None)]
    assert names == ["mine", "Bring in the base branch"]
    env.tasks(  # you delete it: it stays gone
        """
        [[task]]
        name = "mine"
        when = "at_end"
        kind = "shell"
        run = "echo mine"
        """
    )
    config.offer_new_tasks()
    assert [t.name for t in config.load_default_tasks(None)] == ["mine"]
