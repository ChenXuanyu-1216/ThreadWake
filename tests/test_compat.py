"""Paths written into users' hub rules by earlier releases must keep working."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from threadwake.hub import rules
from threadwake.paths import ROOT


def run(*args, cwd=ROOT):
    return subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, encoding="utf-8",
                          errors="replace", timeout=120, env=dict(os.environ, PYTHONIOENCODING="utf-8"))


class LegacyEntryPointTests(unittest.TestCase):
    def test_entry_scripts_and_modules_start(self):
        for args in (["threadwake.py", "--help"], ["runledger.py", "--help"], ["-m", "threadwake", "--help"],
                     ["threadwake.py", "loop", "--help"], ["-m", "workspace.scheduler", "--help"],
                     ["-m", "threadwake.workspace.scheduler", "--help"]):
            with self.subTest(args=args):
                result = run(*args)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_poller_path_runs_the_new_poller_from_any_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            for script in (ROOT / "autoloop" / "github_poll.py", rules.POLLER):
                with self.subTest(script=script.name):
                    result = run(str(script), "--help", cwd=directory)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("owner/name", run(str(script), "bad repo", directory, cwd=directory).stderr)

    def test_runledger_module_keeps_the_public_api(self):
        import runledger
        import threadwake

        for name in ("connect", "delta", "entrypoint", "execute", "get", "main", "snapshot"):
            self.assertIs(getattr(runledger, name), getattr(threadwake, name))


class MigrationTests(unittest.TestCase):
    def config(self, root):
        return {
            "sources": {}, "channels": {},
            "agents": {
                "threadwake-poll-abc": {"use": "command", "command": [
                    "python.exe", str(root / "autoloop" / "github_poll.py"), "a/b", "D:\\data"]},
                "workspace-scheduler": {"use": "command", "command": [
                    "python.exe", "-m", "workspace.scheduler", "db", "hub"]},
                "custom": {"use": "command", "command": ["python.exe", "-m", "workspace.scheduler"]},
            },
            "rules": [{"name": "project-review", "cwd": str(root)}],
        }

    def test_legacy_commands_are_upgraded_once(self):
        config = self.config(ROOT)
        self.assertTrue(rules.migrate_config(config))
        agents = config["agents"]
        self.assertEqual(agents["threadwake-poll-abc"]["command"][1], str(rules.POLLER))
        self.assertEqual(agents["workspace-scheduler"]["command"][2], rules.SCHEDULER_MODULE)
        self.assertEqual(agents["custom"]["command"][2], "workspace.scheduler", "only Threadwake's own agents move")
        self.assertFalse(rules.migrate_config(config))

    def test_rules_from_the_runledger_folder_follow_the_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "ThreadWake"
            (root / "autoloop").mkdir(parents=True)
            (root / "autoloop" / "github_poll.py").touch()
            old = Path(directory) / "RunLedger"
            config = self.config(old)
            config["rules"].append({"name": "github-poll:a/b", "cwd": str(old / ".threadwake")})
            self.assertTrue(rules.migrate_config(config, root))
            self.assertEqual(config["rules"][0]["cwd"], str(root))
            self.assertEqual(config["rules"][1]["cwd"], str(old / ".threadwake"), "missing targets stay put")
            self.assertEqual(config["agents"]["threadwake-poll-abc"]["command"][1],
                             str(root / "threadwake" / "github" / "poll.py"))

    def test_migrate_writes_through_the_checked_atomic_path(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "autoloop"
            folder.mkdir()
            path = folder / "rules.json"
            path.write_text(json.dumps(self.config(ROOT)), encoding="utf-8")
            with patch("threadwake.hub.rules.check") as check:
                self.assertTrue(rules.migrate(folder))
                self.assertFalse(rules.migrate(folder))
            self.assertEqual(check.call_count, 1)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["agents"]["workspace-scheduler"]["command"][2], rules.SCHEDULER_MODULE)
            self.assertFalse(rules.migrate(Path(directory) / "missing"))

    def test_concurrent_rule_changes_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "autoloop"
            folder.mkdir()
            path = folder / "rules.json"
            path.write_text(json.dumps(self.config(ROOT)), encoding="utf-8")

            def meddle(_draft):
                path.write_text("{}", encoding="utf-8")

            with patch("threadwake.hub.rules.check", side_effect=meddle):
                with self.assertRaisesRegex(ValueError, "changed concurrently"):
                    rules.migrate(folder)
            self.assertEqual(path.read_text(encoding="utf-8"), "{}")
            self.assertEqual([p.name for p in folder.iterdir()], ["rules.json"], "the draft is cleaned up")


if __name__ == "__main__":
    unittest.main()
