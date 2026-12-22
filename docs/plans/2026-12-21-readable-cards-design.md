# Readable titles for the engine's cards

Status: approved by the owner on 2026-12-21 ("Build it").

## Problem

When a run fails, stops or goes quiet, the engine adds a card, and its title is the name of the rule that ran it: `workspace:3f9c…e1:edit`. Threadwake makes these names for the engine, not for people. They don't say what happened, and several cards from one project look alike.

Seven kinds of card are affected. Six use the rule name as the whole title, and the notice about an unreadable receipt has it inside the title. The other engine cards (worker offline, usage limit, event loop, broken `rules.json`) already have clear titles.

## Decision

Replace those titles with one sentence that says which run it was and what happened. Runs are named the way the session thread names them, so a card and its run can be matched by number.

| Card | English | 简体中文 |
| --- | --- | --- |
| Failed 3 times, will retry | Codex run 12 keeps failing | Codex 运行 12 多次失败 |
| Failed too often, given up | Codex run 12 failed and won't retry | Codex 运行 12 失败，不再重试 |
| No word for 5 minutes | Codex run 12 stopped responding | Codex 运行 12 没有回应 |
| Its rule was deleted or renamed | Codex run 12 was dropped: its rule is gone | Codex 运行 12 已取消：规则不在了 |
| Finished (only for rules set to always tell) | Codex run 12 finished | Codex 运行 12 已完成 |
| Follow-up check whose rule is gone | Follow-up check by Codex was dropped: its rule is gone | Codex 的复查已取消：规则不在了 |
| Receipt the engine couldn't read | Couldn't read the receipt from Codex | 读不懂 Codex 的回执 |

"Codex run 12" depends on the rule:

| Rule | English | 简体中文 |
| --- | --- | --- |
| A session, with or without hand-off | Codex run 12, Claude Code run 12 | Codex 运行 12 |
| Cross-review | Claude Code review 13 | Claude Code 审查 13 |
| Handed-off sub-task | Claude Code sub-task 14 | Claude Code 子任务 14 |
| PR review | PR review run 91 | PR 审查运行 91 |
| PR check | PR check run 90 for acme/billing | acme/billing 的 PR 检查运行 90 |
| Threadwake's scheduler | Task scheduler run 8 | 任务调度运行 8 |
| The owner's own rules | nightly-report run 40 | nightly-report 运行 40 |

- **The session's name stays out of the title.** The card already shows it: the thread belongs to the session, and the list of decisions links to it above the title. PR reviews show their repository the same way. PR checks don't, so their title has it.
- **Only titles change.** The text below the title keeps its details: the error, the retry time and, when a rule is gone, the rule's name, which is needed to find it in `rules.json`.
- **Both languages.** Chinese mode shows the engine's own words, but a rule name is not words in any language, so these titles are written in both. The language comes from the request, as it does for schedule descriptions.
- **Where:** a new module, `threadwake/hub/titles.py`, turns a card's key and title into the new title. `translate_card` calls it, so the overview, the session thread and PR reviews all get it. The browser code doesn't change.
- **Anything unfamiliar stays as it is:** a card whose key the module doesn't know keeps today's title. A rule name it doesn't know counts as one of the owner's own rules. Agents' cards are never touched, because their keys can't start with `run:` or `timer:`.

Not included: desktop notifications and the terminal, which the engine writes itself, and the names of the hub's schedules on the Tasks page, such as `github-poll:acme/billing`.

## Tests

- Each kind of card in both languages, for each kind of rule.
- Every rule name that `dispatch.py` and `workflow.py` can build is recognised. The module sits below them and can't import them, so this test keeps the two in step.
- Every reason the engine's source gives for a `run:` or `timer:` card has a title. An engine update that adds one fails the test.
- Agents' cards, unknown keys and unknown reasons are unchanged.
- The overview and the session thread both show the new title.
- All pages in a browser, in both languages, against a fake hub.

## Risks

- **GitNexus rates `translate_card` and `is_engine_card` HIGH**, because every card in the overview and the session thread passes through them. The change adds one step for engine cards and leaves the rest alone.
- **A misleading title.** "Stopped responding" doesn't mean the run failed; it may still report back. The text below says so, and the engine closes the card if it does.
- **Without a readable hub database** no key is known, so the raw title stays, as it already does for the translation.
