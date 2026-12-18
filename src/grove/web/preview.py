"""Previews: your dev servers and the files agents show you, on a port of their own.

grove's app is on one port (7300); this is on the next (7301). A dev server is passed through it,
so that one port reaches every dev server (which one is a cookie, grove_port), and an agent's HTML
pages and pictures are served from it too. It's another origin than grove's app on purpose: what
runs in your app (its own scripts, or a library's) can't reach grove's terminals from there.
A key (in the link grove's app makes) keeps everyone else out.

Also here: the feed of what agents showed you (their `show` tool, in approvals.py), and finding the
dev servers each worktree runs.
"""

from __future__ import annotations

import html
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

from .. import git
from ..store import key_for

PREFIX = "/_grove"
KEY_COOKIE = "grove_pkey"
APP_COOKIE = "grove_key"  # grove's app's, + "_<its port>" (on localhost every port shares cookies): never passed on
PORT_COOKIE = "grove_port"
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif", ".bmp", ".ico"}
VIDEOS = {".mp4", ".webm", ".mov", ".ogg"}
PAGES = {".html", ".htm"}
MARKDOWN = {".md", ".markdown", ".mdx"}
# Files grove won't hand out unless the agent showed that very file
SECRET = re.compile(
    r"(^|/)(\.env(\..*)?|.*\.(pem|key|p12|pfx|keystore)|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|\.netrc|\.npmrc|"
    r"\.pypirc|\.git-credentials|credentials(\.\w+)?|secrets?(\.\w+)?)$",
    re.I,
)
LOCAL = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
MAX_COPY = 50 * 1024 * 1024
KEEP = 200  # items per worktree's feed
HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authorization", "te", "trailer",
       "transfer-encoding", "upgrade", "host"}


# ---------------------------------------------------------------- what the agent shows you


def feed_path(state_root: Path, wt_path: Path | str) -> Path:
    return state_root / "shown" / f"{key_for(wt_path)}.jsonl"


def parse_target(what: str) -> tuple[str, dict]:
    """("page", {port, page}) for a localhost address or a port, ("link", {url}) for another web
    address, ("file", {path}) for anything else."""
    w = what.strip()
    if not w:
        raise ValueError("say what to show: a file, a localhost address or a port")
    m = re.fullmatch(r":?(\d{2,5})(/.*)?", w)
    if m:
        return "page", {"port": int(m[1]), "page": m[2] or "/"}
    if w.lower().startswith("file://"):
        return "file", {"path": unquote(urlsplit(w).path)}
    bare = re.match(r"(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d+)?(/|$)", w, re.I)
    if bare or re.match(r"[a-z][a-z0-9+.-]*://", w, re.I):
        u = urlsplit(w if not bare else "http://" + w)
        host = (u.hostname or "").lower()
        if host in LOCAL:
            port = u.port or (443 if u.scheme == "https" else 80)
            page = (u.path or "/") + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
            return "page", {"port": port, "page": page}
        if u.scheme in ("http", "https"):
            return "link", {"url": w}
        raise ValueError(f"grove can't show {w}: give a file, a localhost address or a web address")
    return "file", {"path": w}


def add_shown(state_root: Path, wt_path: Path | str, what: str, caption: str = "", by: str = "") -> dict:
    """Put something in the worktree's feed. A file outside the worktree is copied, so grove
    only ever hands out the worktree's files and what was shown."""
    kind, item = parse_target(what)
    item_id = uuid.uuid4().hex[:10]
    if kind == "file":
        wt = Path(wt_path).resolve()
        p = Path(item["path"]).expanduser()
        p = (p if p.is_absolute() else wt / p).resolve()
        if not p.is_file():
            raise ValueError(f"there's no file at {p}")
        if p == wt or wt in p.parents:
            item = {"path": p.relative_to(wt).as_posix()}
        else:
            if p.stat().st_size > MAX_COPY:
                raise ValueError(f"{p.name} is over {MAX_COPY // 1024 // 1024} MB")
            dest = state_root / "shown" / "files" / item_id / p.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
            item = {"copy": f"{item_id}/{p.name}"}
    item.update(id=item_id, time=time.time(), kind=kind, caption=caption.strip()[:300], by=by)
    f = feed_path(state_root, wt_path)
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(item) + "\n")
    lines = f.read_text(encoding="utf-8").splitlines()
    if len(lines) > KEEP * 2:
        f.write_text("\n".join(lines[-KEEP:]) + "\n", encoding="utf-8")
    return item


def load_shown(state_root: Path, wt_path: Path | str) -> list[dict]:
    """Newest first."""
    f = feed_path(state_root, wt_path)
    items = []
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                items.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        return []
    return items[::-1][:KEEP]


def kind_of(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext in IMAGES:
        return "image"
    if ext in PAGES:
        return "page"
    if ext == ".pdf":
        return "pdf"
    if ext in VIDEOS:
        return "video"
    if ext in MARKDOWN:
        return "markdown"
    return "text"


# ---------------------------------------------------------------- on an Alf computer


def on_alf() -> bool:
    exe = shutil.which("computer")
    return bool(exe) and "smartalfred" in os.path.realpath(exe)


def parse_alf_ports(text: str) -> list[dict]:
    """`computer ports`, line by line: {"port", "url" (its https address when shared, else ""),
    "idle" (shared, and nothing listens on it)}."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if not parts or not parts[0].isdigit():
            continue
        m = re.search(r"https://\S+", line)
        out.append({"port": int(parts[0]), "url": m[0] if m else "", "idle": bool(m) and "nothing listening" in line})
    return out


def alf_ports() -> list[dict] | None:
    """This computer's ports (parse_alf_ports), or None when `computer ports` can't say."""
    try:
        r = subprocess.run(["computer", "ports"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_alf_ports(r.stdout) if r.returncode == 0 else None


def alf_shared(port: int) -> str:
    """The https address the port has, if it's shared already."""
    return next((p["url"] for p in alf_ports() or [] if p["port"] == port), "")


def alf_unshare(port: int) -> bool:
    """No longer reachable from outside the computer."""
    try:
        r = subprocess.run(["computer", "unshare", str(port)], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


class IdlePorts:
    """Shared ports nothing listens on: due to be closed once they've stayed that way for `wait`
    seconds, so a dev server that restarts keeps its address. What grove asked Alf to close is
    checked on the next look: gone is closed; still shared, Alf didn't (asked again after `retry`)."""

    def __init__(self, wait: float = 600, retry: float = 3600):
        self.wait, self.retry = wait, retry
        self.since: dict[int, float] = {}  # port -> when it was first seen with nothing on it
        self.asked: dict[int, float] = {}  # port -> when grove last asked Alf to close it
        self.told: set[int] = set()  # ports Alf didn't close that grove has said so about

    def look(self, ports: list[dict], keep: set[int], now: float) -> dict[str, list[int]]:
        """{"close": due now, "closed": closed since the last look, "stuck": asked, still shared,
        not said yet}."""
        shared = {p["port"] for p in ports if p["url"]}
        idle = {p["port"] for p in ports if p["idle"] and p["port"] not in keep}
        self.since = {p: self.since.get(p, now) for p in idle}
        closed = sorted(p for p in self.asked if p not in shared)
        self.asked = {p: t for p, t in self.asked.items() if p in idle}  # in use again: not ours to close
        self.told &= set(self.asked)
        stuck = sorted(p for p in self.asked if p not in self.told)
        self.told |= set(stuck)
        close = sorted(p for p, t in self.since.items()
                       if now - t >= self.wait and now - self.asked.get(p, -self.retry) >= self.retry)
        return {"close": close, "closed": closed, "stuck": stuck}

    def asking(self, ports: list[int], now: float) -> None:
        self.asked.update(dict.fromkeys(ports, now))


def alf_share(port: int) -> str:
    """Share the port (for your organization, signed in): its https address."""
    url = alf_shared(port)
    if url:
        return url
    r = subprocess.run(["computer", "share", str(port)], capture_output=True, text=True, timeout=60)
    m = re.search(r"https://\S+", r.stdout)
    if r.returncode != 0 or not m:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"computer share {port} failed")
    return m[0]


# ---------------------------------------------------------------- what's running where


def listening() -> dict[int, tuple[str, str]]:
    """Ports something listens on (TCP), with the process's folder and name, as far as this user
    can see them: {port: (cwd, name)}."""
    try:
        if sys.platform.startswith("linux"):
            return _listening_linux()
        if sys.platform == "darwin":
            return _listening_mac()
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {}


def _listening_linux() -> dict[int, tuple[str, str]]:
    inodes: dict[str, int] = {}
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(name).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            parts = row.split()
            if len(parts) > 9 and parts[3] == "0A":  # LISTEN
                inodes[parts[9]] = int(parts[1].rsplit(":", 1)[1], 16)
    found: dict[int, tuple[str, str]] = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if target.startswith("socket:[") and target[8:-1] in inodes:
                port = inodes[target[8:-1]]
                try:
                    cwd = os.readlink(f"/proc/{pid}/cwd")
                    comm = Path(f"/proc/{pid}/comm").read_text().strip()
                except OSError:
                    cwd, comm = "", ""
                found.setdefault(port, (cwd, comm))
    return found


def _listening_mac() -> dict[int, tuple[str, str]]:
    out = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpcn"], capture_output=True,
                         text=True, timeout=10).stdout
    ports: dict[int, tuple[str, str]] = {}
    pid, comm = "", ""
    by_pid: dict[str, list[int]] = {}
    for line in out.splitlines():
        tag, value = line[:1], line[1:]
        if tag == "p":
            pid = value
        elif tag == "c":
            comm = value
        elif tag == "n" and ":" in value:
            try:
                port = int(value.rsplit(":", 1)[1])
            except ValueError:
                continue
            by_pid.setdefault(pid, []).append(port)
            ports.setdefault(port, ("", comm))
    if by_pid:
        cwds = subprocess.run(["lsof", "-a", "-d", "cwd", "-p", ",".join(by_pid), "-Fpn"],
                              capture_output=True, text=True, timeout=10).stdout
        pid = ""
        for line in cwds.splitlines():
            if line[:1] == "p":
                pid = line[1:]
            elif line[:1] == "n":
                for port in by_pid.get(pid, []):
                    ports[port] = (line[1:], ports[port][1])
    return ports


def ports_in(path: Path, found: dict[int, tuple[str, str]], skip: int = 0) -> list[dict]:
    """The ports of processes running in the worktree (their folder is in it)."""
    out = []
    root = str(path.resolve())
    for port, (cwd, name) in sorted(found.items()):
        if port == skip or not cwd:
            continue
        if cwd == root or cwd.startswith(root + os.sep):
            out.append({"port": port, "name": name})
    return out


def recent_images(path: Path, hours: int = 24, limit: int = 60) -> list[dict]:
    """Images changed and not committed, and those committed in the last day: newest first."""
    seen: dict[str, dict] = {}
    status = git.git("-c", "core.quotePath=false", "status", "--porcelain", "-z", "--untracked-files=all",
                     cwd=path, check=False)
    entries = status.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, name = entry[:2], entry[3:]
        if "R" in xy or "C" in xy:
            i += 1  # the old name follows
        if "D" in xy or Path(name).suffix.lower() not in IMAGES:
            continue
        try:
            mtime = (path / name).stat().st_mtime
        except OSError:
            continue
        seen[name] = {"path": name, "time": mtime, "how": "new" if xy in ("??", "A ") else "changed", "committed": False}
    log = git.git("-c", "core.quotePath=false", "log", f"--since={hours} hours ago", "-n", "300",
                  "--name-status", "--diff-filter=AMR", "--format=@%ct", cwd=path, check=False)
    when = 0.0
    for line in log.splitlines():
        if line.startswith("@"):
            when = float(line[1:] or 0)
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name = parts[-1]
        if name in seen or Path(name).suffix.lower() not in IMAGES or not (path / name).is_file():
            continue
        seen[name] = {"path": name, "time": when, "how": "new" if parts[0] == "A" else "changed", "committed": True}
    return sorted(seen.values(), key=lambda d: d["time"], reverse=True)[:limit]


# ---------------------------------------------------------------- the server


class Preview:
    """The preview server. file_for(repo, wt, rel) finds a worktree's file (None: not one to show);
    own_ports are grove's, never passed through."""

    def __init__(self, key: str, file_for: Callable[[str, str, str], Path | None],
                 copy_for: Callable[[str, str], Path | None], own_ports: Callable[[], set[int]]) -> None:
        self.key = key
        self.file_for = file_for
        self.copy_for = copy_for
        self.own_ports = own_ports
        self.port = 0
        self._server: ThreadingHTTPServer | None = None

    def start(self, host: str, port: int, tries: int = 20) -> bool:
        for p in range(port, port + tries):
            try:
                server = ThreadingHTTPServer((host, p), _Handler)
            except OSError:
                continue
            server.daemon_threads = True
            server.preview = self  # type: ignore[attr-defined]
            self._server, self.port = server, p
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True).start()
            return True
        return False

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def _cookies(header: str) -> dict[str, str]:
    out = {}
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k:
            out[k] = v
    return out


def _local_location(value: str, port: int) -> str:
    """http://localhost:5173/x (a dev server's redirect to itself) becomes /x."""
    try:
        u = urlsplit(value)
    except ValueError:
        return value
    if u.scheme in ("http", "https") and (u.hostname or "").lower() in LOCAL and (u.port or 80) in (port, 80):
        return (u.path or "/") + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
    return value


class _Handler(BaseHTTPRequestHandler):
    server_version = "grove"
    preview: Preview

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        self._route()

    do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_GET

    # -------------------------------------------------- routing

    def _route(self) -> None:
        self.preview = self.server.preview  # type: ignore[attr-defined]
        u = urlsplit(self.path)
        cookies = _cookies(self.headers.get("Cookie", ""))
        mine = u.path == PREFIX or u.path.startswith(PREFIX + "/")
        query = parse_qs(u.query)
        given = (query.get("k") or [""])[0] if mine else ""
        cookie = ""
        if given and secrets.compare_digest(given, self.preview.key):
            cookie = f"{KEY_COOKIE}={self.preview.key}; Max-Age=31536000"
        elif not secrets.compare_digest(cookies.get(KEY_COOKIE, ""), self.preview.key):
            return self._send(403, "text/html; charset=utf-8", _message(
                "Open it from grove",
                "This is where grove shows your dev servers and what agents show you. Open it from grove's app."))
        if not mine:
            port = cookies.get(PORT_COOKIE, "")
            if not port.isdigit():
                return self._send(404, "text/html; charset=utf-8", _message(
                    "No preview picked", "Pick a dev server in grove's Preview tab."))
            return self._proxy(int(port))
        sub = u.path[len(PREFIX):].lstrip("/")
        if sub == "go":
            return self._go(query, cookie)
        if sub.startswith("file/"):
            repo, _, rest = sub[5:].partition("/")
            wt, _, rel = rest.partition("/")
            p = self.preview.file_for(unquote(repo), unquote(wt), unquote(rel))
            return self._file(p, view="view" in query, cookie=cookie)
        if sub.startswith("copy/"):
            repo, _, rel = sub[5:].partition("/")
            return self._file(self.preview.copy_for(unquote(repo), unquote(rel)), view="view" in query, cookie=cookie)
        self._send(404, "text/plain", b"not found")

    # -------------------------------------------------- answers

    def _send(self, code: int, ctype: str, body: bytes, headers: dict | None = None, cache: str = "no-store",
              cookie: str = "") -> None:
        self.send_response(code)
        if cookie:
            self.send_header("Set-Cookie", f"{cookie}; Path=/; HttpOnly; SameSite=Lax{self._secure()}")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _secure(self) -> str:
        return "; Secure" if self.headers.get("X-Forwarded-Proto", "") == "https" else ""

    def _go(self, query: dict, cookie: str) -> None:
        """Point the preview at a port (the cookie), then go to the page."""
        port = (query.get("port") or [""])[0]
        page = (query.get("path") or ["/"])[0] or "/"
        if not port.isdigit() or not 0 < int(port) < 65536 or int(port) in self.preview.own_ports():
            return self._send(400, "text/plain", b"no such port")
        if not page.startswith("/") or page.startswith("//") or page.startswith(PREFIX):
            page = "/"
        self.send_response(302)
        self.send_header("Location", page)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for c in (cookie, f"{PORT_COOKIE}={int(port)}"):
            if c:
                self.send_header("Set-Cookie", f"{c}; Path=/; HttpOnly; SameSite=Lax{self._secure()}")
        self.end_headers()

    def _file(self, p: Path | None, view: bool = False, cookie: str = "") -> None:
        if p is None:
            return self._send(404, "text/html; charset=utf-8", _message("Not here", "That file isn't there any more."),
                              cookie=cookie)
        kind = kind_of(p.name)
        if view and kind in ("markdown", "text"):
            return self._send(200, "text/html; charset=utf-8", _render(p, kind), cookie=cookie)
        ctype = mimetypes.guess_type(p.name)[0] or ("text/plain; charset=utf-8" if kind == "text" else "application/octet-stream")
        if ctype.startswith("text/") and "charset" not in ctype:
            ctype += "; charset=utf-8"
        try:
            stat = p.stat()
            stamp = formatdate(stat.st_mtime, usegmt=True)
            if self.headers.get("If-Modified-Since") == stamp and not cookie:
                self.send_response(304)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            body = p.read_bytes()
        except OSError:
            return self._send(404, "text/plain", b"can't read it")
        self._send(200, ctype, body, {"Last-Modified": stamp}, cache="no-cache", cookie=cookie)

    # -------------------------------------------------- the dev server, passed through

    def _proxy(self, port: int) -> None:
        self.close_connection = True
        try:
            up = socket.create_connection(("localhost", port), timeout=5)
        except OSError:
            return self._send(502, "text/html; charset=utf-8", _message(
                f"Nothing on port {port}", f"Nothing answers on port {port} here: the dev server stopped, "
                "or it hasn't started yet."))
        up.settimeout(None)
        try:
            self._pass(up, port)
        except OSError:
            pass
        finally:
            try:
                up.close()
            except OSError:
                pass

    def _pass(self, up: socket.socket, port: int) -> None:
        upgrade = self.headers.get("Upgrade", "").lower() == "websocket"
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            return self._send(411, "text/plain", b"send a Content-Length")
        lines = [f"{self.command} {self.path} HTTP/1.1", f"Host: localhost:{port}"]
        for k, v in self.headers.items():
            lk = k.lower()
            if lk in HOP and not (upgrade and lk in ("connection", "upgrade")):
                continue
            if lk in ("x-forwarded-host", "x-forwarded-proto", "x-forwarded-port"):
                continue  # the app is at localhost, as far as it knows (frameworks check Origin against it)
            if lk == "cookie":
                # this grove's own are kept back; another grove's (one you're previewing) goes through
                mine = {KEY_COOKIE, APP_COOKIE, PORT_COOKIE} | {f"{APP_COOKIE}_{p}" for p in self.preview.own_ports()}
                v = "; ".join(f"{a}={b}" for a, b in _cookies(v).items() if a not in mine)
                if not v:
                    continue
            if lk in ("origin", "referer"):
                u = urlsplit(v)
                v = f"http://localhost:{port}" + (v[len(f"{u.scheme}://{u.netloc}"):] if lk == "referer" else "")
            lines.append(f"{k}: {v}")
        if not upgrade:
            lines.append("Connection: close")
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length > 0 else b""
        up.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body)

        rf = up.makefile("rb")
        status = rf.readline(65537)
        if not status:
            return self._send(502, "text/plain", b"the dev server closed the connection")
        try:
            code = int(status.split()[1])
        except (IndexError, ValueError):
            code = 0
        switching = upgrade and code == 101
        out = [status.decode("latin-1").rstrip("\r\n")]
        vary = False
        while True:
            line = rf.readline(65537)
            if line in (b"\r\n", b"\n", b""):
                break
            k, _, v = line.decode("latin-1").rstrip("\r\n").partition(":")
            v, lk = v.strip(), k.lower()
            if lk == "x-frame-options":
                continue  # it's shown in grove's frame
            if lk == "content-security-policy":
                v = "; ".join(d for d in (s.strip() for s in v.split(";")) if d and not d.lower().startswith("frame-ancestors"))
                if not v:
                    continue
            if lk == "location":
                v = _local_location(v, port)
            if lk == "set-cookie":
                v = re.sub(r";\s*domain=[^;]*", "", v, flags=re.I)
            if lk in ("connection", "keep-alive") and not switching:
                continue
            if lk == "vary":
                vary, v = True, v + ", Cookie"
            out.append(f"{k}: {v}")
        if not switching:
            out.append("Connection: close")
            if not vary:
                out.append("Vary: Cookie")  # one address, several dev servers: don't mix up their files
        self.wfile.write(("\r\n".join(out) + "\r\n\r\n").encode("latin-1"))
        if switching:
            def upstream() -> None:
                try:
                    while data := self.rfile.read1(65536):
                        up.sendall(data)
                except OSError:
                    pass
                try:
                    up.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

            threading.Thread(target=upstream, daemon=True).start()
        while data := rf.read1(65536):
            self.wfile.write(data)
            if switching:
                self.wfile.flush()


def _message(title: str, text: str) -> bytes:
    return f"""<!doctype html><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{background:#0D1017;color:#D6DAE4;font:15px/1.5 system-ui,sans-serif;display:grid;place-items:center;
height:100vh;margin:0}}div{{max-width:440px;padding:24px}}h1{{font-size:17px;margin:0 0 8px}}a{{color:#7AA2FF}}
b{{color:#5BD69A}}</style><div><h1>{html.escape(title)}</h1><p>{text}</p></div>""".encode()


def _render(p: Path, kind: str) -> bytes:
    """Markdown as a page, code highlighted, in grove's colours."""
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if len(text) > 2_000_000:
        text = text[:2_000_000] + "\n…"
    if kind == "markdown":
        from markdown_it import MarkdownIt

        def fence(code: str, lang: str, _attrs: str) -> str:
            from pygments import highlight
            from pygments.formatters import HtmlFormatter
            from pygments.lexers import get_lexer_by_name
            from pygments.util import ClassNotFound

            try:
                lexer = get_lexer_by_name(lang)
            except ClassNotFound:
                return ""  # as it is
            return highlight(code, lexer, HtmlFormatter(style="github-dark", noclasses=True, nowrap=True))

        md = MarkdownIt("commonmark", {"html": False, "highlight": fence}).enable("table").enable("strikethrough")
        body = f"<article>{md.render(text)}</article>"
    else:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import TextLexer, guess_lexer_for_filename
        from pygments.util import ClassNotFound

        try:
            lexer = guess_lexer_for_filename(p.name, text)
        except ClassNotFound:
            lexer = TextLexer()
        body = highlight(text, lexer, HtmlFormatter(style="github-dark", noclasses=True, linenos="table",
                                                    nobackground=True))
    return f"""<!doctype html><meta charset="utf-8"><title>{html.escape(p.name)}</title>
<style>body{{background:#0D1017;color:#D6DAE4;font:15px/1.6 system-ui,sans-serif;margin:0;padding:24px 32px}}
article{{max-width:820px;margin:0 auto}}a{{color:#7AA2FF}}h1,h2,h3{{line-height:1.25}}h1,h2{{border-bottom:1px solid #272D3B;padding-bottom:.3em}}
code,pre{{font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace}}:not(pre)>code{{background:#1A1F2B;padding:.1em .35em;border-radius:4px}}
pre{{background:#131722;padding:12px 14px;border-radius:6px;overflow:auto}}blockquote{{color:#8189A0;border-left:3px solid #272D3B;margin:0;padding-left:14px}}
table{{border-collapse:collapse}}td,th{{border:1px solid #272D3B;padding:4px 10px}}img{{max-width:100%}}
.highlight pre{{background:none;padding:0}}.linenos{{color:#4E566A;padding-right:14px;user-select:none}}.highlighttable td{{border:0}}</style>
{body}""".encode()
