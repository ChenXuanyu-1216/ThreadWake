# Threadwake

Threadwake is a local automation hub for Codex and Claude Code on Windows. It runs them for you in the background, on request or on a schedule, and gives you one browser app to follow the work, answer their questions and review the results. Everything runs on your own computer, with your own sign-ins. The app is in English and Simplified Chinese.

**中文简介：** Threadwake 是在 Windows 本机运行的自动化中枢，让 Codex 和 Claude Code 在后台为你工作：运行会话、定时执行任务、审查 GitHub PR，并在同一个网页应用中回答它们的问题。界面支持简体中文，默认跟随系统语言，也可以在侧栏的“语言”中切换。

![A session in which Claude Code answers a question about the code and Codex reviews the answer. Decisions waiting for you are on the right.](docs/images/sessions.png)

## What it does

| Page | What you can do |
| --- | --- |
| **Sessions** | Add a local folder as a project, start a session on Codex or Claude Code that may only read or may edit files, and send it tasks. Replies, the commands the agent ran, and decisions appear as one thread. The other agent can review each answer, or take sub-tasks that the session's agent hands it. Work continues after you close the page. |
| **Tasks** | Schedule instructions for Codex or Claude Code once or on a repeat (every 15 or 30 minutes, hourly, daily or weekly). Run a task now, pause it, resume it or cancel it. |
| **PR reviews** | Watch a public GitHub repository. Codex or Claude Code, whichever you choose for that repository, reviews each new ready pull request read-only and leaves you an advisory decision. Nothing is ever written to GitHub. |
| **Run history** | Search earlier direct Codex runs by prompt, answer or folder, and open one to see its answer, commands, exit codes, file changes and usage. Read-only. |
| **GitHub** | See the repositories of your GitHub CLI account and link each one to a local checkout. Sign-in stays with GitHub CLI. |

When an agent needs a choice from you, it asks with a decision card. Cards appear in the session thread and under **Waiting for you**, and you can also answer them from the command line.

![The PR reviews page in Simplified Chinese, with a review by Claude Code waiting for a decision.](docs/images/pr-reviews-zh.png)

*Both pictures show made-up projects.*

The work itself is done by the [Agent Autoloop](vendor/README.md) engine, which ships in this repository. It runs as a per-user background service, so scheduled tasks and reviews continue while the app is closed, as long as the computer is awake and you are signed in to Windows.

## Before you rely on it

Threadwake is a personal project. Its automated tests use the real engine but simulate Codex, Claude Code and GitHub. The [checklist for testing with real agents](docs/real-agent-checklist.md) has not been completed yet. Until it has, start with read-only sessions, and keep Codex as the reviewer for pull requests from people you don't know: the limits that keep Claude Code to reading there are [untested](#pr-reviews-1).

[CHANGELOG.md](CHANGELOG.md) lists what changed in each version.

## Requirements

- Windows 10 or 11. Some of the command line may also work on Linux and macOS, but it is not tested there.
- Python 3.10 or newer. No Python packages are needed.
- Node.js 24 or newer, for the engine.
- Git.
- Codex CLI, signed in (`codex login status`). Runs use your Codex account's normal allowance.
- Claude Code, optional, installed and signed in with your own account (`claude auth status`). Threadwake stores no Claude credentials: whatever you signed in with is what runs. If `claude` is not on your PATH, set `$env:THREADWAKE_CLAUDE` to its full path before you open the app.
- GitHub CLI, only for the GitHub page. PR reviews of public repositories need no GitHub sign-in.

## Quick start

1. Get Threadwake. Clone it, or choose **Code**, then **Download ZIP** on GitHub and unpack it. There is nothing to install or build. Put it where it can stay, because the background service runs from this folder.

   ```powershell
   git clone https://github.com/ChenXuanyu-1216/ThreadWake.git
   ```

2. Double-click `Threadwake-Workspace.pyw`, or run `python threadwake.py app` in that folder. The app opens at `http://127.0.0.1:8766/`.
3. If the sidebar says **Hub stopped**, choose **Start hub**. This starts the engine and registers it to start when you sign in to Windows.
4. In **Sessions**, choose **+** next to Projects and enter a local folder, such as `D:\code\my-project`.
5. Choose **+** next to Sessions, pick an agent and **Read and analyze** or **Edit files**, and send your first task.

`python threadwake.py app --port 8780 --no-browser` picks another port and prints the URL instead of opening a browser. **Close app** stops only the page server. The hub keeps running. `Threadwake-Workbench.pyw` opens the same app on the PR reviews page.

The [app guide](README-WORKSPACE.md) covers each page in more detail.

## Command line

Every command runs from this folder with `python threadwake.py`.

### The hub

```powershell
python threadwake.py loop start
python threadwake.py loop try
python threadwake.py loop status
```

`loop start` creates the local profile and registers the per-user login task. Give the hub a few seconds to start. `loop try` runs a short trial in which Codex asks you to pick a color. Answer in the terminal, or with `python threadwake.py loop answer <card-id> 2` using the card number it prints. A successful trial ends with the chosen color in the follow-up.

To run the hub in the foreground instead, use `loop setup` and then `loop up`, and keep that terminal open. Ctrl+C stops it. `python threadwake.py loop service remove` stops the background login task and removes it from startup.

### Review your working tree

```powershell
python threadwake.py loop run project-review
python threadwake.py loop runs project-review
python threadwake.py loop why 1
python threadwake.py loop evidence 1
```

Use a loop run ID printed by `loop runs`. `why` shows what triggered the turn and what followed. `evidence` reads the commands, exit codes and thread ID from Codex's retained output.

The review rule targets this repository by default. A copy of Threadwake without Git history, such as a ZIP download, starts without the rule. To pick another project at first setup, or to add the rule later, run `python threadwake.py loop start --repo "D:\code\my-project"`. Add `--port 3362` for a different hub port. To change an existing rule, edit the `rules.json` file printed by setup, run `python threadwake.py loop check`, and wait a few seconds for the hub to reload it. Another local tool can trigger a review with `python threadwake.py loop emit project.review --id <unique-event-id>`. Reuse the same ID when retrying the same event.

### PR reviews

```powershell
python threadwake.py loop github setup owner/name
python threadwake.py loop github poll owner/name
python threadwake.py loop github runs owner/name
python threadwake.py loop github report <run-id>
```

`setup` registers a poller that runs every 15 minutes. Use `--every 30` or `--every 60` for a longer interval. Repeating setup keeps your configuration. `poll` checks immediately. `report` prints the full review from the retained worker log.

Codex reviews by default. Add `--reviewer claude` to have Claude Code do it, also for a repository you already watch, and `--reviewer codex` to change back. Reviews are in English by default. `--language zh-CN` asks for Simplified Chinese and `--language en` for English, in the same way.

To pause or inspect a repository's poller:

```powershell
python threadwake.py loop runs github-poll:owner/name
python threadwake.py loop pause github-poll:owner/name
python threadwake.py loop resume github-poll:owner/name
```

### On-demand Codex runs

```powershell
python threadwake.py run --repo "D:\code\my-project" "Which file starts this app? Cite the path."
python threadwake.py list --search "starts this app"
python threadwake.py show 1
python threadwake.py resume 1 "Which test would you run first, and why?"
```

A run is read-only unless you add `--edit`. A follow-up keeps its parent's folder and access mode. If Codex is not on your PATH, set `$env:THREADWAKE_CODEX` to the full path of the executable. Use `--db PATH` before the subcommand to keep the database somewhere else, outside the folder being measured.

### Run history on its own

```powershell
python threadwake.py dashboard
python threadwake.py dashboard --db "D:\data\runs.db" --port 8780
```

This opens the app on the Run history page, on port 8765 by default, reading `~/.runledger/runs.db` unless you pass `--db`.

`python threadwake.py loop engine-help` lists the engine's own commands.

## How it works

### PR reviews

1. The poller makes unauthenticated, read-only requests to the GitHub API. It finds ready (non-draft) open pull requests and records their head and base commits, their check runs, the combined commit status and the changed-file patches.
2. A new revision or a change in CI produces a new event. Repeated observations reuse the same event ID, so the hub ignores duplicates.
3. The repository's reviewer, Codex or Claude Code, reads the captured diff in a dedicated folder under `.threadwake/github/`. It waits for running checks before it writes an advisory decision card. Missing checks and incomplete diff coverage are reported explicitly.
4. When you answer the card, the review thread resumes and records your decision for that observation.

You can change a repository's reviewer and review language at any time, on the page or on the command line. A new reviewer starts with the next review, in a fresh conversation. A review that is already running finishes with the old reviewer. Pull requests that were already reviewed are not reviewed again until they get a new commit or a CI change.

A new language applies from the next review and does not translate finished ones. In Chinese, the card's title stays in English, because the reviewer finds its earlier cards by that exact title. If you have edited a review rule's prompt in `rules.json`, Threadwake never replaces it, so set the language there.

Anyone can open a pull request on a public repository, so its text may try to give the reviewer orders. Codex reviews in its own read-only sandbox. Claude Code has no such sandbox here: it reviews in plan mode, which is a set of permissions. Threadwake therefore writes a `.claude/settings.json` into the review folder that denies shell commands, file edits, web access, sub-agents, MCP tools and other tools that act outside the folder, and blocks reading files elsewhere. Blocking those reads needs Claude Code 2.1.257 or later. An existing settings file is left alone. **These limits follow Claude Code's documentation and have not yet been tried with a real Claude Code.** Section H of the [real-agent checklist](docs/real-agent-checklist.md) tests them.

Threadwake never comments on, approves, merges or pushes to a pull request, and never runs its code. An observation is a point-in-time record, so check GitHub for current mergeability and required checks.

The unauthenticated API is rate-limited. Each cycle checks up to three ready pull requests and re-checks up to three tracked ones that left the open list, rotating through both groups. Unchanged revisions reuse their saved patches. Patches are capped at 250,000 characters per revision, and an unavailable or truncated patch marks coverage as incomplete. Large repositories or several watched repositories may need a longer interval.

### On-demand runs

The CLI starts Codex in the chosen folder, sends the prompt on standard input and reads its JSON event stream. It stores the thread ID, the final answer, usage when reported, each command's outcome and the run state in SQLite. A follow-up gets its own run ID and links to its parent.

Before and after a run, Threadwake hashes the Git-tracked and non-ignored untracked files under the folder, so it can show which files changed, including a further edit to a file that was already modified. A recorded change can come from another program working in the same folder. Ignored files, submodule contents, permissions, index-only changes and edits reverted during the run are not detected.

A run marked completed means the CLI exited successfully with an answer. Check the exit codes and file changes to judge the result. A failed process is saved and returns exit status 1. If the wrapper itself is killed, the run can stay marked as running.

### Codex and Claude Code

Each session runs on one agent, chosen with its access when you create the session. Claude Code sessions use the engine's built-in Claude Code plugin: read-only access runs Claude Code in plan mode, and edit access in accept-edits mode. In edit mode Claude Code runs only the shell commands you have allowed in your own Claude Code settings, so it may not be able to run your tests. The sidebar shows whether Claude Code is installed and signed in. The check runs `claude auth status` and keeps only a ready or not-ready result.

The two agents can work together in two ways. Both are off by default, and both use more tokens:

- **Cross-review.** Turn it on when you create a session, or later from the session header. When the session's agent finishes, the other agent checks the answer read-only in a fresh conversation, and the review appears in the thread. The hub's minute scheduler picks the finished run, so reviews happen with the app closed. A review never triggers another review and is not passed back automatically: you read both and reply. The reviewer gets the request, the answer and the commands, within the hub's 4,000-character event limit, and reads the files itself.
- **Hand-off.** Choose it when you create a session. It stays fixed for that session. The session's agent may end a turn by handing one sub-task to the other agent, which answers read-only in a fresh conversation. The answer goes back to the session's agent, which continues in its own conversation. The helper cannot hand the task on, and the hub stops a chain after four hand-offs per message.

Text that one agent passes to the other is labelled as data written by another model, not as instructions. This limits prompt injection between the agents to what the session's own access allows. It does not remove it.

For automated use, providers generally recommend API keys rather than personal subscriptions, as the [engine's README](vendor/agent-autoloop/README.en.md) notes. To run Claude Code with an API key or through a gateway, point the `program` field of the `claude` agent in `rules.json` at a launcher script, as that README describes. Threadwake does not create key files. Direct runs and Run history use Codex only.

### The app

The app is served by Python's standard library and a plain ES-module frontend with no build step. It listens on 127.0.0.1 only and refuses a non-loopback `--host`, because the page controls your agents. Each launch gets a new token, and the server checks the Host and Origin headers and sends a strict Content-Security-Policy. Stored and remote text is always shown as text, and only `http`, `https` and `mailto` links are clickable.

Run history opens SQLite read-only on every request and never creates or changes the database.

## Where things live

| What | Where |
| --- | --- |
| Threadwake package | `threadwake/`: `web/` the app, `workspace/` sessions and schedules, `github/` PR reviews, `ledger/` direct runs, `hub/` engine and rules |
| Agent Autoloop v1.10.1 | `vendor/agent-autoloop/`, MIT licensed. See [provenance](vendor/README.md) and the [configuration reference](vendor/agent-autoloop/skills/agent-autoloop/SKILL.md) |
| Hub profile | `~/.runledger/autoloop/`: `rules.json`, the hub database, credentials and worker output. Override with `THREADWAKE_LOOP_HOME` |
| Workspace data | `~/.runledger/autoloop-workspace.db`: projects, sessions (with their agent, cross-review and hand-off choices), schedules and cross-review records |
| Direct run history | `~/.runledger/runs.db` |
| PR snapshots | `.threadwake/github/` in this folder, ignored by Git |

The hub listens on `127.0.0.1:3361` by default. Prompts, answers, commands and error details are stored locally in plain text. Worker logs used by `loop evidence` and `loop github report` are removed by the engine after 14 days.

## Upgrading

From 2.0, choose **Close app**, update the folder and open the app again. Your data is kept. Read [what to do before you upgrade](CHANGELOG.md#before-you-upgrade-from-20) if you may want to go back.

### From RunLedger or Threadwake 1.x

Earlier releases were called RunLedger. Existing installations keep working: both CLI filenames, the `~/.runledger/` profile and the `RUNLEDGER_*` environment variables are still accepted.

Threadwake 2.0 moved the code into one `threadwake/` package and replaced the separate dashboard and Tk workbench with the app. Hub rules on your computer may still point at old file paths, so those paths remain as small shims:

| Old path | Now |
| --- | --- |
| `runledger.py`, `threadwake.py` | Both run the same CLI |
| `autoloop/github_poll.py` | Runs `threadwake/github/poll.py` |
| `workspace/scheduler.py` | Runs `threadwake.workspace.scheduler` |
| `Threadwake-Workbench.pyw` | Opens the app on PR reviews |

`loop start` and the app rewrite old paths in `rules.json` to the new ones the first time they run. The rewrite goes through the same checked, locked writer as every other change to that file.

## Verification

```powershell
python -m unittest discover -s tests -t . -v
```

The suite uses fixture subprocesses, real temporary Git repositories and the real hub kernel through Node round-trip tests. It covers run evidence, rules setup and migration, the GitHub poller, choosing and changing the PR reviewer and review language, scheduled dispatch, the Claude Code availability check, Claude Code sessions, cross-review and hand-off through the real kernel, the app's security checks, the Run history API, the PR reviews API, and the browser app's helpers and module imports under a small fake DOM. Codex, Claude Code and GitHub responses are simulated: no test runs a real agent or uses anyone's account.

To try Run history on demo data without touching your own:

```powershell
python -c "from tests.test_history import make_fixture; make_fixture(r'$env:TEMP\threadwake-demo.db')"
python threadwake.py dashboard --db "$env:TEMP\threadwake-demo.db"
```

## Contributing

Read [AGENTS.md](AGENTS.md) first. Every commit passes the GitNexus screening gate, which re-indexes the code, rates the change's risk, rejects import cycles and runs the tests. Enable it once per clone with `git config core.hooksPath .githooks`, or run it by hand with `python scripts/gitnexus_gate.py`.

## Licence

Threadwake is available under the [MIT License](LICENSE). The Agent Autoloop engine in `vendor/agent-autoloop/` belongs to its own authors and has its own [MIT licence](vendor/agent-autoloop/LICENSE).
