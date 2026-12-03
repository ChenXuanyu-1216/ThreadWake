# Threadwake 2.0: one package, one app

Status: approved scope (2026-12-02). The decisions came from the owner. They chose one app, the Superpowers workflow followed by hand, and a repo-local GitNexus gate.

## Problem

Threadwake 1.x grew three user interfaces on top of one backend:

| UI | Code | Port |
| --- | --- | --- |
| Run-history dashboard (read-only) | `runledger_dashboard.py`, `dashboard/` | 8765 |
| Tk desktop workbench (PR reviews) | `autoloop/workbench.py` | n/a |
| Browser workspace (sessions, tasks, GitHub) | `workspace/` | 8766 |

The backend modules sat next to tests and launchers at the repository root. Code was duplicated across them:

- Atomic rules-file writes appear twice, as `autoloop.cli.write_rules` and `workspace.runtime.save_rules`.
- Shelling out to `threadwake.py loop` appears twice, as `workbench.run_cli` and `runtime.run_loop`.
- The pythonw-to-python fix appears twice.

## Goals

1. One importable package, `threadwake/`, with explicit layers.
2. One browser app with Sessions, Tasks, Reviews, History and GitHub pages. It replaces the dashboard and the Tk workbench.
3. No regression for existing installs. Profiles, databases, rules.json entries, CLI commands and `.pyw` launchers keep working.
4. Standard library only for Python, and no frontend build step. Both are unchanged from 1.x.
5. Guardrails: AGENTS.md and CLAUDE.md, plus a GitNexus gate that every commit passes.

## Non-goals

- Changing the vendored Agent Autoloop engine (`vendor/agent-autoloop`).
- Exposing the app beyond loopback. Every server binds 127.0.0.1.
- New agent capabilities.

## Package layout

```
threadwake/
  __init__.py        version + ledger API re-exports used by runledger.py callers
  __main__.py        python -m threadwake
  cli.py             top-level CLI (run/resume/show/list/app/dashboard/loop)
  paths.py           ROOT, profile(), default database paths, python_program()
  ledger/            direct Codex runs
    runs.py          connect/get/snapshot/delta/execute
    history.py       read-only queries for the History page
  hub/               Agent Autoloop integration
    engine.py        launches the vendored engine; captured rule checks
    client.py        hub_call (local owner/source HTTP)
    rules.py         setup lock, one atomic edit_rules(), setup, migrations
    evidence.py      read_turns over worker logs
    cli.py           `loop` subcommands
  github/
    poll.py          public PR poller (stdlib only, runnable as a script)
    workflow.py      poll/review rule registration
    account.py       GitHub CLI account + origin detection
  workspace/
    store.py         projects, sessions, messages, schedules (SQLite)
    dispatch.py      workspace rules, scheduler rule, event dispatch
    scheduler.py     minute-tick command agent
  web/
    server.py        loopback HTTP server, security headers, static files
    api.py           route table mapping requests to services
    static/          index.html, styles.css, js/*.js (ES modules, no build)
```

Dependencies only point downward: `web` → `workspace`/`github`/`ledger` → `hub` → `paths`. The gate's `gitnexus check --cycles` enforces that there are no import cycles.

## Compatibility shims

Hub rules written by 1.x store absolute commands, so these paths must keep running:

| Legacy path | Referenced by | Kept as |
| --- | --- | --- |
| `threadwake.py` | README, launchers, `run_loop` | CLI entry script |
| `runledger.py` | RunLedger users | CLI entry script + API re-exports |
| `autoloop/github_poll.py` | `threadwake-poll-*` agent commands | shim → `threadwake/github/poll.py` |
| `python -m workspace.scheduler` | `workspace-scheduler` agent command | shim → `threadwake.workspace.scheduler` |
| `Threadwake-Workspace.pyw`, `Threadwake-Workbench.pyw` | desktop shortcuts | open the unified app |

`threadwake.hub.rules.migrate()` runs on `loop setup`/`loop start` and when the app starts the hub. It rewrites legacy commands to the new paths. It also handles the earlier RunLedger → ThreadWake folder move. The shims then only cover profiles that have not run a migration yet.

## Unified app

- One server on `127.0.0.1:8766`, with a per-launch token, Host/Origin checks and a strict CSP. These are the 1.x workspace protections.
- Pages (hash routed): `#sessions` (default), `#tasks`, `#reviews`, `#history`, `#github`.
- `threadwake.py dashboard [--db PATH] [--port N] [--no-browser]` opens the app on `#history`. The History page stays read-only and opens SQLite with `mode=ro` on every request. `--host` accepts loopback addresses only. A non-loopback bind would hand the session token, and with it full control, to the network.
- The Reviews page replaces the Tk workbench. It enables PR reviews for `owner/repo`, polls now, lists reviews and polls for each repository, and reads full reports.
- The visual design is a fresh, consistent system with light and dark themes. The layout is responsive down to phone width.

## Testing

- The existing Python suites move to `tests/` with imports updated. Every 1.x behavior test keeps passing.
- New tests cover rules migration, the unified API (history, reviews), static asset serving and the legacy shims.
- Node round-trip tests still drive the real hub kernel.
- `node --check` runs on every frontend module.

## Risks

- **Shim drift**: covered by tests that execute both legacy entry points.
- **Rules migration** touches the user's live `rules.json`. It goes through the same lock, engine `check` and compare-and-swap as every other write.
- **Behavior change**: the dashboard's non-loopback `--host` is refused. This is documented in the README.
