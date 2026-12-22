"""Readable titles, in English and Chinese, for the cards that the engine names after a rule.

When a run fails, stops or goes quiet, the engine's card is titled with the rule's name, such as `workspace:<id>:edit`.
The card's key says what happened and to which run, and the rule's name says whose run it was. Runs are called what the
session thread calls them, so a card and its run can be matched by number.
"""
import re
from typing import NamedTuple

HAN = re.compile(r"[\u4e00-\u9fff]")
RUN_KEY = re.compile(r"run:(\d+):([\w-]+)")
TIMER_KEY = re.compile(r"timer:\d+:rule-gone")
UNREADABLE_RECEIPT = re.compile(r"「([^\n]+)」的回执读不懂")
# What a `run:` card is about: the last part of its key, in English and Chinese.
OUTCOMES = {
    "failing": ("keeps failing", "多次失败"),
    "stopped": ("failed and won't retry", "失败，不再重试"),
    "unknown": ("stopped responding", "没有回应"),
    "rule-gone": ("was dropped: its rule is gone", "已取消：规则不在了"),
    "done": ("finished", "已完成"),
}
AGENTS = {"codex": "Codex", "claude": "Claude Code"}
# The rule names built in workspace/dispatch.py and github/workflow.py, which sit above this module.
# tests/test_card_titles.py checks that every one of them is recognised.
SESSION = re.compile(r"workspace:[^:]+:(?:(claude):)?(?:read|edit)|workspace-team:[^:]+:(codex|claude):(?:read|edit)")
REVIEW = re.compile(r"workspace-review:[^:]+:(codex|claude)")
HANDOFF = re.compile(r"workspace-handoff:[^:]+:(codex|claude):(?:read|edit)")
SCHEDULER = "workspace-scheduler"


class Runs(NamedTuple):
    """What a rule's runs are called ("Codex run", then the number), and whose they are when there is no number."""
    run: str
    who: str
    run_zh: str
    who_zh: str
    place: str = ""  # follows the number in English


def runs_of(rule):
    if match := SESSION.fullmatch(rule):
        name = AGENTS[match[1] or match[2] or "codex"]
        return Runs(f"{name} run", name, f"{name} 运行", name)
    if match := REVIEW.fullmatch(rule):
        name = AGENTS[match[1]]
        return Runs(f"{name} review", f"a {name} review", f"{name} 审查", f"{name} 审查")
    if match := HANDOFF.fullmatch(rule):
        name = AGENTS["claude" if match[1] == "codex" else "codex"]  # the rule names the author; the other one helps
        return Runs(f"{name} sub-task", f"a {name} sub-task", f"{name} 子任务", f"{name} 子任务")
    if rule.startswith("github-review:"):
        return Runs("PR review run", "a PR review", "PR 审查运行", "PR 审查")
    if rule.startswith("github-poll:"):
        repo = rule.removeprefix("github-poll:")
        return Runs("PR check run", f"the PR check for {repo}", f"{repo} 的 PR 检查运行", f"{repo} 的 PR 检查", f" for {repo}")
    if rule == SCHEDULER:
        return Runs("Task scheduler run", "the task scheduler", "任务调度运行", "任务调度")
    return Runs(f"{rule} run", rule, spaced(rule, "运行"), rule)  # one of the owner's own rules


def spaced(*parts):
    """Chinese text joined as it is written: a space only between Chinese and anything else."""
    text = parts[0]
    for part in parts[1:]:
        text += part if HAN.match(text[-1]) and HAN.match(part) else " " + part
    return text


def card_title(key, title, chinese):
    """The title for a card the engine named after a rule, or None for any other card, which keeps its own."""
    if not isinstance(key, str) or not isinstance(title, str) or not title:
        return None
    if match := RUN_KEY.fullmatch(key):
        if match[2] not in OUTCOMES:
            return None
        runs, (happened, happened_zh) = runs_of(title), OUTCOMES[match[2]]
        if chinese:
            return spaced(runs.run_zh, match[1], happened_zh)
        return f"{runs.run} {match[1]}{runs.place} {happened}"
    if TIMER_KEY.fullmatch(key):
        runs = runs_of(title)
        if chinese:
            return spaced(runs.who_zh, "的复查已取消：规则不在了")
        return f"Follow-up check by {runs.who} was dropped: its rule is gone"
    if key.startswith("thread:") and (match := UNREADABLE_RECEIPT.fullmatch(title)):
        runs = runs_of(match[1])
        if chinese:
            return spaced("读不懂", runs.who_zh, "的回执")
        return f"Couldn't read the receipt from {runs.who}"
    return None
