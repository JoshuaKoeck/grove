"""grove's previews (web/preview.py), on a port of their own so that dev servers and what agents show
never reach grove's app: its key, the files it may hand out, dev servers passed through (websockets
too), what the agent shows you, and finding a feature's dev servers."""

import json
import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import pytest

from conftest import Client
from grove import git
from grove.web import preview
from test_recommend import mcp

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8cf"
    "c0f01f0005000201a1a9d2b60000000049454e44ae426082"
)


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


def raw(port, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(request)
        out = b""
        while chunk := s.recv(65536):
            out += chunk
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


def pkey(app):
    return f"{preview.KEY_COOKIE}={app.pkey}"


# ---------------------------------------------------------------- what's shown


def test_what_the_agent_can_show(env, tmp_path):
    assert preview.parse_target("5173") == ("page", {"port": 5173, "page": "/"})
    assert preview.parse_target(":3000/login") == ("page", {"port": 3000, "page": "/login"})
    assert preview.parse_target("http://localhost:5173/a?b=1#c") == ("page", {"port": 5173, "page": "/a?b=1#c"})
    assert preview.parse_target("127.0.0.1:8080") == ("page", {"port": 8080, "page": "/"})
    assert preview.parse_target("https://example.com/x") == ("link", {"url": "https://example.com/x"})
    assert preview.parse_target("shots/home.png") == ("file", {"path": "shots/home.png"})
    with pytest.raises(ValueError):
        preview.parse_target("  ")

    repo = git.find_repo(env.root)
    (env.root / "shots").mkdir()
    (env.root / "shots" / "home.png").write_bytes(PNG)
    outside = tmp_path / "screenshot.png"
    outside.write_bytes(PNG)
    a = preview.add_shown(repo.state_root, env.root, "shots/home.png", "The home page", "Claude Code")
    b = preview.add_shown(repo.state_root, env.root, str(outside))  # copied: grove only hands out the worktree's
    c = preview.add_shown(repo.state_root, env.root, "localhost:5173/login", "Sign in")
    assert a["path"] == "shots/home.png" and a["by"] == "Claude Code"
    assert b["copy"].endswith("/screenshot.png")
    assert (repo.state_root / "shown" / "files" / b["copy"]).read_bytes() == PNG
    assert c == {**c, "kind": "page", "port": 5173, "page": "/login"}
    assert [i["id"] for i in preview.load_shown(repo.state_root, env.root)] == [c["id"], b["id"], a["id"]]
    with pytest.raises(ValueError, match="no file"):
        preview.add_shown(repo.state_root, env.root, "nope.png")


def test_images_changed_lately(env):
    (env.root / "a.png").write_bytes(PNG)
    sh(env.root, "git", "add", "a.png")
    sh(env.root, "git", "commit", "-qm", "an image")
    (env.root / "b.png").write_bytes(PNG)  # not committed
    (env.root / "notes.txt").write_text("not an image")
    found = preview.recent_images(env.root)
    assert [(i["path"], i["committed"]) for i in found] == [("b.png", False), ("a.png", True)]


# ---------------------------------------------------------------- the preview port and its key


def test_the_key_and_the_files_it_hands_out(env, app):
    c = Client(app)
    state = c.get("state")
    rid = state["repo"]["id"]
    wt = state["repo"]["features"][0]["key"]
    port = app.preview.port
    (env.root / "shot.png").write_bytes(PNG)
    (env.root / ".env").write_text("TOKEN=secret")

    files = c.get("files", repo=rid, wt=wt)
    [image] = files["images"]
    assert image["path"] == "shot.png" and image["src"] == f"/_grove/file/{rid}/{wt}/shot.png"

    assert get(port, image["src"])[0] == 403
    assert get(port, image["src"], f"grove_key={app.key}")[0] == 403  # the app's key isn't this one
    assert Client(app, cookie=False).request("GET", "/", headers={"Cookie": pkey(app)})[0] == 403  # nor the other way
    status, hdrs, body = get(port, f"{image['src']}?k={app.pkey}")
    assert status == 200 and body == PNG and hdrs["content-type"] == ["image/png"]
    assert any(h.startswith(f"{pkey(app)};") and "HttpOnly" in h for h in hdrs["set-cookie"])
    status, hdrs, body = get(port, image["src"], pkey(app))
    assert status == 200 and body == PNG
    stamp = hdrs["last-modified"][0]
    assert get(port, image["src"], pkey(app), f"If-Modified-Since: {stamp}\r\n")[0] == 304

    base = f"/_grove/file/{rid}/{wt}"
    assert get(port, f"{base}/.env", pkey(app))[0] == 404  # secret-looking
    assert get(port, f"{base}/.git/config", pkey(app))[0] == 404
    assert get(port, f"{base}/{quote('../../etc/passwd', safe='')}", pkey(app))[0] == 404
    assert get(port, f"/_grove/file/{rid}/nope/shot.png", pkey(app))[0] == 404
    preview.add_shown(git.find_repo(env.root).state_root, env.root, ".env", "you asked")  # unless the agent showed it
    assert get(port, f"{base}/.env", pkey(app))[0] == 200

    (env.root / "README.md").write_text("# Hello\n\n`code` and **bold**\n")
    status, _, body = get(port, f"{base}/README.md?view=1", pkey(app))
    assert status == 200 and b"<h1>Hello</h1>" in body and b"<strong>bold</strong>" in body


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


def test_a_dev_server_through_the_preview(app):
    port = app.preview.port
    dev = ThreadingHTTPServer(("127.0.0.1", 0), Dev)
    threading.Thread(target=dev.serve_forever, daemon=True).start()
    devport = dev.server_address[1]
    try:
        status, hdrs, _ = get(port, f"/_grove/go?k={app.pkey}&port={devport}&path=/app%3Fx%3D1")
        assert status == 302 and hdrs["location"] == ["/app?x=1"]
        assert any(c.startswith(f"{preview.PORT_COOKIE}={devport};") for c in hdrs["set-cookie"])
        assert any(c.startswith(f"{pkey(app)};") for c in hdrs["set-cookie"])
        for own in (app.port, port):  # grove's own ports: never
            assert get(port, f"/_grove/go?port={own}", pkey(app))[0] == 400

        # this grove's key cookies stay here; another grove's (a grove you're previewing) goes along
        cookie = (f"{pkey(app)}; grove_key={app.key}; grove_key_{app.port}={app.key}; {preview.PORT_COOKIE}={devport}; "
                  f"grove_key_{devport}=its; theirs=2")
        status, hdrs, body = get(port, "/app?x=1", cookie,
                                 "Origin: https://grove-x--7301.example.com\r\nX-Forwarded-Host: grove-x--7301.example.com\r\n")
        seen = json.loads(body)
        assert status == 200 and seen["path"] == "/app?x=1"
        assert seen["headers"]["Host"] == f"localhost:{devport}"
        assert seen["headers"]["Origin"] == f"http://localhost:{devport}"
        assert seen["headers"]["Cookie"] == f"grove_key_{devport}=its; theirs=2"  # grove's own stay with grove
        assert "X-Forwarded-Host" not in seen["headers"]
        assert "x-frame-options" not in hdrs and hdrs["content-security-policy"] == ["default-src 'self'"]
        assert hdrs["set-cookie"] == ["sid=1; Path=/"] and "Cookie" in hdrs["vary"][0]

        status, hdrs, _ = get(port, "/go-home", cookie)
        assert status == 302 and hdrs["location"] == ["/home"]
        assert get(port, "/x", pkey(app))[0] == 404  # no dev server picked
        assert get(port, "/x", f"{preview.PORT_COOKIE}={devport}")[0] == 403  # no key, nothing
    finally:
        dev.shutdown()
        dev.server_close()
    status, _, body = get(port, "/app", f"{pkey(app)}; {preview.PORT_COOKIE}={devport}")
    assert status == 502 and b"Nothing answers" in body


def test_websockets_pass_through(app):
    """Dev servers reload the page over a websocket: the upgrade, then bytes both ways."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    devport = srv.getsockname()[1]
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
    with socket.create_connection(("127.0.0.1", app.preview.port), timeout=10) as s:
        s.sendall((f"GET /hmr HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: abc\r\nCookie: {pkey(app)}; {preview.PORT_COOKIE}={devport}\r\n\r\n").encode())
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
    assert f"Host: localhost:{devport}" in seen["request"]
    srv.close()


@pytest.mark.skipif(sys.platform == "win32", reason="grove finds dev servers on Linux and macOS")
def test_finds_the_dev_servers_of_a_worktree(env, tmp_path):
    code = "import socket,time\ns=socket.socket()\ns.bind(('127.0.0.1',0))\ns.listen()\nprint(s.getsockname()[1],flush=True)\ntime.sleep(60)"
    proc = subprocess.Popen([sys.executable, "-c", code], cwd=env.root, stdout=subprocess.PIPE, text=True)
    other = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path, stdout=subprocess.PIPE, text=True)
    try:
        port, elsewhere = int(proc.stdout.readline()), int(other.stdout.readline())
        found = preview.listening()
        assert port in found and elsewhere in found
        ports = [p["port"] for p in preview.ports_in(env.root, found)]
        assert port in ports and elsewhere not in ports
    finally:
        proc.kill()
        other.kill()


# ---------------------------------------------------------------- the agent's show


def test_the_agent_shows_you_something(env):
    repo = git.find_repo(env.root)
    (env.root / "home.png").write_bytes(PNG)
    proc, call = mcp(env.root, env.root)
    try:
        call(1, "initialize", {"protocolVersion": "2025-06-18"})
        tool = next(t for t in call(2, "tools/list")["tools"] if t["name"] == "show")
        assert tool["inputSchema"]["required"] == ["what"]
        reply = call(3, "tools/call", {"name": "show", "arguments": {"what": "home.png", "caption": "The home page"}})
        assert not reply["isError"] and "Files tab" in reply["content"][0]["text"]
        reply = call(4, "tools/call", {"name": "show", "arguments": {"what": "localhost:5173/login"}})
        assert not reply["isError"] and "Preview tab" in reply["content"][0]["text"]
        reply = call(5, "tools/call", {"name": "show", "arguments": {"what": "missing.png"}})
        assert reply["isError"] and "no file" in reply["content"][0]["text"]
    finally:
        proc.stdin.close()
        proc.wait(10)
    items = preview.load_shown(repo.state_root, env.root)
    assert [i.get("path") or i.get("port") for i in items] == [5173, "home.png"]
    assert items[1]["caption"] == "The home page"


# ---------------------------------------------------------------- on an Alf computer: unused ports close

PORTS = """\
22     sshd           not shared \u2192 computer share 22
7300   -              https://grove-grove-root--7300.smartalfred.com
7301   -              https://grove-grove-root--7301.smartalfred.com
5173   node           https://grove-grove-root--5173.smartalfred.com
23406  -              https://grove-grove-root--23406.smartalfred.com (nothing listening on it)
23407  -              https://grove-grove-root--23407.smartalfred.com (nothing listening on it)
"""


def test_reads_what_computer_ports_says():
    ports = {p["port"]: p for p in preview.parse_alf_ports(PORTS)}
    assert sorted(ports) == [22, 5173, 7300, 7301, 23406, 23407]
    assert ports[22] == {"port": 22, "url": "", "idle": False}  # not shared: nothing to close
    assert ports[5173]["url"] == "https://grove-grove-root--5173.smartalfred.com" and not ports[5173]["idle"]
    assert ports[23406]["idle"] and ports[23407]["idle"]
    assert preview.parse_alf_ports("computer: not on a computer\n") == []


def test_a_port_closes_once_nothing_has_listened_on_it_for_a_while():
    idle = preview.IdlePorts(wait=600, retry=3600)
    gone = lambda *ports: [{"port": p, "url": "https://x", "idle": True} for p in ports]  # noqa: E731
    busy = lambda p: {"port": p, "url": "https://x", "idle": False}  # noqa: E731
    close = lambda ports, now, keep=frozenset({7300, 7301}): idle.look(ports, set(keep), now)["close"]  # noqa: E731
    assert close(gone(23406, 7300), 0) == []
    assert close(gone(23406, 7300), 599) == []
    assert close(gone(23406, 7300), 600) == [23406]  # never grove's own
    # a dev server that comes back in time keeps its address, and the wait starts over when it goes
    assert close([busy(5173)], 0) == []
    assert close(gone(5173), 100) == []
    assert close([busy(5173)], 500) == []
    assert close(gone(5173), 900) == []
    assert close(gone(5173), 1500) == [5173]


def test_what_alf_closed_and_what_it_didnt():
    idle = preview.IdlePorts(wait=0, retry=3600)
    gone = lambda *ports: [{"port": p, "url": "https://x", "idle": True} for p in ports]  # noqa: E731
    assert idle.look(gone(1, 2), set(), 0) == {"close": [1, 2], "closed": [], "stuck": []}
    idle.asking([1, 2], 0)
    # a minute on: 1 is gone, 2 is still shared. Said once, and asked again only after an hour
    assert idle.look(gone(2), set(), 60) == {"close": [], "closed": [1], "stuck": [2]}
    assert idle.look(gone(2), set(), 120) == {"close": [], "closed": [], "stuck": []}
    assert idle.look(gone(2), set(), 3600) == {"close": [2], "closed": [], "stuck": []}
    idle.asking([2], 3600)
    assert idle.look([], set(), 3660) == {"close": [], "closed": [2], "stuck": []}  # closed at last
    # a port that's in use again isn't grove's to close, nor to say anything about
    idle.asking([3], 3660)
    assert idle.look([{"port": 3, "url": "https://x", "idle": False}], set(), 3720) == {"close": [], "closed": [], "stuck": []}


def fake_computer(folder, ports: str, stuck: str = ""):
    """A stand-in for Alf's `computer` CLI (in a folder named smartalfred, as on a computer): prints
    `ports`, writes down what it's asked to unshare and takes it off the list, except the ports in
    `stuck`, which stay shared (as when Alf doesn't close them)."""
    bin_dir = folder / "smartalfred"
    bin_dir.mkdir()
    (bin_dir / "ports.txt").write_text(ports)
    (bin_dir / "stuck.txt").write_text(stuck + "\n")
    exe = bin_dir / "computer"
    exe.write_text(f'''#!/bin/sh
cd "{bin_dir}"
if [ "$1" = ports ]; then cat ports.txt
elif [ "$1" = unshare ]; then
  echo "$2" >> unshared
  grep -qx "$2" stuck.txt || {{ grep -v "^$2 " ports.txt > ports.new; mv ports.new ports.txt; }}
  echo "Port $2 stops being shared within about 15 seconds."
fi
''')
    exe.chmod(0o755)
    return bin_dir


def wait_for(check, seconds=5):
    for _ in range(int(seconds / 0.05)):
        if check():
            return True
        threading.Event().wait(0.05)
    return False


@pytest.mark.skipif(sys.platform == "win32", reason="Alf computers are Linux")
def test_grove_closes_unused_ports_on_an_alf_computer(app, tmp_path, monkeypatch):
    from grove.web import server

    bin_dir = fake_computer(tmp_path, PORTS.replace("7300 ", f"{app.port} ").replace("7301 ", f"{app.preview.port} "),
                            stuck="23407")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(server, "IDLE_PORT_WAIT", 0)
    monkeypatch.setattr(server, "PORT_LOOK_EVERY", 0.1)
    assert preview.alf_shared(5173) == "https://grove-grove-root--5173.smartalfred.com"

    threading.Thread(target=app.close_unused_ports, daemon=True).start()
    said = lambda: [n.text for n in app.grove.notices]  # noqa: E731
    assert wait_for(lambda: any("Alf didn't close" in t for t in said()))
    threading.Event().wait(0.5)  # a few more looks: nothing new to say, and 23407 isn't asked again yet
    unshared = bin_dir / "unshared"
    assert unshared.read_text().split() == ["23406", "23407"]  # not grove's own, not the dev server's
    assert [t for t in said() if "port" in t] == [
        "Closed 1 port (23406) on this Alf computer that nothing had listened on for 0 minutes.",
        "Alf didn't close 1 port (23407) that nothing listens on: `computer unshare` said it would, and "
        "it's still shared. grove tries again every hour."]

    unshared.unlink()
    app.shared = True  # its own two were shared: stopping grove closes them
    app.stop()
    assert sorted(unshared.read_text().split()) == sorted([str(app.port), str(app.preview.port)])
