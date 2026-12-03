import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from threadwake.paths import ROOT
from threadwake.hub.evidence import read_turns


class LoopTests(unittest.TestCase):
    def test_setup_routes_review_and_preserves_customized_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "profile"
            env = dict(os.environ, THREADWAKE_LOOP_HOME=str(home))
            # Setup detects an installed Codex CLI. Supply a discoverable executable for this fixture.
            bin_dir = Path(temp) / "bin"
            bin_dir.mkdir()
            shim = bin_dir / ("codex.cmd" if os.name == "nt" else "codex")
            shim.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n")
            shim.chmod(0o755)
            env["PATH"] = str(bin_dir) + os.pathsep + env["PATH"]

            def cli(*args):
                return subprocess.check_output(
                    [sys.executable, ROOT / "threadwake.py", "loop", *args],
                    env=env, cwd=ROOT, encoding="utf-8", errors="replace"
                )

            cli("setup", "--repo", str(ROOT))
            rules_file = home / "rules.json"
            rules = json.loads(rules_file.read_text(encoding="utf-8"))
            review = next(rule for rule in rules["rules"] if rule["name"] == "project-review")
            self.assertEqual(Path(review["cwd"]), ROOT)
            self.assertEqual(rules["agents"][review["to"]]["access"], "read")
            self.assertIn("threadwake-reader", cli("emit", "project.review", "--dry-run"))
            review["prompt"] = "Customized prompt"
            rules_file.write_text(json.dumps(rules), encoding="utf-8")
            before = rules_file.read_bytes()
            cli("setup")
            self.assertEqual(before, rules_file.read_bytes())

            # Restart the actual SQLite-backed kernel between the question and its answer.
            for phase in ("ask", "answer"):
                subprocess.run(["node", "--disable-warning=ExperimentalWarning",
                                ROOT / "tests" / "loop-roundtrip.mjs", phase, home], check=True)

    def test_evidence_preserves_attempts_and_incomplete_turns(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            folder = home / "worker" / "runs" / "11-2"
            folder.mkdir(parents=True)
            events = [{"type": "thread.started", "thread_id": "abc"},
                      {"type": "item.completed", "item": {"type": "command_execution",
                                                        "command": "git status", "exit_code": 0}}]
            (folder / "stdout-1.log").write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            (folder / "exit-1").write_text("0")
            (folder / "stdout-2.log").write_text("null\n{", encoding="utf-8")
            result = read_turns(home, 11)["turns"]
            self.assertEqual(result[0], {"attempt": 2, "turn": 1, "thread": "abc", "exit_code": 0,
                                         "commands": [{"command": "git status", "exit_code": 0}]})
            self.assertIsNone(result[1]["exit_code"])
            with self.assertRaisesRegex(ValueError, "No local worker output"):
                read_turns(home, 1)

    def test_review_report_returns_only_completed_codex_answers(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            folder = home / "worker" / "runs" / "11-1"
            folder.mkdir(parents=True)
            partial = {"type": "item.completed", "item": {"type": "agent_message", "text": "Unfinished result"}}
            complete = {"type": "item.completed", "item": {"type": "agent_message", "text": "Review result"}}
            (folder / "stdout-1.log").write_text(json.dumps(partial), encoding="utf-8")
            (folder / "stdout-2.log").write_text("\n".join(map(json.dumps, [
                complete, {"type": "turn.completed"}])), encoding="utf-8")
            report = subprocess.check_output([sys.executable, ROOT / "threadwake.py", "loop", "github", "report", "11"],
                                             cwd=ROOT, env=dict(os.environ, THREADWAKE_LOOP_HOME=str(home)), encoding="utf-8")
            self.assertEqual(report.strip(), "Run 11, attempt 1, turn 2\nReview result")
