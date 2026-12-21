"""Claude Code beside Codex: availability, evidence parsing, per-session agent and its routes.

No test here runs the real `claude` program or contacts Anthropic. Claude Code is replaced by small
fixture programs and hand-written logs in its `stream-json` output format.
"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from threadwake.hub import claude, codex
from threadwake.hub.evidence import read_turns
from threadwake.web.server import Server
from threadwake.workspace.dispatch import event_type, register_rule, rule_name
from threadwake.workspace.scheduler import collect
from threadwake.workspace.store import Workspace


def fake(stdout, code=0):
    """A command line that prints `stdout` and exits with `code`, standing in for `claude`."""
    return [sys.executable, "-c", f"import sys; sys.stdout.write({stdout!r}); sys.exit({code})"]


def base_config(**agents):
    return {"sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
            "agents": {"codex": {"name": "Codex", "worker": "local-worker", "use": "codex", "access": "edit"},
                       **agents}}


class AvailabilityTests(unittest.TestCase):
    def test_codex_checks_login_without_returning_account_details(self):
        self.assertEqual(codex.check(None)["state"], "missing")
        self.assertEqual(codex.check(fake("Not logged in", 1))["state"], "signed_out")
        self.assertEqual(codex.check(fake("unexpected failure", 2))["state"], "unavailable")
        result = codex.check(fake("Logged in as someone@example.com"))
        self.assertEqual(result["state"], "ready")
        self.assertNotIn("someone", str(result))

    def test_timeout_is_not_a_missing_installation(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("status", 20)):
            for agent in (codex, claude):
                self.assertEqual(agent.check(["tool"])["state"], "unavailable")

    def test_check_reports_missing_signed_out_and_ready(self):
        self.assertEqual(claude.check(None)["state"], "missing")
        self.assertEqual(claude.check([str(Path(tempfile.gettempdir()) / "no-such-claude.exe")])["state"], "missing")
        self.assertEqual(claude.check(fake('{"loggedIn": false}', 1))["state"], "signed_out")
        self.assertEqual(claude.check(fake("not json"))["state"], "signed_out")
        self.assertEqual(claude.check(fake('{"loggedIn": true, "email": "someone@example.com"}'))["state"], "ready")

    def test_check_never_returns_the_programs_output(self):
        result = claude.check(fake('{"loggedIn": true, "email": "someone@example.com"}'))
        self.assertNotIn("someone@example.com", json.dumps(result))

    def test_locate_prefers_the_configured_program(self):
        with patch.dict(os.environ, THREADWAKE_CLAUDE="C:/tools/claude.exe"):
            self.assertEqual(claude.locate(), ["C:/tools/claude.exe"])
        with patch.dict(os.environ, {}, clear=False), patch("threadwake.hub.claude.shutil.which", return_value=None):
            os.environ.pop("THREADWAKE_CLAUDE", None)
            self.assertIsNone(claude.locate())

    def test_availability_checks_in_the_background_and_caches(self):
        calls = []
        gate = threading.Event()

        def slow_check():
            calls.append(1)
            gate.wait(5)
            return {"state": "ready", "message": "Claude Code is ready."}

        available = claude.Availability(slow_check, ttl=60)
        self.assertEqual(available.get()["state"], "checking")
        self.assertEqual(available.get()["state"], "checking")
        gate.set()
        available.join()
        self.assertEqual(available.get()["state"], "ready")
        self.assertEqual(len(calls), 1)


class ClaudeEvidenceTests(unittest.TestCase):
    def test_reads_claude_stream_json_commands_and_final_answer(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            folder = home / "worker" / "runs" / "7-1"
            folder.mkdir(parents=True)
            lines = [
                {"type": "system", "subtype": "init", "session_id": "claude-session"},
                {"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "Checking."},
                    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git status"}},
                    {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "npm test"}},
                    {"type": "tool_use", "id": "t3", "name": "Read", "input": {"file_path": "README.md"}}]}},
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "clean"},
                    {"type": "tool_result", "tool_use_id": "t2", "is_error": True, "content": "1 failed"}]}},
                {"type": "result", "subtype": "success", "is_error": False, "result": "All done.",
                 "session_id": "claude-session"},
            ]
            (folder / "stdout-1.log").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
            (folder / "exit-1").write_text("0")
            turn = read_turns(home, 7, include_answer=True)["turns"][0]
            self.assertEqual(turn["thread"], "claude-session")
            self.assertEqual(turn["answer"], "All done.")
            self.assertEqual(turn["exit_code"], 0)
            self.assertEqual(turn["commands"], [
                {"command": "git status", "exit_code": None, "failed": False},
                {"command": "npm test", "exit_code": None, "failed": True},
            ])

    def test_a_failed_claude_result_is_not_an_answer(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            folder = home / "worker" / "runs" / "8-1"
            folder.mkdir(parents=True)
            lines = [{"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "Stopped"}]
            (folder / "stdout-1.log").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
            self.assertIsNone(read_turns(home, 8, include_answer=True)["turns"][0]["answer"])


class SessionAgentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.base / "hub"))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("THREADWAKE_CLAUDE", None)

    def test_an_existing_workspace_database_gains_the_agent_column(self):
        path = self.base / "workspace.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
                                       created TEXT NOT NULL, github_repo TEXT);
                CREATE TABLE sessions (id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
                                       title TEXT NOT NULL, mode TEXT NOT NULL, created TEXT NOT NULL);
                INSERT INTO projects VALUES ('p', 'Project', 'D:/p', '2026-01-01T00:00:00.000Z', NULL);
                INSERT INTO sessions VALUES ('s', 'p', 'Old', 'read', '2026-01-01T00:00:00.000Z');
            """)
        work = Workspace(path)
        self.assertEqual(work.overview()["sessions"][0]["agent"], "codex")
        Workspace(path)  # Opening twice does not try to add the column again.

    def test_sessions_record_their_agent_and_reject_unknown_ones(self):
        work = Workspace(self.base / "workspace.db")
        project = work.add_project(str(self.base), "Project")
        self.assertEqual(work.add_session(project["id"], "read")["agent"], "codex")
        session = work.add_session(project["id"], "edit", "claude")
        self.assertEqual((session["agent"], session["mode"]), ("claude", "edit"))
        with self.assertRaisesRegex(ValueError, "Codex or Claude Code"):
            work.add_session(project["id"], "read", "gemini")
        self.assertEqual({row["agent"] for row in work.overview()["sessions"]}, {"codex", "claude"})

    def test_codex_rule_names_are_unchanged(self):
        self.assertEqual(rule_name("p1", "read"), "workspace:p1:read")
        self.assertEqual(event_type("p1", "edit"), "workspace.p1.edit")
        self.assertEqual(rule_name("p1", "read", "codex"), "workspace:p1:read")
        self.assertEqual(rule_name("p1", "read", "claude"), "workspace:p1:claude:read")
        self.assertEqual(event_type("p1", "edit", "claude"), "workspace.p1.claude.edit")

    def test_registering_a_claude_rule_adds_claude_agents_from_the_codex_worker(self):
        config = base_config()
        project = {"id": "p1", "path": "D:/code/p1"}
        self.assertTrue(register_rule(config, project, "read", "claude"))
        self.assertFalse(register_rule(config, project, "read", "claude"))
        self.assertEqual(config["agents"]["claude"],
                         {"name": "Claude Code", "worker": "local-worker", "use": "claude", "access": "edit"})
        agent = config["agents"]["workspace-claude-read"]
        self.assertEqual((agent["use"], agent["access"], agent["worker"]), ("claude", "read", "local-worker"))
        rule = next(r for r in config["rules"] if r["name"] == "workspace:p1:claude:read")
        self.assertEqual(rule["to"], "workspace-claude-read")
        self.assertEqual(rule["when"], {"source": "local", "types": ["workspace.p1.claude.read"]})
        self.assertIn("Claude Code", rule["prompt"])
        self.assertNotIn("Codex workspace assistant", rule["prompt"])
        register_rule(config, project, "read")
        codex = next(r for r in config["rules"] if r["name"] == "workspace:p1:read")
        self.assertEqual(codex["to"], "workspace-codex-read")
        self.assertIn("Codex workspace assistant", codex["prompt"])

    def test_a_configured_claude_program_is_kept_on_the_base_agent(self):
        config = base_config()
        with patch.dict(os.environ, THREADWAKE_CLAUDE="C:/tools/claude-launcher.cmd"):
            register_rule(config, {"id": "p1", "path": "D:/code/p1"}, "edit", "claude")
        self.assertEqual(config["agents"]["claude"]["program"], "C:/tools/claude-launcher.cmd")

    def test_a_foreign_claude_agent_is_not_overwritten(self):
        config = base_config(claude={"name": "Mine", "worker": "local-worker", "use": "command", "command": ["x"]})
        with self.assertRaisesRegex(ValueError, "agent named claude"):
            register_rule(config, {"id": "p1", "path": "D:/code/p1"}, "read", "claude")
        self.assertEqual(config["rules"], [])

    def test_scheduled_claude_tasks_route_to_the_claude_rule(self):
        hub = self.base / "hub"
        hub.mkdir()
        with closing(sqlite3.connect(hub / "hub.db")) as db, db:
            db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, source TEXT, key TEXT, routed TEXT, paused TEXT)")
        work = Workspace(self.base / "workspace.db")
        project = work.add_project(str(self.base), "Project")
        task = {"project": project["id"], "title": "Report", "prompt": "Summarize", "mode": "read", "agent": "claude",
                "start": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), "interval": 0}
        with patch("threadwake.workspace.store.ensure_rule") as ensure, \
                patch("threadwake.workspace.store.ensure_scheduler"):
            scheduled = work.schedule(task)
            with self.assertRaisesRegex(ValueError, "Codex or Claude Code"):
                work.schedule(dict(task, agent="gemini"))
        self.assertEqual(ensure.call_args.args[1:], ("read", "claude"))
        self.assertEqual(work.overview()["schedules"][0]["agent"], "claude")
        events = collect(work, hub)
        self.assertEqual([(e["type"], e["subject"]) for e in events],
                         [(event_type(project["id"], "read", "claude"), scheduled["session"])])

    def test_dispatch_sends_claude_messages_to_the_claude_rule(self):
        work = Workspace(self.base / "workspace.db")
        project = work.add_project(str(self.base), "Project")
        session = work.add_session(project["id"], "read", "claude")
        routed = {"event": 5, "routed": [rule_name(project["id"], "read", "claude")]}
        with patch("threadwake.workspace.dispatch.ensure_rule") as ensure, \
                patch("threadwake.workspace.dispatch.hub_call", return_value=routed) as hub:
            work.send(session["id"], "b" * 32, "Explain the layout")
        self.assertEqual(ensure.call_args.args[1:], ("read", "claude"))
        self.assertEqual(hub.call_args.args[1]["type"], event_type(project["id"], "read", "claude"))

    @unittest.skipUnless(shutil.which("node"), "Requires Node 24")
    def test_real_hub_routes_and_resumes_a_claude_session(self):
        hub = self.base / "hub"
        hub.mkdir()
        store = Workspace(self.base / "workspace.db")
        project = store.add_project(str(self.base), "Project")
        session = store.add_session(project["id"], "read", "claude")
        other = store.add_session(project["id"], "read", "claude")
        codex = store.add_session(project["id"], "read")
        config = base_config()
        register_rule(config, project, "read", "claude")
        register_rule(config, project, "read")
        (hub / "rules.json").write_text(json.dumps(config), encoding="utf-8")
        script = Path(__file__).with_name("workspace-roundtrip.mjs")
        result = subprocess.run(["node", "--disable-warning=ExperimentalWarning", str(script), str(hub),
                                 rule_name(project["id"], "read", "claude"), event_type(project["id"], "read", "claude"),
                                 session["id"], other["id"], "claude"], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        detail = store.detail(session["id"])
        self.assertEqual(len(detail["runs"]), 3)
        self.assertEqual({run["agent"] for run in detail["runs"]}, {"claude"})
        self.assertEqual(detail["cards"][0]["state"], "done")
        self.assertEqual(store.detail(codex["id"])["runs"], [], "a Codex session does not see Claude runs")


class ClaudeRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.base / "hub"))
        env.start()
        self.addCleanup(env.stop)
        self.server = Server(0, Workspace(self.base / "workspace.db"), self.base / "runs.db")
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None):
        headers = {"X-Threadwake-Token": self.server.token}
        data = None
        if body is not None:
            headers.update({"Content-Type": "application/json", "Origin": self.server.origin})
            data = json.dumps(body).encode()
        request = urllib.request.Request(self.server.origin + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_overview_reports_both_agents_without_a_hub(self):
        agents = {"claude": claude.verdict("ready"), "codex": codex.verdict("signed_out")}
        with patch.object(self.server.api.claude, "get", return_value=agents["claude"]), \
                patch.object(self.server.api.codex, "get", return_value=agents["codex"]):
            _, body = self.call("/api/overview")
        self.assertFalse(body["hub"]["online"])
        self.assertEqual(body["agents"], agents)

    def test_creating_a_claude_session_through_the_api(self):
        folder = self.base / "project"
        folder.mkdir()
        _, project = self.call("/api/projects", {"path": str(folder)})
        code, session = self.call("/api/sessions", {"project": project["id"], "mode": "read", "agent": "claude"})
        self.assertEqual((code, session["agent"]), (200, "claude"))
        code, session = self.call("/api/sessions", {"project": project["id"], "mode": "read"})
        self.assertEqual((code, session["agent"]), (200, "codex"))
        self.assertEqual(self.call("/api/sessions", {"project": project["id"], "mode": "read", "agent": 3})[0], 400)


if __name__ == "__main__":
    unittest.main()
