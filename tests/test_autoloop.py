import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from threadwake.paths import ROOT
from threadwake.hub import rules as hub_rules
from threadwake.hub.evidence import read_turns


class LoopTests(unittest.TestCase):
    def test_setup_works_from_a_download_without_git(self):
        # GitHub's ZIP has no .git folder. The hub must still start; only the sample rule that reviews a checkout is left out.
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp).resolve()
            download, project, bin_dir = base / "download", base / "project", base / "bin"
            for folder in (download, project, bin_dir):
                folder.mkdir()
            shim = bin_dir / ("codex.cmd" if os.name == "nt" else "codex")
            shim.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n")
            shim.chmod(0o755)
            env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
            env.update(THREADWAKE_LOOP_HOME=str(base / "profile"), PATH=str(bin_dir) + os.pathsep + env["PATH"])

            def reviewed():
                rules = json.loads((base / "profile" / "rules.json").read_text(encoding="utf-8"))["rules"]
                return [rule["cwd"] for rule in rules if rule["name"] == "project-review"]

            with patch.dict(os.environ, env, clear=True), patch.object(hub_rules, "ROOT", download), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                with self.assertRaisesRegex(ValueError, "is not a Git repository"):
                    hub_rules.setup(project, 3399)
                self.assertFalse((base / "profile" / "rules.json").exists(), "a refused folder changes nothing")
                self.assertEqual(hub_rules.setup(None, 3399), 0)
                self.assertEqual(reviewed(), [])
                self.assertIn("--repo", output.getvalue(), "says how to add the rule")
                self.assertEqual(hub_rules.setup(None, 3399), 0, "starting again works too")
                subprocess.run(["git", "init", "--quiet", str(project)], check=True)
                self.assertEqual(hub_rules.setup(project, 3399), 0)
                self.assertEqual(reviewed(), [str(project)])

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

            project = Path(temp).resolve() / "project"
            subprocess.run(["git", "init", "--quiet", str(project)], check=True)
            cli("setup", "--repo", str(project))
            rules_file = home / "rules.json"
            rules = json.loads(rules_file.read_text(encoding="utf-8"))
            review = next(rule for rule in rules["rules"] if rule["name"] == "project-review")
            self.assertEqual(Path(review["cwd"]), project)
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
