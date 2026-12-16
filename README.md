<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark.svg">
    <img src="site/assets/wordmark-ink.svg" alt="grove" width="220">
  </picture>
</p>

# grove

[![CI](https://github.com/JoshuaKoeck/grove/actions/workflows/ci.yml/badge.svg)](https://github.com/JoshuaKoeck/grove/actions/workflows/ci.yml)
[![Deploy on Alf](https://runalf.com/deploy-button.svg)](https://runalf.com/deploy?url=https://github.com/JoshuaKoeck/grove/blob/main/computer/alf.toml)

A mouse-friendly terminal app for working with coding agents across git worktrees.

- **Chats**: plain Claude Code, Codex or OpenCode sessions in your main checkout, one click away. They're the agent as you'd run it yourself, so `/mcp`, `!` shell commands and everything else work.
- **A terminal inside grove.** Chats, a worktree's agent and its shell open in a panel in grove, and keep running while you look at something else.
- **Deploy to [Alf](https://runalf.com)** from the top bar or any worktree: live, as a candidate beside the live version, or to a preview of the worktree's own.
- **Worktrees in one click.** Each one gets its own branch, folder and agent conversation.
- **A queue of tasks per worktree.** Tasks run one after another in the background, continuing the same agent conversation (Claude Code, Codex, OpenCode, or any CLI you add). They keep running after you close grove.
- **Default tasks that run for you**: when a worktree is created, before or after each prompt, and when you're done (commit → push → watch CI). If CI fails, grove can hand the failure to the agent, let it fix it, and run the end tasks again.
- **The agent asks, you answer in grove.** When Claude Code wants to do something it may not do on its own, or asks you a multiple-choice question, it waits for you in the worktree, with the answers as buttons. Each worktree has an access level: **Ask first**, **Auto** or **Allow all**.
- **Overview page**: one look shows what every worktree is doing now and what's next.
- **Pin** the worktrees you care about to the top.
- **Pick your default agent once**, the first time you open it. If it isn't installed (or the GitHub CLI that watches CI isn't), grove offers to install it and sign it in.
- **Always on, on an [Alf computer](https://runalf.com/computers).** Run grove on a Linux machine of your own that's kept until you delete it: your queues keep going with your laptop shut, and you open it again from anywhere.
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
| See the app and what the agent shows you, in your browser | **Browser ↗** (top bar) | `b` |
| Leave the terminal panel | click outside it | ctrl+] |
| Copy from the terminal panel | drag over it (double click: a word, triple: the line) | |
| Pin to the top | **☆** next to the worktree's name | `P` |
| Answer the agent | the buttons in the card above the queue | |
| Let the end tasks run | **✓ Done adding**, above the add-task box | |
| Default tasks, default agent | **⚙ Settings** | `s` |

![A worktree with its queue and live output](site/shots/worktree.svg)

Click a task to see its output. **⟲ Follow running** goes back to live output. In the queue, ✦ marks a prompt for the agent and `$` a command.

The **Changes** tab shows what changed, file by file: the changed files as a tree on the left (`+` added, `●` changed, `−` deleted, `→` renamed, with their line counts), and the diff on the right, with line numbers and the language's colours. The tree's top line shows every file's; **⤢** opens it all full screen (`n` and `p` step through the files, `esc` closes it). Its picker says which changes:

- **This branch, since main**: everything the worktree changed since it split off.
- **Your 3 tasks here**: since before the first of your tasks in this queue. It shows what they changed even once it's committed, pushed or merged, and in the main checkout, which has no branch of its own.
- **✦ one task**: just what that task changed, up to where the next one started.

It starts on the branch, or on your tasks when the branch shows nothing. Each task you add records where it started when it runs (`git stash create`, which changes nothing, so uncommitted changes from before aren't counted as its own). **Clear** forgets the finished tasks and starts over.

From the shell:

```bash
grove add "Add rate limiting to the API"        # queue in the worktree you're in
grove add -w login-page --shell "npm test"      # a shell task in another worktree
grove done -w login-page                        # that's all: the end tasks run once the queue is empty
grove ls                                         # every worktree and its queue
grove config                                     # where the config files are
grove update                                     # install the newest grove
```

## Chats

The **Chats** list above the worktrees is for talking to an agent directly, outside any queue: setting up MCP servers with `/mcp`, running `!` shell commands, asking about the code. A chat opens the agent in the main checkout exactly as you'd start it yourself, in a terminal panel inside grove. With no chats yet, the list shows one for your default agent; clicking it creates it.

- **Claude Code**: each chat keeps its own conversation (grove starts it with `--session-id` and reopens it with `--resume`).
- **Codex and OpenCode**: a chat starts fresh the first time, then continues the latest conversation in the main checkout (`codex resume --last`, `opencode --continue`).

**⋯** (or a right click) on a chat renames it, moves it to another agent, starts a new conversation in it, or removes it from the list. The conversation itself stays in the agent's history. The list is kept in `.git/grove/chats.json`.

## grove in your browser

A terminal can't show a web app or a picture, so grove gives you a page for them, the way an app has a preview pane. **Browser ↗** (top right, or `b`) hands you its link. Open it beside grove; it follows the worktree you open in grove.

- **Preview** shows the worktree's dev server: grove notices when one starts there (any process listening, run from inside the worktree) and shows it, with an address bar and **↗** to open it in its own tab. It goes through the panel's own address, so one link reaches every dev server, live reload included.
- **Files** has what your agent showed you, and the images changed today (not committed yet, or committed in the last day). Images, HTML pages, PDFs and videos show as they are, Markdown and code readably.

Claude Code gets a `show` tool for it, in chats and tasks: "show me the sign-in page", or it uses it by itself after starting a dev server, changing how something looks or taking a screenshot. The page goes there on its own, and grove says so in a notice.

**Who can open it:**

- On an Alf computer, **Browser ↗** shares the panel's port (`computer share`), for the people of your Alf organization, signed in. The link stays the same.
- Anywhere else it's on `http://localhost:7300`, for you. Over SSH, forward the port: `ssh -L 7300:localhost:7300 …`.

Either way, the link carries a key that the page asks for. grove keeps it in `.git/grove/panel.json`. The page never hands out files from `.git`, or secret-looking ones (`.env`, keys, credentials), unless the agent showed you that very file. `panel = false` in config.toml turns it off, and `panel_port` picks another port. grove finds dev servers on Linux and macOS; on Windows, type the port in.

## The terminal panel

Chats, **Open …** in a worktree, **Shell** and terminal editors open in a panel inside grove: a real terminal (a pseudo-terminal, drawn with [pyte](https://github.com/selectel/pyte)), so the agent runs exactly as it would in your own terminal.

- Every key goes to the program while the panel has focus, including ctrl+c, ctrl+p and ctrl+q. Click outside it or press **ctrl+]** to get back to grove.
- Sessions keep running when you open something else. A green dot on a chat (and **● Claude Code** on a worktree's button) means it's still going; click it to come back.
- Scroll up for earlier output. Full-screen programs get the wheel as they would in a terminal.
- **Drag to select** text and it's copied when you let go. A double click takes a word (a whole path or link), a triple click the line. In a program that uses the mouse itself, hold shift while dragging.
- **What a program in the panel copies** (OSC 52, as Textual apps, vim and tmux do) goes on your clipboard, as in a terminal. So grove on another computer, opened in this grove's panel, copies to this one.
- **■ Stop** ends the program, **↻ Restart** starts it again (a chat picks its conversation back up), **✕ Close** ends it and closes the page. Quitting grove ends them all, after asking.

Prefer the agent in your own terminal? Set `open_mode` in config.toml (below).

## Deploy to Alf

**▟▙ alf** in the top bar deploys the checkout on screen, and **▟▙ Deploy** in a worktree deploys that worktree: its branch, with uncommitted changes. grove finds the app's `alf.toml` (asking which, if there are several) and runs `alf deploy` in the terminal panel, so you see the build and can answer alf's questions.

- **Live**: build it and put it live.
- **Candidate**: start the new version beside the live one (`--candidate`). Try it, then promote or discard it in the dashboard (**Dashboard ↗**).
- **Preview**: a copy of the project with its own address (`--preview`), named after the branch. This is the default for a worktree.
- **Plan only**: show what a deploy would change, and stop.

The first time, grove sets things up for you:

- **No Alf CLI yet**: **Install alf** runs [Alf's installer](https://runalf.com/docs/cli) (`curl -fsSL https://runalf.com/cli.sh | sh`, or `cli.ps1` on Windows; no sudo or admin) and signs you in, then the deploy dialog comes back. grove finds the CLI where the installer put it, even before that folder is on your PATH.
- **Signed out**: **Sign in** runs `alf login`. It shows a link and a code to approve in any browser where you're signed in to Alf, so it works over SSH and in sandboxes too (double-click the link to copy it). Where grove can tell there's no browser, it passes `--no-browser`.
- **No `alf.toml` yet**: **Launch on Alf** (`alf launch`) creates the project and deploys it the first time.
- **The project was deleted on Alf**: the dialog says so and offers **Create it again**, which runs `alf launch` with what `alf.toml` describes. If a deploy runs into it, grove offers the same.

With no browser to open (SSH, a sandbox), **Dashboard ↗** copies the link and shows it instead.

## grove on an Alf computer

An [Alf computer](https://runalf.com/docs/computers) is a Linux machine of your own on Alf, kept until you delete it. Run grove there and it stays up: your queues keep going with your laptop shut, and you check in from anywhere. The card in the bottom right (**Set it up**) does it:

1. Makes the computer (`alf computer create <name> --size <size> --keep`), or picks the one you have by that name. It's billed by its size, for the hours it runs (see [Alf's pricing](https://runalf.com/pricing)).
2. Copies a setup script there and runs it over `alf ssh`. It installs tmux and grove, signs the computer in to GitHub (`gh auth login`, to clone and push), and clones this repo's `origin` (GitHub over HTTPS). New commits get your GitHub name and private noreply address.
3. Starts grove there in a tmux session called `grove`. Close the panel and it keeps running. **Open grove on it** (the same dialog) or `alf ssh <name> -t tmux attach -t grove` from any computer brings it back.

grove on the computer offers to install the agent it needs, like anywhere else. Its **✕** hides the card for good (`alf_ad = false` in config.toml); it never shows on an Alf computer itself.

### Or with the button

No grove on this computer yet? **Deploy on Alf** makes the same computer from your browser:

[![Deploy on Alf](https://runalf.com/deploy-button.svg)](https://runalf.com/deploy?url=https://github.com/JoshuaKoeck/grove/blob/main/computer/alf.toml)

Alf shows what [`computer/alf.toml`](computer/alf.toml) sets up and what it costs a month, and asks for the repository to work on (or leave it empty). The computer, `grove`, is size m (1 GB, 1 core), always on, in the project you pick (or a new one; give it a name that isn't one of your projects' already, or `alf deploy` there can't tell them apart). Making it installs tmux, the GitHub CLI and grove, and has every login open grove (log in while it's still installing and it says so). Then, in your terminal:

```
alf ssh grove
```

The first time, grove asks for the repository if the form had none, signs the computer in to GitHub, clones it and starts in tmux. `ctrl+b` then `d` leaves it running and gives you the computer's shell; `alf ssh grove` brings it back from anywhere. grove's **▟▙ Deploy** leaves files like this one out: Alf deploys them from the button's page.

## Copying, over SSH too

grove puts what you copy on the clipboard every way it can: your terminal's (OSC 52, which reaches the computer in front of you over SSH, through GNU screen too), tmux's (`tmux load-buffer -w`, which tmux passes on to your terminal), and the computer grove runs on (`pbcopy`, `clip`, `wl-copy`, `xclip`).

Over SSH, it's up to your terminal to take it. iTerm2 asks for **Settings → General → Selection → Applications in terminal may access clipboard**; kitty, WezTerm, Ghostty, Alacritty, foot and Windows Terminal take it as they are; macOS Terminal can't.

grove can't see your clipboard from there, so the first time it copies over SSH, a card in the bottom right asks **Did that reach your clipboard?** It says what your terminal needs (when grove can tell which it is), and it stays until it's settled:

- **Paste into it** (⌘V, ctrl+shift+V): if that's what grove copied, copying works, and the card goes.
- **⌶ Select with my terminal**: grove hands the mouse to your terminal, so you select and copy with it as usual (⌘C); any key gives it back. Also **F7** (fn+F7 on a Mac keyboard), or **⌶ Select** above a panel.
- **✓ Got it**: you know how you'll copy; it isn't asked again.

Either answer sets `copy_checked = true` in config.toml; set it back to `false` to be asked again.

## Tools grove uses

grove runs the agents' own CLIs, the GitHub CLI (Watch CI, pull requests) and Alf's. When one this repo needs is missing (the default agent's, and `gh` when a default task watches CI) or `gh` isn't signed in, grove offers to install it when it starts. **Settings → Tools** lists them all any time. **Install** runs the tool's official installer in the terminal panel, where you see it and answer what it asks, then its own sign-in:

| Tool | macOS / Linux | Windows | Then |
| --- | --- | --- | --- |
| Claude Code | `curl -fsSL https://claude.ai/install.sh \| bash` | `irm https://claude.ai/install.ps1 \| iex` | `claude auth login` |
| Codex | `npm install -g @openai/codex` (into `~/.local` when npm's own folder needs sudo), or `brew install --cask codex` | `npm install -g @openai/codex` | `codex login` |
| OpenCode | `curl -fsSL https://opencode.ai/install \| bash` | `npm install -g opencode-ai` | `opencode auth login` |
| GitHub CLI | `brew install gh`, or GitHub's apt repository (Debian, Ubuntu) or `dnf install gh` (Fedora), with sudo | `winget install --id GitHub.cli` | `gh auth login` |
| Alf | [Alf's installer](https://runalf.com/docs/cli) | the same, in PowerShell | `alf login` |

Where there's no way grove knows, **How ↗** opens the tool's install page. grove adds the folders these installers use (`~/.local/bin`, `~/.opencode/bin`, ...) to its own PATH, so a tool works right away, before a new shell would have it.

## How the queue runs

For each prompt you add, grove runs:

```
[before each prompt defaults] → your prompt → [after each prompt defaults]
```

The **when the queue is done** defaults (for example Push → Watch CI) wait for you: while you're adding tasks, the agent works through them, and the end tasks don't start in between. Press **✓ Done adding** (or `grove done`) and they run once the queue is empty. Add more work later and they wait for **Done adding** again. Set `wait_for_done = false` to have them run as soon as the queue runs out.

The first prompt in a worktree starts a conversation. Later prompts continue it (`claude -p --continue`, `codex exec resume --last`, `opencode run --continue`). **↺ Fresh start** makes the next prompt start a new one. **Open** resumes the same conversation interactively, so you can take over.

If a task fails, grove does what its **If it fails** setting says:

- **Stop the queue** (the default). Fix it, then **↻ Retry** or **⤼ Skip**.
- **Keep going.**
- **Ask the agent to fix it, then retry.** grove sends the agent the command and the end of its output. After the fix, the end tasks run again from the top, up to the number of attempts you set. The built-in **Watch CI** default works this way: `grove ci-wait` waits for the GitHub Actions runs on the pushed commit and prints the failed jobs' logs.

You get a desktop notification when a queue finishes, stops on a failure, or the agent needs you.

The **Output** tab shows what the agent does as it goes. Claude Code's own text (headings, lists, `code`, code blocks, tables) shows as Markdown; its tool calls and commands stay as they are. Codex and OpenCode print their own output, which grove shows unchanged.

## When the agent needs you

Each worktree has an access level, next to its agent:

| | Claude Code | Codex | OpenCode |
| --- | --- | --- | --- |
| **Ask first** | edits files in the worktree; anything else, it asks you | keeps to the worktree; what it can't do there fails | its own settings |
| **Auto** (default) | its auto mode decides; when unsure, it asks you | auto review (`approvals_reviewer = auto_review`) | its own settings |
| **Allow all** | `bypassPermissions` | `--dangerously-bypass-approvals-and-sandbox` | `--auto` |

When Claude Code asks, the queue waits and the worktree shows a card above the queue (the sidebar and overview say **needs you**):

- **A permission prompt**: what it wants to do, with **Allow**, **Always allow …** (that kind of command, edits, or site, in this worktree from now on), **Don't allow**, or a box to tell it what to do instead.
- **A question** (its multiple-choice AskUserQuestion): each option as a button with its description, or your own answer.

This uses Claude Code's `--permission-prompt-tool`: grove gives it a small MCP server (`grove _approve`) that puts the request in the worktree's state and waits for your answer. It waits as long as it takes, even with grove closed; open grove to answer. Codex and OpenCode can't ask while running in the background: what they're blocked from fails, and they work around it or say so. Raise the access level, then **↻ Retry**.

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

## Recommendations from your agent

Your agent knows your repository better than grove's defaults do: its package manager, its test and lint commands, what CI runs. **✨ Recommend for this repo** (bottom of the overview, or in Settings) has it look and suggest default tasks and settings, each with the reason it gives:

- It runs your default agent once in the main checkout, **reading only**: Claude Code without edits or shell commands, Codex in its read-only sandbox, OpenCode's plan agent (each agent's `access_read` line in config.toml).
- You tick what you want and **Apply**. Tasks go into this repository's tasks (one of the same name is replaced); settings into config.toml.

You can also just ask in a chat or a task: "run the tests after each task", "set grove up for this repo". grove gives Claude Code two tools for it (`settings` reads grove's settings and tasks, `suggest_settings` suggests changes). The suggestions wait behind **✨ Suggestions** (top right) for you to apply or dismiss.

Nothing changes until you apply it. That's on purpose: a default task runs commands in every worktree without asking, and the agent's access level is a setting. So an agent can't suggest its access level, its command lines or which agent runs, only default tasks, `branch_prefix`, `autostart` and `wait_for_done`.

## Configuration

`~/.config/grove/config.toml` is created on first run, with comments. It holds:

- the agents: the commands for interactive use, for a first queued prompt, and for continuing one
- where worktrees go (default `../<repo>.worktrees/<name>`), and the branch prefix
- autostart (on by default: adding a task to an idle worktree starts it), notifications, editor
- `check_updates` (on by default): grove asks GitHub for newer commits at most every 6 hours and shows **↑ Update** when there are some. Nothing else is sent.
- `open_mode`: where chats, **Open**, **Shell** and deploys run. `auto` is the terminal panel inside grove. `suspend` hands this terminal to the program until you exit it, `tmux` opens a tmux window, and `terminal` a new macOS Terminal or iTerm window.

On Windows, shell tasks run in Git Bash, so the default tasks work as written. The terminal panel uses Windows' ConPTY (through pywinpty); set `open_mode = "terminal"` to get a new console window instead. Agents installed through npm are `.cmd` shims, so grove sends them the prompt on stdin (`stdin_prompt` in config.toml), which keeps `&` and `|` in a prompt from reaching `cmd.exe`.

- `default_access` (`auto`): a new worktree's access level. What each level means for each agent is in its `access_ask`, `access_auto` and `access_all` lines, which take the place of `{access}` in its `run` lines. A `run` line of your own without `{access}` decides for itself. `access_read` is how **✨ Recommend** runs it: looking without changing anything.
- `wait_for_done` (on): end tasks wait for **Done adding**.
- `check_tools` (on): at start, offer to install the tools this repo needs that aren't here.
- `alf_ad` (on): the card about running grove on an Alf computer.
- `panel` (on) and `panel_port` (7300): grove in your browser.
- `copy_checked` (off): over SSH, whether the copy check was answered (it isn't shown again).

Default tasks are kept in `~/.config/grove/tasks.toml` (all repos) and `.git/grove/tasks.toml` (one repo). Queue state and logs are in `.git/grove/`, so nothing is ever committed.

## Layout

```
src/grove/
  cli.py          entry point and grove add / done / ls / ci-wait / config
  approvals.py    Claude Code's permission prompts and questions, answered in grove, and its settings and show tools (grove _approve)
  panel.py        grove in your browser: the page (panel.html), its server, dev servers passed through, what the agent shows
  config.py       settings, agents, default tasks
  git.py          worktree and status helpers
  store.py        per-worktree queue state (JSON + file locks)
  chats.py        the Chats list and the command that opens each chat
  update.py       is there a newer grove, and installing it (_build.py: the installed commit)
  term.py         a program on a pseudo-terminal, its screen kept by pyte (the terminal panel)
  alf.py          deploying with Alf's CLI
  computer.py     grove on an Alf computer: making it, and the setup that runs there (grove _computer,
                  and grove _computer-start at each login on one from the button)
  tools.py        the CLIs grove runs: found, installed, signed in
  tui/terminal.py the terminal panel widget: drawing, keys, paste, mouse, scrollback
  tui/deploy.py   the Alf logo and the deploy dialog
  tui/asks.py     the card for what the agent is waiting on you for
  tui/tools.py    the Tools dialog
  tui/computer.py the Alf computers card and its dialog
  tui/browser.py  Browser ↗: the link to grove in your browser
  runner.py       background queue runner (one detached process per worktree)
  actions.py      what the buttons do, independent of the UI
  formatters.py   readable output for Claude's stream-json (its text marked as Markdown)
  recommend.py    ✨ the agent suggests default tasks and settings; you apply them
  ci.py           grove ci-wait
  tui/            the Textual app: app.py, screens.py, widgets.py, diffview.py (Changes), recommend.py, app.tcss
tests/            queue logic, background runner, and UI flows (headless)
computer/alf.toml the computer the Deploy on Alf button makes
site/             the website (an alf.toml of its own)
```
