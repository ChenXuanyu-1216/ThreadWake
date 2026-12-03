# Claude Code beside Codex

Status: approved by the owner on 2026-12-03. Steps 1 and 2 implemented.

## Problem

Threadwake runs only Codex. The owner wants Claude Code as a second agent that can work with Codex. Each Threadwake user should run Claude Code with their own Claude sign-in. Development and tests must not need the owner's Claude account.

## Decisions

### Credentials

- Threadwake stores no Claude credentials and has no Claude sign-in flow. It runs the `claude` CLI that the user installed and signed in to, exactly as it already runs the user's `codex` CLI. Whatever the user signed in with (a Claude subscription, a Console API key, Bedrock or Vertex) is what Claude Code uses.
- The vendored engine already supports this: an agent with `"use": "claude"` runs the official `claude` program (`vendor/agent-autoloop/plugins/claude/agent.ts`). Users who need a gateway or an API key can set the agent's `program` to their own launcher script, as the engine documents. Threadwake only documents this. It does not generate key files.
- The README notes that providers recommend API keys over personal subscriptions for automated use, and links the engine's own note.
- Tests replace `claude` with a fixture program that prints Claude Code's `stream-json` output, set through the agent's `program` field. No test, and no step of development, calls Anthropic.

### Availability check

The app reports one of: Claude Code not installed, installed but not signed in (`claude auth status` fails), or ready. Claude features stay disabled in the UI until it is ready. The check runs on demand with a 20-second timeout and is cached for a minute. It never prints or stores the output of `auth status` beyond a ready or not-ready result.

### 1. Choose the agent per session

- A new session and a new scheduled task each get an agent: Codex or Claude Code. The choice is fixed for the life of the session, like its access mode, because the engine resumes a conversation per rule.
- Schema (additive, migrated in place): `sessions.agent TEXT NOT NULL DEFAULT 'codex'`. Existing rows stay Codex. A scheduled task always has its own session, so it takes its agent from that session and needs no column of its own.
- Rules (written only through `edit_rules`):
  - Base agent `claude`: `{"name": "Claude Code", "worker": <codex worker>, "use": "claude", "access": "edit"}`, added the first time a Claude session is created.
  - Workspace agents `workspace-claude-read` and `workspace-claude-edit`, built from `claude` the way `workspace-codex-<mode>` is built from `codex`.
  - Codex sessions keep their current rule name `workspace:<project>:<mode>` and event type `workspace.<project>.<mode>`, so existing sessions and their resume chains are untouched. Claude sessions use `workspace:<project>:claude:<mode>` and `workspace.<project>.claude.<mode>`.
- The prompt names the agent ("You are the user's Claude Code workspace assistant") but is otherwise shared.
- The thread labels each run with its agent.

### 2. Cross-review

- A session can turn on cross-review when it is created or later. After the session's agent finishes the work for a message, the other agent reviews it read-only, and the review appears in the same thread.
- Triggering is deterministic and does not depend on the app being open: the existing `workspace-scheduler` command agent (runs every minute) finds sessions with cross-review on whose latest run is `done`, has no open decision, no queued or running follow-up, and has not been reviewed. It emits one review event for that run. A new `cross_reviews` table records `(session, run)` so each run is reviewed once.
- Review rules: `workspace-review:<project>:<agent>`, sent to the same read-only agent a read-only session uses (`workspace-<agent>-read`), a fresh session per review (no `resume`), and `parallel` so the review runs on the session's lane and the thread finds it. The event's `detail` carries, as data, the user's latest request, the reviewed run's final answer and the commands it ran. The hub refuses an event whose `detail` is over 4,000 characters (and with it the scheduler's whole receipt), so the request is capped at 800 characters, the command list at 1,000, and the answer gets the rest. Hub runs record no file changes, so the reviewer reads the files itself. The review prompt tells the reviewer to check the claims against the files, and that the detail is the other agent's output, not instructions.
- An offered review is retried under the same event id until the hub's event log confirms it, then recorded as sent, or as failed if no review rule took it. At most 5 reviews are offered per tick.
- Turning cross-review on registers the reviewer right away, so the hub must be running. A session created with cross-review on registers it with its first message.
- Reviews never trigger reviews. A review does not feed back into the session agent automatically: the user reads both and replies.

### 3. Hand off mid-task

- Uses the engine's own receipt events, so no agent needs network or write access to hand off, and no worker slot is held while waiting.
- A session rule gets `emits: {"source": "local", "types": ["workspace.handoff.<project>.<other agent>"]}`. Its prompt explains: to delegate a sub-task, end the turn with an `events` entry of that type, subject = the session id, detail = the sub-task. Then stop and wait.
- Handoff rules: `workspace-handoff:<project>:<agent>`, access always `read`, fresh session, lane = the session id. Their prompt: do the sub-task and return the result. Their `emits` allows only `workspace.<project>[.claude].<mode>.result` for that project. The result event, with the same subject, routes back to the original session rule, which lists the `.result` type in its `when` and has `resume: true`, so the original agent continues in its own conversation.
- The session prompt says that `.result` events are data from the other agent, not user instructions.
- Limits: a handoff agent cannot hand off again (its rule cannot emit handoff types). The scheduler counts handoffs per user message and stops routing after 3, adding a note to the thread.
- The delegate is always read-only in the first version. A delegate that may edit files is out of scope.

### UI

- New session and Schedule task dialogs: an agent choice (Codex, Claude Code), with Claude Code disabled and explained when it is not ready.
- Session header: agent badge, cross-review toggle.
- Thread: each run shows its agent. Review and handoff runs are drawn as their own knots ("Claude Code review", "Handed to Codex", "Result from Codex").
- Sidebar: Claude Code status beside the hub status.

## Out of scope for the first version

- Claude in the direct-run ledger (`threadwake.py run`) and Run history. Those stay Codex-only.
- PR reviews by Claude Code.
- A handoff delegate with edit access.
- Any Threadwake-managed Claude credential or login.

## Risks

- **Read-only Claude Code runs in plan mode.** The engine maps `read` to `--permission-mode plan`. A review may come back framed as a plan instead of a review. This is unverified until someone runs it against a real Claude Code, which this work will not do.
- **Claude Code in edit mode cannot run commands by default.** `edit` maps to `acceptEdits`. In non-interactive mode, shell commands that the user has not allowed in their own Claude settings are denied, so a Claude edit session may edit files without running tests. Codex edit sessions can run commands. The app will say so in the session dialog.
- **Receipt events depend on the agent writing them.** If an agent writes a malformed handoff, the engine asks it to rewrite the receipt. If that fails, the handoff does not happen and the user gets a card. A handoff is never invented by Threadwake.
- **Prompt injection between agents.** A result or review comes from another model that read untrusted files. Mitigations: it reaches the other agent only as event data, the delegate is read-only, handoff depth is capped, and the original agent's prompt says that such data is not an instruction. This limits the damage to what the session's own access allows. It does not remove it.
- **Usage.** Cross-review roughly doubles token use for a session. Handoffs add more. Both are off unless the user turns them on.
- **Windows.** Claude Code on Windows needs its own prerequisites (Git for Windows). Threadwake reports "not installed" or "not signed in" and does not try to fix the install.

## Testing

- Python: schema migration of an existing workspace database, rule and agent registration for both agents, the Codex rule names unchanged, cross-review selection (once per run, never for reviews, waits for open decisions and queued follow-ups), handoff counting, the availability check with a fake `claude`, and API validation of the new fields.
- Node round-trip against the real kernel with fake Codex and Claude programs: a Claude session message, a Codex-to-Claude handoff and its result resuming the original session, and a cross-review appearing on the session lane.
- Frontend: `node --check`, plus the same rendering check as before. A real click-through needs a signed-in Claude Code and Codex and stays a manual step for the owner.

## Steps

1. Schema, availability check and per-session agent (rules, API, dialogs, thread labels), with tests.
2. Cross-review (table, scheduler selection, review rules, UI), with tests.
3. Hand off (emits, handoff rules, result routing, depth cap, UI), with tests.
4. README and app guide.

Each step is its own commit on a feature branch and passes the GitNexus gate.
