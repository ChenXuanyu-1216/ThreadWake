# AGENTS.md — rules for every coding agent in this repository

This file applies to Codex, Claude Code and any other agent. `CLAUDE.md` imports it. If the two disagree, this file wins.

## What Threadwake is

Threadwake is a local Codex automation hub for Windows, which earlier releases called RunLedger. It wraps the vendored Agent Autoloop engine, records direct Codex runs in SQLite, polls public GitHub PRs for read-only review, and serves one loopback-only browser app. The design of record is in `docs/plans/2026-12-02-one-app-design.md`.

## Layout (dependencies only point down)

```
threadwake/web        loopback HTTP server, API routes, static ES-module frontend
threadwake/workspace  projects/sessions/schedules store, dispatch, scheduler agent
threadwake/github     public PR poller, review workflow registration and reviewer choice, gh account
threadwake/ledger     direct Codex runs (read/write) and read-only history queries
threadwake/hub        the two agents, engine launcher, hub HTTP client, rules.json edits + migrations, English for engine messages, readable card titles
threadwake/paths.py   filesystem locations and environment variables
vendor/agent-autoloop third-party engine (MIT). Do not edit.
tests/                Python unittest suites + Node round-trip tests against the real kernel + a Node test of the frontend helpers
```

Compatibility shims: `threadwake.py`, `runledger.py`, `autoloop/github_poll.py`, `workspace/scheduler.py` and the `.pyw` launchers. Hub rules on users' machines reference these paths. Never delete or rename one without a migration plus a test.

## Hard constraints

1. **Python standard library only.** The frontend has no build step: plain ES modules, no CDN, no npm runtime dependencies. Node 24+ is required only for the vendored engine and the tests.
2. **Loopback only.** Servers bind 127.0.0.1. Keep the per-launch token, the Host/Origin checks, `Content-Security-Policy` and `nosniff`. Render all stored or remote text as text, never as HTML.
3. **User data is precious.** `~/.runledger/` (runs.db, autoloop/, the workspace db) and `rules.json` belong to the user. Write `rules.json` only through `threadwake.hub.rules.edit_rules`, which takes the lock, runs the engine check and does an atomic compare-and-swap. Schema changes must be additive and migrate in place.
4. **No GitHub writes.** The PR workflow never comments, approves, merges, pushes or runs PR code.
5. **Do not edit `vendor/`.** Upstream provenance is in `vendor/README.md`. The engine writes its messages in Chinese; `threadwake/hub/messages.py` translates the ones that reach the app. After a vendor update, `tests/test_engine_messages.py` lists any new message that still needs an English template.
6. Python 3.10 compatible. Windows is the primary platform, but keep POSIX working where it already does.

## Workflow (Superpowers discipline, applied by hand)

The Superpowers plugin is **not installed** in this repository's tooling. Agents follow its method manually and must not claim that the plugin ran.

1. **Brainstorm and spec.** For any non-trivial change, write or update a design note in `docs/plans/YYYY-MM-DD-<topic>-design.md`: problem, decision, risks. Get the owner's approval on scope before large changes.
2. **Plan.** Break the work into small steps, each with a verifiable outcome.
3. **Test first.** Add or adjust a failing test that captures the behavior, then make it pass. Refactors keep the existing tests green, and pure moves change imports only.
4. **Verify before claiming.** Run the commands below and read their output. Report failures with the output. "Should work" is not verification.
5. **Review.** Before committing, re-read the diff for correctness, security (see the hard constraints) and dead code.

## Commands

```powershell
python -m unittest discover -s tests -t . -v     # all Python + Node round-trip tests
python scripts/gitnexus_gate.py                  # full GitNexus screening gate (staged changes)
python scripts/gitnexus_gate.py --scope compare --base-ref main   # screen a whole branch
python threadwake.py app                         # run the unified app (http://127.0.0.1:8766)
```

## GitNexus screening gate (mandatory for every commit)

`scripts/gitnexus_gate.py` runs these steps:

1. Re-indexes the repository with the pinned GitNexus 1.6.12 (`.gitnexus/`, which git ignores).
2. Runs `detect-changes` for the requested scope and records the changed symbols and the risk level.
3. Runs `check --cycles`. Any import cycle fails the gate.
4. Runs the full test suite and `node --check` on every frontend module.
5. Writes `.gitnexus/gate-report.json`, which records the screened tree hash and each step's verdict.

The pre-commit hook in `.githooks/pre-commit` runs the gate. Enable it once per clone with `git config core.hooksPath .githooks`. Rules:

- **HIGH or CRITICAL risk fails the gate** unless it is acknowledged with `--accept-risk "<reason>"`. The reason is saved in the report and must also go in the commit message.
- **If a step cannot run** (GitNexus missing, a crash, unrecognised output), the gate fails. Never describe such a commit as screened.
- A `partial`/`truncated` result, or "no indexed symbols overlap", is **not** a clean result. Say so in your report.
- Never bypass the gate with `--no-verify`. If the gate is wrong, fix the gate in its own commit, which also has to pass.
- Report honestly. If something was not checked, or is unclear, say that it was not checked or is unclear.

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **ThreadWake**. The gate refreshes the index (`python scripts/gitnexus_gate.py`). For ad-hoc queries use the pinned CLI the gate installs: `node .gitnexus/tool/node_modules/gitnexus/dist/cli/index.js <command>`. No MCP server is configured for this repository.

## Always Do

- **MUST run impact before editing** a shared symbol: `... impact "symbolName" --direction upstream`. Report callers, processes and risk.
- **MUST analyze graph changes before committing.** The gate runs `detect-changes`. For regression review use `--scope compare --base-ref main`. `partial: true` or `truncated: true` is not a clean check.
- MUST warn on HIGH/CRITICAL `risk` before editing.
- **MUST treat `risk: UNKNOWN` as unresolved, not as low.** An empty caller set can mean dynamic dispatch, plain-object access or a cross-language call (for example JS → Python over HTTP). Confirm with a text search before treating a symbol as unused.
- Use `query "concept"` for flows, `context "symbolName"` for one symbol and `impact` for blast radius.

## Never Do

- NEVER edit a function, class or method before impact analysis.
- NEVER ignore HIGH or CRITICAL risk warnings, and never read `UNKNOWN` as an all-clear.
- NEVER commit before graph change analysis (the gate).

## Skills

| Task | Skill file |
| --- | --- |
| Understand architecture | `.claude/skills/gitnexus-exploring/SKILL.md` |
| Blast radius | `.claude/skills/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs | `.claude/skills/gitnexus-debugging/SKILL.md` |
| Rename / extract / split | `.claude/skills/gitnexus-refactoring/SKILL.md` |
| Tools and schema reference | `.claude/skills/gitnexus-guide/SKILL.md` |
| Index / status / clean CLI | `.claude/skills/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->
