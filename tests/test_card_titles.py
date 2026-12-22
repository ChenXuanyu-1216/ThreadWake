"""Titles for the cards the engine names after a rule: what they say, and that they keep up with the engine and with the
rule names Threadwake builds."""
from pathlib import Path
import re
import unittest

from threadwake.github.workflow import rule_names
from threadwake.hub.agents import AGENTS, other_agent
from threadwake.hub.titles import OUTCOMES, card_title
from threadwake.workspace.dispatch import SCHEDULER, handoff_rule_name, review_rule_name, rule_name

DECIDE = Path(__file__).resolve().parents[1] / "vendor" / "agent-autoloop" / "kernel" / "decide.ts"
PROJECT = "3f9c0a7be1d24c58a1b2c3d4e5f60718"
POLL, REVIEW = rule_names("acme/billing")


def both(key, title):
    return card_title(key, title, chinese=False), card_title(key, title, chinese=True)


class CardTitleTests(unittest.TestCase):
    def test_what_happened(self):
        rule = rule_name(PROJECT, "edit")
        cases = {
            "run:12:failing": ("Codex run 12 keeps failing", "Codex 运行 12 多次失败"),
            "run:12:stopped": ("Codex run 12 failed and won't retry", "Codex 运行 12 失败，不再重试"),
            "run:12:unknown": ("Codex run 12 stopped responding", "Codex 运行 12 没有回应"),
            "run:12:rule-gone": ("Codex run 12 was dropped: its rule is gone", "Codex 运行 12 已取消：规则不在了"),
            "run:12:done": ("Codex run 12 finished", "Codex 运行 12 已完成"),
            "timer:4:rule-gone": ("Follow-up check by Codex was dropped: its rule is gone",
                                  "Codex 的复查已取消：规则不在了"),
        }
        for key, expected in cases.items():
            self.assertEqual(both(key, rule), expected, key)
        self.assertEqual(both("thread:r:l:abc", f"「{rule}」的回执读不懂"),
                         ("Couldn't read the receipt from Codex", "读不懂 Codex 的回执"))

    def test_whose_run_it_was(self):
        cases = {
            rule_name(PROJECT, "read", "claude"): ("Claude Code run 7", "Claude Code 运行 7"),
            review_rule_name(PROJECT, "claude"): ("Claude Code review 7", "Claude Code 审查 7"),
            handoff_rule_name(PROJECT, "edit", "codex"): ("Claude Code sub-task 7", "Claude Code 子任务 7"),
            REVIEW: ("PR review run 7", "PR 审查运行 7"),
            POLL: ("PR check run 7 for acme/billing", "acme/billing 的 PR 检查运行 7"),
            SCHEDULER: ("Task scheduler run 7", "任务调度运行 7"),
            "nightly-report": ("nightly-report run 7", "nightly-report 运行 7"),
            "夜间 {0} 报告": ("夜间 {0} 报告 run 7", "夜间 {0} 报告运行 7"),
        }
        for rule, (english, chinese) in cases.items():
            self.assertEqual(both("run:7:done", rule), (f"{english} finished", f"{chinese} 已完成"), rule)

    def test_titles_without_a_run_number(self):
        cases = {
            review_rule_name(PROJECT, "codex"): ("a Codex review", "读不懂 Codex 审查的回执"),
            handoff_rule_name(PROJECT, "read", "claude"): ("a Codex sub-task", "读不懂 Codex 子任务的回执"),
            REVIEW: ("a PR review", "读不懂 PR 审查的回执"),
            POLL: ("the PR check for acme/billing", "读不懂 acme/billing 的 PR 检查的回执"),
            SCHEDULER: ("the task scheduler", "读不懂任务调度的回执"),
            "nightly-report": ("nightly-report", "读不懂 nightly-report 的回执"),
        }
        for rule, (who, chinese) in cases.items():
            self.assertEqual(both("thread:r:l:abc", f"「{rule}」的回执读不懂"),
                             (f"Couldn't read the receipt from {who}", chinese), rule)

    def test_every_rule_name_threadwake_builds_is_recognised(self):
        """titles.py sits below the modules that build these names, so it matches them by pattern."""
        for agent, name in AGENTS.items():
            for mode in ("read", "edit"):
                for handoff in (False, True):
                    self.assertEqual(card_title("run:1:done", rule_name(PROJECT, mode, agent, handoff), False),
                                     f"{name} run 1 finished")
                self.assertEqual(card_title("run:1:done", handoff_rule_name(PROJECT, mode, agent), False),
                                 f"{AGENTS[other_agent(agent)]} sub-task 1 finished")
            self.assertEqual(card_title("run:1:done", review_rule_name(PROJECT, agent), False),
                             f"{name} review 1 finished")

    def test_every_card_the_engine_names_after_a_rule_has_a_title(self):
        source = DECIDE.read_text(encoding="utf-8")
        keys = set(re.findall(r"notify\(\s*draft,\s*`([^`]+)`,\s*(?:run|timer)\.rule\b", source))
        self.assertTrue({"run:${id}:failing", "run:${run.id}:${why}"} <= keys, "the engine's source has moved")
        reasons = set(re.findall(r'\bstopRun\(\s*draft,\s*\w+,\s*"([^"]+)"', source))
        self.assertEqual(len(re.findall(r"(?<!function )\bstopRun\(", source)),
                         len(re.findall(r'\bstopRun\(\s*draft,\s*\w+,\s*"', source)), "a reason is not a plain string")
        for key in keys:
            for reason in reasons if "${why}" in key else [""]:
                sample = re.sub(r"\$\{[^}]+\}", "9", key.replace("${why}", reason))
                self.assertIsNotNone(card_title(sample, "nightly-report", False), sample)
        self.assertEqual({key.rsplit(":", 1)[1] for key in keys if key.startswith("run:")} - {"${why}"} | reasons,
                         set(OUTCOMES), "a title nothing uses, or a reason without one")

    def test_other_cards_keep_their_titles(self):
        for key, title in [("run:12:brand-new", "workspace:p:edit"), ("run:x:done", "workspace:p:edit"),
                           ("limit:2026-12-21T10:00:00.000Z", "Agent 用量到上限"), ("rules:abc", "x"),
                           ("thread:r:l:abc", "要不要重试？"), ("source:local:k", "workspace:p:edit"), (None, "x"),
                           ("run:12:done", None), ("run:12:done", "")]:
            self.assertEqual(both(key, title), (None, None), (key, title))


if __name__ == "__main__":
    unittest.main()
