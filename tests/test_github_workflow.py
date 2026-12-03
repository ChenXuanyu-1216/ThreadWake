import json
import os
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from threadwake.paths import ROOT


REPO = "chenxuanyu-1216/dailyboss"
BASE = "b" * 40
HEAD = "a" * 40


class GitHubFixture:
    def __init__(self):
        self.head = HEAD
        self.open = True
        self.status = "in_progress"
        self.conclusion = None
        self.patch = "@@ -1 +1 @@\n-old\n+new"
        self.fail_list = False
        self.change_during_files = False
        self.no_checks = False
        self.additional_checks = []
        self.statuses = []
        self.file_requests = 0

    def pr(self):
        return {
            "number": 17, "title": "Update results", "state": "open" if self.open else "closed", "draft": False,
            "head": {"sha": self.head}, "base": {"sha": BASE, "ref": "main"},
            "changed_files": 1, "body": "Test the result panel.",
        }

    def get(self, resource):
        if resource.startswith("pulls?"):
            if self.fail_list:
                raise OSError("GitHub unavailable")
            return [self.pr()] if self.open else []
        if resource == f"commits/{self.head}/check-runs?filter=latest&per_page=100&page=1":
            if self.no_checks:
                return {"total_count": 0, "check_runs": []}
            return {"total_count": 1 + len(self.additional_checks), "check_runs": [
                {"id": 123, "name": "CI", "status": self.status, "conclusion": self.conclusion},
                *self.additional_checks,
            ]}
        if resource == f"commits/{self.head}/status?per_page=100&page=1":
            states = {row["state"] for row in self.statuses}
            state = "failure" if states & {"failure", "error"} else "pending" if not states or "pending" in states else "success"
            return {"state": state, "total_count": len(self.statuses), "statuses": self.statuses}
        if resource == "pulls/17":
            return self.pr()
        if resource == "pulls/17/files?per_page=100&page=1":
            self.file_requests += 1
            if self.change_during_files:
                self.head = "d" * 40
                self.change_during_files = False
            return [{"filename": "src/result.ts", "status": "modified",
                     "additions": 1, "deletions": 1, "patch": self.patch}]
        raise AssertionError(resource)


class GitHubWorkflowTests(unittest.TestCase):
    def test_network_error_reports_cause(self):
        import socket
        from unittest.mock import patch
        from urllib.error import URLError
        from threadwake.github.poll import github_get
        with patch("threadwake.github.poll.urlopen", side_effect=URLError(socket.gaierror(11001, "lookup failed"))):
            with self.assertRaisesRegex(OSError, "DNS lookup failed.*11001"):
                github_get(REPO, "pulls")

    def test_same_revision_and_ci_reuse_event_id_after_restart(self):
        from threadwake.github.poll import poll
        fixture = GitHubFixture()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            first, errors = poll(REPO, folder, fixture.get)
            self.assertEqual(errors, [])
            again, errors = poll(REPO, folder, fixture.get)
            self.assertEqual(first[0]["id"], again[0]["id"])
            self.assertEqual(first[0]["subject"], f"{REPO}#17")
            self.assertEqual(fixture.file_requests, 1)
            snapshot = json.loads((folder / first[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["ci"]["state"], "pending")
            self.assertEqual(snapshot["pr"]["head"], HEAD)

    def test_ci_transition_and_new_commit_generate_distinct_observations(self):
        from threadwake.github.poll import poll
        fixture = GitHubFixture()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            pending, _ = poll(REPO, folder, fixture.get)
            fixture.status, fixture.conclusion = "completed", "success"
            passed, _ = poll(REPO, folder, fixture.get)
            snapshot = json.loads((folder / passed[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["ci"]["state"], "passed")
            self.assertNotEqual(pending[0]["id"], passed[0]["id"])
            self.assertEqual(fixture.file_requests, 1)
            fixture.head = "c" * 40
            new, _ = poll(REPO, folder, fixture.get)
            self.assertNotEqual(passed[0]["id"], new[0]["id"])
            self.assertEqual(fixture.file_requests, 2)

    def test_failed_list_cannot_close_prior_pr_and_real_closure_updates_it(self):
        from threadwake.github.poll import poll
        fixture = GitHubFixture()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            original, _ = poll(REPO, folder, fixture.get)
            fixture.fail_list = True
            events, errors = poll(REPO, folder, fixture.get)
            self.assertEqual(events, [])
            self.assertTrue(errors)
            latest = folder / "latest-pr-17.json"
            self.assertEqual(json.loads(latest.read_text())["snapshot"], original[0]["detail"])
            fixture.fail_list = False

            def shifted_page(resource):
                if resource.startswith("pulls?"):
                    return []
                return fixture.get(resource)

            omitted, errors = poll(REPO, folder, shifted_page)
            self.assertEqual((omitted, errors), ([], []))
            self.assertEqual(json.loads(latest.read_text())["snapshot"], original[0]["detail"])
            fixture.open = False
            closed, _ = poll(REPO, folder, fixture.get)
            self.assertEqual(closed[0]["type"], "github.pr.observed")
            snapshot = json.loads((folder / closed[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["state"], "unavailable")
            self.assertNotEqual(original[0]["id"], closed[0]["id"])

    def test_ci_pass_does_not_imply_complete_review_evidence(self):
        from threadwake.github.poll import poll
        fixture = GitHubFixture()
        fixture.status, fixture.conclusion = "completed", "success"
        fixture.patch = None
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            events, _ = poll(REPO, folder, fixture.get)
            snapshot = json.loads((folder / events[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["ci"]["state"], "passed")
            self.assertFalse(snapshot["coverage"]["complete"])

    def test_new_closures_are_offered_before_the_retry_backlog(self):
        from threadwake.github.poll import poll

        fixture = GitHubFixture()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            observed = datetime.now(timezone.utc).isoformat()
            for number in range(1000, 1100):
                item = {"state": "unavailable", "snapshot": f"old-{number}.json",
                        "observed_at": observed, "event_id": f"old-{number}"}
                (folder / f"latest-pr-{number}.json").write_text(json.dumps(item), encoding="utf-8")
            poll(REPO, folder, fixture.get)
            fixture.open = False
            events, errors = poll(REPO, folder, fixture.get)
            self.assertEqual(errors, [])
            self.assertEqual(len(events), 100)
            self.assertEqual(events[0]["subject"], f"{REPO}#17")
            self.assertEqual(events[0]["summary"], "PR #17: unavailable")

    def test_missing_checks_and_failed_checks_are_never_passed(self):
        from threadwake.github.poll import poll
        fixture = GitHubFixture()
        fixture.no_checks = True
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            events, _ = poll(REPO, folder, fixture.get)
            snapshot = json.loads((folder / events[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["ci"]["state"], "missing")
            fixture.no_checks = False
            fixture.status, fixture.conclusion = "completed", "failure"
            events, _ = poll(REPO, folder, fixture.get)
            snapshot = json.loads((folder / events[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["ci"]["state"], "failed")

    def test_active_checks_and_commit_statuses_keep_failed_ci_pending(self):
        from threadwake.github.poll import ci_for

        fixture = GitHubFixture()
        fixture.status, fixture.conclusion = "completed", "failure"
        fixture.additional_checks = [{"id": 124, "name": "Integration", "status": "in_progress", "conclusion": None}]
        self.assertEqual(ci_for(fixture.get, HEAD)["state"], "pending")
        fixture.additional_checks = []
        fixture.statuses = [{"context": "lint", "state": "failure"}, {"context": "integration", "state": "pending"}]
        self.assertEqual(ci_for(fixture.get, HEAD)["state"], "pending")
        fixture.statuses[1]["state"] = "success"
        self.assertEqual(ci_for(fixture.get, HEAD)["state"], "failed")

    def test_pr_moving_during_collection_does_not_publish_mismatched_diff(self):
        from threadwake.github.poll import poll
        fixture = GitHubFixture()
        fixture.change_during_files = True
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            events, errors = poll(REPO, folder, fixture.get)
            self.assertEqual(events, [])
            self.assertTrue(errors)
            self.assertFalse((folder / "latest-pr-17.json").exists())
            events, errors = poll(REPO, folder, fixture.get)
            self.assertEqual(errors, [])
            snapshot = json.loads((folder / events[0]["detail"]).read_text(encoding="utf-8"))
            self.assertEqual(snapshot["pr"]["head"], "d" * 40)

    def test_setup_registers_scheduled_poll_and_routes_review_in_real_kernel(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            home = base / "profile"
            workspace = base / "public-pr-data"
            env = dict(os.environ, THREADWAKE_LOOP_HOME=str(home), PYTHONIOENCODING="utf-8")
            bin_dir = base / "bin"
            bin_dir.mkdir()
            shim = bin_dir / ("codex.cmd" if os.name == "nt" else "codex")
            shim.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n")
            shim.chmod(0o755)
            env["PATH"] = str(bin_dir) + os.pathsep + env["PATH"]

            def cli(*args):
                return subprocess.run([sys.executable, ROOT / "threadwake.py", "loop", *args],
                                      cwd=ROOT, env=env, check=True, capture_output=True)

            cli("github", "setup", REPO, "--data-dir", str(workspace))
            path = home / "rules.json"
            before = path.read_bytes()
            cli("github", "setup", REPO, "--data-dir", str(workspace))
            self.assertEqual(path.read_bytes(), before)
            subprocess.run(["node", "--disable-warning=ExperimentalWarning",
                            ROOT / "tests" / "github-roundtrip.mjs", home, REPO], check=True)
