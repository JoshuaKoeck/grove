"""✨ Recommendations: the agent suggests default tasks and settings; nothing changes until you apply them.
And the agent's Markdown in the output tab."""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from grove import approvals, chats, config, git, recommend
from grove.config import load_settings

ANSWER = """I looked at **package.json** and the CI workflow.

```json
{"suggestions": [
 {"type": "task", "name": "Install dependencies", "when": "on_create", "kind": "shell", "run": "pnpm install",
  "why": "pnpm-lock.yaml is here."},
 {"type": "task", "name": "Test", "when": "after_each", "kind": "shell", "run": "pnpm test", "on_fail": "fix",
  "why": "package.json has a test script and CI runs it."},
 {"type": "setting", "name": "branch_prefix", "value": "feature/", "why": "Every branch starts with feature/."},
 {"type": "setting", "name": "default_access", "value": "all", "why": "So I can do more."}
]}
```"""

# Speaks `claude -p ... --output-format stream-json`: writes down how it was run, reads a file, answers.
STREAM_AGENT = textwrap.dedent(
    """
    import json, os, sys
    with open(os.environ["AGENT_ARGS"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    answer = open(os.environ["AGENT_ANSWER"]).read()
    def ev(d): print(json.dumps(d), flush=True)
    ev({"type": "system", "subtype": "init", "session_id": "abcd1234", "model": "fake"})
    ev({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "package.json"}}]}})
    ev({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
    ev({"type": "result", "subtype": "success", "result": answer, "duration_ms": 1200, "num_turns": 2})
    """
)


@pytest.fixture
def stream(env, tmp_path, monkeypatch):
    """The default agent speaks Claude Code's stream and takes {access}, with a read-only level."""
    script = tmp_path / "stream_agent.py"
    script.write_text(STREAM_AGENT)
    answer = tmp_path / "answer.txt"
    answer.write_text(ANSWER)
    args = tmp_path / "args.jsonl"
    monkeypatch.setenv("AGENT_ARGS", str(args))
    monkeypatch.setenv("AGENT_ANSWER", str(answer))
    py, sc = Path(sys.executable).as_posix(), script.as_posix()
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text().replace('default_agent = "fake"', 'default_agent = "stream"') + textwrap.dedent(
        f"""
        [agents.stream]
        label = "Streamy"
        interactive = "true"
        run = "'{py}' '{sc}' {{prompt}} {{access}}"
        access_ask = "--ask"
        access_auto = "--auto"
        access_all = "--all"
        access_read = "--read-only --no-bash"
        output = "claude-stream-json"
        """
    ))

    class S:
        def calls(self):
            return [json.loads(line) for line in args.read_text().splitlines()] if args.exists() else []

        def answer(self, text):
            answer.write_text(text)

    return S()


# ---------------------------------------------------------------- reading what the agent says


def test_the_last_json_block_is_the_answer():
    assert recommend.parse('x ```json\n{"suggestions": [{"a": 1}]}\n``` y ```json\n{"suggestions": []}\n```') == []
    assert recommend.parse('Here: {"suggestions": [{"type": "task"}]} done') == [{"type": "task"}]
    assert recommend.parse("no json here") is None
    assert recommend.parse('```json\n{"suggestions": "nope"}\n```') is None


def test_only_what_grove_takes_and_what_changes_something(env):
    env.tasks(
        """
        [[task]]
        name = "Commit"
        when = "after_each"
        kind = "shell"
        run = "git commit -am x"
        """
    )
    repo = git.find_repo(env.root)
    found, skipped = recommend.check(
        [
            {"type": "setting", "name": "default_access", "value": "all"},  # its own access: never
            {"type": "setting", "name": "branch_prefix", "value": "a\nb"},
            {"type": "setting", "name": "autostart", "value": "true", "why": "w"},  # off now (conftest)
            {"type": "task", "name": "Commit", "when": "after_each", "kind": "shell", "run": "git commit -am x"},
            {"type": "task", "name": "Commit", "when": "after_each", "kind": "shell", "run": "git commit -m '$GROVE_TASK'"},
            {"type": "task", "name": "Lint", "when": "sometimes", "run": "ruff check"},
            {"type": "task", "name": "Gone", "enabled": False},  # turning off one there isn't
        ],
        repo,
        load_settings(),
    )
    assert [s.title() for s in found] == ["Setting: autostart = on", "After each task: Commit  (replaces yours)"]
    assert found[0].value is True and found[1].replaces.run == "git commit -am x"
    assert any("default_access" in s for s in skipped) and any("Lint" in s for s in skipped)
    assert any("branch_prefix" in s for s in skipped)


def test_applying_writes_this_repos_tasks_and_your_settings(env):
    repo = git.find_repo(env.root)
    found, _ = recommend.check(
        [
            {"type": "task", "name": "Test", "when": "after_each", "kind": "shell", "run": "pnpm test", "on_fail": "fix"},
            {"type": "setting", "name": "branch_prefix", "value": 'we "quote"/'},
        ],
        repo,
        load_settings(),
    )
    recommend.apply(repo, found)
    tasks = config.read_tasks(config.repo_tasks_path(repo.state_root), "repo")
    assert [(t.name, t.run, t.on_fail) for t in tasks] == [("Test", "pnpm test", "fix")]
    assert config.read_tasks(config.global_tasks_path(), "global") == []  # yours stay as they are
    assert load_settings().branch_prefix == 'we "quote"/'  # escaped in TOML


def test_the_agent_looks_read_only(env):
    s = load_settings()  # the built-in agents, with the user's fake one
    claude = s.agents["claude"]
    argv, stdin = recommend.command(claude, "look")
    assert stdin is None and argv[:3] == ["claude", "-p", "look"]
    assert "--permission-mode" in argv and argv[argv.index("--permission-mode") + 1] == "default"
    assert "Bash,Edit,Write,MultiEdit,NotebookEdit" in argv and "bypassPermissions" not in argv
    assert "sandbox_mode=read-only" in recommend.command(s.agents["codex"], "look")[0]
    assert recommend.command(s.agents["opencode"], "look")[0][-3:] == ["--agent", "plan", "look"]
    assert recommend.command(s.agents["fake"], "look") is None  # a run line of its own: grove can't tell


def test_asking_the_agent(env, stream):
    repo = git.find_repo(env.root)
    lines = []
    found, skipped, error = recommend.Asking(repo, load_settings(), on_line=lines.append).run()
    assert error == ""
    assert [s.title() for s in found] == [
        "When a worktree is made: Install dependencies",
        "After each task: Test",
        'Setting: branch_prefix = "feature/"',
    ]
    assert any("default_access" in s for s in skipped)
    assert any("package.json" in line for line in lines)  # what it's doing, as it goes
    (argv,) = stream.calls()
    assert argv[-2:] == ["--read-only", "--no-bash"] and "grove" in argv[0] and "default tasks" in argv[0]

    stream.answer("I couldn't find anything.")
    found, _, error = recommend.Asking(repo, load_settings()).run()
    assert found == [] and "no suggestions" in error


# ---------------------------------------------------------------- an agent suggests (MCP)


def mcp(repo_root, wt, *task):
    proc = subprocess.Popen(
        [sys.executable, "-m", "grove", "_approve", str(repo_root), str(wt), *task],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )

    def call(i, method, params=None):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}) + "\n")
        proc.stdin.flush()
        return json.loads(proc.stdout.readline())["result"]

    return proc, call


def test_an_agent_in_a_chat_suggests(env):
    repo = git.find_repo(env.root)
    proc, call = mcp(env.root, env.root)
    try:
        call(1, "initialize", {"protocolVersion": "2025-06-18"})
        assert [t["name"] for t in call(2, "tools/list")["tools"]] == ["settings", "suggest_settings", "show"]  # no approve
        text = call(3, "tools/call", {"name": "settings", "arguments": {}})["content"][0]["text"]
        assert "Default tasks" in text and "branch_prefix" in text
        reply = call(4, "tools/call", {"name": "suggest_settings", "arguments": {"suggestions": [
            {"type": "task", "name": "Test", "when": "after_each", "kind": "shell", "run": "npm test", "why": "w"},
            {"type": "setting", "name": "default_access", "value": "all", "why": "more"},
        ]}})
        text = reply["content"][0]["text"]
        assert "Nothing changes until they apply them" in text and "default_access" in text and not reply["isError"]
    finally:
        proc.stdin.close()
        proc.wait(10)
    pending = recommend.load_pending(repo, load_settings())
    assert [s.title() for s in pending.suggestions] == ["After each task: Test"]
    assert load_settings().agents and config.read_tasks(config.repo_tasks_path(repo.state_root), "repo") == []


def test_chats_and_queued_runs_get_the_settings_tools(env):
    args = approvals.chat_args(Path("/r"), Path("/r/wt"))
    server = json.loads(args[1])["mcpServers"]["grove"]["args"]
    assert args[0] == "--mcp-config" and server[-2:] == [str(Path("/r")), str(Path("/r/wt"))]
    assert args[2:] == ["--allowedTools", *approvals.ALLOWED]
    run = approvals.claude_args(Path("/r"), Path("/r/wt"), "t1")
    assert run[-len(approvals.ALLOWED) - 1:] == ["--allowedTools", *approvals.ALLOWED]  # suggesting and showing need no asking
    claude = load_settings().agents["claude"]
    chat = chats.Chat(id="c1", name="Claude Code", agent="claude", session="1111")
    assert chats.command(claude, chat, args)[-4:] == args[-4:]


# ---------------------------------------------------------------- in grove


# ---------------------------------------------------------------- Markdown in the output tab


