<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark.svg">
    <img src="site/assets/wordmark-ink.svg" alt="grove" width="220">
  </picture>
</p>

# grove

[![CI](https://github.com/JoshuaKoeck/grove/actions/workflows/ci.yml/badge.svg)](https://github.com/JoshuaKoeck/grove/actions/workflows/ci.yml)
[![Deploy on Alf](https://runalf.com/deploy-button.svg)](https://runalf.com/deploy?url=https://github.com/JoshuaKoeck/grove/blob/main/computer/alf.toml)

Coding agents on several features of your repositories at once, side by side, in your browser. grove runs on your computer (or on one that stays on) and you open it as a web page: it looks and types like a dev tool.

- **Features, from a name.** **+ New feature**, type a name: grove makes its branch, here and on your remote (`git push -u`), and a folder of its own for it (a git worktree), so agents never get in each other's way.
- **Reviews, too.** **◇ Review a PR or branch**, click one: the agent reads it and tells you what it thinks (bugs, risks, missing tests, with file and line). A review never commits or pushes anything, and its agent only reads.
- **A queue of tasks per feature.** Prompts for the agent and shell commands run one after another in the background, continuing the same agent conversation (Claude Code, Codex, OpenCode, or any CLI you add). They keep running when you close the tab.
- **Default tasks that run for you**: when a feature is made, before or after each prompt, and when you're done (commit → push → watch CI). If CI fails, grove can hand the failure to the agent, let it fix it, and run the end tasks again.
- **Real terminals in the page.** Chats, a feature's agent and its shell are real terminals ([xterm.js](https://xtermjs.org), drawn on the GPU), typing goes straight to the program, and they keep running while you look at something else, or close the tab.
- **The agent asks, you answer in grove.** When Claude Code wants to do something it may not do on its own, or asks you a multiple-choice question, it waits for you in the feature, with the answers as buttons. Each feature has an access level: **Ask first**, **Auto** or **Allow all**.
- **One conversation per feature, with Changes, Preview and Files beside it.** What you asked and what the agent said and did (its Markdown drawn), one after the other as in Claude Code, with one box to type in. Beside it, once they have something: what changed (per prompt, as a file tree and diffs), your dev server, and what the agent showed you: pictures, pages, PDFs.
- **Chats**: plain Claude Code, Codex or OpenCode sessions in your main checkout, one click away. They're the agent as you'd run it yourself, so `/mcp`, `!` shell commands and everything else work.
- **All your repositories in one grove.** One address; a picker at the top switches between them. Add one on the computer grove runs on, or clone one.
- **Deploy to [Alf](https://runalf.com)** from the top bar or any feature: live, as a candidate beside the live version, or to a preview of the feature's own.
- **Always on, on an [Alf computer](https://runalf.com/computers).** Run grove on a Linux machine of your own that's kept until you delete it: your queues keep going with your laptop shut, and you open grove's address from anywhere.
- Works on macOS, Linux and Windows.

## Install

**macOS / Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.sh | sh
```

**Windows** (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/JoshuaKoeck/grove/main/install.ps1 | iex"
```

Both install [uv](https://docs.astral.sh/uv/) if you don't have it, then grove. uv also downloads Python if needed, so all you need beforehand is git (on Windows: [Git for Windows](https://git-scm.com/download/win), whose Git Bash runs the shell tasks). To update, click **↑ Update** when it shows up in grove's top bar (grove restarts by itself), or run `grove update` (`grove update --check` only looks). Running the same line again works too.

Already have uv or pipx? `uv tool install "grove @ https://github.com/JoshuaKoeck/grove/archive/refs/heads/main.tar.gz"` or `pipx install https://github.com/JoshuaKoeck/grove/archive/refs/heads/main.tar.gz`.

**"Bad CPU type in executable" from git on an Apple Silicon Mac?** An old Intel-only git (usually `/usr/local/bin/git`) comes first on your PATH. The installer no longer needs git, and grove's tasks skip past it to a git that runs. To remove it for good: `sudo /usr/local/git/uninstall.sh`, or install Rosetta with `softwareupdate --install-rosetta`.

For development: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest`.

## Use

```bash
cd your-repo
grove
```

grove starts (one for the whole computer), adds the repository you're in, and opens its page in your browser. The link it prints carries a key: only someone with it gets in. Run `grove` in another repository and it's added to the same grove. `grove url` prints the link again, `grove stop` stops it.

The first time, grove asks which coding agent you use. After that:

| Do this | Mouse | Key |
| --- | --- | --- |
| See every feature | **▦ Overview** (sidebar) | `v` |
| A new feature | **+ New feature**: a name, and (optionally) its first tasks | `n` |
| Review a pull request or branch | **◇ Review a PR or branch**: click one (or type `#12`, its link, or a branch), **Start review** | `R` |
| Open a feature | click it in the sidebar or on the overview | `[` `]` step through them |
| Tell the agent what to do | the box under the conversation, Enter (Shift+Enter: a new line). With `!` in front it's a shell command, as in Claude Code. Paste or drop images to send them along | `a` |
| Run / pause / stop the queue | **▶ Run** · **‖ Pause** · **■ Stop**, above the box | `r` `p` `x` |
| Let the end tasks run | **Done adding**, above the box | |
| Answer the agent | the box in the bottom right corner | `i` |
| Its agent, model, effort, and what it may do | the **✦ Claude Code ▾** button in the feature's header | `m` next model |
| Talk to the feature's agent yourself | **Open** beside it (continues the queue's conversation) | `o` |
| A shell in the feature's folder | **$ Shell** | `t` |
| The conversation, Changes, Preview, Files | the tabs on the right, there once they have something (**+** for the others) | `1` – `4` |
| Show or hide the sidebar | the button at the top left; in a narrow window the sidebar lies over the page until you pick something | `b` |
| Chat with an agent in the main checkout | **Chats** in the sidebar, **+** for another, **⋯** for options | `c` |
| Deploy to Alf | **Deploy** (top bar) | |
| Pin, rename, new conversation, remove | **⋯** in the feature's header | `P` pins |
| Default tasks, default agent, config.toml | **⚙ Settings** | `s` |
| Another repository | the picker next to grove's name, **+ Add a repository…** | |

The conversation shows each prompt you sent and, under it, what the agent said and did. Commands (`$`: yours and default tasks like Commit) are a line each: click one for its output (a failed one opens by itself). What's still to run waits under **Up next**, where you can move, edit, skip or remove it, and you can keep typing while the agent works: it takes the next one in turn. **What it changed**, under an answer, opens Changes on just that prompt.

The **Changes** tab shows what changed, file by file: the files as a tree on the left, with their line counts, and the diff on the right, with line numbers. **⤢ Large** fills the window with it. Its picker says which changes:

- **This branch, since main**: everything the feature changed since it split off.
- **Your 3 tasks here**: since before the first of your tasks in this queue. It shows what they changed even once it's committed, pushed or merged, and in the main checkout, which has no branch of its own.
- **✦ one task**: just what that task changed, up to where the next one started.

It starts on the branch, or on your tasks when the branch shows nothing. Each task records where it started when it runs (`git stash create`, which changes nothing, so uncommitted changes from before aren't counted as its own). **Clear done** forgets the finished tasks and starts over.

From the shell:

```bash
grove add "Add rate limiting to the API"        # queue in the feature you're in
grove add -w login-page --shell "npm test"      # a shell task in another feature
grove done -w login-page                        # that's all: the end tasks run once the queue is empty
grove ls                                         # every feature and its queue
grove config                                     # where the config files are
grove update                                     # install the newest grove
```

## Reviews

**◇ Review a PR or branch** (or **Review** at the top of the new-feature dialog) lists the repository's open pull requests (with GitHub's CLI) and its branches, newest first. Click one and **Start review**; you can name something to look at especially. Typing works too: `#12`, a pull request's link, or a branch's name.

grove puts it in a folder of its own at that commit, with no branch of its own, and the agent reviews what it changes compared with its base branch: what goes wrong where (file and line), and what it would do instead. Ask it more in the box as in any feature. **↻ Get the latest** moves the review to the newest commits (a pull request that got more since); then ask for another look.

What makes it a review:

- **Nothing is committed or pushed.** None of the default tasks run in it (no commit, push, pull request or CI), and grove refuses to push from it.
- **The agent only reads**: its `access_read` line (for Claude Code, no shell and no edits; Codex's read-only sandbox; OpenCode's plan agent). Before each prompt grove writes what changed (the commits, the files, the diff) to a file in its state folder for the agent to read, since a read-only agent can't run git.
- Your own `!` commands still run, like `!npm test`.

Removing a review takes only its folder: what it reviewed stays where it is.

## Chats

The **Chats** list in the sidebar is for talking to an agent directly, outside any queue: setting up MCP servers with `/mcp`, running `!` shell commands, asking about the code. A chat opens the agent in the main checkout exactly as you'd start it yourself, in a terminal in grove's page.

- **Claude Code**: each chat keeps its own conversation (grove starts it with `--session-id` and reopens it with `--resume`).
- **Codex and OpenCode**: a chat starts fresh the first time, then continues the latest conversation in the main checkout (`codex resume --last`, `opencode --continue`).

**⋯** (or a right click) on a chat renames it, moves it to another agent, starts a new conversation in it, or removes it from the list. The conversation itself stays in the agent's history. The list is kept in `.git/grove/chats.json`.

## Terminals in the page

Chats, **Open Claude Code** in a feature, **$ Shell**, installers and deploys run in real terminals: a pseudo-terminal on the computer grove runs on, drawn in the page by [xterm.js](https://xtermjs.org) (on the GPU, with WebGL), so the agent runs exactly as it would in your own terminal.

- Typing goes straight to the program, with nothing in between: on the same computer a key's echo is back in well under a millisecond. Ctrl+C, arrows, Escape, Tab and full-screen programs (vim, htop, Claude Code itself) work as in a terminal. While a terminal is on screen, typing anywhere outside a text box goes to it.
- **Shift+Enter** is a new line in Claude Code and Codex, as their own terminal setup makes it.
- **Copy**: select with the mouse, then ⌘C (on Windows and Linux, Ctrl+C copies while something is selected, and Ctrl+Shift+C always). What a program copies itself (OSC 52, as vim and tmux can) goes on your clipboard too, even with grove on another computer. **Paste**: ⌘V or Ctrl+V.
- Links in a terminal open on click; one to a dev server here (`localhost:5173`) opens in the feature's **Preview**.
- ⌘/Ctrl **+** and **−** make the text bigger or smaller.
- Sessions keep running when you open something else or close the tab, and a reload shows what they printed. A green dot on a chat (and **● Claude Code** on a feature's button) means it's still going.
- **■ Stop** ends the program, **↻ Restart** starts it again (a chat picks its conversation back up), **Close** ends it and lets it go. Stopping grove ends them.

## Preview and Files

- **Preview** shows the feature's dev server: grove notices when one starts there (any process listening, run from inside the feature's folder) and shows it, with an address bar and **↗** to open it in its own tab. It goes through grove, so one address reaches every dev server, live reload included.
- **Files** has what your agent showed you, and the images changed today (not committed yet, or committed in the last day). Images, HTML pages, PDFs and videos show as they are, Markdown and code readably.

Claude Code gets a `show` tool for it, in chats and tasks: "show me the sign-in page", or it uses it by itself after starting a dev server, changing how something looks or taking a screenshot. The feature you're looking at goes there by itself.

Previews come from a second port (the app's plus one, 7301 by default), with a key of their own: a page there (your dev server, or HTML an agent made) is another site to the browser, so it can't reach grove's app or its terminals. They never hand out files from `.git`, or secret-looking ones (`.env`, keys, credentials), unless the agent showed you that very file. grove finds dev servers on Linux and macOS; on Windows, type the port in.

## Who can open grove

- On your computer it's on `http://localhost:7300` (`port` in config.toml picks another), for whoever has the link with its key. The key is kept in grove's config folder (`server.json`, readable only by you), and the page keeps it in a cookie.
- Over SSH, forward both ports: `ssh -L 7300:localhost:7300 -L 7301:localhost:7301 …`, then open the link on your computer.
- On an Alf computer, grove shares both ports (`computer share`): an https address that only the people of your Alf organization open, signed in. `grove url` prints it. Shared ports nothing has listened on for 10 minutes are closed again, and grove's own two when you stop it (`close_unused_ports`).

## Deploy to Alf

**Deploy** in the top bar deploys the feature on screen (or the main checkout): its branch, with uncommitted changes. grove finds the app's `alf.toml` (asking which, if there are several) and runs `alf deploy` in a terminal in the page, so you see the build and can answer alf's questions. The dialog says where it goes before you deploy: the project, its organization (the one `alf.toml` names, else the one alf uses, which `alf use <org>` changes) and who alf is signed in as. Launching says which organization the new project goes in.

- **Live**: build it and put it live.
- **Candidate**: start the new version beside the live one (`--candidate`). Try it, then promote or discard it in the dashboard (**Dashboard ↗**).
- **Preview**: a copy of the project with its own address (`--preview`), named after the branch. This is the default for a feature.
- **Plan only**: show what a deploy would change, and stop.

The first time, grove sets things up for you:

- **No Alf CLI yet**: **Install alf** runs [Alf's installer](https://runalf.com/docs/cli) (`curl -fsSL https://runalf.com/cli.sh | sh`, or `cli.ps1` on Windows; no sudo or admin) and signs you in, then the deploy dialog comes back. grove finds the CLI where the installer put it, even before that folder is on your PATH.
- **Signed out**: **Sign in** runs `alf login`. It shows a link and a code to approve in any browser where you're signed in to Alf, so it works over SSH and in sandboxes too. Where grove can tell there's no browser, it passes `--no-browser`.
- **No `alf.toml` yet**: **Launch on Alf** (`alf launch`) creates the project and deploys it the first time.
- **The project was deleted on Alf**: the dialog says so and offers **Create it again**, which runs `alf launch` with what `alf.toml` describes. If a deploy runs into it, grove offers the same.


## grove on an Alf computer

An [Alf computer](https://runalf.com/docs/computers) is a Linux machine of your own on Alf, kept until you delete it. Run grove there and it stays up: your queues keep going with your laptop shut, and you open grove's address from anywhere. The card in the sidebar (**Set it up**) does it:

1. Makes the computer (`alf computer create <name> --size <size> --keep`), or picks the one you have by that name. It's billed by its size, for the hours it runs (see [Alf's pricing](https://runalf.com/pricing)).
2. Copies a setup script there and runs it over `alf ssh`, in a terminal in the page. It installs tmux and grove, signs the computer in to GitHub (`gh auth login`, to clone and push), and clones this repo's `origin` (GitHub over HTTPS). New commits get your GitHub name and private noreply address.
3. Starts grove there in a tmux session called `grove`, so it keeps running, adds the repository, and prints grove's link: an https address that only your Alf organization opens.

grove on the computer offers to install the agent it needs, like anywhere else. **Hide** hides the card for good (`alf_ad = false` in config.toml); it never shows on an Alf computer itself.

### Or with the button

No grove on this computer yet? **Deploy on Alf** makes the same computer from your browser:

[![Deploy on Alf](https://runalf.com/deploy-button.svg)](https://runalf.com/deploy?url=https://github.com/JoshuaKoeck/grove/blob/main/computer/alf.toml)

Alf shows what [`computer/alf.toml`](computer/alf.toml) sets up and what it costs a month, and asks for the repository to work on (or leave it empty). The computer, `grove`, is size m (1 GB, 1 core), always on, in the project you pick (or a new one; give it a name that isn't one of your projects' already, or `alf deploy` there can't tell them apart). Making it installs tmux, the GitHub CLI and grove, and has every login make sure grove runs and print its link (log in while it's still installing and it says so). Then, in your terminal:

```
alf ssh grove
```

The first time, grove asks for the repository if the form had none, signs the computer in to GitHub, clones it, starts in tmux and prints its link; then you're in the computer's shell. Open the link in your browser, from anywhere. grove's **Deploy** leaves files like this one out: Alf deploys them from the button's page.

## Tools grove uses

grove runs the agents' own CLIs, the GitHub CLI (Watch CI, pull requests) and Alf's. When one this repo needs is missing (the default agent's, and `gh` when a default task watches CI) or `gh` isn't signed in, grove offers to install it. **Tools** (top bar) lists them all any time. **Install** runs the tool's official installer in a terminal in the page, where you see it and answer what it asks, then its own sign-in:

| Tool | macOS / Linux | Windows | Then |
| --- | --- | --- | --- |
| Claude Code | `curl -fsSL https://claude.ai/install.sh \| bash` | `irm https://claude.ai/install.ps1 \| iex` | `claude auth login` |
| Codex | `npm install -g @openai/codex` (into `~/.local` when npm's own folder needs sudo), or `brew install --cask codex` | `npm install -g @openai/codex` | `codex login` |
| OpenCode | `curl -fsSL https://opencode.ai/install \| bash` | `npm install -g opencode-ai` | `opencode auth login` |
| GitHub CLI | `brew install gh`, or GitHub's apt repository (Debian, Ubuntu) or `dnf install gh` (Fedora), with sudo | `winget install --id GitHub.cli` | `gh auth login` |
| Alf | [Alf's installer](https://runalf.com/docs/cli) | the same, in PowerShell | `alf login` |

**↗** opens each tool's own docs. grove adds the folders these installers use (`~/.local/bin`, `~/.opencode/bin`, ...) to its own PATH, so a tool works right away, before a new shell would have it.

## How the queue runs

For each prompt you add, grove runs:

```
[before each prompt defaults] → your prompt → [after each prompt defaults]
```

The **when the queue is done** defaults (for example Push → Watch CI) wait for you: while you're adding tasks, the agent works through them, and the end tasks don't start in between. Press **Done adding** (or `grove done`) and they run once the queue is empty. Add more work later and they wait for **Done adding** again. Set `wait_for_done = false` to have them run as soon as the queue runs out.

The first prompt in a feature starts a conversation. Later prompts continue it (`claude -p --continue`, `codex exec resume --last`, `opencode run --continue`). **New conversation** (in **⋯**) makes the next prompt start a new one. **Open Claude Code** resumes the same conversation in a terminal, so you can take over.

If a task fails, grove does what its **If it fails** setting says:

- **Stop the queue** (the default). Fix it, then **↻ Retry** or **⤼ Skip**.
- **Keep going.**
- **Ask the agent to fix it, then retry.** grove sends the agent the command and the end of its output. After the fix, the end tasks run again from the top, up to the number of attempts you set. The built-in **Watch CI** default works this way: `grove ci-wait` waits for the GitHub Actions runs on the pushed commit and prints the failed jobs' logs.

grove tells you when a queue finishes, stops on a failure, or the agent needs you: in the page, and as a notification from your browser while the tab is in the background (Settings asks for its OK).

The conversation shows what the agent does as it goes. Claude Code's own text (headings, lists, `code`, code blocks, tables) shows as Markdown. Each tool call is a line (the tool in bold, its command or file), with what came back right under it: its first lines, then how many more, and errors in red. Calls made side by side are shown one after the other, each with its own result. Reads and edits say how many lines, and the to-do list shows as a checklist. Codex and OpenCode print their own output, which grove shows unchanged.

## When the agent needs you

Each feature has an access level, in the menu of its agent's button (in the feature's header):

| | Claude Code | Codex | OpenCode |
| --- | --- | --- | --- |
| **Ask first** | edits files in the feature's folder; anything else, it asks you | keeps to the folder; what it can't do there fails | its own settings |
| **Auto** (default) | its auto mode decides; when unsure, it asks you | auto review (`approvals_reviewer = auto_review`) | its own settings |
| **Allow all** | `bypassPermissions` | `--dangerously-bypass-approvals-and-sandbox` | `--auto` |

When Claude Code asks, the queue waits and the question shows in a box in the bottom right corner, every feature's in turn (the sidebar and overview show it too):

- **A permission prompt**: what it wants to do, with **Allow**, **Always allow …** (that kind of command, edits, or site, in this feature from now on), **Don't allow**, or a box to tell it what to do instead.
- **A question** (its multiple-choice AskUserQuestion): each option as a button with its description, or your own answer.

This uses Claude Code's `--permission-prompt-tool`: grove gives it a small MCP server (`grove _approve`) that puts the request in the feature's state and waits for your answer. It waits as long as it takes, even with the tab closed. Codex and OpenCode can't ask while running in the background: what they're blocked from fails, and they work around it or say so. Raise the access level, then **↻ Retry**.

## Default tasks out of the box

| When | Task | On |
| --- | --- | --- |
| feature made | Install dependencies (pnpm / yarn / npm / uv) | off |
| feature made | Copy `.env*` files from the main checkout | off |
| after each prompt | Commit (`git add -A && git commit -m "<task>"`) | on |
| queue done | Push (skipped if there's no `origin`) | on |
| queue done | Watch CI (`grove ci-wait`, asks the agent to fix failures, 3 tries) | on |
| queue done | Open pull request (`gh pr create --fill`) | off |


Switch them on and off in Settings. Edit, add, reorder, or limit them to one repo there too (**Save tasks**). Shell tasks get `$GROVE_BRANCH`, `$GROVE_BASE`, `$GROVE_REPO`, `$GROVE_WORKTREE`, `$GROVE_NAME` and `$GROVE_TASK`.

## Recommendations from your agent

Your agent knows your repository better than grove's defaults do: its package manager, its test and lint commands, what CI runs. **✨ Recommend** (in Settings) has it look and suggest default tasks and settings, each with the reason it gives:

- It runs your default agent once in the main checkout, **reading only**: Claude Code without edits or shell commands, Codex in its read-only sandbox, OpenCode's plan agent (each agent's `access_read` line in config.toml).
- You tick what you want and **Apply**. Tasks go into this repository's tasks (one of the same name is replaced); settings into config.toml.

You can also just ask in a chat or a task: "run the tests after each task", "set grove up for this repo". grove gives Claude Code two tools for it (`settings` reads grove's settings and tasks, `suggest_settings` suggests changes). The suggestions wait behind **✨ Suggestions** (top bar) for you to apply or dismiss.

Nothing changes until you apply it. That's on purpose: a default task runs commands in every feature without asking, and the agent's access level is a setting. So an agent can't suggest its access level, its command lines or which agent runs, only default tasks, `branch_prefix`, `autostart` and `wait_for_done`.

## Configuration

`~/.config/grove/config.toml` is created on first run, with comments. It holds:

- the agents: the commands for interactive use, for a first queued prompt, and for continuing one
- their models and efforts (how hard it thinks), which a feature's **✦ agent ▾** button picks from. Claude Code's are a list (`models`, `efforts`). OpenCode's and Codex's come from the agent itself (`catalog`): grove asks `opencode models --verbose` and `codex debug models` for the models you have, and each model's efforts (OpenCode's variants). Until you pick, the agent uses its own.
- where features' folders go (default `../<repo>.worktrees/<name>`), and the branch prefix
- autostart (on by default: adding a task to an idle feature starts it), notifications, editor
- `port` (7300): grove's page; previews use the next port
- `check_updates` (on by default): grove asks GitHub for newer commits at most every 6 hours and shows **↑ Update** when there are some. Nothing else is sent.
On Windows, shell tasks run in Git Bash, so the default tasks work as written. Terminals use Windows' ConPTY (through pywinpty). Agents installed through npm are `.cmd` shims, so grove sends them the prompt on stdin (`stdin_prompt` in config.toml), which keeps `&` and `|` in a prompt from reaching `cmd.exe`.

- `default_access` (`auto`): a new feature's access level. What each level means for each agent is in its `access_ask`, `access_auto` and `access_all` lines, which take the place of `{access}` in its `run` lines. A `run` line of your own without `{access}` decides for itself. `access_read` is how **✨ Recommend** runs it: looking without changing anything.
- `wait_for_done` (on): end tasks wait for **Done adding**.
- `check_tools` (on): offer to install the tools this repo needs that aren't here.
- `alf_ad` (on): the card about running grove on an Alf computer.
- `close_unused_ports` (on): on an Alf computer, grove closes shared ports nothing has listened on for 10 minutes (`computer unshare`), like a dev server that's gone, and its own two when you stop it.

Default tasks are kept in `~/.config/grove/tasks.toml` (all repos) and `.git/grove/tasks.toml` (one repo). The repositories grove has are in `~/.config/grove/repos.json`. Queue state and logs are in `.git/grove/`, so nothing is ever committed. Settings shows config.toml too, and saves it only once grove can read it.

## Layout

```
src/grove/
  cli.py          entry point: grove [PATH] / url / stop, and grove add / done / ls / ci-wait / config
  web/server.py   grove's server: the page, its API, server-sent events, terminals over websockets
  web/api.py      what the page shows (state) and what its buttons do (actions), for every repository
  web/terms.py    the terminals: one program each, what it printed lately, the pages watching it
  web/ws.py       websockets (RFC 6455), with nothing but the standard library
  web/preview.py  previews, on a port of their own: dev servers passed through, what the agent shows
  web/render.py   a task's output: colours, Markdown, read as the log grows
  web/static/     the page: index.html, app.js, app.css (no build step)
  web/vendor/     xterm.js and its add-ons (MIT)
  approvals.py    Claude Code's permission prompts and questions, answered in grove, and its settings and show tools (grove _approve)
  config.py       settings, agents, default tasks
  git.py          worktree and status helpers
  store.py        per-feature queue state (JSON + file locks)
  chats.py        the Chats list and the command that opens each chat
  update.py       is there a newer grove, and installing it (_build.py: the installed commit)
  term.py         a program on a pseudo-terminal (ConPTY on Windows)
  alf.py          deploying with Alf's CLI
  computer.py     grove on an Alf computer: making it, and the setup that runs there (grove _computer,
                  and grove _computer-start at each login on one from the button)
  tools.py        the CLIs grove runs: found, installed, signed in
  runner.py       background queue runner (one detached process per feature)
  actions.py      making and removing features, and the queue's operations, independent of the page
  review.py       reviews: a pull request or branch in a folder of its own, read by the agent, never pushed
  models.py       the models and efforts an agent offers: config.toml's list, or asked of OpenCode and Codex
  formatters.py   readable output for Claude's stream-json (its text marked as Markdown, its tool calls styled)
  recommend.py    ✨ the agent suggests default tasks and settings; you apply them
  ci.py           grove ci-wait
tests/            queue logic, the background runner, the server and its API, terminals and previews
computer/alf.toml the computer the Deploy on Alf button makes
site/             the website (an alf.toml of its own)
```
