# Threadwake

Threadwake runs a local Codex automation hub on your computer. A rule assigns incoming work to a worker. Codex can finish, ask you a question or request a later check. The hub saves the decision and schedules a follow-up in the same Codex thread. For individual investigations, Threadwake also records Git file changes, command exit codes and answers in its original searchable ledger.

Previously named RunLedger. Existing installations can use either CLI filename and keep their history in `~/.runledger/`. The original `RUNLEDGER_CODEX` and `RUNLEDGER_LOOP_HOME` environment variables also work.

Threadwake 2.0 has one browser app for everything: Codex sessions in your local projects, scheduled tasks, automatic PR reviews, run history and GitHub checkouts. See [the app guide](README-WORKSPACE.md). Earlier releases had a separate dashboard and a Tk workbench. Both now open pages of this app, and your existing profile, databases and rules keep working.

## Start the loop on Windows

Double-click `Threadwake-Workspace.pyw` in File Explorer to open the app at `http://127.0.0.1:8766/`. If the sidebar says **Hub stopped**, choose **Start hub**. This starts the hub and registers it for future Windows sign-ins. To review pull requests, open **PR reviews**, enter a public repository as `owner/name` and choose **Enable PR reviews**. **Check now** runs the first check. Open decisions appear on that page and under **Waiting for you** in Sessions. `Threadwake-Workbench.pyw` opens the same app on the PR reviews page. You can close the browser tab. Scheduled checks and tasks keep running while the computer is awake and your Windows account is signed in.

From a terminal, `python threadwake.py app` opens the app. Add `--port N` or `--no-browser` if needed.

Open PowerShell in this repository. You need Python 3.10+, Node.js 24+, Git and a signed-in Codex CLI. The engine ships in the repository. Run the following in your normal Windows login session.

```powershell
python threadwake.py loop start
python threadwake.py loop try
```

`start` creates a local profile and registers a per-user login task. Give the hub a few seconds to start. The trial uses your Codex account and asks you to pick a color. Enter a choice in the terminal, or use the card number it prints with `python threadwake.py loop answer <card-id> 2`. A successful trial ends with the chosen color in the follow-up. Check current activity with `python threadwake.py loop status`.

### Review your current working tree

```powershell
python threadwake.py loop run project-review
python threadwake.py loop runs project-review
```

Use a **loop run ID** printed by `loop runs` in the following commands. The timeline shows what triggered the turn and what decision or result followed. The evidence view reads the commands, exit codes and thread ID from retained local Codex output across attempts.

```powershell
python threadwake.py loop why 1
python threadwake.py loop evidence 1
```

By default the review rule targets this repository. To select another project at **first setup**, use e.g. `python threadwake.py loop start --repo "D:\code\DailyBoss"`. Set a different initial port using `--port 3362`. To change an existing rule, edit the file printed by setup, run `python threadwake.py loop check`, and allow a few seconds for the hub to reload it.

### Automatic GitHub PR review

Register a public GitHub repository by its owner and name, then poll it immediately:

```powershell
python threadwake.py loop github setup ChenXuanyu-1216/dailyboss
python threadwake.py loop status
python threadwake.py loop github poll ChenXuanyu-1216/dailyboss
python threadwake.py loop github runs ChenXuanyu-1216/dailyboss
```

The hub must be running. If necessary, run `python threadwake.py loop start` first. The rules reload in a few seconds after setup. The poller runs every 15 minutes and makes read-only GitHub API requests without authentication. No webhook, GitHub CLI or token is needed for public repositories. Use `--every 30` or `--every 60` at setup for a longer interval. Repeating setup preserves your configuration and upgrades the original generated beta review prompt when present.

1. The poller discovers ready (non-draft) open PRs and tracks their head and base SHAs. It collects observed check runs, combined commit status and the PR's changed-file patches.
2. New revisions and changes in observed CI produce distinct events. Repeated observations reuse the same event ID, so the hub deduplicates retries.
3. Codex reviews the captured diff in a dedicated read-only evidence directory. The workflow waits for active checks before creating an advisory desktop decision card. Missing checks and incomplete diff coverage are reported explicitly.
4. Pick a decision with the desktop card or `python threadwake.py loop answer <card-id> <choice>`. The review thread resumes and records your decision for that observation. GitHub comments, approvals, merges, pushes and PR code execution are outside this workflow.

For each review, use its run ID with `loop why` and `loop evidence`. Public PR snapshots are stored in the ignored `.threadwake/github/` directory. An observation is a point-in-time record of the PR and its head commit's visible CI. Check GitHub directly for current mergeability and required checks.

Read the full completed Codex report from a retained worker log with `python threadwake.py loop github report <run-id>`. Reports are subject to the same worker-log retention period as command evidence.

The unauthenticated API is rate-limited. In each cycle the poller checks up to three ready PRs and verifies up to three tracked PRs missing from the open list. It rotates both groups, reuses captured diff patches for unchanged revisions, and reports partial API failures in the poll history. A confirmed closure or return to draft produces a follow-up observation. Larger repositories or multiple schedules may need longer intervals. Patches are limited to 250,000 characters per revision. Unavailable or truncated patches mark coverage incomplete.

To inspect polling history or pause the workflow:

```powershell
python threadwake.py loop runs github-poll:chenxuanyu-1216/dailyboss
python threadwake.py loop pause github-poll:chenxuanyu-1216/dailyboss
python threadwake.py loop resume github-poll:chenxuanyu-1216/dailyboss
```

Register a second public repository by running `loop github setup owner/repo` with its own name. The poll and review rules are scoped to that repository.

### Foreground mode

```powershell
python threadwake.py loop setup
python threadwake.py loop up
```

Keep that terminal open and use a second terminal for `loop try` or `loop run project-review`. Ctrl+C stops the foreground hub. To stop the background login task and remove it from startup, run `python threadwake.py loop service remove`.

### Where things live

| Component | Location | Purpose |
| --- | --- | --- |
| Threadwake package | `threadwake/` | `hub/` engine and rules, `ledger/` direct runs, `github/` PR workflow, `workspace/` sessions and schedules, `web/` the app |
| Agent Autoloop v1.10.1 | `vendor/agent-autoloop/` | Event routing and scheduling in `kernel/`, Windows hosting in `host/`, agent execution in `worker/`, adapters in `plugins/` |
| Private loop profile | `~/.runledger/autoloop/` | Rules, hub database, credentials and worker output. Override with `THREADWAKE_LOOP_HOME` in every terminal |
| Direct Codex runs | `threadwake/ledger/` and `~/.runledger/runs.db` | On-demand runs, parent threads, command results and before/after Git evidence |
| App | `threadwake/web/` | One loopback-only browser app (port 8766). Loop history is also available through `loop runs` and `loop why` |
| Compatibility shims | `threadwake.py`, `runledger.py`, `autoloop/github_poll.py`, `workspace/scheduler.py` | Paths referenced by existing hub rules. `loop start` and the app upgrade such rules automatically |

The default hub listens on `127.0.0.1:3361`. The initial rules accept the local trial and project review. To trigger a review from another local tool, call `python threadwake.py loop emit project.review --id <unique-event-id>`. Reuse the same ID when retrying the same event. Schedules and additional event sources can be added in the profile's `rules.json`. Run `python threadwake.py loop engine-help` for the engine commands. The loop and direct ledger have independent run IDs. Worker logs used by `loop evidence` are subject to upstream cleanup after 14 days.

The engine is distributed under its original MIT license. See [upstream provenance](vendor/README.md) and the [configuration reference](vendor/agent-autoloop/skills/agent-autoloop/SKILL.md).

## On-demand Codex runs and dashboard

You need Python 3.10+, Git, and a signed-in Codex CLI with JSON output and session resume. No Python packages are required. Open PowerShell in the project folder. Supply your own local Git project path.

```powershell
codex login status
python threadwake.py run --repo "D:\我的项目\DailyBoss" "Which file starts this app? Cite the path."
python threadwake.py list --search "starts this app"
python threadwake.py show 1
python threadwake.py resume 1 "Which test would you run first, and why?"
```

Use the actual run ID printed by the first command. If Codex is installed outside PATH, set `$env:THREADWAKE_CODEX` to the full path to the executable. Calls use the CLI's existing authentication and consume your account's usual Codex allowance. A normal run requests read-only access. Add `--edit` to the run command to request workspace edits. A follow-up inherits its parent's folder and access mode.

## Run history

The app's **Run history** page lists saved runs on the left, with search and a status filter. On the right it shows the selected run's answer, commands, exit codes, file changes and usage. To open it directly on a specific database:

```powershell
python threadwake.py dashboard
python threadwake.py dashboard --db "D:\path	ouns.db" --port 8780
```

`dashboard` reads `~/.runledger/runs.db` by default and serves the app on port 8765 with the History page open. `--db` works before or after `dashboard`, and `--no-browser` prints the URL only. The server listens on 127.0.0.1 only. A non-loopback `--host` is refused, because the page controls your agents.

History is read-only. SQLite is opened in read-only mode on every request, and the database is never created, migrated or changed. If the file does not exist yet, the page shows setup steps. Stored `created` values are UTC and the page shows them in your local time with the UTC value beside it. All stored text is rendered as text, and only `http`, `https` and `mailto` links are clickable.

## How it works

The CLI starts a Codex process in the chosen directory, sends the prompt on standard input, then reads newline-delimited JSON from stdout. It stores the thread ID, completed agent message, usage when supplied, command outcomes, and run state in SQLite. A follow-up gets its own run ID and links back to its parent. Both records remain available. The database defaults to `~/.runledger/runs.db`. Set a different location with `--db PATH` before the subcommand; keep it outside the measured repository.

The snapshots hash bytes of Git-tracked and nonignored untracked files under the requested folder. They can detect another edit to a file that was already dirty. A recorded change can come from another program working in the same folder. Ignored untracked files, nested submodule contents, permissions, index-only changes and temporary edits reverted during the run are outside this comparison. Large datasets can make scanning slow. An exit code is evidence about that particular command, and a command list covers only the events Codex emitted.

A completed run indicates that the CLI exited successfully with a completed answer. Check command exit codes and file changes to judge the result. A normal process failure is saved and returns exit status 1. If the wrapper itself is forcibly killed, the run can remain marked running. An on-demand run returns a JSON report when the process exits. Prompts, answers, command strings, and error details are saved locally in plain text.

## Verification

```powershell
python -m unittest discover -s tests -t . -v
```

The suite uses fixture subprocesses, real temporary Git repositories and the real hub kernel through Node round-trip tests. It covers run retrieval and evidence, rules setup and migration, the GitHub poller, scheduled dispatch, the app's security checks, the read-only History API and the PR reviews API.

To try Run history on demo data without touching your history:

```powershell
python -c "from tests.test_history import make_fixture; make_fixture(r'$env:TEMP	hreadwake-demo.db')"
python threadwake.py dashboard --db "$env:TEMP	hreadwake-demo.db"
```

## Contributing

Read [AGENTS.md](AGENTS.md) first. Every commit passes the GitNexus screening gate (`python scripts/gitnexus_gate.py`, run by `.githooks/pre-commit` after `git config core.hooksPath .githooks`).
