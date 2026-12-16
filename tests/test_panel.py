"""grove in your browser (panel.py): the link and its key, what the agent shows you, the files it may
hand out, dev servers passed through (websockets too), and the Browser ↗ button."""

import json
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from grove import git, panel
from grove.panel import Panel
from grove.tui.app import GroveApp
from grove.tui.browser import BrowserScreen
from test_recommend import mcp

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8cf"
    "c0f01f0005000201a1a9d2b60000000049454e44ae426082"
)


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


def raw(port, request: bytes, read_all=True) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(request)
        out = b""
        while chunk := s.recv(65536):
            out += chunk
            if not read_all and b"\r\n\r\n" in out:
                break
        return out


def get(port, path, cookie="", headers=""):
    req = f"GET {path} HTTP/1.1\r\nHost: localhost:{port}\r\n"
    if cookie:
        req += f"Cookie: {cookie}\r\n"
    req += headers + "Connection: close\r\n\r\n"
    head, _, body = raw(port, req.encode()).partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    hdrs: dict[str, list[str]] = {}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        hdrs.setdefault(k.strip().lower(), []).append(v.strip())
    return int(lines[0].split()[1]), hdrs, body


@pytest.fixture
def web(env):
    repo = git.find_repo(env.root)
    p = Panel(repo, port=17300)
    assert p.start()
    p.set_worktrees(git.list_worktrees(repo))
    p.set_current(env.root)
    yield p
    p.stop()


def key_cookie(web):
    return f"{panel.KEY_COOKIE}={web.key}"


# ---------------------------------------------------------------- what's shown


def test_what_the_agent_can_show(env, tmp_path):
    assert panel.parse_target("5173") == ("page", {"port": 5173, "page": "/"})
    assert panel.parse_target(":3000/login") == ("page", {"port": 3000, "page": "/login"})
    assert panel.parse_target("http://localhost:5173/a?b=1#c") == ("page", {"port": 5173, "page": "/a?b=1#c"})
    assert panel.parse_target("127.0.0.1:8080") == ("page", {"port": 8080, "page": "/"})
    assert panel.parse_target("https://example.com/x") == ("link", {"url": "https://example.com/x"})
    assert panel.parse_target("shots/home.png") == ("file", {"path": "shots/home.png"})
    with pytest.raises(ValueError):
        panel.parse_target("  ")

    repo = git.find_repo(env.root)
    (env.root / "shots").mkdir()
    (env.root / "shots" / "home.png").write_bytes(PNG)
    outside = tmp_path / "screenshot.png"
    outside.write_bytes(PNG)
    a = panel.add_shown(repo.state_root, env.root, "shots/home.png", "The home page", "Claude Code")
    b = panel.add_shown(repo.state_root, env.root, str(outside))  # copied: the panel only hands out the worktree's
    c = panel.add_shown(repo.state_root, env.root, "localhost:5173/login", "Sign in")
    assert a["path"] == "shots/home.png" and a["by"] == "Claude Code"
    assert b["copy"].endswith("/screenshot.png")
    assert (repo.state_root / "shown" / "files" / b["copy"]).read_bytes() == PNG
    assert c == {**c, "kind": "page", "port": 5173, "page": "/login"}
    assert [i["id"] for i in panel.load_shown(repo.state_root, env.root)] == [c["id"], b["id"], a["id"]]
    with pytest.raises(ValueError, match="no file"):
        panel.add_shown(repo.state_root, env.root, "nope.png")


def test_images_changed_lately(env):
    (env.root / "a.png").write_bytes(PNG)
    sh(env.root, "git", "add", "a.png")
    sh(env.root, "git", "commit", "-qm", "an image")
    (env.root / "b.png").write_bytes(PNG)  # not committed
    (env.root / "notes.txt").write_text("not an image")
    found = panel.recent_images(env.root)
    assert [(i["path"], i["committed"]) for i in found] == [("b.png", False), ("a.png", True)]


# ---------------------------------------------------------------- the server


def test_the_key_and_what_it_hands_out(env, web):
    status, _, body = get(web.port, "/_grove/")
    assert status == 403 and b"the link grove gives you" in body
    status, hdrs, _ = get(web.port, f"/_grove/?k={web.key}")
    assert status == 302 and hdrs["location"] == ["/_grove/"]
    assert any(c.startswith(f"{panel.KEY_COOKIE}={web.key};") and "HttpOnly" in c for c in hdrs["set-cookie"])
    assert json.loads(panel.info_path(web.repo.state_root).read_text())["url"] == web.url
    assert panel.link(web.repo.state_root) == web.url

    status, _, body = get(web.port, "/_grove/", key_cookie(web))
    assert status == 200 and b"<title>grove</title>" in body

    (env.root / "shot.png").write_bytes(PNG)
    (env.root / ".env").write_text("TOKEN=secret")
    state = json.loads(get(web.port, "/_grove/state?wt=", key_cookie(web))[2])
    assert state["repo"] == env.root.name and state["following"] == state["wt"]["key"]
    key = state["wt"]["key"]
    assert [i["path"] for i in state["wt"]["images"]] == ["shot.png"]
    status, hdrs, body = get(web.port, f"/_grove/file/{key}/shot.png", key_cookie(web))
    assert status == 200 and body == PNG and hdrs["content-type"] == ["image/png"]
    stamp = hdrs["last-modified"][0]
    assert get(web.port, f"/_grove/file/{key}/shot.png", key_cookie(web), f"If-Modified-Since: {stamp}\r\n")[0] == 304
    assert get(web.port, f"/_grove/file/{key}/.env", key_cookie(web))[0] == 404  # secret-looking
    assert get(web.port, f"/_grove/file/{key}/.git/config", key_cookie(web))[0] == 404
    assert get(web.port, f"/_grove/file/{key}/..%2F..%2Fetc%2Fpasswd", key_cookie(web))[0] == 404
    panel.add_shown(web.repo.state_root, env.root, ".env", "you asked")  # unless the agent showed that very file
    assert get(web.port, f"/_grove/file/{key}/.env", key_cookie(web))[0] == 200

    (env.root / "README.md").write_text("# Hello\n\n`code` and **bold**\n")
    status, _, body = get(web.port, f"/_grove/file/{key}/README.md?view=1", key_cookie(web))
    assert status == 200 and b"<h1>Hello</h1>" in body and b"<strong>bold</strong>" in body


def test_the_page_hears_of_changes(env, web):
    with socket.create_connection(("127.0.0.1", web.port), timeout=10) as s:
        s.sendall(f"GET /_grove/events HTTP/1.1\r\nHost: x\r\nCookie: {key_cookie(web)}\r\n\r\n".encode())
        first = s.recv(4096).decode()
        while "data:" not in first:
            first += s.recv(4096).decode()
        assert "text/event-stream" in first
        before = web.version
        panel.add_shown(web.repo.state_root, env.root, "3000", "the app")  # the agent, in its own process
        got = ""
        deadline = time.time() + 10
        while f"data: {before + 1}" not in got and time.time() < deadline:
            got += s.recv(4096).decode()
        assert f"data: {before + 1}" in got


# ---------------------------------------------------------------- dev servers, passed through


class Dev(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/go-home":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_address[1]}/home")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps({"path": self.path, "headers": dict(self.headers)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.send_header("Set-Cookie", "sid=1; Domain=localhost; Path=/")
        self.end_headers()
        self.wfile.write(body)


def test_a_dev_server_through_the_panel(web):
    dev = ThreadingHTTPServer(("127.0.0.1", 0), Dev)
    threading.Thread(target=dev.serve_forever, daemon=True).start()
    port = dev.server_address[1]
    try:
        status, hdrs, _ = get(web.port, f"/_grove/go?port={port}&path=/app%3Fx%3D1", key_cookie(web))
        assert status == 302 and hdrs["location"] == ["/app?x=1"]
        assert any(c.startswith(f"{panel.PORT_COOKIE}={port};") for c in hdrs["set-cookie"])
        assert get(web.port, f"/_grove/go?port={web.port}", key_cookie(web))[0] == 400  # not itself

        cookie = f"{key_cookie(web)}; {panel.PORT_COOKIE}={port}; theirs=2"
        status, hdrs, body = get(web.port, "/app?x=1", cookie,
                                 "Origin: https://grove-x--7300.example.com\r\nX-Forwarded-Host: grove-x--7300.example.com\r\n")
        seen = json.loads(body)
        assert status == 200 and seen["path"] == "/app?x=1"
        assert seen["headers"]["Host"] == f"localhost:{port}"
        assert seen["headers"]["Origin"] == f"http://localhost:{port}"
        assert seen["headers"]["Cookie"] == "theirs=2"  # grove's own stay with grove
        assert "X-Forwarded-Host" not in seen["headers"]
        assert "x-frame-options" not in hdrs and hdrs["content-security-policy"] == ["default-src 'self'"]
        assert hdrs["set-cookie"] == ["sid=1; Path=/"] and "Cookie" in hdrs["vary"][0]

        status, hdrs, _ = get(web.port, "/go-home", cookie)
        assert status == 302 and hdrs["location"] == ["/home"]
        assert get(web.port, "/x", key_cookie(web))[0] == 302  # no port picked: to the panel
        assert get(web.port, "/x", f"{panel.PORT_COOKIE}={port}")[0] == 403  # no key, no app
    finally:
        dev.shutdown()
        dev.server_close()
    status, _, body = get(web.port, "/app", f"{key_cookie(web)}; {panel.PORT_COOKIE}={port}")
    assert status == 502 and b"Nothing answers" in body


def test_websockets_pass_through(web):
    """Dev servers reload the page over a websocket: the upgrade, then bytes both ways."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    port = srv.getsockname()[1]
    seen = {}

    def serve():
        conn, _ = srv.accept()
        data = b""
        while b"\r\n\r\n" not in data:
            data += conn.recv(4096)
        seen["request"] = data.decode()
        conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
        while chunk := conn.recv(4096):
            conn.sendall(chunk.upper())
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    with socket.create_connection(("127.0.0.1", web.port), timeout=10) as s:
        s.sendall((f"GET /hmr HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: abc\r\nCookie: {key_cookie(web)}; {panel.PORT_COOKIE}={port}\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += s.recv(4096)
        assert head.startswith(b"HTTP/1.1 101") and b"Upgrade: websocket" in head
        s.sendall(b"hello")
        got = b""
        while len(got) < 5:
            got += s.recv(4096)
        assert got == b"HELLO"
    assert "Upgrade: websocket" in seen["request"] and "Sec-WebSocket-Key: abc" in seen["request"]
    assert f"Host: localhost:{port}" in seen["request"]
    srv.close()


@pytest.mark.skipif(sys.platform == "win32", reason="grove finds dev servers on Linux and macOS")
def test_finds_the_dev_servers_of_a_worktree(env, tmp_path):
    code = "import socket,time\ns=socket.socket()\ns.bind(('127.0.0.1',0))\ns.listen()\nprint(s.getsockname()[1],flush=True)\ntime.sleep(60)"
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=env.root, stdout=subprocess.PIPE, text=True)
    other = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path, stdout=subprocess.PIPE, text=True)
    try:
        port, elsewhere = int(proc.stdout.readline()), int(other.stdout.readline())
        found = panel.listening()
        assert port in found and elsewhere in found
        ports = [p["port"] for p in panel.ports_in(env.root, found)]
        assert port in ports and elsewhere not in ports
    finally:
        proc.kill()
        other.kill()


# ---------------------------------------------------------------- the agent's show, and grove's button


def test_the_agent_shows_you_something(env):
    repo = git.find_repo(env.root)
    (env.root / "home.png").write_bytes(PNG)
    proc, call = mcp(env.root, env.root)
    try:
        call(1, "initialize", {"protocolVersion": "2025-06-18"})
        tool = next(t for t in call(2, "tools/list")["tools"] if t["name"] == "show")
        assert tool["inputSchema"]["required"] == ["what"]
        reply = call(3, "tools/call", {"name": "show", "arguments": {"what": "home.png", "caption": "The home page"}})
        assert not reply["isError"] and "Browser ↗" in reply["content"][0]["text"]  # grove isn't open
        reply = call(4, "tools/call", {"name": "show", "arguments": {"what": "missing.png"}})
        assert reply["isError"] and "no file" in reply["content"][0]["text"]
    finally:
        proc.stdin.close()
        proc.wait(10)
    [item] = panel.load_shown(repo.state_root, env.root)
    assert item["path"] == "home.png" and item["caption"] == "The home page"


async def test_browser_button_and_the_notice(env):
    app = GroveApp(git.find_repo(env.root))
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause(0.3)
        assert app.web is not None and app.web.port
        await pilot.click("#btn-browser")
        for _ in range(50):
            await pilot.pause(0.1)
            if isinstance(app.screen, BrowserScreen):
                break
        assert isinstance(app.screen, BrowserScreen) and app.screen.url == app.web.url
        assert f"?k={app.web.key}" in app.web.url
        await pilot.press("escape")
        url = app.web.url
        assert panel.link(app.repo.state_root) == url

        (env.root / "home.png").write_bytes(PNG)
        panel.add_shown(app.repo.state_root, env.root, "home.png", "The home page", "Fake")
        app._check_shown()
        await pilot.pause(0.2)
        assert any("The home page" in str(n.message) for n in app._notifications)
    assert panel.link(app.repo.state_root) == ""  # grove closed: no panel
