"""grove's terminals: chats, agents, shells, installers and deploys, each a program on a pty that
any number of browser tabs can watch and type into. What a terminal printed is kept (its last MB),
so a tab that opens later, or comes back after a dropped connection, sees it all."""

from __future__ import annotations

import itertools
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from .. import compat
from ..term import Session, plain_text

KEEP = 1024 * 1024
Hook = Callable[["Term", int], None]


class Term:
    def __init__(self, terms: "Terms", key: str, label: str, kind: str, repo: str = "", wt: str = "") -> None:
        self.terms = terms
        self.id = uuid.uuid4().hex[:10]
        self.key = key  # what it is (chat:<id>, agent:<path>, ...): opening that again shows this one
        self.label = label
        self.kind = kind  # chat, agent, shell, tool, deploy, clone, update, computer, run
        self.repo = repo
        self.wt = wt
        self.cwd = ""
        self.argv: list[str] = []
        self.lock = threading.RLock()
        self.buf = bytearray()
        self.subs: list[Callable[[bytes | None], None]] = []
        self.session: Session | None = None
        self.size = (30, 100)
        self.exit_code: int | None = None
        self.error = ""
        self.started = time.time()
        self.order = next(terms.counter)
        self.then: list[Hook] = []  # run once the program ends: may start another (start() again)

    # -------------------------------------------------- running

    def start(self, argv: list[str], cwd: Path | str, then: Hook | None = None, env: dict | None = None) -> None:
        self.argv, self.cwd = compat.resolve_exe(list(argv)), str(cwd)
        self.exit_code, self.error = None, ""
        if then is not None:
            self.then.append(then)
        if self.session is not None:  # a next step in the same terminal (install, then sign in)
            self._output(b"\r\n")
        rows, cols = self.size
        # On an Alf computer, each login shell outside tmux starts grove (`grove _computer-start`,
        # from ~/.bashrc) unless GROVE_START=0. grove is running already: a shell in its page starting
        # it again would sit inside this one, and `exit` would leave only that.
        env = {**(os.environ if env is None else env), "GROVE_START": "0"}
        try:
            self.session = Session(self.argv, self.cwd, rows, cols, env=env, on_output=self._output,
                                   on_exit=self._exited)
        except Exception as e:  # pywinpty refusing, a folder that's gone
            self.session = None
            self.error = f"Couldn't start {self.argv[0] if self.argv else 'it'}: {e}"
            self._output(f"\r\n\x1b[31m{self.error}\x1b[0m\r\n".encode())
            self._exited(127)
            return
        self.terms.changed()

    @property
    def alive(self) -> bool:
        return self.session is not None and self.session.alive

    def _output(self, raw: bytes) -> None:
        with self.lock:
            self.buf += raw
            if len(self.buf) > KEEP * 2:
                del self.buf[: len(self.buf) - KEEP]
            subs = list(self.subs)
        for fn in subs:
            fn(raw)

    def _exited(self, code: int) -> None:
        self.exit_code = code
        hooks, self.then = self.then, []
        for hook in hooks:
            try:
                hook(self, code)
            except Exception as e:  # a hook's mistake shouldn't take the terminal down
                self._output(f"\r\n\x1b[31mgrove: {e}\x1b[0m\r\n".encode())
        if not self.alive:  # (a hook may have started the next step)
            with self.lock:
                subs = list(self.subs)
            for fn in subs:
                fn(None)
        self.terms.changed()

    # -------------------------------------------------- watching it

    def attach(self, fn: Callable[[bytes | None], None]) -> bytes:
        """fn gets what comes from now on (None: it ended); returns what came before."""
        with self.lock:
            self.subs.append(fn)
            return bytes(self.buf)

    def detach(self, fn: Callable[[bytes | None], None]) -> None:
        with self.lock:
            if fn in self.subs:
                self.subs.remove(fn)

    def write(self, data: str) -> None:
        if self.session is not None:
            self.session.write(data)

    def resize(self, rows: int, cols: int) -> None:
        self.size = (max(rows, 2), max(cols, 10))
        if self.session is not None and self.session.alive:
            self.session.resize(*self.size)

    def terminate(self) -> None:
        self.then = []
        if self.session is not None:
            self.session.terminate()

    def text(self, tail: int = 200_000) -> str:
        with self.lock:
            return plain_text(bytes(self.buf[-tail:]))

    def info(self) -> dict:
        return {
            "id": self.id, "key": self.key, "label": self.label, "kind": self.kind, "repo": self.repo,
            "wt": self.wt, "alive": self.alive, "exit_code": self.exit_code, "error": self.error,
            "started": self.started, "order": self.order, "cwd": self.cwd,
        }


class Terms:
    def __init__(self, on_change: Callable[[], None] = lambda: None) -> None:
        self.items: dict[str, Term] = {}
        self.lock = threading.Lock()
        self.counter = itertools.count()
        self.on_change = on_change

    def changed(self) -> None:
        self.on_change()

    def open(self, key: str, argv: list[str], cwd: Path | str, label: str, kind: str, repo: str = "", wt: str = "",
             then: Hook | None = None, env: dict | None = None, again: bool = False) -> Term:
        """The terminal for key: the one running already (unless again), or a new one running argv."""
        with self.lock:
            old = next((t for t in self.items.values() if t.key == key), None)
            if old is not None and old.alive and not again:
                return old
            if old is not None:
                old.terminate()
                self.items.pop(old.id, None)
            t = Term(self, key, label, kind, repo, wt)
            self.items[t.id] = t
        t.start(argv, cwd, then=then, env=env)
        self.changed()
        return t

    def get(self, tid: str) -> Term | None:
        return self.items.get(tid)

    def by_key(self, key: str) -> Term | None:
        return next((t for t in self.items.values() if t.key == key), None)

    def close(self, tid: str) -> None:
        with self.lock:
            t = self.items.pop(tid, None)
        if t is not None:
            t.terminate()
            self.changed()

    def list(self) -> list[dict]:
        return [t.info() for t in sorted(self.items.values(), key=lambda t: t.order)]

    def running(self) -> list[Term]:
        return [t for t in self.items.values() if t.alive]

    def stop_all(self) -> None:
        for t in list(self.items.values()):
            t.terminate()


def env_for_terms() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("GROVE_SERVER", None)
    return env
