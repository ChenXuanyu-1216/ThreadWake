# PR reviews by Claude Code

Status: approved by the owner and built on 2026-12-21. Not yet tried with a real Claude Code.

## Problem

Sessions and tasks can run on Codex or Claude Code, but PR reviews always run on Codex. Someone who prefers Claude Code, or whose Codex usage has run out, can't use it for reviews. The first Claude Code design (2026-12-02) left this out on purpose.

## Decision

Each watched repository has one reviewer: Codex or Claude Code. Codex stays the default, and repositories already being watched don't change.

### On the page

- **Adding a repository:** the form gets a **Reviewer** choice. Claude Code is disabled, with the reason, when it isn't ready, as in the New session dialog.
- **A watched repository:** its header shows the reviewer and lets you change it. Adding a repository that is already watched never changes its reviewer.
- **Each review** says who wrote it, such as "Claude Code run 91", so older reviews keep the right name after a change.
- **Command line:** `loop github setup owner/name --reviewer claude`. Without `--reviewer`, a watched repository keeps its reviewer.

### Changing the reviewer

- It applies from the next review. A review that is running finishes with the old reviewer, and one that is still queued goes to the new one.
- The new reviewer starts a fresh conversation for each PR and reads the saved evidence. The engine never passes one agent's conversation to the other.
- An open decision card stays open. Your answer goes to the new reviewer, which finds the evidence through the card. The review prompt already covers this.
- PRs that were already reviewed aren't reviewed again until they get a new commit or a CI change.

### Keeping Claude Code to reading

Anyone can open a pull request on a public repository, so its text may try to give the reviewer orders. Codex reviews run in Codex's read-only sandbox. Claude Code's read-only mode, plan mode, is a set of permissions and not a sandbox: it can still run shell commands to explore, and the owner's own Claude Code settings may allow more.

So Threadwake puts a `.claude/settings.json` in the review folder, which it owns, before Claude Code first reviews there. The file:

- denies shell commands, file edits, web access, sub-agents, every MCP tool, and the other built-in tools that run code or act outside the folder, such as `Artifact` and `RemoteTrigger`. Claude Code's documentation says a project's deny rule beats an allow rule in the user's settings.
- blocks reading outside the review folder and the folder where the engine puts the run's event. This setting needs Claude Code 2.1.257 or later.
- leaves out this repository's own `CLAUDE.md`. The review folders are inside the Threadwake checkout, and Claude Code loads `CLAUDE.md` from the folders above. Those rules are for developing Threadwake, not for reviewing someone's PR.

A review needs nothing else: the engine gives the path of the event's file in the prompt, and the evidence is in the review folder. If the file already exists, Threadwake leaves it alone.

The review prompt gets two sentences: give the review itself and not a plan for one, and ignore instruction files from the folders above. Repositories already being watched get the new prompt when their reviewer changes, and only if nobody has customised the old one.

### In the code

- `threadwake/hub/agents.py` (new) takes the agent names and `base_agent` from `workspace/dispatch.py`. PR reviews need them too, and `github` can't import from `workspace`. `titles.py` then stops keeping its own copy of the names.
- `threadwake/github/workflow.py` registers and changes the reviewer. Claude Code reviews use a second agent, `threadwake-pr-<id>-claude`, so past runs keep the agent that ran them. Every change goes through `edit_rules`.
- `threadwake/github/reviews.py` and `web/api.py` report each repository's and each run's reviewer, and add `POST /api/reviews/reviewer`.

## Steps

1. Move the shared agent code into `hub/agents.py`, with no change in behaviour, as its own commit.
2. Register and change reviewers, write the settings file, add `--reviewer`.
3. The page and its API, in English and Chinese.
4. README, and a PR review section in the real-agent checklist.

## Tests

- Registering with each reviewer, changing it both ways, customised prompts left alone, an existing settings file left alone, and an unchanged `rules.json` when nothing changes.
- Through the engine's real kernel: a Claude Code review runs, the reviewer changes while a card is open, and the answer starts a fresh conversation with the new reviewer.
- API validation, and each run's reviewer in the history.
- The page in a browser, in both languages, against a fake hub.
- No test runs a real agent or uses anyone's account.

## Risks

- **Not tried with a real Claude Code.** The settings names come from its documentation, read on 2026-12-21. If one were wrong, Claude Code might ignore it, and plan mode would be the only guard. Section H of the checklist tests this before its first review, and the README says so until someone has run it.
- **A review framed as a plan.** Plan mode may do this. The new sentence in the prompt asks it not to.
- **GitNexus rates `register` and `enable` HIGH**, because the app, the command line and every rules change reach them. Codex registration must produce exactly the same rules as today, apart from the two new sentences in the prompt.
- **Usage.** Each review uses the owner's own Claude Code account, up to three PRs per check.

## Not included

- Both agents reviewing the same PR. It would mean two decision cards per PR and twice the usage. It can follow if one reviewer isn't enough.
- Private repositories, and any writing to GitHub.
- Claude Code in Run history. That is the next feature, with its own design note.
