<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark.svg">
    <img src="site/assets/wordmark-ink.svg" alt="grove" width="220">
  </picture>
</p>

# grove

[![CI](https://github.com/JoshuaKoeck/grove/actions/workflows/ci.yml/badge.svg)](https://github.com/JoshuaKoeck/grove/actions/workflows/ci.yml)

A mouse-friendly terminal app for working with coding agents across git worktrees.

- **Chats**: plain Claude Code, Codex or OpenCode sessions in your main checkout, one click away. They're the agent as you'd run it yourself, so `/mcp`, `!` shell commands and everything else work.
- **A terminal inside grove.** Chats, a worktree's agent and its shell open in a panel in grove, and keep running while you look at something else.
- **Deploy to [Alf](https://runalf.com)** from the top bar or any worktree: live, as a candidate beside the live version, or to a preview of the worktree's own.
- **Worktrees in one click.** Each one gets its own branch, folder and agent conversation.
- **A queue of tasks per worktree.** Tasks run one after another in the background, continuing the same agent conversation (Claude Code, Codex, OpenCode, or any CLI you add). They keep running after you close grove.
- **Default tasks that run for you**: when a worktree is created, before or after each prompt, and when the queue is done (commit → push → watch CI). If CI fails, grove can hand the failure to the agent, let it fix it, and run the end tasks again.
- **Overview page**: one look shows what every worktree is doing now and what's next.
- **Pin** the worktrees you care about to the top.
- **Pick your default agent once**, the first time you open it.
- Works on macOS, Linux and Windows.

![Overview](site/shots/overview.svg)

## Install

**macOS / Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.sh | sh
```

**Windows** (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.ps1 | iex"
```

Both install [uv](https://docs.astral.sh/uv/) if you don't have it, then grove. uv also downloads Python if needed, so all you need beforehand is git (on Windows: [Git for Windows](https://git-scm.com/download/win), whose Git Bash runs the shell tasks). To update, click **↑ Update** when it shows up in grove's top bar, or run `grove update` (`grove update --check` only looks). Running the same line again works too.

Already have uv or pipx? `uv tool install "grove @ https://github.com/JoshuaKoeck/grove/archive/refs/heads/main.tar.gz"` or `pipx install https://github.com/JoshuaKoeck/grove/archive/refs/heads/main.tar.gz`.

**"Bad CPU type in executable" from git on an Apple Silicon Mac?** An old Intel-only git (usually `/usr/local/bin/git`) comes first on your PATH. The installer no longer needs git, and grove's tasks skip past it to a git that runs. To remove it for good: `sudo /usr/local/git/uninstall.sh`, or install Rosetta with `softwareupdate --install-rosetta`.

For development: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest`.

## Use

```bash
cd your-repo
grove
```

The first time, grove asks which coding agent you use. After that:

| Do this | Mouse | Key |
| --- | --- | --- |
| See everything | **▦ Overview** (top left) | `v` |
| Chat with an agent in the main checkout | click a chat under **Chats**, **+** for another, **⋯** for options | `c` (the last one) |
| New worktree | **+ New worktree** | `n` |
| Open a worktree | click it in the sidebar or on the overview | ↑↓ Enter |
| Add a task | type in the box at the bottom, press Enter (**⤢** for a long one) | `a` |
| Add a task to any worktree | the bar at the top of the overview | `a` on the overview |
| Run / pause / stop the queue | **▶ Run** · **⏸ Pause** · **■ Stop** | `r` `p` `x` |
| Talk to a worktree's agent yourself | **Open …** (continues the queue's conversation) | `o` |
| Shell / editor in the worktree | **$ Shell** · **✎ Editor** | `t` `e` |
| Deploy to Alf | **▟▙ alf** (top bar) · **▟▙ Deploy** (a worktree) | |
| Leave the terminal panel | click outside it | ctrl+] |
| Copy from the terminal panel | drag over it (double click: a word, triple: the line) | |
| Pin to the top | **📌 Pin** | `P` |
| Default tasks, default agent | **⚙ Settings** | `s` |

![A worktree with its queue and live output](site/shots/worktree.svg)

Click a task to see its output. **⟲ Follow running** goes back to live output. The **Changes** tab shows the worktree's diff against the branch it started from.

From the shell:

```bash
grove add "Add rate limiting to the API"        # queue in the worktree you're in
grove add -w login-page --shell "npm test"      # a shell task in another worktree
grove ls                                         # every worktree and its queue
grove config                                     # where the config files are
grove update                                     # install the newest grove
```

## Chats

The **Chats** list above the worktrees is for talking to an agent directly, outside any queue: setting up MCP servers with `/mcp`, running `!` shell commands, asking about the code. A chat opens the agent in the main checkout exactly as you'd start it yourself, in a terminal panel inside grove. With no chats yet, the list shows one for your default agent; clicking it creates it.

- **Claude Code**: each chat keeps its own conversation (grove starts it with `--session-id` and reopens it with `--resume`).
- **Codex and OpenCode**: a chat starts fresh the first time, then continues the latest conversation in the main checkout (`codex resume --last`, `opencode --continue`).

**⋯** (or a right click) on a chat renames it, moves it to another agent, starts a new conversation in it, or removes it from the list. The conversation itself stays in the agent's history. The list is kept in `.git/grove/chats.json`.

## The terminal panel

Chats, **Open …** in a worktree, **Shell** and terminal editors open in a panel inside grove: a real terminal (a pseudo-terminal, drawn with [pyte](https://github.com/selectel/pyte)), so the agent runs exactly as it would in your own terminal.

- Every key goes to the program while the panel has focus, including ctrl+c, ctrl+p and ctrl+q. Click outside it or press **ctrl+]** to get back to grove.
- Sessions keep running when you open something else. A green dot on a chat (and **● Claude Code** on a worktree's button) means it's still going; click it to come back.
- Scroll up for earlier output. Full-screen programs get the wheel as they would in a terminal.
- **Drag to select** text and it's copied when you let go. A double click takes a word (a whole path or link), a triple click the line. In a program that uses the mouse itself, hold shift while dragging.
- **■ Stop** ends the program, **↻ Restart** starts it again (a chat picks its conversation back up), **✕ Close** ends it and closes the page. Quitting grove ends them all, after asking.

Prefer the agent in your own terminal? Set `open_mode` in config.toml (below).

## Deploy to Alf

**▟▙ alf** in the top bar deploys the checkout on screen, and **▟▙ Deploy** in a worktree deploys that worktree: its branch, with uncommitted changes. grove finds the app's `alf.toml` (asking which, if there are several) and runs `alf deploy` in the terminal panel, so you see the build and can answer alf's questions.

- **Live**: build it and put it live.
- **Candidate**: start the new version beside the live one (`--candidate`). Try it, then promote or discard it in the dashboard (**Dashboard ↗**).
- **Preview**: a copy of the project with its own address (`--preview`), named after the branch. This is the default for a worktree.
- **Plan only**: show what a deploy would change, and stop.

The first time, grove sets things up for you:

- **No Alf CLI yet**: **Install alf** runs [Alf's installer](https://runalf.com/docs/cli) (`curl -fsSL https://runalf.com/cli.sh | sh`, or `cli.ps1` on Windows; no sudo or admin) and signs you in through your browser, then the deploy dialog comes back. grove finds the CLI where the installer put it, even before that folder is on your PATH.
- **Signed out**: **Sign in** runs `alf login`.
- **No `alf.toml` yet**: **Launch on Alf** (`alf launch`) creates the project and deploys it the first time.

## How the queue runs

For each prompt you add, grove runs:

```
[before each prompt defaults] → your prompt → [after each prompt defaults]
```

When nothing is left, the **when the queue is done** defaults run once, for example Push → Watch CI. Add more work later and they run again.

The first prompt in a worktree starts a conversation. Later prompts continue it (`claude -p --continue`, `codex exec resume --last`, `opencode run --continue`). **↺ Fresh start** makes the next prompt start a new one. **Open** resumes the same conversation interactively, so you can take over.

If a task fails, grove does what its **If it fails** setting says:

- **Stop the queue** (the default). Fix it, then **↻ Retry** or **⤼ Skip**.
- **Keep going.**
- **Ask the agent to fix it, then retry.** grove sends the agent the command and the end of its output. After the fix, the end tasks run again from the top, up to the number of attempts you set. The built-in **Watch CI** default works this way: `grove ci-wait` waits for the GitHub Actions runs on the pushed commit and prints the failed jobs' logs.

You get a desktop notification when a queue finishes or stops on a failure.

## Default tasks out of the box

| When | Task | On |
| --- | --- | --- |
| worktree created | Install dependencies (pnpm / yarn / npm / uv) | off |
| worktree created | Copy `.env*` files from the main checkout | off |
| after each prompt | Commit (`git add -A && git commit -m "<task>"`) | on |
| queue done | Push (skipped if there's no `origin`) | on |
| queue done | Watch CI (`grove ci-wait`, asks the agent to fix failures, 3 tries) | on |
| queue done | Open pull request (`gh pr create --fill`) | off |

![Settings](site/shots/settings.svg)

Toggle them by clicking their dot in Settings. Edit, add, reorder, or limit them to one repo there too. Shell tasks get `$GROVE_BRANCH`, `$GROVE_BASE`, `$GROVE_REPO`, `$GROVE_WORKTREE`, `$GROVE_NAME` and `$GROVE_TASK`.

## Configuration

`~/.config/grove/config.toml` is created on first run, with comments. It holds:

- the agents: the commands for interactive use, for a first queued prompt, and for continuing one
- where worktrees go (default `../<repo>.worktrees/<name>`), and the branch prefix
- autostart (on by default: adding a task to an idle worktree starts it), notifications, editor
- `check_updates` (on by default): grove asks GitHub for newer commits at most every 6 hours and shows **↑ Update** when there are some. Nothing else is sent.
- `open_mode`: where chats, **Open**, **Shell** and deploys run. `auto` is the terminal panel inside grove. `suspend` hands this terminal to the program until you exit it, `tmux` opens a tmux window, and `terminal` a new macOS Terminal or iTerm window.

On Windows, shell tasks run in Git Bash, so the default tasks work as written. The terminal panel uses Windows' ConPTY (through pywinpty); set `open_mode = "terminal"` to get a new console window instead. Agents installed through npm are `.cmd` shims, so grove sends them the prompt on stdin (`stdin_prompt` in config.toml), which keeps `&` and `|` in a prompt from reaching `cmd.exe`.

Agent permissions: queued Claude Code prompts run with `--permission-mode auto`. Codex runs with the `workspace-write` sandbox, and OpenCode with its own defaults. Change the `run` and `run_continue` lines to give agents more or less freedom.

Default tasks are kept in `~/.config/grove/tasks.toml` (all repos) and `.git/grove/tasks.toml` (one repo). Queue state and logs are in `.git/grove/`, so nothing is ever committed.

## Layout

```
src/grove/
  cli.py          entry point and grove add / ls / ci-wait / config
  config.py       settings, agents, default tasks
  git.py          worktree and status helpers
  store.py        per-worktree queue state (JSON + file locks)
  chats.py        the Chats list and the command that opens each chat
  update.py       is there a newer grove, and installing it (_build.py: the installed commit)
  term.py         a program on a pseudo-terminal, its screen kept by pyte (the terminal panel)
  alf.py          deploying with Alf's CLI
  tui/terminal.py the terminal panel widget: drawing, keys, paste, mouse, scrollback
  tui/deploy.py   the Alf logo and the deploy dialog
  runner.py       background queue runner (one detached process per worktree)
  actions.py      what the buttons do, independent of the UI
  formatters.py   readable output for Claude's stream-json
  ci.py           grove ci-wait
  tui/            the Textual app: app.py, screens.py, widgets.py, app.tcss
tests/            queue logic, background runner, and UI flows (headless)
```
