"""grove in your browser: the server and its key, the API the page uses (features from a name, the
queue, changes, settings, repositories), what changed (server-sent events), and terminals over a
websocket."""

import base64
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from grove import term
from conftest import Client
from grove.web import render, server, ws
from grove.web.api import commits_since
from grove.web.terms import Terms


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


def wait_for(check, timeout=20.0, step=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = check()
        if got:
            return got
        time.sleep(step)
    raise AssertionError("waited too long")


def repo_id(c: Client) -> str:
    return c.get("state")["repo"]["id"]


# ---------------------------------------------------------------- the key


def test_the_key_and_the_page(app):
    anon = Client(app, cookie=False)
    status, _, body = anon.request("GET", "/")
    assert status == 403 and b"grove url" in body
    assert anon.request("GET", "/api/state")[0] == 403
    assert anon.request("GET", "/api/ping")[2] == b"grove"  # how `grove` finds the one that's running

    status, hdrs, _ = anon.request("GET", f"/?k={app.key}")
    assert status == 302 and hdrs["location"] == ["/"]
    assert any(c.startswith(f"grove_key_{app.port}={app.key};") and "HttpOnly" in c and "SameSite=Lax" in c
               for c in hdrs["set-cookie"])  # its own name: two groves on localhost don't sign each other out
    status, _, body = anon.request("GET", "/?k=wrong")
    assert status == 403 and b"isn't this grove's key" in body and b'<form action="/"' in body
    link = quote(f"http://localhost:{app.port}/?k={app.key}")  # the whole link, pasted on that page
    assert anon.request("GET", f"/?k={link}")[0] == 302
    old = Client(app, cookie=False)
    old.cookie = f"grove_key={app.key}"  # set by a grove before the cookie had the port in its name
    assert old.request("GET", "/")[0] == 200
    old.cookie = f"grove_key_{app.port + 2}={app.key}"  # another grove's cookie isn't this one's
    assert old.request("GET", "/")[0] == 403

    c = Client(app)
    status, _, body = c.request("GET", "/")
    assert status == 200 and b"<title>grove</title>" in body
    for path in ("/static/app.js", "/static/app.css", "/static/vendor/xterm.js", "/static/vendor/addon-webgl.js"):
        assert c.request("GET", path)[0] == 200, path
    assert c.request("GET", "/static/../server.py")[0] == 404

    # installing grove as an app: the manifest and icons without the key (browsers may fetch them without
    # cookies), and the key in where the app starts only for whoever has it
    status, hdrs, body = anon.request("GET", "/static/manifest.webmanifest")
    assert status == 200 and hdrs["content-type"] == ["application/manifest+json"]
    m = json.loads(body)
    assert m["start_url"] == "/" and m["display"] == "standalone" and app.key not in body.decode()
    assert {i["sizes"] for i in m["icons"]} >= {"192x192", "512x512"}
    for icon in ("icon-192.png", "icon-512.png", "icon-180.png"):
        status, hdrs, body = anon.request("GET", f"/static/{icon}")
        assert status == 200 and body.startswith(b"\x89PNG") and hdrs["content-type"] == ["image/png"], icon
    assert anon.request("GET", "/static/app.js")[0] == 403  # the rest still needs the key
    assert json.loads(c.request("GET", "/static/manifest.webmanifest")[2])["start_url"] == f"/?k={app.key}"

    info = server.read_info()
    assert info["key"] == app.key and info["port"] == app.port and info["preview_port"] == app.preview.port
    assert server.running()["pid"] == os.getpid()
    assert oct(server.info_path().stat().st_mode & 0o777) == "0o600" or os.name == "nt"


def test_actions_only_from_groves_page(app):
    c = Client(app)
    body = json.dumps({"name": "branch_prefix", "value": "x/"})
    for headers in ({}, {"X-Grove": "1", "Origin": "https://evil.example"}, {"Origin": f"http://localhost:{app.port}"}):
        status, _, raw = c.request("POST", "/api/settings/set", json.loads(body), headers)
        assert status == 403, headers
    assert "branch_prefix" not in (Path(os.environ["GROVE_CONFIG_DIR"]) / "config.toml").read_text()
    status, data = c.post("nothing/here", ok=False)
    assert status == 400 and "error" in data


# ---------------------------------------------------------------- features, from a name


def test_a_feature_from_a_name_gets_its_branch_here_and_on_the_remote(env, app, tmp_path):
    origin = tmp_path / "origin.git"
    sh(tmp_path, "git", "init", "-q", "--bare", str(origin))
    sh(env.root, "git", "remote", "add", "origin", str(origin))
    sh(env.root, "git", "push", "-q", "-u", "origin", "main")
    c = Client(app)
    rid = repo_id(c)

    made = c.post("feature/new", repo=rid, name="Login page redesign", tasks=["Make the form"])
    assert made["branch"] == "login-page-redesign"
    wt = made["wt"]
    feature = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["key"] == wt)
    assert feature["name"] == "Login page redesign" and feature["branch"] == "login-page-redesign"
    assert not feature["main"] and Path(feature["path"]).is_dir()
    assert [t["text"] for t in feature["tasks"] if not t["auto"]] == ["Make the form"]
    assert "login-page-redesign" in sh(env.root, "git", "branch", "--list")

    wait_for(lambda: "login-page-redesign" in sh(origin, "git", "branch", "--list"))
    wait_for(lambda: any("on origin too" in n["text"] for n in c.get("state", repo=rid)["notices"]))
    upstream = sh(feature["path"], "git", "rev-parse", "--abbrev-ref", "@{upstream}").strip()
    assert upstream == "origin/login-page-redesign"

    c.post("settings/set", name="branch_prefix", value="me/")
    assert c.post("feature/new", repo=rid, name="Second one!", push=False)["branch"] == "me/second-one"
    assert "me/second-one" not in sh(origin, "git", "branch", "--list")
    status, data = c.post("feature/new", ok=False, repo=rid, name="  ")
    assert status == 400 and "name" in data["error"]

    info = c.post("feature/info", repo=rid, wt=wt)
    assert info == {**info, "changed": 0, "remote": "origin", "branch": "login-page-redesign"}
    c.post("feature/remove", repo=rid, wt=wt, delete_branch=True, delete_remote=True)
    assert not Path(feature["path"]).exists()
    wait_for(lambda: "login-page-redesign" not in sh(origin, "git", "branch", "--list"))
    assert "login-page-redesign" not in sh(env.root, "git", "branch", "--list")


def test_a_feature_without_a_remote_stays_here(env, app):
    c = Client(app)
    rid = repo_id(c)
    made = c.post("feature/new", repo=rid, name="Offline")
    state = c.get("state", repo=rid)
    assert state["repo"]["remote"] == ""
    assert any(f["key"] == made["wt"] for f in state["repo"]["features"])

    # removing it: commits only on its branch are counted, so the page keeps the branch for them
    wt = next(f for f in state["repo"]["features"] if f["key"] == made["wt"])
    assert c.post("feature/info", repo=rid, wt=wt["key"])["only_here"] == 0
    for cmd in (["git", "commit", "-q", "--allow-empty", "-m", "one"], ["git", "commit", "-q", "--allow-empty", "-m", "two"]):
        subprocess.run(cmd, cwd=wt["path"], check=True, capture_output=True)
    assert c.post("feature/info", repo=rid, wt=wt["key"])["only_here"] == 2
    subprocess.run(["git", "branch", "-q", "keep", wt["branch"]], cwd=env.root, check=True)  # on another branch too
    assert c.post("feature/info", repo=rid, wt=wt["key"])["only_here"] == 0


# ---------------------------------------------------------------- the queue, its output and changes


def test_the_queue_its_output_and_what_it_changed(env, app):
    c = Client(app)
    rid = repo_id(c)
    main = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])
    wt = main["key"]
    c.post("task/add", repo=rid, wt=wt, kind="shell", text="printf 'x\\n' > out.txt && echo made-it")
    c.post("queue/run", repo=rid, wt=wt)
    done = wait_for(lambda: next((f for f in c.get("state", repo=rid)["repo"]["features"]
                                  if f["key"] == wt and f["done"] == f["total"] and not f["alive"]), None))
    task = done["tasks"][-1]
    assert task["status"] == "done" and task["kind"] == "shell"

    log = c.get("log", repo=rid, wt=wt, task=task["id"], offset=0)
    text = " ".join(" ".join(i.get("text", [])) for i in log["items"])
    assert "made-it" in text and log["offset"] == log["size"]
    assert c.get("log", repo=rid, wt=wt, task=task["id"], offset=log["offset"])["items"] == []

    changes = c.get("changes", repo=rid, wt=wt)
    assert any(r["key"] == f"task:{task['id']}" for r in changes["ranges"])
    assert [f["path"] for f in changes["files"]] == ["out.txt"]
    diff = c.get("diff", repo=rid, wt=wt, pick=changes["picked"], file="out.txt")["diff"]
    assert "+x" in diff

    c.post("task/op", repo=rid, wt=wt, id=task["id"], op="remove")
    assert all(t["id"] != task["id"] for t in c.get("state", repo=rid)["repo"]["features"][0]["tasks"])


def test_the_box_sends_a_prompt_or_with_an_exclamation_mark_a_command(env, app):
    """One box under the conversation, as in Claude Code: what you type goes to the agent, a line with
    ! in front runs in a shell."""
    c = Client(app)
    rid = repo_id(c)
    main = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])
    c.post("queue/pause", repo=rid, wt=main["key"])
    for text in ("!npm test", "Fix the cart", "  ! ls -la  "):
        c.post("task/add", repo=rid, wt=main["key"], text=text)
    tasks = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])["tasks"]
    assert [(t["kind"], t["text"]) for t in tasks[-3:]] == [("shell", "npm test"), ("prompt", "Fix the cart"), ("shell", "ls -la")]


def test_what_the_tabs_beside_the_conversation_have(env, app):
    """Changes, Preview and Files show once they have something: the page is told what each has."""
    c = Client(app)
    rid = repo_id(c)
    made = c.post("feature/new", repo=rid, name="Counted")
    f = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["key"] == made["wt"])
    assert (f["commits"], f["pages"], f["files"]) == (0, 0, 0)
    base = sh(env.root, "git", "rev-parse", "HEAD").strip()
    assert commits_since(Path(f["path"]), base) == 0
    sh(f["path"], "git", "commit", "-q", "--allow-empty", "-m", "one")
    assert commits_since(Path(f["path"]), base) == 1
    assert commits_since(Path(f["path"]), "") == 0


def test_the_model_toggle(env, app):
    """A feature's model and effort: ones its agent offers, or the agent's own; a new agent starts on its own."""
    c = Client(app)
    rid = repo_id(c)
    main = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])
    body = {"repo": rid, "wt": main["key"]}
    agents = {a["key"]: a for a in c.get("state")["agents"]}
    assert agents["claude"]["pick_model"] and agents["claude"]["pick_effort"]
    assert not agents["fake"]["pick_model"] and not agents["fake"]["pick_effort"]
    offered = c.get("models", agent="claude")
    assert [m["id"] for m in offered["models"]] == ["fable", "opus", "sonnet", "haiku"]
    assert offered["efforts"] == ["low", "medium", "high", "xhigh", "max"] == offered["models"][1]["efforts"]

    for what, value in (("model", "opus"), ("effort", "high")):  # the fake agent offers none
        status, _ = c.post(f"feature/{what}", ok=False, **{what: value}, **body)
        assert status == 400
    c.post("feature/agent", agent="claude", **body)
    c.post("feature/model", model="opus", **body)
    c.post("feature/effort", effort="high", **body)
    here = lambda: next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["key"] == main["key"])
    assert (here()["model"], here()["effort"]) == ("opus", "high")
    status, _ = c.post("feature/model", ok=False, model="gpt-9", **body)
    assert status == 400 and here()["model"] == "opus"
    status, _ = c.post("feature/effort", ok=False, effort="ultra", **body)
    assert status == 400 and here()["effort"] == "high"
    c.post("feature/model", model="", **body)  # back to Claude Code's default: it has that effort too
    assert (here()["model"], here()["effort"]) == ("", "high")
    c.post("feature/model", model="haiku", **body)
    c.post("feature/agent", agent="fake", **body)  # another agent: its own default
    assert (here()["model"], here()["effort"]) == ("", "")


def test_the_page_hears_of_changes(app):
    c = Client(app)
    with socket.create_connection(("127.0.0.1", app.port), timeout=10) as s:
        s.sendall(f"GET /api/events HTTP/1.1\r\nHost: localhost\r\nCookie: {c.cookie}\r\n\r\n".encode())
        got = s.recv(4096).decode()
        while "data:" not in got:
            got += s.recv(4096).decode()
        assert "text/event-stream" in got
        first = int(got.rsplit("data:", 1)[1].split()[0])
        c.post("settings/set", name="notify", value=True)
        deadline = time.time() + 10
        while f"data: {first + 1}" not in got and time.time() < deadline:
            got += s.recv(4096).decode()
        assert any(f"data: {n}" in got for n in range(first + 1, first + 5))


# ---------------------------------------------------------------- settings and repositories


def test_settings_from_the_page(env, app):
    c = Client(app)
    c.post("settings/set", name="branch_prefix", value="grove/")
    c.post("settings/set", name="autostart", value=True)
    text = (env.config / "config.toml").read_text()
    assert 'branch_prefix = "grove/"' in text and "autostart = true" in text
    assert c.get("state")["settings"]["branch_prefix"] == "grove/"
    for name, value in (("autostart", "yes"), ("default_agent", "nobody"), ("agents", "x")):
        status, data = c.post("settings/set", ok=False, name=name, value=value)
        assert status == 400, name
    status, data = c.post("settings/config", ok=False, text="not = [toml")
    assert status == 400 and "TOML" in data["error"]
    assert 'branch_prefix = "grove/"' in (env.config / "config.toml").read_text()  # left as it was


def test_adding_and_removing_repositories(env, app, tmp_path):
    c = Client(app)
    plain = tmp_path / "notes"
    plain.mkdir()
    assert c.post("repo/add", path=str(plain))["confirm_init"] == str(plain.resolve())
    added = c.post("repo/add", path=str(plain), init=True)["repo"]
    assert (plain / ".git").is_dir()
    repos = c.get("state", repo=added)["repos"]
    assert {r["name"] for r in repos} == {env.root.name, "notes"}
    c.post("repo/remove", repo=added)
    assert [r["name"] for r in c.get("state")["repos"]] == [env.root.name]
    assert (plain / ".git").is_dir()  # only out of grove's list
    browse = c.get("browse", path=str(tmp_path))
    assert any(d["name"] == env.root.name and d["repo"] for d in browse["dirs"])


# ---------------------------------------------------------------- terminals, over a websocket


def test_the_websocket_handshake_is_rfc_6455():
    assert ws.accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


class Socket:
    """A websocket client, as a browser is one: masked frames out."""

    def __init__(self, port: int, path: str, cookie: str, origin: str) -> None:
        self.s = socket.create_connection(("127.0.0.1", port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET {path} HTTP/1.1\r\nHost: localhost:{port}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                        f"Origin: {origin}\r\nCookie: {cookie}\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.s.recv(1)
        self.status = int(head.split()[1])
        assert self.status != 101 or ws.accept_key(key).encode() in head

    def _read(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = self.s.recv(n - len(out))
            if not chunk:
                raise EOFError
            out += chunk
        return out

    def recv(self) -> tuple[int, bytes]:
        b0, b1 = self._read(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        return b0 & 0x0F, self._read(n)

    def send(self, text: str) -> None:
        data, mask = text.encode(), os.urandom(4)
        head = bytes([0x81]) + (bytes([0x80 | len(data)]) if len(data) < 126 else bytes([0x80 | 126]) + struct.pack(">H", len(data)))
        self.s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def until(self, needle: bytes, timeout: float = 15) -> bytes:
        seen = b""
        deadline = time.time() + timeout
        while needle not in seen:
            assert time.time() < deadline, seen[-500:]
            op, data = self.recv()
            if op == 2:
                seen += data
        return seen

    def close(self) -> None:
        self.s.close()


@pytest.mark.skipif(not term.supported(), reason="no pseudo-terminal support here")
def test_a_terminal_in_the_page(env, app):
    c = Client(app)
    rid = repo_id(c)
    main = next(f for f in c.get("state", repo=rid)["repo"]["features"] if f["main"])
    tid = c.post("term/open", repo=rid, wt=main["key"], kind="shell")["term"]
    assert c.post("term/open", repo=rid, wt=main["key"], kind="shell")["term"] == tid  # the same one, again
    origin = f"http://localhost:{app.port}"

    assert Socket(app.port, f"/api/pty/{tid}", c.cookie, "https://evil.example").status == 403
    assert Socket(app.port, f"/api/pty/{tid}", "", origin).status == 403
    assert Socket(app.port, "/api/pty/nope", c.cookie, origin).status == 404

    s = Socket(app.port, f"/api/pty/{tid}?rows=20&cols=77", c.cookie, origin)
    assert s.status == 101
    op, hello = s.recv()
    assert op == 1 and json.loads(hello)["hello"]["id"] == tid
    s.send("0" + ("echo $((40+2))-$TERM-start=$GROVE_START; tput cols\r" if os.name != "nt" else "echo 42-ok\r"))
    out = s.until(b"42-")
    if os.name != "nt":
        out += s.until(b"77")
        assert b"42-xterm-256color-start=0" in out  # and no Alf login hook (GROVE_START=0)
        s.send("1" + json.dumps({"rows": 30, "cols": 91}))
        time.sleep(0.2)
        s.send("0tput cols\r")
        s.until(b"91")
    s.close()

    again = Socket(app.port, f"/api/pty/{tid}", c.cookie, origin)  # a reload: what it printed, then live
    kinds = []
    replay = b""
    while True:
        op, data = again.recv()
        kinds.append(json.loads(data).keys() if op == 1 else "output")
        if op == 2:
            replay += data
        if op == 1 and "live" in json.loads(data):
            break
    assert b"42-" in replay and list(kinds[0]) == ["hello"]
    again.send("0exit\r")
    while True:
        op, data = again.recv()
        if op == 1 and "exit" in json.loads(data):
            assert json.loads(data) == {"exit": 0, "alive": False}
            break
    again.close()
    info = next(t for t in c.get("state")["terms"] if t["id"] == tid)
    assert not info["alive"] and info["exit_code"] == 0
    c.post("term/close", term=tid)
    assert all(t["id"] != tid for t in c.get("state")["terms"])


@pytest.mark.skipif(not term.supported(), reason="no pseudo-terminal support here")
def test_a_program_runs_in_a_session(tmp_path):
    out: list[bytes] = []
    ended = threading.Event()
    code = "import shutil,sys; print('cols', shutil.get_terminal_size().columns); print(sys.stdin.readline().strip()[::-1])"
    s = term.Session([sys.executable, "-c", code], str(tmp_path), rows=10, cols=66,
                     on_output=out.append, on_exit=lambda c: ended.set())
    wait_for(lambda: b"cols 66" in b"".join(out))
    s.write("olleh\r")
    assert ended.wait(15)
    assert b"hello" in b"".join(out) and s.exit_code == 0 and not s.alive


@pytest.mark.skipif(not term.supported(), reason="no pseudo-terminal support here")
def test_grove_terminals_do_not_start_grove_again(tmp_path):
    """An Alf computer's ~/.bashrc starts grove on login unless GROVE_START=0: not in grove's own terminals."""
    code = "import os; print('start=' + os.environ.get('GROVE_START', 'unset'))"
    terms = Terms()
    for env in (None, {**os.environ, "GROVE_START": "1"}):
        t = terms.open(f"k{env is None}", [sys.executable, "-c", code], tmp_path, "check", "shell", env=env)
        wait_for(lambda: not t.alive)
        assert "start=0" in t.text() and t.exit_code == 0


# ---------------------------------------------------------------- what the Output tab draws


def test_colors_and_progress_bars_in_the_output():
    html = render.ansi_html("\x1b[1;32mok\x1b[0m <b>")
    assert html.startswith("<span") and ">ok</span>" in html and html.endswith(" &lt;b&gt;")
    assert render.ansi_html("10%\r50%\r100%") == "100%"
    assert "<script" not in render.ansi_html("<script>alert(1)</script>")


def test_markdown_in_the_output():
    html = render.markdown_html("# Title\n\n**bold** <img src=x onerror=alert(1)> [x](javascript:alert(1))\n\n```py\nx = 1\n```\n")
    assert "<h1>Title</h1>" in html and "<strong>bold</strong>" in html
    assert "<img" not in html and 'href="javascript' not in html
    assert 'class="highlight' in html or "<span" in html


def test_the_output_is_read_as_it_grows(tmp_path):
    log = tmp_path / "t.log"
    log.write_text("$ npm test\nok 1\npart")
    first = render.log_chunk(log, 0, finished=False)
    texts = [line for i in first["items"] for line in i.get("text", [])]
    assert any("npm test" in t for t in texts) and not any("part" in t for t in texts)  # a line still being written
    with open(log, "a") as f:
        f.write("ial line\n\x1f**done**\n")
    rest = render.log_chunk(log, first["offset"], finished=True)
    assert any("partial line" in t for i in rest["items"] for t in i.get("text", []))
    assert any("<strong>done</strong>" in i.get("md", "") for i in rest["items"])
    assert render.log_chunk(log, rest["offset"], finished=True)["items"] == []


def test_an_installed_grove_serves_the_page_it_started_with(monkeypatch):
    """Reinstalling grove replaces its files while the server runs on with its old code: the page it
    serves stays the one it started with, so the page and the API match until it restarts."""
    from grove import update
    from grove.web import server

    monkeypatch.setattr(server, "_ASSETS", None)
    monkeypatch.setattr(update, "installed", lambda: ("", ""))  # a source checkout: read afresh, to edit and reload
    server.keep_assets()
    assert server._ASSETS is None and b"deployDialog" in server._asset("app.js")

    monkeypatch.setattr(update, "installed", lambda: ("a" * 40, "2026-12-17T00:00:00Z"))
    server.keep_assets()
    kept = server._asset("app.js")
    assert b"deployDialog" in kept and server._asset("vendor/xterm.js")
    server._ASSETS["app.js"] = b"what it started with"  # as if the file on disk changed since
    assert server._asset("app.js") == b"what it started with"
    assert server._asset("nope.js") is None
