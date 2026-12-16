import time


from grove import chats
from grove.chats import Chat, Chats
from grove.config import Agent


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


FAKE_CLAUDE = """
import sys, time
if "--resume" in sys.argv:
    print("No conversation found with session ID: " + sys.argv[-1])
    sys.exit(1)
print("started " + sys.argv[-1], flush=True)
time.sleep(30)
"""


