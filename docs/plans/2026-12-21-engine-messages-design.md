# English for the engine's messages

Status: approved by the owner on 2026-12-21 ("Translate them"), after the choice between translating the engine's messages and switching the app to Chinese.

## Problem

The vendored engine, Agent Autoloop, writes its messages in Chinese. AGENTS.md forbids editing `vendor/`, and the app is in English, so Chinese text appears in the middle of English pages:

- **Run errors and summaries** in the thread, on the Tasks page and in PR reviews, such as 「Codex 没有完成并留下实际结果」 or 「连续 3 次没跑成，不再自动重试」.
- **Cards the engine creates itself** under Waiting for you: an offline worker, a usage limit, retries given up, a broken `rules.json`.
- **Schedule descriptions** on the Tasks and PR reviews pages: 「每天 09:00」, or a raw cron such as `*/15 * * * *` for the intervals Threadwake registers.
- **Notices**: errors from the hub's HTTP API (answering a card, stopping a run, pausing a schedule), from the engine's rules check when Threadwake edits `rules.json`, and from `loop start`.

26 engine files can produce text that reaches the app, with 232 distinct messages. Agents may also write in Chinese, and their text must stay exactly as they wrote it.

## Decision

Translate at Threadwake's boundary with the engine, in `threadwake/hub/messages.py`:

- **A table of the engine's message templates**, Chinese to English, with `{}` for the parts the engine fills in. The table is written from the engine's source.
- **Whole messages only.** A template applies when it matches the entire text, never a fragment. Each filled-in part is translated the same way, so composed messages work: the rules check's list of problems, or a run error followed by 「（完整原因：agent-autoloop why 12）」. Text with several lines is tried whole, then line by line. A final 「。」 may be missing, as the engine drops it from run errors.
- **Two kinds of filled-in part.** A value, such as a number, a field name or another engine message, must have no Chinese left once translated. That keeps an agent sentence that happens to fit a template's shape, such as 「函数缺少 return」 against 「{}缺少 {}」, as it was written. Free text that the engine passes on (an error, a path, a name in 「」, a value from the owner's rules) may be anything, and is translated where it is itself an engine message.
- **Short templates apply only inside a longer message.** Templates with fewer than two Chinese characters of their own, such as `{}的 {} {}` (where, field, problem), never apply to a whole field. Labels apply only inside the messages that use them: weekday names inside 「每周…」, and 「本人」 or 「通道」 inside 「要…自己的密钥」.
- **Unknown text stays as it is**: agent text, command output, and any engine message added later.
- **Where it applies:**
  - hub API errors
  - rules check errors and `loop start` errors
  - each run's `error` and `summary`
  - each schedule's `every` text, with English for the intervals the engine leaves as cron (`*/15 * * * *` becomes "every 15 minutes", `0 * * * *` "every hour")
  - cards the engine created itself: title, text and result. The engine's own cards are those with its keys: `hops:`, `run:`, `worker:`, `limit:`, `timer:` and `rules:`. Agents' cards (`thread:`) and cards from sources and tasks elsewhere (`source:`, `elsewhere:`, `elsewhere-ask:`) are not. The exception is the notice the engine adds to an agent's receipt when it can't read the receipt, which carries the agent's key and is known by its title. The hub's state view has no keys, so they are read from the hub's database, read-only, as the session states already are. Without the database, no card is translated.
- **Agent text is never translated**: an agent's card title and text, its answers, and summaries unless they are exactly an engine message.
- **The terminal stays as the engine prints it.** `threadwake.py loop ...` passes the engine's own command-line output through, and translating it is not in this scope. Only what `check` and `start` can print counts, as it reaches the app when they fail.

## Tests

- **Coverage:** a test reads every Chinese string in the 26 engine files, fills each `{}` with a sample value, and checks that the translation has no Chinese characters or punctuation left. In `cli/main.ts` only the functions `check` and `start` use count. Text the engine sends to agents as instructions (the receipt contract, the Codex prompt preface, the kinds of decision to ask about first) is listed as an exception, with the reason. The exceptions are marked by the code around them, not by line numbers, and a second test checks that those markers still exist. When an engine update adds a message, this test fails until the message is translated.
- **Behaviour:** whole-message matching, nested parts, multi-line rules-check output, weekday names, interval crons, agent text left alone even when it contains engine phrases, the engine's own cards translated and agent cards not, and each boundary (hub errors, rules check, run fields, schedules, cards).

## Risks

- **A wrong translation.** The table is written by hand from the engine's source. A template whose meaning drifts would mislead. Each entry keeps the engine's meaning, and file paths, commands, field names and numbers pass through unchanged.
- **Agent text equal to an engine message.** An agent's summary of exactly 「已停止」 would show as "Stopped". This is accepted: the meaning is kept.
- **A new engine message.** After a vendor update it shows in Chinese until the table has it. The coverage test makes the update fail until then.
- **Cost.** 232 templates, tried only on fields that contain Chinese, with results cached. Each refresh has a few dozen short strings.
