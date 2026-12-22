# Changes

Versions follow `major.minor.patch`. The version you have is in `threadwake/__init__.py`.

## 2.1.1 (2026-12-22)

The app works exactly as in 2.1.0. This version adds what was missing from its download:

- The MIT License.
- A new README, with pictures of the app, a short introduction in Chinese, how to get Threadwake, and what to know before you rely on it.

## 2.1.0 (2026-12-22)

### Claude Code beside Codex

- Run a session or a scheduled task on Codex or Claude Code, with your own sign-in. The sidebar shows whether each one is ready.
- **Cross-review:** the other agent checks each answer, read-only.
- **Hand-off:** a session's agent can pass one sub-task to the other agent and continue with its answer.
- **PR reviews by Claude Code:** choose the reviewer for each repository and change it whenever you like. Codex stays the default.

### English and Simplified Chinese

- Show the app in English or Simplified Chinese. It follows your system language unless you choose one.
- Choose English or Chinese for each repository's PR reviews. Repositories you already watch stay in English.
- The engine's own Chinese messages appear in the language of the app.

### Easier to follow

- A new look, called Loom. Each session shows whether it needs you, is running, failed or is idle, and the sidebar counts what is waiting for you.
- Cards about runs say what happened, such as "Codex run 12 keeps failing", instead of showing the name of a rule.
- A schedule whose time has passed says "Due now".

### Fixed

- The hub could not start from a copy of Threadwake without Git history, such as GitHub's ZIP download.

### Before you upgrade from 2.0

Projects, sessions, tasks and rules are kept, and there is nothing to convert. The engine has not changed, so the hub can keep running. Choose **Close app**, update the folder, and open the app again.

Going back to 2.0 afterwards only half works: it shows your sessions and tasks, but cannot create new ones. If you may want to go back, first choose **Close app**, stop the hub with `python threadwake.py loop service remove`, and copy the `.runledger` folder in your user folder somewhere safe. Start the hub again from the app. To go back, put that copy in place of the folder.

This version does not have that problem: it keeps working on a database to which a later version has added columns.

### Not tested yet

No automated test runs a real Codex or Claude Code. The [real-agent checklist](docs/real-agent-checklist.md) is the manual test, and nobody has completed it for this version. In particular, the limits that keep Claude Code to reading during a PR review follow its documentation, and have not been tried with the real program.

## 2.0.0 (2026-12-02)

- One browser app replaces the separate dashboard, Tk workbench and workspace: sessions, tasks, PR reviews, run history and GitHub.
- The code moved into one `threadwake/` package. The old file paths still work, and rules that point at them are updated the first time the app or the hub starts.
- Every commit goes through a GitNexus check and the full test suite.

Earlier versions were called RunLedger and have no notes here.
