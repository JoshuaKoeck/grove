import sys
import time
from pathlib import Path

import pytest

from grove import chats, git, term
from grove.chats import Chat, Chats
from grove.config import Agent
from grove.tui.app import GroveApp
from grove.tui.screens import ChatScreen
from grove.tui.widgets import ChatRow

async def wait_for(pilot, cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        await pilot.pause(0.1)
        if cond():
            return True
    return False


async def click(pilot, selector, **kw):
    """Click once the target is laid out (a slow machine can be late)."""

    def ready():
        try:
            return pilot.app.screen.query_one(selector).region.area > 0
        except Exception:
            return False

    assert await wait_for(pilot, ready), f"{selector} never appeared"
    await pilot.pause()
    await pilot.click(selector, **kw)


CLAUDE = Agent("claude", "Claude Code", "claude", "claude --continue", "", "",
               chat_start="--session-id {session}", chat_resume="--resume {session}")
CODEX = Agent("codex", "Codex", "codex", "codex resume --last", "", "")


def test_chat_list_round_trip(tmp_path):
    store = Chats(tmp_path / "state")
    assert store.list() == []
    a = store.add("", "claude", fallback="Claude Code")
    b = store.add("", "claude", fallback="Claude Code")
    c = store.add("  notes ", "codex")
    assert [x.name for x in store.list()] == ["Claude Code", "Claude Code 2", "notes"]
    assert a.session and a.session != b.session and a.opened == 0

    store.opened(a.id)
    assert store.get(a.id).opened > 0
    store.update(a.id, "release", "claude")
    assert store.get(a.id).name == "release" and store.get(a.id).session == a.session

    # moving a chat to another agent, or asking for a new conversation, starts over
    store.update(b.id, "", "codex")
    assert store.get(b.id).agent == "codex" and store.get(b.id).session != b.session
    old = store.get(a.id).session
    store.new_conversation(a.id)
    assert store.get(a.id).session != old and store.get(a.id).opened == 0

    store.remove(c.id)
    assert [x.id for x in store.list()] == [a.id, b.id]


def test_claude_chats_keep_their_own_conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    chat = Chat(id="x", name="c", agent="claude", session="1111-2222", created=time.time())

    # first open: start a conversation with grove's id for it
    assert chats.command(CLAUDE, chat) == ["claude", "--session-id", "1111-2222"]

    # opened before on a new machine, where Claude Code hasn't saved anything anywhere yet (only signed
    # in, or trusted the folder): there's nothing to resume, so start it again
    chat.opened = time.time()
    assert not (tmp_path / "claude").exists()
    assert chats.command(CLAUDE, chat) == ["claude", "--session-id", "1111-2222"]

    # opened before, but Claude never saved it (only /mcp, nothing said): start it again
    (tmp_path / "claude" / "projects" / "-repo").mkdir(parents=True)
    chat.opened = time.time()
    assert chats.command(CLAUDE, chat) == ["claude", "--session-id", "1111-2222"]

    # saved: reopen that conversation
    (tmp_path / "claude" / "projects" / "-repo" / "1111-2222.jsonl").write_text("{}\n")
    assert chats.command(CLAUDE, chat) == ["claude", "--resume", "1111-2222"]


def test_other_agents_start_fresh_then_continue(tmp_path):
    chat = Chat(id="x", name="c", agent="codex", session="s", created=time.time())
    assert chats.command(CODEX, chat) == ["codex"]
    chat.opened = time.time()
    assert chats.command(CODEX, chat) == ["codex", "resume", "--last"]


async def test_chats_in_the_sidebar(env):
    repo = git.find_repo(env.root)
    app = GroveApp(repo)
    opened: list[tuple[list[str], str]] = []
    app.open_interactive = lambda argv, cwd, label, key=None: opened.append((argv, label))  # type: ignore[method-assign]
    async with app.run_test(size=(140, 40)) as pilot:
        # with no chats yet, one row for the default agent stands in for the first
        assert await wait_for(pilot, lambda: len(app.query(ChatRow)) == 1)
        assert app.query(ChatRow).first().chat_id is None

        await click(pilot, "#chat-first", offset=(4, 0))
        assert await wait_for(pilot, lambda: len(opened) == 1)
        assert opened[-1] == (["true"], "Fake")
        first = app.chats.list()[0]
        assert await wait_for(pilot, lambda: bool(app.query(f"#chat-{first.id}")))

        # a second chat from the + button
        await click(pilot, "#btn-add-chat")
        assert await wait_for(pilot, lambda: isinstance(app.screen, ChatScreen))
        app.screen.query_one("#chat-name").value = "mcp setup"
        await click(pilot, "#open")
        assert await wait_for(pilot, lambda: len(opened) == 2)
        assert [c.name for c in app.chats.list()] == ["Fake", "mcp setup"]
        assert opened[-1][1] == "Fake · mcp setup"
        second = app.chats.list()[1]
        assert await wait_for(pilot, lambda: bool(app.query(f"#chat-{second.id}")))

        # the ⋯ at the end of a row: its options. Remove it
        width = app.query_one(f"#chat-{second.id}").size.width
        await click(pilot, f"#chat-{second.id}", offset=(width - 2, 0))
        assert await wait_for(pilot, lambda: isinstance(app.screen, ChatScreen))
        await click(pilot, "#remove")
        assert await wait_for(pilot, lambda: len(app.query(ChatRow)) == 1)
        assert [c.name for c in app.chats.list()] == ["Fake"]

        # "c" reopens the chat used last
        await pilot.press("c")
        assert await wait_for(pilot, lambda: len(opened) == 3)
        assert opened[-1][1] == "Fake"


FAKE_CLAUDE = """
import sys, time
if "--resume" in sys.argv:
    print("No conversation found with session ID: " + sys.argv[-1])
    sys.exit(1)
print("started " + sys.argv[-1], flush=True)
time.sleep(30)
"""


@pytest.mark.skipif(not term.supported(), reason="no pseudo-terminal support here")
async def test_a_chat_with_nothing_saved_starts_afresh(env, tmp_path):
    """Resuming a conversation Claude Code never saved fails: grove starts the chat fresh instead."""
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE_CLAUDE)
    py = Path(sys.executable).as_posix()
    cfg = env.config / "config.toml"
    cfg.write_text(cfg.read_text() + f"""
[agents.fc]
label = "FC"
interactive = "'{py}' '{script.as_posix()}'"
resume = "true"
run = "true {{prompt}}"
run_continue = "true {{prompt}}"
chat_start = "--session-id {{session}}"
chat_resume = "--resume {{session}}"
""")
    app = GroveApp(git.find_repo(env.root))
    chat = app.chats.add("c", "fc")
    app.chats.opened(chat.id)  # opened before: grove would resume it
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.5)
        app.open_chat(chat.id)

        def fresh():
            view = app.terms.get(f"chat:{chat.id}")
            now = app.chats.get(chat.id)
            return bool(view and view.session and now.session != chat.session
                        and f"started {now.session}" in view.session.text())

        deadline = time.time() + 15
        while time.time() < deadline and not fresh():
            await pilot.pause(0.2)
        assert fresh()
        for view in app.terms.values():
            view.terminate()
