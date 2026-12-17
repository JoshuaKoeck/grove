import json
import random
import socket
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

FAKE_AGENT = textwrap.dedent(
    """
    import sys, pathlib
    mode, prompt = sys.argv[1], sys.argv[2]
    with open("agent_calls.txt", "a") as f:
        f.write(f"{mode}: {prompt.splitlines()[0]}\\n")
    print(f"agent ({mode}) working on: {prompt.splitlines()[0]}")
    if "failed with exit code" in prompt and pathlib.Path(".can_fix").exists():
        pathlib.Path("fixed.txt").write_text("ok")
    if "failed with exit code" in prompt and pathlib.Path(".fix.sh").exists():
        import subprocess
        subprocess.run(["sh", ".fix.sh"], check=True)  # what a test has the agent do to fix it
    if "AGENT_FAIL" in prompt:
        sys.exit(2)
    """
)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A git repo plus an isolated grove config using a fake agent."""
    cfg = tmp_path / "config"
    cfg.mkdir()
    agent = tmp_path / "fake_agent.py"
    agent.write_text(FAKE_AGENT)
    # forward slashes: valid in a TOML string and accepted by Windows
    py = Path(sys.executable).as_posix()
    agent = agent.as_posix()
    (cfg / "config.toml").write_text(
        textwrap.dedent(
            f"""
            default_agent = "fake"
            notify = false

            autostart = false
            check_tools = false
            alf_ad = false
            [agents.fake]
            label = "Fake"
            interactive = "true"
            resume = "true"
            run = "'{py}' '{agent}' fresh {{prompt}}"
            run_continue = "'{py}' '{agent}' continue {{prompt}}"
            """
        )
    )
    (cfg / "tasks.toml").write_text("")
    monkeypatch.setenv("GROVE_CONFIG_DIR", str(cfg))
    # Not on an Alf computer, even when the tests run on one: else each server shares its ports
    # there for real (`computer share`), and its links change under the test.
    from grove.web import preview

    monkeypatch.setattr(preview, "on_alf", lambda: False)
    monkeypatch.delenv("GROVE_ON_ALF", raising=False)

    repo = tmp_path / "proj"
    repo.mkdir()
    run = lambda *a: subprocess.run(a, cwd=repo, check=True, capture_output=True)  # noqa: E731
    run("git", "init", "-q", "-b", "main")
    run("git", "config", "user.email", "t@example.com")
    run("git", "config", "user.name", "T")
    (repo / "README.md").write_text("hi\n")
    run("git", "add", ".")
    run("git", "commit", "-qm", "init")

    class E:
        root = repo
        config = cfg

        @staticmethod
        def tasks(toml: str) -> None:
            (cfg / "tasks.toml").write_text(textwrap.dedent(toml))

    return E


@pytest.fixture
def app(env):
    """grove's server on free ports, with the test repo added."""
    with open(env.config / "config.toml", "a") as f:
        f.write("\ncheck_updates = false\n")
    from grove.web import api, server

    api.register(env.root)
    for _ in range(20):
        s = server.Server("127.0.0.1", random.randrange(20000, 60000, 2))
        try:
            s.start()
            break
        except OSError:
            continue
    threading.Thread(target=s.serve, daemon=True).start()
    yield s
    s.stop()


class Client:
    """The page, talking to grove's server."""

    def __init__(self, s, cookie: bool = True) -> None:
        self.port = s.port
        self.cookie = f"grove_key_{s.port}={s.key}" if cookie else ""

    def request(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        data = json.dumps(body).encode() if body is not None else b""
        h = {"Host": f"localhost:{self.port}", "Connection": "close", **(headers or {})}
        if self.cookie:
            h["Cookie"] = self.cookie
        if data:
            h["Content-Type"] = "application/json"
            h["Content-Length"] = str(len(data))
        req = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
        with socket.create_connection(("127.0.0.1", self.port), timeout=15) as sock:
            sock.sendall(req.encode() + data)
            out = b""
            while chunk := sock.recv(65536):
                out += chunk
        head, _, rest = out.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        hdrs: dict[str, list[str]] = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            hdrs.setdefault(k.strip().lower(), []).append(v.strip())
        return int(lines[0].split()[1]), hdrs, rest

    def get(self, _what: str, **params):
        from urllib.parse import urlencode

        status, _, body = self.request("GET", f"/api/{_what}?{urlencode(params)}")
        data = json.loads(body)
        assert status == 200, data
        return data

    def post(self, _action: str, ok: bool = True, **body):
        status, _, raw = self.request("POST", f"/api/{_action}", body,
                                      {"X-Grove": "1", "Origin": f"http://localhost:{self.port}"})
        data = json.loads(raw)
        if ok:
            assert status == 200, data
        return data if ok else (status, data)
