"""Background queue runner: one detached process per worktree with work to do.

It survives closing the TUI. The TUI and the runner talk only through the
state file (see store.py), so either side can restart at any time.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import approvals, compat, git
from .config import DefaultTask, Settings, load_default_tasks, load_settings
from .formatters import make_formatter, plain
from .store import DONE, FAILED, PENDING, RUNNING, SKIPPED, Store, Task, WtState, image_name, new_task

DEFAULT_FIX_PROMPT = (
    "The command `{command}` failed with exit code {code}. This is the end of its output:\n\n"
    "```\n{output}\n```\n\nFind the cause and fix it. Do not disable or skip checks to make them pass."
)


KEEP_GOING_UNTIL = 3  # failures in a row that pause a queue that keeps going


# ---------------------------------------------------------------- control API (used by TUI/CLI)


def spawn(repo: git.Repo, wt_path: Path) -> None:
    """Start a runner for this worktree unless one is already running."""
    store = Store(repo.state_root)
    if store.runner_alive(wt_path):
        return
    log = open(store.runner_log(wt_path), "a", encoding="utf-8")
    subprocess.Popen(
        [sys.executable, "-m", "grove", "_runner", str(repo.root), str(wt_path)],
        cwd=str(wt_path),
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        close_fds=True,
        **compat.popen_group_kwargs(),
    )
    log.close()


def start(repo: git.Repo, wt_path: Path) -> None:
    store = Store(repo.state_root)
    with store.edit(wt_path) as st:
        st.paused = False
    spawn(repo, wt_path)


def pause(repo: git.Repo, wt_path: Path) -> None:
    """Let the current task finish, then stop."""
    with Store(repo.state_root).edit(wt_path) as st:
        st.paused = True


def stop(repo: git.Repo, wt_path: Path, grace: float = 4.0) -> None:
    """Pause and kill the running task now. It goes back to pending so Run retries it."""
    store = Store(repo.state_root)
    pgid = None
    with store.edit(wt_path) as st:
        st.paused = True
        t = st.running()
        if t:
            # if the process hasn't recorded its pgid yet, the runner kills it when it does
            st.stop_requested = True
            pgid = t.pgid
    if pgid:
        compat.kill_tree(pgid, grace)


def from_default(d: DefaultTask, parent: str = "") -> Task:
    return new_task(
        d.kind, d.run, group=d.when, title=d.name, on_fail=d.on_fail, max_fixes=d.max_fixes, parent=parent
    )


# ---------------------------------------------------------------- queue logic


def prepare_next(st: WtState, defaults: list[DefaultTask]) -> Task | None:
    """Expand default tasks where they belong and return the next task to run."""
    enabled = [d for d in defaults if d.enabled]
    while True:
        t = st.next_pending()
        if t is None:
            if st.needs_at_end:
                ends = [d for d in enabled if d.when == "at_end"]
                if ends and st.hold:
                    return None  # they wait for "Done adding"
                st.needs_at_end = False
                if ends:
                    st.tasks.extend(from_default(d) for d in ends)
                    continue
            return None
        if t.kind == "prompt" and t.group in ("user", "fix") and not t.expanded:
            t.expanded = True
            i = st.index(t.id)
            before = [from_default(d, t.id) for d in enabled if d.when == "before_each"]
            after = [from_default(d, t.id) for d in enabled if d.when == "after_each"]
            st.tasks[i : i + 1] = before + [t] + after
            continue
        return t


def record_result(st: WtState, task_id: str, code: int, output_tail: str, settings: Settings) -> str:
    """Update state after a task ends. Returns "ok", "stopped", "continue", "went_on" (it failed, the
    queue keeps going) or "halt"."""
    st.asks = [a for a in st.asks if a.get("task") != task_id]  # nobody's waiting for those answers now
    t = st.task(task_id)
    if t is None:  # removed while it ran
        return "ok"
    t.pgid = None
    t.finished = time.time()
    t.exit_code = code
    if st.stop_requested:
        st.stop_requested = False
        if code != 0:
            t.status = PENDING
            t.started = t.finished = None
            t.exit_code = None
            t.note = "stopped"
            return "stopped"
        # it finished on its own just as Stop was pressed: keep the result; paused ends the run
    if code == 0:
        t.status = DONE
        st.fails_in_row = 0
        if t.kind == "prompt":
            st.session = True
        if t.group in ("user", "fix"):
            st.needs_at_end = True
        return "ok"

    t.status = FAILED
    if t.kind == "prompt":
        st.session = True  # the agent likely started a conversation; keep continuing it
    if t.on_fail == "continue":
        t.note = "failed, carried on"
        return "continue"
    if t.on_fail == "fix":
        used = st.fixes.get(t.title, 0)
        if used < t.max_fixes:
            st.fixes[t.title] = used + 1
            template = settings.fix_prompt or DEFAULT_FIX_PROMPT
            prompt = (
                template.replace("{command}", t.text if t.kind == "shell" else t.title)
                .replace("{code}", str(code))
                .replace("{output}", output_tail)
            )
            fix = new_task("prompt", prompt, group="fix", title=f"Fix: {t.title}", parent=t.id)
            st.tasks.insert(st.index(t.id) + 1, fix)
            if t.group == "base_moved":
                # bringing in the base branch again once it's fixed: it concludes the merge, or finds it done
                again = new_task(t.kind, t.text, group=t.group, title=t.title, on_fail=t.on_fail, max_fixes=t.max_fixes)
                st.tasks.insert(st.index(fix.id) + 1, again)
            if t.group == "at_end":
                # the end tasks run again (from the top) once the fix is done
                for other in st.tasks:
                    if other.group == "at_end" and other.status == PENDING:
                        other.status = SKIPPED
                        other.note = "runs again after the fix"
            t.note = f"asking the agent to fix it ({used + 1}/{t.max_fixes})"
            return "continue"
        t.note = f"still failing after {t.max_fixes} fixes"
    st.fails_in_row += 1
    if settings.keep_going and st.fails_in_row < KEEP_GOING_UNTIL:
        t.note = (t.note + ": went on with the next task") if t.note else "failed: went on with the next task"
        return "went_on"
    if settings.keep_going:
        t.note = f"{KEEP_GOING_UNTIL} failures in a row: paused (something may be wrong for every task)"
    st.paused = True
    st.last_event = "failed"
    return "halt"


# ---------------------------------------------------------------- execution


def _env(repo: git.Repo, wt_path: Path, st: WtState, task: Task, agent_key: str) -> dict[str, str]:
    env = dict(os.environ)
    parent = st.task(task.parent) if task.parent else None
    env.update(
        GROVE_REPO=str(repo.root),
        GROVE_WORKTREE=str(wt_path),
        GROVE_NAME=wt_path.name,
        GROVE_BRANCH=git.current_branch(wt_path),
        GROVE_BASE=st.base,
        GROVE_AGENT=agent_key,
        GROVE_TASK=(parent or task).title,
        GROVE_TASK_TEXT=(parent or task).text,
        GIT_TERMINAL_PROMPT="0",
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
    )
    bindir = str(Path(sys.executable).parent)
    env["PATH"] = os.pathsep.join(p for p in (bindir, compat.git_fix_dir(), env.get("PATH", "")) if p)
    return env


def build_argv(template: str, prompt: str, stdin_token: str | None = None, access: list[str] | None = None) -> list[str]:
    """Split the template and put the prompt in place of {prompt}, as one argument, and the
    access level's arguments in place of {access}.

    With stdin_token set, the prompt is sent on stdin instead and {prompt} becomes
    that token ("" drops it, codex wants "-").
    """
    parts: list[str] = []
    for p in shlex.split(template):
        parts.extend(access or []) if p == "{access}" else parts.append(p)
    value = prompt if stdin_token is None else stdin_token
    if "{prompt}" not in parts:
        return parts + ([value] if value else [])
    return [value if p == "{prompt}" else p for p in parts if not (p == "{prompt}" and value == "")]


def prompt_of(task: Task) -> str:
    """What the agent is sent: the prompt, and where its attached images are (agents open them themselves)."""
    if not task.images:
        return task.text
    lines = "\n".join(f"- {p}" for p in task.images)
    return (f"{task.text}\n\nAttached image{'s' if len(task.images) > 1 else ''} "
            f"(part of the request: open and look at each before you start):\n{lines}")


def access_level(st: WtState, settings: Settings) -> str:
    if st.review:
        return "read"  # a review's agent only reads
    return st.access if st.access in ("ask", "auto", "all") else settings.default_access


def tail(path: Path, lines: int = 120, chars: int = 8000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    out = "\n".join(plain(line) for line in text.splitlines()[-lines:])
    return out[-chars:]


def execute(
    store: Store, repo: git.Repo, wt_path: Path, task: Task, st: WtState, settings: Settings
) -> int:
    agent = settings.agent(st.agent)
    log_path = store.log_path(wt_path, task.id)
    formatter = None
    stdin_text: str | None = None
    extra: list[str] = []
    if task.kind == "prompt":
        template = agent.run_continue if st.session else agent.run
        level = access_level(st, settings) if agent.has_access else settings.default_access
        access = shlex.split(agent.read_only if level == "read" else agent.access.get(level, ""))
        extra = agent.model_argv(st.model) + agent.effort_argv(st.effort)
        prompt = prompt_of(task)
        if task.images:
            extra += agent.attach_argv(str(Path(task.images[0]).parent))
        if st.review:  # what changed, for an agent that can't run git: written fresh for each prompt
            from . import review

            out = review.diff_file(store, wt_path)
            review.write_diff(wt_path, st.base, out)
            extra += agent.attach_argv(str(out.parent))
            prompt += review.context(out, st.base)
        if agent.grove_prompts:
            extra += approvals.claude_args(repo.root, wt_path, task.id)
        argv = compat.resolve_exe(build_argv(template, prompt, access=access)) + extra
        formatter = make_formatter(agent.output, wt_path)
        model = (f" · {st.model}" if agent.model_argv(st.model) else "") + (f" · {st.effort}" if agent.effort_argv(st.effort) else "")
        header = f"▶ {agent.label}{model}{' (continuing conversation)' if st.session else ''}\n{task.text}\n"
        if task.images:
            header += "📎 " + ", ".join(image_name(p) for p in task.images) + "\n"
        if compat.is_batch_file(argv[0]):
            # cmd.exe would interpret & | < > in the prompt: send it on stdin instead
            if agent.stdin_prompt is None:
                with open(log_path, "a", encoding="utf-8") as log:
                    log.write(
                        f"{header}\n✗ {agent.label} is installed as a Windows batch file ({argv[0]}), "
                        "which can't take a prompt as an argument safely. Set stdin_prompt for this "
                        "agent in config.toml, or install its .exe version.\n"
                    )
                return 126
            argv = compat.resolve_exe(build_argv(template, prompt, agent.stdin_prompt, access)) + extra
            stdin_text = prompt
    else:
        argv = compat.shell_argv(task.text)
        header = f"$ {task.text}\n"
    env = _env(repo, wt_path, st, task, agent.key)
    if agent.grove_prompts and task.kind == "prompt":
        env["MCP_TOOL_TIMEOUT"] = str(7 * 24 * 3600 * 1000)  # a question waits for you as long as it takes

    with open(log_path, "a", buffering=1, encoding="utf-8") as log:
        if log.tell() > 0:
            log.write(f"\n──────── retry {time.strftime('%H:%M:%S')} ────────\n")
        log.write(header + "\n")
        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(wt_path),
                stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **compat.popen_group_kwargs(),
            )
        except FileNotFoundError:
            log.write(f"✗ command not found: {argv[0]}\n")
            return 127
        if stdin_text is not None:
            def feed(pipe=proc.stdin, text=stdin_text):
                try:
                    pipe.write(text)
                    pipe.close()
                except OSError:
                    pass

            threading.Thread(target=feed, daemon=True).start()
        with store.edit(wt_path) as s2:
            t2 = s2.task(task.id)
            if t2:
                t2.pgid = proc.pid
            stop_now = s2.stop_requested

        def pump(out=proc.stdout) -> None:
            try:
                for line in out:
                    if formatter:  # one write for each event, so a reader gets a Markdown block whole
                        log.write("".join(text + "\n" for text in formatter.feed(line)))
                    else:
                        log.write(line if line.endswith("\n") else line + "\n")
            except (OSError, ValueError):
                pass  # pipe or log closed under us

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        # Wait for the task, and kill it ourselves when a stop is requested: on Windows the
        # UI's taskkill can miss children that a shell started.
        killed = False
        while proc.poll() is None:
            if not killed:
                if not stop_now:
                    try:
                        stop_now = store.load(wt_path).stop_requested
                    except OSError:
                        pass
                if stop_now:
                    killed = True
                    threading.Thread(target=compat.kill_tree, args=(proc.pid, 4.0), daemon=True).start()
            try:
                proc.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                pass
        code = proc.wait()
        # A child the task left behind may keep the pipe open: don't wait on it for long.
        reader.join(timeout=2 if killed else 10)
        if formatter and getattr(formatter, "is_error", False) and code == 0:
            code = 1
        if code and not killed and formatter and getattr(formatter, "finished", False):
            # Claude had finished, and well: something it left running (a server it started in the
            # background, say) kept it alive and it was ended after. The work is done; don't fail it.
            log.write(f"\n(exit code {code} after Claude had finished: counted as done)\n")
            code = 0
        if code < 0:
            log.write(f"\n✗ killed by signal {-code}\n")
        elif code:
            log.write(f"\n✗ exit code {code}\n")
        return code


def run(repo_root: Path, wt_path: Path) -> int:
    repo = git.find_repo(repo_root)
    store = Store(repo.state_root)
    wt_path = wt_path.resolve()
    with store.runner_lock(wt_path) as ok:
        if not ok:
            return 0
        with store.edit(wt_path) as st:
            st.stop_requested = False
            for t in st.tasks:
                if t.status == RUNNING:
                    t.status, t.note, t.pgid = PENDING, "interrupted", None
        ran = 0
        outcome = "idle"
        failed_title = ""
        went_on: list[str] = []  # tasks that failed and the queue went on after
        while True:
            settings = load_settings()
            defaults = load_default_tasks(repo.state_root)
            with store.edit(wt_path) as st:
                if st.paused:
                    outcome = "paused"
                    break
                task = prepare_next(st, [] if st.review else defaults)  # a review: no commits, pushes or PRs
                if task is None:
                    if ran:
                        st.last_event = "waiting" if st.needs_at_end else "done"  # held end tasks
                        if st.last_event == "waiting":
                            outcome = "waiting"
                    break
                if task.group == "user":
                    st.fixes = {}
                    if not task.before:  # a retry keeps where it first started
                        task.before = git.snapshot(wt_path)
                task.status = RUNNING
                task.started = time.time()
                task.finished = None
                task.exit_code = None
                task.note = ""
                snapshot = WtState.from_json(st.to_json())
            code = execute(store, repo, wt_path, task, snapshot, settings)
            ran += 1
            with store.edit(wt_path) as st:
                result = record_result(st, task.id, code, tail(store.log_path(wt_path, task.id)), settings)
            if result == "stopped":
                outcome = "paused"
                break
            if result == "halt":
                outcome = "failed"
                failed_title = task.title
                break
            if result == "went_on":
                went_on.append(task.title)
        if settings.notify and ran:
            name = wt_path.name
            if outcome == "idle" and went_on:
                compat.notify("grove", f"{name}: queue finished, {len(went_on)} failed: " + ", ".join(f"“{t}”" for t in went_on[:3]))
            elif outcome == "idle":
                compat.notify("grove", f"✓ {name}: queue finished")
            elif outcome == "waiting":
                compat.notify("grove", f"✓ {name}: tasks done. Done adding runs the end tasks")
            elif outcome == "failed":
                compat.notify("grove", f"✗ {name}: “{failed_title}” failed")
    return 0
