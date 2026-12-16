"""grove in your browser: a page beside grove, like an app's preview pane.

grove serves it on one port (7300, or the next free one) of the machine it runs on. On an Alf
computer grove shares that port (`computer share`), which gives it an https address only your
organization's people can open, signed in; elsewhere it's http://localhost:7300 (over SSH, forward
the port). Either way a key in the link (kept in .git/grove/panel.json) keeps everyone else out.

For the worktree open in grove (the page follows along) it shows:
- Preview: a dev server running in the worktree. It's passed through the panel's own address, so
  one port reaches every dev server; which one is a cookie (grove_port).
- Files: what the agent showed you (its `show` tool, in approvals.py) and the images changed lately.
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
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import git
from .store import Store, key_for

PORT = 7300
TRIES = 20
PREFIX = "/_grove"
KEY_COOKIE = "grove_key"
PORT_COOKIE = "grove_port"
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif", ".bmp", ".ico"}
VIDEOS = {".mp4", ".webm", ".mov", ".ogg"}
PAGES = {".html", ".htm"}
MARKDOWN = {".md", ".markdown", ".mdx"}
# Files the panel won't hand out unless the agent showed that very file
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
    """Put something in the worktree's feed. A file outside the worktree is copied, so the panel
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


# ---------------------------------------------------------------- the panel's address


def info_path(state_root: Path) -> Path:
    return state_root / "panel.json"


def read_info(state_root: Path) -> dict:
    try:
        return json.loads(info_path(state_root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def link(state_root: Path) -> str:
    """The address grove's panel has for you, when grove is open (for the agent to pass on)."""
    info = read_info(state_root)
    pid = info.get("pid")
    if not info.get("url") or not isinstance(pid, int):
        return ""
    try:
        if sys.platform != "win32":
            os.kill(pid, 0)
    except OSError:
        return ""
    return info["url"]


def on_alf() -> bool:
    exe = shutil.which("computer")
    return bool(exe) and "smartalfred" in os.path.realpath(exe)


def alf_shared(port: int) -> str:
    """The https address the port has, if it's shared already."""
    try:
        out = subprocess.run(["computer", "ports"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] == str(port):
            m = re.search(r"https://\S+", line)
            return m[0] if m else ""
    return ""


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


class Panel:
    """The server, in a thread of grove's own process. grove tells it which worktrees there are and
    which one is open; it hands out its address."""

    def __init__(self, repo: git.Repo, port: int = PORT):
        self.repo = repo
        self.store = Store(repo.state_root)
        self.wanted = port
        self.port = 0
        self.url = ""  # the address you open (with the key)
        self.base = ""  # without it
        self.shared = False  # an Alf address
        info = read_info(repo.state_root)
        self.key = info.get("key") or secrets.token_urlsafe(18)
        self.worktrees: list[git.Worktree] = []
        self.current: Path | None = None
        self.version = 1
        self.cond = threading.Condition()
        self.clients = 0
        self.closing = False
        self._server: ThreadingHTTPServer | None = None
        self._ports: dict[int, tuple[str, str]] = {}
        self._ports_at = 0.0
        self._sig: object = None

    # -------------------------------------------------- running

    def start(self) -> bool:
        for port in range(self.wanted, self.wanted + TRIES):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
            except OSError:
                continue
            server.daemon_threads = True
            server.panel = self  # type: ignore[attr-defined]
            self._server, self.port = server, port
            break
        else:
            return False
        self.base = f"http://localhost:{self.port}"
        self._save()
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()
        if on_alf():  # shared before (it stays shared): its address
            threading.Thread(target=self._find_share, daemon=True).start()
        return True

    def _find_share(self) -> None:
        shared = alf_shared(self.port)
        if shared and not self.shared:
            self.base, self.shared = shared, True
            self._save()

    def stop(self) -> None:
        with self.cond:
            self.closing = True
            self.cond.notify_all()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        info = read_info(self.repo.state_root)
        if info.get("pid") == os.getpid():
            info.pop("pid", None)
            self._write(info)

    def share(self) -> str:
        """On an Alf computer: the https address (shared now if it isn't yet)."""
        if on_alf() and not self.shared:
            self.base, self.shared = alf_share(self.port), True
            self._save()
        return self.url

    def _save(self) -> None:
        self.url = f"{self.base}{PREFIX}/?k={self.key}"
        self._write({"port": self.port, "key": self.key, "url": self.url, "shared": self.shared, "pid": os.getpid()})

    def _write(self, info: dict) -> None:
        f = info_path(self.repo.state_root)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(info), encoding="utf-8")
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass

    # -------------------------------------------------- what grove tells it

    def set_worktrees(self, wts: list[git.Worktree]) -> None:
        if [w.path for w in wts] != [w.path for w in self.worktrees]:
            self.worktrees = list(wts)
            self.bump()

    def set_current(self, path: Path | None) -> None:
        if path is not None and path != self.current:
            self.current = path
            self.bump()

    def bump(self) -> None:
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def _watch(self) -> None:
        """While a page is open: notice what the agent showed, tasks moving on and dev servers
        starting or stopping, and tell the page."""
        ports: tuple = ()
        while not self.closing:
            try:
                if self.clients:  # (looking for dev servers costs a little: only for a page)
                    ports = tuple(sorted(self.ports(fresh=True)))
                sig = (self._feed_sig(), ports)
            except Exception:
                sig = self._sig
            if self._sig is not None and sig != self._sig:
                self.bump()
            self._sig = sig
            time.sleep(1.5)

    def _feed_sig(self) -> tuple:
        out = []
        for w in self.worktrees:
            for f in (feed_path(self.repo.state_root, w.path), self.store.dir(w.path) / "state.json"):
                try:
                    out.append(f.stat().st_mtime_ns)
                except OSError:
                    out.append(0)
        return tuple(out)

    def ports(self, fresh: bool = False) -> dict[int, tuple[str, str]]:
        if fresh or time.monotonic() - self._ports_at > 2:
            self._ports, self._ports_at = listening(), time.monotonic()
        return self._ports

    # -------------------------------------------------- what the page reads

    def worktree(self, key: str) -> git.Worktree | None:
        return next((w for w in self.worktrees if key_for(w.path) == key), None)

    def state(self, key: str) -> dict:
        found = self.ports()
        wts = [
            {"key": key_for(w.path), "name": w.name, "branch": w.branch, "main": w.is_main,
             "ports": ports_in(w.path, found, skip=self.port)}
            for w in self.worktrees
        ]
        following = key_for(self.current) if self.current is not None else ""
        wt = self.worktree(key) or self.worktree(following) or (self.worktrees[0] if self.worktrees else None)
        out: dict = {"version": self.version, "repo": self.repo.name, "following": following, "worktrees": wts}
        if wt is None:
            return out
        wkey = key_for(wt.path)
        shown, same = [], set()
        for item in load_shown(self.repo.state_root, wt.path):
            what = (item.get("kind"), item.get("path") or item.get("copy"), item.get("port"), item.get("page"), item.get("url"))
            if what in same:
                continue  # shown again: the newest is enough
            same.add(what)
            if item.get("kind") == "file":
                name = item.get("path") or item.get("copy", "")
                item["name"] = Path(name).name
                item["type"] = kind_of(name)
                item["src"] = (f"{PREFIX}/file/{wkey}/{quote(item['path'])}" if item.get("path")
                               else f"{PREFIX}/copy/{quote(item.get('copy', ''))}")
            shown.append(item)
        try:
            shown_paths = {i.get("path") for i in shown}
            images = [i for i in recent_images(wt.path) if i["path"] not in shown_paths]
        except Exception:
            images = []
        for img in images:
            img["src"] = f"{PREFIX}/file/{wkey}/{quote(img['path'])}"
            img["name"] = Path(img["path"]).name
        out["wt"] = {"key": wkey, "name": wt.name, "shown": shown, "images": images}
        return out

    def file_for(self, key: str, rel: str) -> Path | None:
        """A worktree's file the page may have: not .git's, and nothing secret-looking unless the
        agent showed that very file."""
        wt = self.worktree(key)
        if wt is None:
            return None
        root = wt.path.resolve()
        p = (root / rel).resolve()
        if root not in p.parents or not p.is_file():
            return None
        relp = p.relative_to(root).as_posix()
        if relp == ".git" or relp.startswith(".git/"):
            return None
        if SECRET.search(relp):
            shown = {i.get("path") for i in load_shown(self.repo.state_root, wt.path)}
            if relp not in shown:
                return None
        return p

    def copy_for(self, rel: str) -> Path | None:
        root = (self.repo.state_root / "shown" / "files").resolve()
        p = (root / rel).resolve()
        return p if root in p.parents and p.is_file() else None


def _page() -> bytes:
    return resources.files("grove").joinpath("panel.html").read_bytes()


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
    panel: Panel

    def log_message(self, format: str, *args: object) -> None:  # quiet: grove's screen is a TUI
        pass

    def do_GET(self) -> None:
        self._route()

    do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_GET

    # -------------------------------------------------- routing

    def _route(self) -> None:
        self.panel = self.server.panel  # type: ignore[attr-defined]
        u = urlsplit(self.path)
        cookies = _cookies(self.headers.get("Cookie", ""))
        mine = u.path == PREFIX or u.path.startswith(PREFIX + "/")
        query = parse_qs(u.query)
        given = (query.get("k") or [""])[0] if mine else ""
        if given and secrets.compare_digest(given, self.panel.key):
            return self._redirect(f"{PREFIX}/", cookie=f"{KEY_COOKIE}={self.panel.key}; Max-Age=31536000")
        if not secrets.compare_digest(cookies.get(KEY_COOKIE, ""), self.panel.key):
            return self._send(403, "text/html; charset=utf-8", _message(
                "Open it with grove's link",
                "This is grove's panel. Open it with the link grove gives you: <b>Browser ↗</b>, top right in grove."))
        if not mine:
            port = cookies.get(PORT_COOKIE, "")
            if not port.isdigit():
                return self._redirect(f"{PREFIX}/")
            return self._proxy(int(port))
        sub = u.path[len(PREFIX):].lstrip("/")
        if sub in ("", "index.html"):
            return self._send(200, "text/html; charset=utf-8", _page())
        if sub == "state":
            body = json.dumps(self.panel.state((query.get("wt") or [""])[0])).encode()
            return self._send(200, "application/json", body)
        if sub == "events":
            return self._events()
        if sub == "go":
            return self._go(query)
        if sub.startswith("file/"):
            key, _, rel = sub[5:].partition("/")
            p = self.panel.file_for(key, unquote(rel))
            return self._file(p, view="view" in query)
        if sub.startswith("copy/"):
            return self._file(self.panel.copy_for(unquote(sub[5:])), view="view" in query)
        self._send(404, "text/plain", b"not found")

    # -------------------------------------------------- answers

    def _send(self, code: int, ctype: str, body: bytes, headers: dict | None = None, cache: str = "no-store") -> None:
        self.send_response(code)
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

    def _redirect(self, where: str, cookie: str = "") -> None:
        self.send_response(302)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", f"{cookie}; Path=/; HttpOnly; SameSite=Lax{self._secure()}")
        self.end_headers()

    def _go(self, query: dict) -> None:
        """Point the preview at a port (the cookie), then go to the page."""
        port = (query.get("port") or [""])[0]
        page = (query.get("path") or ["/"])[0] or "/"
        if not port.isdigit() or not 0 < int(port) < 65536 or int(port) == self.panel.port:
            return self._send(400, "text/plain", b"no such port")
        if not page.startswith("/") or page.startswith("//") or page.startswith(PREFIX):
            page = "/"
        self._redirect(page, cookie=f"{PORT_COOKIE}={int(port)}")

    def _file(self, p: Path | None, view: bool = False) -> None:
        if p is None:
            return self._send(404, "text/html; charset=utf-8", _message("Not here", "That file isn't there any more."))
        kind = kind_of(p.name)
        if view and kind in ("markdown", "text"):
            return self._send(200, "text/html; charset=utf-8", _render(p, kind))
        ctype = mimetypes.guess_type(p.name)[0] or ("text/plain; charset=utf-8" if kind == "text" else "application/octet-stream")
        if ctype.startswith("text/") and "charset" not in ctype:
            ctype += "; charset=utf-8"
        try:
            stat = p.stat()
            stamp = formatdate(stat.st_mtime, usegmt=True)
            if self.headers.get("If-Modified-Since") == stamp:
                self.send_response(304)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            body = p.read_bytes()
        except OSError:
            return self._send(404, "text/plain", b"can't read it")
        self._send(200, ctype, body, {"Last-Modified": stamp}, cache="no-cache")

    def _events(self) -> None:
        """Server-sent events: the state's version, whenever it changes (and a ping now and then)."""
        panel = self.panel
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        with panel.cond:
            panel.clients += 1
        last = -1
        try:
            while True:
                with panel.cond:
                    panel.cond.wait_for(lambda: panel.version != last or panel.closing, timeout=15)
                    version, closing = panel.version, panel.closing
                if closing:
                    break
                if version != last:
                    self.wfile.write(f"data: {version}\n\n".encode())
                    last = version
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with panel.cond:
                panel.clients -= 1
        self.close_connection = True

    # -------------------------------------------------- the dev server, passed through

    def _proxy(self, port: int) -> None:
        self.close_connection = True
        try:
            up = socket.create_connection(("localhost", port), timeout=5)
        except OSError:
            return self._send(502, "text/html; charset=utf-8", _message(
                f"Nothing on port {port}", f"Nothing answers on port {port} here: the dev server stopped, "
                f"or it hasn't started yet. <a href='{PREFIX}/' target='_top'>Back to grove's panel</a>"))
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
                v = "; ".join(f"{a}={b}" for a, b in _cookies(v).items() if a not in (KEY_COOKIE, PORT_COOKIE))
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
                continue  # it's shown in the panel's frame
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
    """Markdown as a page, code highlighted, in the panel's colours."""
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
