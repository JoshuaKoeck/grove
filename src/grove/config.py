"""Settings (config.toml) and default tasks (tasks.toml), both edited in grove's Settings or by hand."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import tomllib
from dataclasses import asdict, dataclass, field
from importlib import resources
from pathlib import Path

import tomli_w

WHEN_CHOICES = ("on_create", "before_each", "after_each", "at_end", "base_moved")
WHEN_LABELS = {
    "on_create": "When a feature is made",
    "before_each": "Before each prompt",
    "after_each": "After each prompt",
    "at_end": "When the queue is done",
    "base_moved": "When its base branch moves on",  # another feature merged into main, say: grove looks every few minutes
}
KIND_CHOICES = ("prompt", "shell")
ON_FAIL_CHOICES = ("stop", "continue", "fix")
ON_FAIL_LABELS = {
    "stop": "Count it as failed",  # the queue stops then only when "Keep going after a failure" is off
    "continue": "Keep going",
    "fix": "Ask the agent to fix it, then retry",
}


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(os.environ.get("GROVE_CONFIG_DIR") or Path(base) / "grove")


@dataclass
class Agent:
    key: str
    label: str
    interactive: str
    resume: str
    run: str
    run_continue: str
    output: str = ""
    stdin_prompt: str | None = None  # Windows .cmd shims: send the prompt on stdin, {prompt} -> this
    chat_start: str = ""  # added to `interactive` to give a chat's session its id ({session})
    chat_resume: str = ""  # added to `interactive` to reopen that session
    access: dict[str, str] = field(default_factory=dict)  # level -> what {access} becomes
    grove_prompts: bool = False  # Claude Code: its permission prompts and questions come to grove
    read_only: str = ""  # what {access} becomes to look without changing anything (✨ Recommend)
    models: list[str] = field(default_factory=list)  # the models a feature can pick
    model: str = ""  # how the agent's CLI takes one: "--model {model}"
    catalog: str = ""  # "opencode" or "codex": the models (and their efforts) are asked of the CLI (models.py)
    efforts: list[str] = field(default_factory=list)  # how hard it may think (with a catalog: per model)
    effort: str = ""  # how the CLI takes one: "--effort {effort}"
    attach: str = ""  # lets it read a prompt's attached images: "--add-dir {dir}" ({dir}: the folder they're in)

    def model_argv(self, model: str) -> list[str]:
        """The arguments for this model: none for the agent's own default, or a model it doesn't offer
        (with a catalog, what the CLI listed when it was picked)."""
        if not model or "{model}" not in self.model or (not self.catalog and model not in self.models):
            return []
        return [p.replace("{model}", model) for p in shlex.split(self.model)]

    def effort_argv(self, effort: str) -> list[str]:
        """The arguments for this effort: none for the model's own."""
        if not effort or "{effort}" not in self.effort or (not self.catalog and effort not in self.efforts):
            return []
        return [p.replace("{effort}", effort) for p in shlex.split(self.effort)]

    def attach_argv(self, folder: str) -> list[str]:
        """The arguments that let it read the attached images' folder (none: it reads where it likes)."""
        return [folder if p == "{dir}" else p for p in shlex.split(self.attach)]

    @property
    def has_access(self) -> bool:
        """Does the run command take the access level? (A run line of your own may not.)"""
        return "{access}" in self.run and "{access}" in self.run_continue


@dataclass
class DefaultTask:
    name: str
    when: str
    kind: str
    run: str
    enabled: bool = True
    on_fail: str = "stop"
    max_fixes: int = 3
    scope: str = "global"  # "global" or "repo"; not written to file

    def to_toml(self) -> dict:
        d = asdict(self)
        d.pop("scope")
        if d["on_fail"] != "fix":
            d.pop("max_fixes")
        return d

    @classmethod
    def from_toml(cls, d: dict, scope: str) -> "DefaultTask":
        when = d.get("when", "at_end")
        kind = d.get("kind", "shell")
        on_fail = d.get("on_fail", "stop")
        return cls(
            name=str(d.get("name", "Task")),
            when=when if when in WHEN_CHOICES else "at_end",
            kind=kind if kind in KIND_CHOICES else "shell",
            run=str(d.get("run", "")),
            enabled=bool(d.get("enabled", True)),
            on_fail=on_fail if on_fail in ON_FAIL_CHOICES else "stop",
            max_fixes=int(d.get("max_fixes", 3)),
            scope=scope,
        )


BUILTIN_TASKS = [
    DefaultTask(
        name="Install dependencies",
        when="on_create",
        kind="shell",
        run=(
            "if [ -f pnpm-lock.yaml ]; then pnpm install; "
            "elif [ -f yarn.lock ]; then yarn install; "
            "elif [ -f package-lock.json ]; then npm ci; "
            "elif [ -f uv.lock ]; then uv sync; "
            "else echo 'nothing to install'; fi"
        ),
        enabled=False,
    ),
    DefaultTask(
        name="Copy .env files",
        when="on_create",
        kind="shell",
        run='for f in "$GROVE_REPO"/.env*; do [ -f "$f" ] && cp -n "$f" . && echo "copied $(basename "$f")"; done; true',
        enabled=False,
    ),
    DefaultTask(
        name="Switch to the branch, up to date",
        when="on_create",
        kind="shell",
        run=(
            'branch=$(git symbolic-ref -q --short HEAD) || { echo "not on a branch (detached HEAD)"; exit 1; }; '
            'echo "on $branch"; '
            'git remote get-url origin >/dev/null 2>&1 || { echo "no origin remote: nothing to update from"; exit 0; }; '
            "git fetch -q --prune origin || exit 1; "
            'if git rev-parse -q --verify "refs/remotes/origin/$branch" >/dev/null; then '
            'git branch -q --set-upstream-to "origin/$branch" && git merge --ff-only "origin/$branch"; '
            'elif [ -n "$GROVE_BASE" ] && git rev-parse -q --verify "refs/remotes/origin/$GROVE_BASE" >/dev/null; then '
            'git merge --ff-only "origin/$GROVE_BASE" || echo "$branch has commits of its own: left as it is"; '
            "fi"
        ),
    ),
    DefaultTask(
        name="Commit",
        when="after_each",
        kind="shell",
        run='git add -A && { git diff --cached --quiet && echo "nothing to commit"; } || git commit -m "$GROVE_TASK"',
        on_fail="continue",
    ),
    DefaultTask(
        name="Push",
        when="after_each",
        kind="shell",
        run=(
            'git remote get-url origin >/dev/null 2>&1 || { echo "no origin remote, not pushing"; exit 0; }; '
            "git push -u origin HEAD"
        ),
    ),
    DefaultTask(
        name="Open pull request",
        when="at_end",
        kind="shell",
        run=(
            'git remote get-url origin >/dev/null 2>&1 || { echo "no origin remote: no pull request"; exit 0; }; '
            'if gh pr view --json url -q .url 2>/dev/null; then echo "PR already open"; exit 0; fi; '
            'base=""; if [ -n "$GROVE_BASE" ] && git rev-parse -q --verify "refs/remotes/origin/$GROVE_BASE" >/dev/null; then base="$GROVE_BASE"; fi; '
            'if [ -n "$base" ] && [ "$(git branch --show-current)" = "$base" ]; then echo "on $base itself: no pull request"; exit 0; fi; '
            'if [ -n "$base" ] && [ "$(git rev-list --count "origin/$base..HEAD")" = 0 ]; then echo "no commits that $base lacks: no pull request"; exit 0; fi; '
            'git push -q -u origin HEAD && gh pr create --fill ${base:+--base "$base"}'
        ),
    ),
    DefaultTask(
        name="Bring in the base branch",
        when="base_moved",
        kind="shell",
        run="grove bring-in-base",  # conflicts: the agent resolves them (fix), and it runs again
        on_fail="fix",
        max_fixes=3,
    ),
    DefaultTask(
        name="Watch CI",
        when="at_end",
        kind="shell",
        run="grove ci-wait",
        on_fail="fix",
        max_fixes=10,
    ),
]


# How much the agent may do on its own in the queue. What each means is per agent (access_* in config.toml).
ACCESS = {
    "ask": "Ask first",
    "auto": "Auto",
    "all": "Allow all",
}

# Run lines grove itself used to write into config.toml. A copy of one of these is a default, not a choice,
# so the current default takes its place.
OLD_DEFAULTS = {
    "claude": {
        "run": "claude -p {prompt} --permission-mode auto --output-format stream-json --verbose",
        "run_continue": "claude -p {prompt} --continue --permission-mode auto --output-format stream-json --verbose",
        "models": ["opus", "sonnet", "haiku"],
    },
    "codex": {
        "run": "codex exec --sandbox workspace-write {prompt}",
        "run_continue": "codex exec resume --last -c sandbox_mode=workspace-write {prompt}",
        "models": [],  # before grove asked codex (catalog)
    },
    "opencode": {"run": "opencode run {prompt}", "run_continue": "opencode run --continue {prompt}", "models": []},
}


def _builtin_settings() -> dict:
    text = resources.files("grove").joinpath("default_config.toml").read_text(encoding="utf-8")
    return tomllib.loads(text)


@dataclass
class Settings:
    default_agent: str = ""
    worktree_dir: str = "../{repo}.worktrees/{name}"
    branch_prefix: str = ""
    autostart: bool = True
    notify: bool = True
    check_updates: bool = True
    editor: str = ""
    fix_prompt: str = ""
    default_access: str = "auto"
    wait_for_done: bool = True
    keep_going: bool = True  # a failed task doesn't stop the queue (3 in a row do)
    check_tools: bool = True
    alf_ad: bool = True
    close_unused_ports: bool = True  # on an Alf computer: shared ports nothing has used for 10 minutes
    port: int = 7300  # grove's app; its previews are on the next port
    agents: dict[str, Agent] = field(default_factory=dict)

    def agent(self, key: str | None) -> Agent:
        if key and key in self.agents:
            return self.agents[key]
        if self.default_agent in self.agents:
            return self.agents[self.default_agent]
        return next(iter(self.agents.values()))

    @property
    def needs_agent_choice(self) -> bool:
        return self.default_agent not in self.agents

    def installed_agents(self) -> list[Agent]:
        return [a for a in self.agents.values() if agent_installed(a)]


def agent_installed(agent: Agent) -> bool:
    try:
        exe = shlex.split(agent.run)[0]
    except (ValueError, IndexError):
        return False
    return shutil.which(exe) is not None


def set_default_agent(key: str) -> None:
    """Change only the default_agent line of the user's config.toml, keeping everything else."""
    set_setting("default_agent", key)


def set_setting(name: str, value: str | bool) -> None:
    """Change one top-level line of the user's config.toml (or add it), keeping everything else."""
    ensure_user_files()
    cfg = config_dir() / "config.toml"
    text = cfg.read_text(encoding="utf-8")
    line = f"{name} = " + (("true" if value else "false") if isinstance(value, bool) else json.dumps(value, ensure_ascii=False))
    pattern = re.compile(rf"^{re.escape(name)}\s*=.*$", re.M)
    if pattern.search(text):
        text = pattern.sub(lambda _: line, text, count=1)
    else:
        text = line + "\n" + text
    cfg.write_text(text, encoding="utf-8")


def ensure_user_files() -> None:
    """Write the starter config.toml and tasks.toml on first run."""
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    cfg = d / "config.toml"
    if not cfg.exists():
        cfg.write_text(
            resources.files("grove").joinpath("default_config.toml").read_text(encoding="utf-8"), encoding="utf-8"
        )
    tasks = d / "tasks.toml"
    if not tasks.exists():
        write_tasks(tasks, BUILTIN_TASKS)
        _offered(set(OFFER_ONCE))


# Built-in tasks that came after tasks.toml was written: added to it once (deleting one keeps it gone).
OFFER_ONCE = ("Bring in the base branch",)


def _offered(add: set[str] | None = None) -> set[str]:
    f = config_dir() / "tasks-offered.txt"
    try:
        done = {x.strip() for x in f.read_text(encoding="utf-8").splitlines() if x.strip()}
    except OSError:
        done = set()
    if add and not add <= done:
        done |= add
        f.write_text("".join(n + "\n" for n in sorted(done)), encoding="utf-8")
    return done


def offer_new_tasks() -> None:
    """Add the built-in tasks tasks.toml hasn't seen yet, once (as grove starts)."""
    new = [n for n in OFFER_ONCE if n not in _offered()]
    if not new:
        return
    path = global_tasks_path()
    try:
        have = read_tasks(path, "global")
    except ConfigError:
        return  # a broken file: Settings says so; don't write over it
    names = {t.name for t in have}
    add = [t for t in BUILTIN_TASKS if t.name in new and t.name not in names]
    if add:
        write_tasks(path, have + add)
    _offered(set(new))


def load_settings(user_config: bool = True) -> Settings:
    """Settings: grove's own, with config.toml's on top (unless user_config is False)."""
    data = _builtin_settings()
    user = config_dir() / "config.toml"
    if user_config and user.exists():
        try:
            u = tomllib.loads(user.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{user}: {e}") from e
        agents = dict(data.get("agents", {}))
        for k, v in u.get("agents", {}).items():
            old = OLD_DEFAULTS.get(k, {})
            v = {kk: vv for kk, vv in v.items() if old.get(kk) != vv}
            agents[k] = {**agents.get(k, {}), **v}
        data.update(u)
        data["agents"] = agents
    agents = {}
    for key, a in data.get("agents", {}).items():
        if not a.get("run"):
            continue
        agents[key] = Agent(
            key=key,
            label=a.get("label", key),
            interactive=a.get("interactive", key),
            resume=a.get("resume", a.get("interactive", key)),
            run=a["run"],
            run_continue=a.get("run_continue", a["run"]),
            output=a.get("output", ""),
            stdin_prompt=a.get("stdin_prompt"),
            chat_start=a.get("chat_start", ""),
            chat_resume=a.get("chat_resume", ""),
            access={level: str(a.get(f"access_{level}", "")) for level in ACCESS},
            grove_prompts=bool(a.get("grove_prompts", False)),
            read_only=str(a.get("access_read", "")),
            models=[str(m) for m in a.get("models", []) if str(m).strip()],
            model=str(a.get("model", "")),
            catalog=str(a.get("catalog", "")),
            efforts=[str(e) for e in a.get("efforts", []) if str(e).strip()],
            effort=str(a.get("effort", "")),
            attach=str(a.get("attach", "")),
        )
    if not agents:
        raise ConfigError("no agents configured")
    return Settings(
        default_agent=data.get("default_agent", ""),
        worktree_dir=data.get("worktree_dir", "../{repo}.worktrees/{name}"),
        branch_prefix=data.get("branch_prefix", ""),
        autostart=bool(data.get("autostart", True)),
        notify=bool(data.get("notify", True)),
        check_updates=bool(data.get("check_updates", True)),
        editor=data.get("editor", ""),
        fix_prompt=data.get("fix_prompt", "").strip(),
        default_access=data.get("default_access", "auto") if data.get("default_access") in ACCESS else "auto",
        wait_for_done=bool(data.get("wait_for_done", True)),
        keep_going=bool(data.get("keep_going", True)),
        check_tools=bool(data.get("check_tools", True)),
        alf_ad=bool(data.get("alf_ad", True)),
        close_unused_ports=bool(data.get("close_unused_ports", True)),
        port=_port(data.get("port", data.get("panel_port", 7300))),
        agents=agents,
    )


def _port(value: object) -> int:
    try:
        port = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 7300
    return port if 1024 <= port < 65535 else 7300


class ConfigError(Exception):
    pass


def global_tasks_path() -> Path:
    return config_dir() / "tasks.toml"


def repo_tasks_path(state_root: Path) -> Path:
    return state_root / "tasks.toml"


def read_tasks(path: Path, scope: str) -> list[DefaultTask]:
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    return [DefaultTask.from_toml(t, scope) for t in data.get("task", [])]


def write_tasks(path: Path, tasks: list[DefaultTask]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Default tasks grove adds to every feature's queue. Edit them in grove's Settings\n"
        "# or by hand. when: on_create | before_each | after_each | at_end | base_moved\n"
        "# kind: prompt (sent to the agent) | shell (run in the worktree)\n"
        "# on_fail: stop | continue | fix (agent fixes it, then the end tasks run again)\n\n"
    )
    body = tomli_w.dumps({"task": [t.to_toml() for t in tasks]}, multiline_strings=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(header + body, encoding="utf-8")
    tmp.replace(path)


def load_default_tasks(state_root: Path | None) -> list[DefaultTask]:
    """Global tasks, then repo tasks. A repo task with the same name replaces the global one."""
    g = read_tasks(global_tasks_path(), "global")
    r = read_tasks(repo_tasks_path(state_root), "repo") if state_root else []
    names = {t.name for t in r}
    return [t for t in g if t.name not in names] + r


def load_task_lists(state_root: Path) -> list[DefaultTask]:
    """Both scopes, unmerged, for the editor (which saves them back per scope)."""
    return read_tasks(global_tasks_path(), "global") + read_tasks(repo_tasks_path(state_root), "repo")


def save_default_tasks(state_root: Path, tasks: list[DefaultTask]) -> None:
    write_tasks(global_tasks_path(), [t for t in tasks if t.scope == "global"])
    write_tasks(repo_tasks_path(state_root), [t for t in tasks if t.scope == "repo"])
