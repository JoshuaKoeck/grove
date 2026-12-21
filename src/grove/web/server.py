"""grove's server: the app you open in your browser, on this computer's port 7300 (or the next free
one), and its previews on the port after it (preview.py).

One server serves every repository you added. It listens on localhost only: on an Alf computer it
shares both ports (`computer share`: https, for your organization, signed in); over SSH you forward
them. A key in the link it prints (kept in server.json, beside config.toml) keeps everyone else out.

- GET  /?k=KEY            the key, as a cookie; then the app
- GET  /api/state         everything the page shows (and /api/<what> for the rest: logs, changes…)
- GET  /api/events        server-sent events: the state's version, whenever it changes
- POST /api/<action>      a button (JSON in and out; needs the X-Grove header)
- GET  /api/pty/<id>      a terminal, over a websocket: output as binary frames; typing as text
                          (text frames from grove: hello, then the last output, then live; exit)
                          frames starting with "0", a resize as "1" + {"rows": r, "cols": c}
"""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import compat, config
from . import preview, ws
from .api import Grove, Problem

IDLE_PORT_WAIT = 600  # seconds a shared port has nothing on it before grove closes it (on Alf)
PORT_LOOK_EVERY = 60  # seconds between looks at the computer's ports

KEY_COOKIE = "grove_key"  # + "_<port>": on localhost cookies don't keep to a port, so each grove has its own


def key_cookie(port: int) -> str:
    return f"{KEY_COOKIE}_{port}"


def _key_given(value: str) -> str:
    """?k= is the key, or (pasted on the page that asks for it) grove's whole link."""
    if "k=" in value:
        return (parse_qs(urlsplit(value.strip()).query).get("k") or [""])[0]
    return value.strip()
TRIES = 20
STATIC = {"app.js": "application/javascript", "app.css": "text/css", "favicon.svg": "image/svg+xml", "manifest.webmanifest": "application/manifest+json"}
# what a browser fetches to install grove as an app, maybe without the key's cookie: nothing private
PUBLIC = {"manifest.webmanifest", "favicon.svg", "icon-180.png", "icon-192.png", "icon-512.png"}


# ---------------------------------------------------------------- where it is


def info_path() -> Path:
    return config.config_dir() / "server.json"


def read_info() -> dict:
    try:
        return json.loads(info_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_info(info: dict) -> None:
    f = info_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(info, indent=1), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(f)


def running() -> dict:
    """The server that's up on this computer (its info), or {}."""
    info = read_info()
    pid, port = info.get("pid"), info.get("port")
    if not isinstance(pid, int) or not isinstance(port, int):
        return {}
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.5) as s:
            s.sendall(b"GET /api/ping HTTP/1.0\r\nHost: localhost\r\n\r\n")
            answer = s.recv(200)
    except OSError:
        return {}
    return info if b"grove" in answer else {}


# ---------------------------------------------------------------- the server


class Server:
    def __init__(self, host: str = "127.0.0.1", port: int = 7300) -> None:
        self.host = host
        self.wanted = port
        info = read_info()
        self.key = info.get("key") or secrets.token_urlsafe(18)
        self.pkey = info.get("pkey") or secrets.token_urlsafe(18)
        self.port = 0
        self.grove = Grove(own_ports=self.own_ports, restart=self.restart)
        self.preview = preview.Preview(self.pkey, self.grove.file_for, self.grove.copy_for, self.own_ports)
        self._server: ThreadingHTTPServer | None = None
        self.base = ""  # the app's address, without the key
        self.preview_base = ""  # the preview's, when it isn't the app's host at the next port (Alf)
        self.shared = False

    def own_ports(self) -> set[int]:
        return {p for p in (self.port, self.preview.port) if p}

    @property
    def url(self) -> str:
        return f"{self.base}/?k={self.key}"

    def start(self) -> None:
        keep_assets()
        for port in range(self.wanted, self.wanted + TRIES, 2):
            try:
                server = ThreadingHTTPServer((self.host, port), _Handler)
            except OSError:
                continue
            if not self.preview.start(self.host, port + 1, tries=1):
                server.server_close()
                continue
            server.daemon_threads = True
            server.app = self  # type: ignore[attr-defined]
            self._server, self.port = server, port
            break
        else:
            raise OSError(f"no free ports from {self.wanted} to {self.wanted + TRIES}")
        self.base = f"http://localhost:{self.port}"
        self._links()
        threading.Thread(target=self.grove.watch, daemon=True).start()
        threading.Thread(target=self.grove.check_updates, daemon=True).start()
        threading.Thread(target=self.grove.watch_bases, daemon=True).start()
        if preview.on_alf():
            threading.Thread(target=self.share, daemon=True).start()
            threading.Thread(target=self.close_unused_ports, daemon=True).start()

    def serve(self) -> None:
        assert self._server is not None
        self._server.serve_forever(poll_interval=0.5)

    def share(self) -> None:
        """On an Alf computer: both ports shared (they stay shared), and their https addresses."""
        try:
            app = preview.alf_share(self.port)
            pre = preview.alf_share(self.preview.port)
        except Exception as e:  # `computer share` said why
            self.grove.notice(f"Couldn't share grove's ports on this Alf computer: {e}", "error")
            return
        self.base, self.preview_base, self.shared = app.rstrip("/"), pre.rstrip("/"), True
        self._links()
        print(f"\nOn Alf: {self.url}\n", flush=True)

    def close_unused_ports(self) -> None:
        """On an Alf computer: a shared port is an address anyone in your organization can reach, so
        one nothing has listened on for 10 minutes (a dev server that's gone, a grove that stopped) is
        closed. grove's own two stay."""
        idle = preview.IdlePorts(IDLE_PORT_WAIT)
        while not self.grove.closing:
            if self.grove.settings().close_unused_ports:
                ports = preview.alf_ports()
                if ports is not None:
                    seen = idle.look(ports, self.own_ports(), time.time())
                    if seen["closed"]:
                        self.grove.notice(f"Closed {_ports(seen['closed'])} on this Alf computer that nothing had "
                                          f"listened on for {IDLE_PORT_WAIT // 60} minutes.")
                    if seen["stuck"]:
                        still = "they're" if len(seen["stuck"]) > 1 else "it's"
                        self.grove.notice(f"Alf didn't close {_ports(seen['stuck'])} that nothing listens on: `computer "
                                          f"unshare` said it would, and {still} still shared. grove tries again every hour.", "warn")
                    for p in seen["close"]:
                        preview.alf_unshare(p)  # whether it worked shows on the next look
                    idle.asking(seen["close"], time.time())
            end = time.time() + PORT_LOOK_EVERY
            while time.time() < end:
                if self.grove.closing:
                    return
                time.sleep(min(1, PORT_LOOK_EVERY))

    def _links(self) -> None:
        write_info({"pid": os.getpid(), "port": self.port, "preview_port": self.preview.port, "key": self.key,
                    "pkey": self.pkey, "url": self.url, "preview_url": self.preview_base, "shared": self.shared})
        self.grove.links = {"url": self.base, "preview": self.preview_base, "preview_port": self.preview.port,
                            "pkey": self.pkey, "shared": self.shared, "port": self.port}
        self.grove.bump()

    def stop(self) -> None:
        g = self.grove
        with g.cond:
            g.closing = True
            g.cond.notify_all()
        g.terms.stop_all()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        self.preview.stop()
        info = read_info()
        if info.get("pid") == os.getpid():
            info.pop("pid", None)
            write_info(info)
        if self.shared:  # grove stopped for good (an update's restart doesn't come here): its ports close too
            for p in self.own_ports():
                preview.alf_unshare(p)

    def restart(self) -> None:
        """After an update: the new grove in this one's place (same arguments)."""
        from .. import update

        self.grove.terms.stop_all()
        if self._server is not None:
            self._server.server_close()
        self.preview.stop()
        update.restart()


def _ports(ports: list[int]) -> str:
    """"3 ports (5173, 8080, 9000)", the first 8 of them."""
    shown = ", ".join(map(str, ports[:8])) + (f" and {len(ports) - 8} more" if len(ports) > 8 else "")
    return f"{len(ports)} port{'s' if len(ports) > 1 else ''} ({shown})"


def _cookies(header: str) -> dict[str, str]:
    out = {}
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k:
            out[k] = v
    return out


_ASSETS: dict[str, bytes] | None = None  # the page as this server started with it (an install), else None


def _asset(name: str) -> bytes | None:
    if _ASSETS is not None:
        return _ASSETS.get(name)
    base = resources.files("grove").joinpath("web")
    try:
        if name.startswith("vendor/"):
            return base.joinpath("vendor").joinpath(name[7:]).read_bytes()
        return base.joinpath("static").joinpath(name).read_bytes()
    except (OSError, FileNotFoundError):
        return None


def keep_assets() -> None:
    """Read the page once, as this server starts. Reinstalling grove (an update outside the page, like
    `grove update` or uv) replaces its files while this server runs on with the code it started with:
    reading them afresh would pair the new page with this server's old API, and the page breaks on what
    the API doesn't send yet. This way the page matches the server until it restarts.
    (Not in a source checkout: there you edit the page and reload it.)"""
    global _ASSETS
    from .. import update

    if not update.installed()[0]:
        return
    base = resources.files("grove").joinpath("web")
    found: dict[str, bytes] = {}
    for folder, prefix in (("static", ""), ("vendor", "vendor/")):
        try:
            for f in base.joinpath(folder).iterdir():
                if f.is_file():
                    found[prefix + f.name] = f.read_bytes()
        except OSError:
            pass
    _ASSETS = found


class _Handler(BaseHTTPRequestHandler):
    server_version = "grove"
    protocol_version = "HTTP/1.1"
    app: Server

    def log_message(self, format: str, *args: object) -> None:
        if os.environ.get("GROVE_DEBUG"):
            sys.stderr.write("grove: " + (format % args) + "\n")

    def do_GET(self) -> None:
        self._route()

    def do_POST(self) -> None:
        self._route()

    do_HEAD = do_GET

    # -------------------------------------------------- routing

    def _route(self) -> None:
        self.app = self.server.app  # type: ignore[attr-defined]
        u = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/ping":
            return self._send(200, "text/plain", b"grove")
        given = _key_given(query.get("k", ""))
        if u.path == "/" and given and secrets.compare_digest(given, self.app.key):
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "") == "https" else ""
            self.send_header("Set-Cookie", f"{key_cookie(self.app.port)}={self.app.key}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax{secure}")
            self.end_headers()
            return
        cookies = _cookies(self.headers.get("Cookie", ""))
        # grove_key: what groves before grove_key_<port> set; still good when it holds this grove's key
        keyed = any(secrets.compare_digest(cookies.get(name, ""), self.app.key) for name in (key_cookie(self.app.port), KEY_COOKIE))
        if u.path.startswith("/static/") and u.path[8:] in PUBLIC:
            name = u.path[8:]
            body = _asset(name)
            if body is None:
                return self._send(404, "text/plain", b"not found")
            if name == "manifest.webmanifest" and keyed:
                # installed as an app, grove opens with its link: an iPhone's or iPad's home-screen app
                # keeps its own cookies, so without the key it would only show "Open grove with its link"
                m = json.loads(body)
                m["start_url"] = f"/?k={self.app.key}"
                body = json.dumps(m).encode()
            return self._send(200, STATIC.get(name) or mimetypes.guess_type(name)[0] or "application/octet-stream", body,
                              cache="no-store" if name == "manifest.webmanifest" else "no-cache")
        if not keyed:
            wrong = given and u.path == "/"
            return self._send(403, "text/html; charset=utf-8", preview._message(
                "Open grove with its link",
                ("That isn't this grove's key. " if wrong else "")
                + "grove printed a link when it started: open that one, or paste it here. "
                "(It has a key in it, so only you get in.)"
                '<form action="/" method="get" style="display:flex;gap:6px;margin:14px 0">'
                '<input name="k" placeholder="http://localhost:7300/?k=…" autofocus required '
                'style="flex:1;min-width:0;font:13px ui-monospace,monospace;padding:6px 8px;background:#0D1017;color:#D6DAE4;border:1px solid #39414F">'
                '<button style="font:600 13px system-ui;padding:6px 12px;background:#7AA2FF;color:#0D1017;border:0;cursor:pointer">Open</button></form>'
                "<code>grove url</code> prints it again."))
        if u.path in ("/", "/index.html"):
            return self._send(200, "text/html; charset=utf-8", _asset("index.html") or b"", cache="no-cache")
        if u.path.startswith("/static/"):
            name = u.path[8:]
            body = _asset(name) if ".." not in name else None
            if body is None:
                return self._send(404, "text/plain", b"not found")
            ctype = STATIC.get(name) or mimetypes.guess_type(name)[0] or "application/octet-stream"
            return self._send(200, ctype, body, cache="no-cache")
        if u.path == "/api/events":
            return self._events()
        if u.path.startswith("/api/pty/") and self.command == "GET":
            return self._term(u.path[9:], query)
        if u.path.startswith("/api/"):
            return self._api(u.path[5:], query)
        self._send(404, "text/plain", b"not found")

    # -------------------------------------------------- answers

    def _send(self, code: int, ctype: str, body: bytes, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if ctype.startswith("text/html"):
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _attachment(self, name: str, body: bytes) -> None:
        """An image attached to a prompt. Sandboxed, so an SVG's scripts don't run as grove's page."""
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data: object, code: int = 200) -> None:
        self._send(code, "application/json", json.dumps(data, default=str).encode())

    def _same_origin(self) -> bool:
        """A request from grove's own page (not another site's, nor a preview's)."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
        return urlsplit(origin).netloc.lower() == host.lower()

    def _api(self, name: str, query: dict) -> None:
        g = self.app.grove
        try:
            if self.command == "POST":
                if self.headers.get("X-Grove") != "1" or not self._same_origin():
                    return self._json({"error": "Not from grove's page."}, 403)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                if not isinstance(body, dict):
                    raise Problem("Send an object.")
                return self._json(g.act(name, body))
            r, w = query.get("repo", ""), query.get("wt", "")
            if name == "attachment":
                return self._attachment(*g.attachment(r, w, query.get("task", ""), int(query.get("n") or 0)))
            if name == "state":
                return self._json(g.state(r))
            if name == "log":
                return self._json(g.log(r, w, query.get("task", ""), int(query.get("offset") or 0)))
            if name == "changes":
                return self._json(g.changes(r, w, query.get("pick", "")))
            if name == "diff":
                return self._json(g.diff(r, w, query.get("pick", ""), query.get("file", "")))
            if name == "files":
                return self._json(g.files(r, w))
            if name == "branches":
                return self._json(g.branches(r))
            if name == "review":
                return self._json(g.review_choices(r))
            if name == "models":
                return self._json(g.models_info(query.get("agent", ""), bool(query.get("refresh"))))
            if name == "deploy":
                return self._json(g.deploy_info(r, w))
            if name == "tools":
                return self._json(g.tools_info(r))
            if name == "update":
                return self._json(g.update_info())
            if name == "computer":
                return self._json(g.computer_info(r))
            if name == "settings":
                return self._json(g.settings_info(r))
            if name == "suggestions":
                return self._json(g.suggestions_info(r))
            if name == "browse":
                return self._json(_browse(query.get("path", "")))
            return self._json({"error": "No such thing."}, 404)
        except Problem as e:
            return self._json({"error": str(e)}, 400)
        except (ValueError, KeyError) as e:
            return self._json({"error": f"grove couldn't do that: {e}"}, 400)
        except Exception as e:  # a bug, or git saying no: say it, don't drop the connection
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _events(self) -> None:
        g = self.app.grove
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True
        with g.cond:
            g.clients += 1
        last = -1
        try:
            while True:
                with g.cond:
                    g.cond.wait_for(lambda: g.version != last or g.closing, timeout=15)
                    version, closing = g.version, g.closing
                if closing:
                    break
                if version != last:
                    time.sleep(0.05)  # a burst of changes: one message
                    with g.cond:
                        version = g.version
                    self.wfile.write(f"data: {version}\n\n".encode())
                    last = version
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with g.cond:
                g.clients -= 1

    # -------------------------------------------------- terminals

    def _term(self, tid: str, query: dict) -> None:
        self.close_connection = True
        term = self.app.grove.terms.get(tid)
        key = self.headers.get("Sec-WebSocket-Key", "")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            return self._send(400, "text/plain", b"a websocket, please")
        if not self._same_origin():
            return self._send(403, "text/plain", b"not from grove's page")
        if term is None:
            return self._send(404, "text/plain", b"no such terminal")
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws.accept_key(key))
        self.end_headers()
        self.wfile.flush()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # keys go out at once
        except OSError:
            pass
        sock = ws.WebSocket(self.rfile, self.wfile)
        out: queue.SimpleQueue = queue.SimpleQueue()
        pending = [0]

        def push(data: bytes | None) -> None:
            if data is not None:
                pending[0] += len(data)
                if pending[0] > 8 * 1024 * 1024:  # a page that stopped reading: let it go
                    out.put(b"")
                    return
            out.put(data)

        def writer() -> None:
            try:
                while True:
                    item = out.get()
                    if item == b"":
                        break
                    if item is None:
                        sock.send_text(json.dumps({"exit": term.exit_code, "alive": term.alive}))
                        continue
                    chunks = [item]
                    while not out.empty() and sum(map(len, chunks)) < 262144:  # what came meanwhile: one frame
                        nxt = out.get()
                        if not isinstance(nxt, bytes) or nxt == b"":
                            out.put(nxt)  # (an end, or a stop: after this frame)
                            break
                        chunks.append(nxt)
                    data = b"".join(chunks)
                    pending[0] -= len(data)
                    sock.send_binary(data)
            except ws.Closed:
                pass
            sock.close()

        try:
            rows, cols = int(query.get("rows") or 0), int(query.get("cols") or 0)
        except ValueError:
            rows = cols = 0
        if rows > 1 and cols > 1:
            term.resize(rows, cols)
        before = term.attach(push)
        t = threading.Thread(target=writer, daemon=True)
        try:
            sock.send_text(json.dumps({"hello": term.info()}))
            if before:
                sock.send_binary(before)
            sock.send_text('{"live": true}')  # what follows is new (the page answers terminal queries from here on)
            if not term.alive and term.exit_code is not None:
                sock.send_text(json.dumps({"exit": term.exit_code, "alive": False}))
            t.start()
            while True:
                kind, data = sock.recv()
                text = data.decode("utf-8", "replace")
                if not text:
                    continue
                if text[0] == "0":
                    term.write(text[1:])
                elif text[0] == "1":
                    size = json.loads(text[1:])
                    term.resize(int(size.get("rows", 24)), int(size.get("cols", 80)))
        except (ws.Closed, OSError, ValueError):
            pass
        finally:
            term.detach(push)
            out.put(b"")


def _browse(path: str) -> dict:
    """Folders, for "Add a repository": where you are, what's in it, and which are git repositories."""
    p = Path(path).expanduser() if path else Path.home()
    try:
        p = p.resolve()
        entries = sorted((e for e in p.iterdir() if e.is_dir() and not e.name.startswith(".")), key=lambda e: e.name.lower())
    except OSError as e:
        return {"path": str(p), "parent": str(p.parent), "error": str(e), "dirs": []}
    return {
        "path": str(p),
        "parent": str(p.parent) if p.parent != p else "",
        "repo": (p / ".git").exists(),
        "dirs": [{"name": e.name, "path": str(e), "repo": (e / ".git").exists()} for e in entries[:500]],
    }


def run(port: int = 0, host: str = "127.0.0.1", open_browser: bool = True) -> int:
    """`grove`: the server, until Ctrl+C."""
    settings = None
    try:
        settings = config.load_settings()
    except config.ConfigError as e:
        print(f"grove: config.toml has a mistake ({e}): grove runs with its own settings until it's fixed.")
    server = Server(host, port or (settings.port if settings else 7300))
    try:
        server.start()
    except OSError as e:
        print(f"grove: can't start: {e}")
        return 1
    print(f"\n  grove is running. Open it:\n\n    {server.url}\n")
    if preview.on_alf():
        print("  (On this Alf computer grove shares its ports; the https link follows in a moment.)\n")
    elif compat.is_remote():
        p = server.port
        print(f"  Over SSH: forward its ports, then open the link on your computer:\n"
              f"    ssh -L {p}:localhost:{p} -L {p + 1}:localhost:{p + 1} <this computer>\n")
    print("  Ctrl+C stops it (terminals open in it end; queues keep running).\n", flush=True)
    if open_browser and not preview.on_alf() and compat.can_open_browser():
        threading.Timer(0.3, compat.open_url, args=(server.url,)).start()
    try:
        server.serve()
    except KeyboardInterrupt:
        print("\ngrove stopped.")
    finally:
        server.stop()
    return 0
