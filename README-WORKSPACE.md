# The Threadwake app

The sidebar checks Codex and Claude Code independently, even when the hub is stopped. If a CLI is missing, open its installation guide and restart Threadwake after installation. To sign in, run `codex login` or `claude auth login` in a terminal. With the page open, allow about a minute for the status to refresh. Ready means the local CLI reports a login. It does not verify quota or remote access.

Choose **Language** in the sidebar to switch between **English**, **简体中文** and **Follow system language**. The default follows your browser’s preferred language, using Simplified Chinese for Chinese locales and English otherwise. The browser remembers the choice for this local address and port. Changing languages keeps your draft and leaves prompts, agent replies and project data in their original language.

One browser app for your Threadwake installation: **Sessions**, **Tasks**, **PR reviews**, **Run history** and **GitHub**. The Agent Autoloop hub remains responsible for running Codex and Claude Code, scheduling background work and resuming sessions after decisions.

## Open the app

Double-click `Threadwake-Workspace.pyw` (or run `python threadwake.py app`) to open the local browser page at `http://127.0.0.1:8766/`. Python 3.10+, Node 24+ and Codex CLI are the same prerequisites as the existing Threadwake commands. Sign in to Codex if needed. Claude Code is optional: install it and sign in with your own account to use it. The sidebar shows whether it is ready.

1. Click **Start hub** if the status is offline. This starts Threadwake's existing Windows sign-in service. If the repository was renamed from RunLedger to ThreadWake, it also repairs the known previous project-review and GitHub rule paths when their replacements exist.
2. In **Sessions**, choose **+** next to Projects and paste an absolute local project folder, such as `D:\我的项目\DailyBoss` or `D:\我的项目\my-project`. Git is optional.
3. Choose **+** next to Sessions. Pick the agent, **Codex** or **Claude Code**. Pick **Read and analyze** for read-only access, or **Edit files** to let the agent edit the project folder. The agent and access are fixed for the session.
4. Send a task or question. The agent receives it in its workspace through the persistent hub. Continue with follow-up messages in the same session. The composer accepts up to 4,000 characters.
5. The session appears as one thread: your messages, the agent's runs with their commands, and decisions. Answer a decision in the thread or under **Waiting for you**. Stop a running or queued run from its entry in the thread.
6. Each session in the list shows its state: **Needs you** when a decision is waiting, **Running** or **Failed**. The counts beside **Sessions**, **PR reviews** and **Tasks** are what needs you: open decisions, open review decisions, and scheduled tasks whose delivery failed.

## Codex and Claude Code together

The New session dialog has two more choices. Each is available when the other agent is ready, and each uses more tokens.

- **Cross-review**: when the session's agent finishes, the other agent checks the answer read-only and its review appears in the thread as a dashed entry. Turn it on or off later with the **Cross-review** button in the session header. The scheduler sends the answer for review within about a minute, even with the app closed.
- **Hand-off**: the session's agent may hand a sub-task to the other agent, which answers read-only. The answer appears in the thread as a sub-task entry, and the session's agent then continues. This choice is fixed for the session, and its header shows **Hand-off**.

[README.md](README.md#codex-and-claude-code) explains the limits of both. To try them with your own signed-in agents, follow the [real-agent checklist](docs/real-agent-checklist.md).

## GitHub repositories

Open **GitHub** to see repositories available to your active GitHub CLI account. Install GitHub CLI if prompted, then choose **Connect GitHub** to sign in and **Refresh** after sign-in completes. Under a repository, choose **Link local folder** and enter the path of a checkout whose `origin` matches that repository. Credentials stay with GitHub CLI.

## Scheduled tasks

Open **Tasks** and select **Schedule task**. Choose a project, the agent and its access mode, the task and when it should start. You can schedule it once or select a fixed repeat interval. Each schedule uses its own session. From its task card you can open that session, run the task immediately, pause or resume the schedule, or cancel future occurrences. The Tasks page also lists existing hub schedules and their controls.

The workspace interprets the start time in your browser's time zone. The hub checks for due tasks every minute. After downtime, a repeating schedule queues one missed occurrence and advances to its next regular time. A one-time task shows **Sent** once its message is queued locally. If the hub skips it, the task shows **Delivery failed** and its session explains how to run it again. Pausing or cancelling a schedule leaves already queued messages in place.

The hub keeps running independently of the browser and workspace interface. **Close app** stops the browser interface server while leaving the hub running. Reopen it by double-clicking the launcher.

Workspace metadata lives in `~/.runledger/autoloop-workspace.db` by default. Existing hub runs and decision records remain in the hub database. Completed answers and command evidence are cached when a session is viewed. Uncached worker output is subject to the engine's existing log retention policy.

## PR reviews and run history

**PR reviews** replaces the 1.x Tk workbench, and **Run history** replaces the 1.x dashboard. Both are described in [README.md](README.md).

## Development tests

From the Threadwake directory, run:

```powershell
python -m unittest discover -s tests -t . -v
python scripts/gitnexus_gate.py --scope compare --base-ref main
```

The tests use temporary databases and the real hub kernel to verify routing, session resumption and scheduled dispatch. They simulate Codex, Claude Code and GitHub responses.
