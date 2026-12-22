"""Choosing who reviews a repository's PRs and in which language: rules, the locked review folder, the CLI and the kernel.

No test runs a real agent: the kernel test finishes the reviews itself.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from threadwake.github import workflow
from threadwake.github.workflow import (REVIEW_PROMPT, change_language, change_reviewer, register, review_language,
                                        review_prompt, rule_names)

ROOT = Path(__file__).resolve().parents[1]
REPO = "acme/billing"
SHORT = hashlib.sha256(REPO.encode()).hexdigest()[:12]
POLL, REVIEW = rule_names(REPO)


def config(**agents):
    return {"sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
            "agents": {"codex": {"name": "Codex", "worker": "w", "use": "codex", "access": "edit"}, **agents}}


def rule(rules, name):
    return next(item for item in rules["rules"] if item["name"] == name)


class ReviewerRuleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name).resolve() / "evidence"
        self.folder = self.data / SHORT
        self.settings = self.folder / ".claude" / "settings.json"
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("THREADWAKE_CLAUDE", None)

    def test_codex_reviews_are_registered_as_before(self):
        rules = config()
        self.assertEqual(register(rules, REPO, 15, self.data), (True, self.folder))
        self.assertEqual(set(rules["agents"]), {"codex", f"threadwake-poll-{SHORT}", f"threadwake-pr-{SHORT}"})
        self.assertEqual(rules["agents"][f"threadwake-pr-{SHORT}"],
                         {"name": f"GitHub reviewer {REPO}", "worker": "w", "use": "codex", "access": "read"})
        self.assertEqual(rule(rules, REVIEW), {
            "name": REVIEW, "when": {"source": f"threadwake-gh-{SHORT}", "types": ["github.pr.observed"]},
            "to": f"threadwake-pr-{SHORT}", "cwd": str(self.folder), "prompt": REVIEW_PROMPT, "parallel": 1,
            "resume": True, "title": "PR-{id}", "channels": ["desktop"]})
        self.assertFalse(self.settings.exists(), "Codex has its own sandbox")

    def test_claude_code_reviews_read_only_in_a_locked_folder(self):
        rules = config()
        register(rules, REPO, 15, self.data, "claude")
        agent = rules["agents"][f"threadwake-pr-{SHORT}-claude"]
        self.assertEqual((agent["use"], agent["access"], agent["worker"]), ("claude", "read", "w"))
        self.assertEqual(rule(rules, REVIEW)["to"], f"threadwake-pr-{SHORT}-claude")
        self.assertEqual(rules["agents"]["claude"]["use"], "claude", "the user's own Claude Code is added once")
        saved = json.loads(self.settings.read_text(encoding="utf-8"))
        denied = saved["permissions"]["deny"]
        for tool in ("Bash", "PowerShell", "Monitor", "REPL", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch",
                     "Agent", "Workflow", "Skill", "Artifact", "CodeHost", "RemoteTrigger", "mcp__*"):
            self.assertIn(tool, denied)
        self.assertFalse({"Read", "Glob", "Grep"} & set(denied), "a review has to read the evidence")
        self.assertNotIn("allow", saved["permissions"])
        self.assertIs(saved["permissions"]["blockReadsOutsideWorkingDirectories"], True)
        self.assertIn((self.data.parent / "CLAUDE.md").as_posix(), saved["claudeMdExcludes"])
        self.assertNotIn((self.folder / "CLAUDE.md").as_posix(), saved["claudeMdExcludes"])

    def test_the_default_review_folder_leaves_out_this_repositorys_instructions(self):
        excluded = workflow.reading_only(workflow.GITHUB_DATA / SHORT)["claudeMdExcludes"]
        self.assertIn((ROOT / "CLAUDE.md").as_posix(), excluded)

    def test_adding_a_watched_repository_again_keeps_its_reviewer(self):
        rules = config()
        register(rules, REPO, 15, self.data, "claude")
        before = copy.deepcopy(rules)
        self.assertEqual(register(rules, REPO, 30, self.data, "codex"), (False, self.folder))
        self.assertEqual(rules, before)

    def test_changing_the_reviewer_both_ways(self):
        rules = config()
        register(rules, REPO, 15, self.data)
        codex_only = copy.deepcopy(rules)
        self.assertFalse(change_reviewer(rules, REPO, "codex"))
        self.assertEqual(rules, codex_only)
        self.assertTrue(change_reviewer(rules, REPO, "claude"))
        self.assertEqual(rule(rules, REVIEW)["to"], f"threadwake-pr-{SHORT}-claude")
        self.assertIn(f"threadwake-pr-{SHORT}", rules["agents"], "past runs keep the agent that ran them")
        self.assertTrue(self.settings.is_file(), "locked before the first review")
        self.assertTrue(change_reviewer(rules, REPO, "codex"))
        self.assertEqual(rule(rules, REVIEW), rule(codex_only, REVIEW))
        self.assertTrue(change_reviewer(rules, REPO, "claude"), "the second agent is reused")

    def test_only_a_generated_prompt_is_replaced(self):
        previous = REVIEW_PROMPT.replace(workflow.REVIEW_NOT_PLAN, "")
        self.assertEqual(hashlib.sha256(previous.encode()).hexdigest(), workflow.GENERATED_PROMPTS[-1])
        for prompt, expected in ((previous, REVIEW_PROMPT), ("My own review rules.", "My own review rules.")):
            rules = config()
            register(rules, REPO, 15, self.data)
            rule(rules, REVIEW)["prompt"] = prompt
            register(rules, REPO, 15, self.data)
            self.assertEqual(rule(rules, REVIEW)["prompt"], prompt, "repeating setup keeps the prompt")
            change_reviewer(rules, REPO, "claude")
            self.assertEqual(rule(rules, REVIEW)["prompt"], expected)

    def test_an_existing_settings_file_is_left_alone(self):
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text('{"mine": true}', encoding="utf-8")
        register(config(), REPO, 15, self.data, "claude")
        self.assertEqual(self.settings.read_text(encoding="utf-8"), '{"mine": true}')

    def test_refusals_change_nothing(self):
        other = config(claude={"name": "Mine", "worker": "w", "use": "codex", "access": "edit"})
        watched = config()
        register(watched, REPO, 15, self.data)
        elsewhere = copy.deepcopy(watched)
        rule(elsewhere, REVIEW)["cwd"] = str(self.data.parent / "my-project")
        taken = copy.deepcopy(watched)
        taken["agents"][f"threadwake-pr-{SHORT}-claude"] = {"name": "x", "worker": "w", "use": "claude", "access": "edit"}
        for call, message in (
                (lambda: register(config(), REPO, 15, self.data, "gemini"), "Choose Codex or Claude Code"),
                (lambda: register(other, REPO, 15, self.data, "claude"), "already has an agent named claude"),
                (lambda: change_reviewer(watched, REPO, "gemini"), "Choose Codex or Claude Code"),
                (lambda: change_reviewer(config(), REPO, "claude"), "isn't being watched"),
                (lambda: change_reviewer(elsewhere, REPO, "claude"), "runs in another folder"),
                (lambda: change_reviewer(taken, REPO, "claude"), "access configuration has changed")):
            with self.assertRaisesRegex(ValueError, message):
                call()
        self.assertFalse((self.data.parent / "my-project").exists(), "nothing is written into the user's own folder")


class ReviewLanguageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name).resolve() / "evidence"
        self.rules = config()

    def language(self):
        return review_language(rule(self.rules, REVIEW))

    def test_generated_prompts_are_pinned(self):
        # Changing a prompt? First add the old hash and its language to GENERATED_PROMPTS. Otherwise repositories that
        # still use it would look customised, and their language could no longer be changed.
        self.assertEqual({name: hashlib.sha256(review_prompt(name).encode()).hexdigest() for name in ("en", "zh-CN")}, {
            "en": "9e3a1fbeefadb742e38e956db244a4eb8c507c44e3d96d28633f6e028854fbb8",
            "zh-CN": "d946e386bb654c59f276ee631aa11571efbb6fcf709ea71fe024c1743977a162"})
        self.assertEqual(REVIEW_PROMPT, review_prompt("en"))

    def test_the_chinese_prompt_changes_only_the_closing_paragraph(self):
        english, chinese = review_prompt("en"), review_prompt("zh-CN")
        self.assertEqual(chinese.partition("Answer in")[0], english.partition("Answer in")[0])
        self.assertIn("Answer in Simplified Chinese", chinese)
        self.assertNotIn("Answer in English", chinese)
        self.assertIn('"PR #N review: pr-N-V-HASH.json"', chinese, "older cards are found by this exact title")

    def test_registering_in_a_language(self):
        register(self.rules, REPO, 15, self.data)
        self.assertEqual(self.language(), "en")
        self.rules = config()
        register(self.rules, REPO, 15, self.data, "claude", "zh-CN")
        self.assertEqual(self.language(), "zh-CN")
        before = copy.deepcopy(self.rules)
        self.assertFalse(register(self.rules, REPO, 15, self.data, "codex", "en")[0])
        self.assertEqual(self.rules, before, "a watched repository keeps its language")

    def test_changing_the_language_both_ways(self):
        register(self.rules, REPO, 15, self.data)
        english = copy.deepcopy(self.rules)
        self.assertFalse(change_language(self.rules, REPO, "en"))
        self.assertTrue(change_language(self.rules, REPO, "zh-CN"))
        self.assertEqual(self.language(), "zh-CN")
        self.assertFalse(change_language(self.rules, REPO, "zh-CN"))
        self.assertTrue(change_language(self.rules, REPO, "en"))
        self.assertEqual(self.rules, english, "nothing but the prompt changes")

    def test_a_new_reviewer_keeps_the_language(self):
        register(self.rules, REPO, 15, self.data, "codex", "zh-CN")
        for reviewer in ("claude", "codex"):
            change_reviewer(self.rules, REPO, reviewer)
            self.assertEqual(self.language(), "zh-CN")

    def test_an_earlier_generated_prompt_can_change_language(self):
        register(self.rules, REPO, 15, self.data)
        rule(self.rules, REVIEW)["prompt"] = REVIEW_PROMPT.replace(workflow.REVIEW_NOT_PLAN, "")
        self.assertEqual(self.language(), "en")
        self.assertTrue(change_language(self.rules, REPO, "zh-CN"))
        self.assertEqual(rule(self.rules, REVIEW)["prompt"], review_prompt("zh-CN"))

    def test_refusals_change_nothing(self):
        with self.assertRaisesRegex(ValueError, "isn't being watched"):
            change_language(self.rules, REPO, "zh-CN")
        with self.assertRaisesRegex(ValueError, "Choose English or Chinese"):
            register(self.rules, REPO, 15, self.data, "codex", "fr")
        self.assertEqual(self.rules, config())
        register(self.rules, REPO, 15, self.data)
        with self.assertRaisesRegex(ValueError, "Choose English or Chinese"):
            change_language(self.rules, REPO, "fr")
        rule(self.rules, REVIEW)["prompt"] = "My own review rules."
        self.assertEqual(self.language(), "custom")
        before = copy.deepcopy(self.rules)
        with self.assertRaisesRegex(ValueError, "uses your own review instructions"):
            change_language(self.rules, REPO, "zh-CN")
        self.assertEqual(self.rules, before)


@unittest.skipUnless(shutil.which("node"), "Requires Node 24")
class ReviewerKernelTests(unittest.TestCase):
    def test_the_reviewer_and_language_change_while_a_decision_is_open(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home, data = base / "profile", base / "evidence"
            bin_dir = base / "bin"
            bin_dir.mkdir()
            shim = bin_dir / ("codex.cmd" if os.name == "nt" else "codex")
            shim.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n")
            shim.chmod(0o755)
            env = dict(os.environ, THREADWAKE_LOOP_HOME=str(home), PYTHONIOENCODING="utf-8",
                       PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])

            def setup(*extra):
                subprocess.run([sys.executable, ROOT / "threadwake.py", "loop", "github", "setup", REPO,
                                "--data-dir", str(data), *extra], cwd=ROOT, env=env, check=True, capture_output=True)
                return (home / "rules.json").read_bytes()

            codex = setup()
            claude = setup("--reviewer", "claude")
            self.assertNotEqual(codex, claude)
            self.assertEqual(setup(), claude, "without --reviewer the reviewer stays")
            self.assertTrue((data / SHORT / ".claude" / "settings.json").is_file())
            chinese = setup("--language", "zh-CN")
            self.assertNotEqual(chinese, claude)
            self.assertEqual(setup("--reviewer", "claude"), chinese, "without --language the language stays")
            (home / "rules.json").write_bytes(codex)
            (base / "chinese-rules.json").write_bytes(chinese)
            (base / "claude-rules.json").write_bytes(claude)
            subprocess.run(["node", "--disable-warning=ExperimentalWarning", ROOT / "tests" / "github-reviewer.mjs",
                            home, REPO, base / "claude-rules.json", base / "chinese-rules.json"], check=True)


if __name__ == "__main__":
    unittest.main()
