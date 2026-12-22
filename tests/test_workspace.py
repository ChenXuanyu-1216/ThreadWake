import json
import io
import os
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from threadwake.workspace.dispatch import event_type, register_rule, rule_name
from threadwake.workspace.store import Workspace
from threadwake.web.api import Api
from threadwake.web.server import Handler


class WorkspaceTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Requires Node 24")
    def test_scheduled_tasks_route_in_batches_and_acknowledge_only_queued_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            hub = base / "hub"
            hub.mkdir()
            (hub / "rules.json").write_text(json.dumps({
                "sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
                "agents": {"codex": {"name": "Codex", "worker": "local-worker", "use": "codex", "access": "edit"}},
            }), encoding="utf-8")
            with patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(hub)):
                store = Workspace(base / "workspace.db")
                project = store.add_project(str(base), "Project")
                task = {"project": project["id"], "title": "Report", "prompt": "Summarize results", "mode": "read",
                        "start": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(), "interval": 0}
                with patch("threadwake.workspace.dispatch.wait_rule"):
                    once = store.schedule(task)
                    recurring = store.schedule(dict(task, interval=1440))
                    paused = store.schedule(dict(task, mode="edit"))
                    long_tasks = [store.schedule(dict(task, prompt="😀" * 4000)) for _ in range(24)]
                script = Path(__file__).with_name("workspace-scheduler.mjs")
                result = subprocess.run(["node", "--disable-warning=ExperimentalWarning", str(script),
                                         str(hub), once["session"], recurring["session"], paused["session"],
                                         rule_name(project["id"], "edit"), *(row["session"] for row in long_tasks)],
                                        capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)
                schedules = {row["id"]: row for row in store.overview()["schedules"]}
                self.assertEqual(schedules[once["id"]]["state"], "finished")
                self.assertEqual(schedules[paused["id"]]["state"], "failed")
                self.assertGreater(schedules[recurring["id"]]["next_at"], datetime.now(timezone.utc).isoformat())
                for scheduled in (once, recurring):
                    detail = store.detail(scheduled["session"])
                    self.assertEqual([row["state"] for row in detail["messages"]], ["sent"])
                    self.assertEqual([row["state"] for row in detail["runs"]], ["done"])
                detail = store.detail(paused["session"])
                self.assertEqual([row["state"] for row in detail["messages"]], ["failed"])
                self.assertIn("paused", detail["messages"][0]["error"])
                self.assertEqual(detail["runs"], [])

    def test_a_database_from_a_later_version_still_works(self):
        # A later version may add columns. Going back to this one must not stop new sessions, tasks or messages.
        with tempfile.TemporaryDirectory() as directory:
            store = Workspace(Path(directory) / "workspace.db")
            with closing(store.connect()) as db, db:
                tables = [row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
                for table in tables:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN from_a_later_version TEXT")
            self.assertIn("messages", tables)
            project = store.add_project(directory, "Project")
            session = store.add_session(project["id"], "read")
            with patch("threadwake.workspace.store.ensure_rule"), patch("threadwake.workspace.store.ensure_scheduler"), \
                    patch("threadwake.workspace.store.dispatch", return_value=5):
                store.schedule({"project": project["id"], "title": "Report", "prompt": "Summarize", "mode": "read",
                                "start": "2030-01-01T08:00:00Z", "interval": 0})
                self.assertEqual(store.send(session["id"], "a" * 32, "Hello")["state"], "sent")
            self.assertEqual(len(store.overview()["sessions"]), 2)

    def test_every_insert_names_its_columns(self):
        root = Path(__file__).resolve().parents[1] / "threadwake"
        unnamed = [f"{path.name}: {match[0]}" for path in root.rglob("*.py")
                   for match in re.finditer(r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+\w+\s+VALUES", path.read_text(encoding="utf-8"))]
        self.assertEqual(unnamed, [], "an insert without column names breaks once a later version adds a column")

    def test_github_lists_repositories_as_the_active_account(self):
        from threadwake.github.account import account

        with patch("threadwake.github.account.executable", return_value="gh"), patch("threadwake.github.account.gh_json", side_effect=[
            {"login": "alex", "name": "Alex"},
            [[{"name": "notes", "full_name": "alex/notes", "private": True}],
             [{"name": "shared", "full_name": "team/shared", "private": False}]],
        ]):
            result = account()
        self.assertEqual((result["status"], result["login"], result["name"]), ("connected", "alex", "Alex"))
        self.assertEqual([row["full_name"] for row in result["repositories"]], ["alex/notes", "team/shared"])

    @unittest.skipUnless(shutil.which("git"), "Requires Git")
    def test_refreshing_local_checkout_clears_a_removed_github_origin(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, GIT_CONFIG_COUNT="0"):
            base = Path(directory)
            subprocess.run(["git", "init", "--quiet", directory], check=True)
            subprocess.run(["git", "-C", directory, "remote", "add", "origin", "https://github.com/team/shared.git"], check=True)
            store = Workspace(base / "workspace.db")
            project = store.add_project(directory, "Shared", "team/shared")
            session = store.add_session(project["id"], "read")
            subprocess.run(["git", "-C", directory, "remote", "remove", "origin"], check=True)
            updated = store.add_project(directory, "Shared")
            self.assertEqual(updated["id"], project["id"])
            self.assertIsNone(updated["github_repo"])
            self.assertEqual(store.detail(session["id"])["project"], updated)

    def test_http_actions_require_local_origin_and_token(self):
        class Stream:
            def __init__(self, request):
                self.input = io.BytesIO(request)
                self.output = bytearray()

            def makefile(self, *_args):
                return self.input

            def sendall(self, data):
                self.output.extend(data)

        with tempfile.TemporaryDirectory() as directory:
            work = Workspace(Path(directory) / "workspace.db")
            server = SimpleNamespace(workspace=work, token="test-token", origin="http://127.0.0.1:8766", assets={},
                                     api=Api(work, Path(directory) / "runs.db", lambda: None))
            body = json.dumps({"path": directory}).encode()

            def request(origin, token):
                headers = (f"POST /api/projects HTTP/1.1\r\nHost: 127.0.0.1:8766\r\n"
                           f"Origin: {origin}\r\nX-Threadwake-Token: {token}\r\n"
                           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
                           "Connection: close\r\n\r\n").encode()
                stream = Stream(headers + body)
                Handler(stream, ("127.0.0.1", 10000), server)
                return bytes(stream.output)

            self.assertIn(b"403", request("https://example.com", "test-token").splitlines()[0])
            self.assertIn(b"403", request(server.origin, "wrong").splitlines()[0])
            self.assertEqual(work.overview()["projects"], [])
            self.assertIn(b"200", request(server.origin, "test-token").splitlines()[0])
            self.assertEqual(len(work.overview()["projects"]), 1)

    def test_local_folder_sessions_and_idempotent_message_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(base / "hub")):
                work = Workspace(base / "workspace.db")
                folder = base / "research"
                folder.mkdir()
                project = work.add_project(str(folder), "Research")
                self.assertEqual(project, work.add_project(str(folder), "Duplicate"))
                session = work.add_session(project["id"], "read")
                with patch("threadwake.workspace.store.dispatch", side_effect=ValueError("offline")):
                    with self.assertRaisesRegex(ValueError, "offline"):
                        work.send(session["id"], "a" * 32, "Study the data")
                self.assertEqual(work.detail(session["id"])["messages"][0]["state"], "failed")
                with patch("threadwake.workspace.store.dispatch", return_value=42) as send:
                    work.send(session["id"], "a" * 32, "Study the data")
                    work.send(session["id"], "a" * 32, "Study the data")
                    self.assertEqual(send.call_count, 1)
                reopened = Workspace(base / "workspace.db")
                self.assertEqual(reopened.detail(session["id"])["messages"][0]["event"], 42)
                self.assertEqual(reopened.overview()["sessions"][0]["title"], "Study the data")

    @unittest.skipUnless(shutil.which("node"), "Requires Node 24")
    def test_real_hub_routes_and_resumes_independent_workspace_lanes(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            hub = base / "hub"
            hub.mkdir()
            with patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(hub)):
                store = Workspace(base / "workspace.db")
                project = store.add_project(str(base), "Project")
                session = store.add_session(project["id"], "read")
                other = store.add_session(project["id"], "read")
                config = {"sources": {"local": {"name": "Local"}},
                          "agents": {"codex": {"name": "Codex", "worker": "local-worker", "use": "codex", "access": "edit"}},
                          "channels": {}, "rules": []}
                self.assertTrue(register_rule(config, project, "read"))
                self.assertFalse(register_rule(config, project, "read"))
                (hub / "rules.json").write_text(json.dumps(config), encoding="utf-8")
                script = Path(__file__).with_name("workspace-roundtrip.mjs")
                result = subprocess.run(["node", "--disable-warning=ExperimentalWarning", str(script),
                                         str(hub), rule_name(project["id"], "read"), event_type(project["id"], "read"),
                                         session["id"], other["id"]], capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)
                detail = store.detail(session["id"])
                self.assertEqual(len(detail["runs"]), 3)
                self.assertEqual(detail["cards"][0]["state"], "done")
                self.assertEqual(len(store.detail(other["id"])["runs"]), 1)
