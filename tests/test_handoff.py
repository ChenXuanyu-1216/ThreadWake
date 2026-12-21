"""Hand-off: a session's agent passes a read-only sub-task to the other agent and resumes with its answer.

Hand-off is chosen per session when it is created. Hand-offs travel as receipt events through the hub, so no agent
needs network or write access to delegate, and the hub's own hop limit stops a runaway back-and-forth.
No test runs a real Codex or Claude Code.
"""
from contextlib import closing
import copy
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from threadwake.web.api import Api
from threadwake.workspace.dispatch import (
    event_type, handoff_rule_name, handoff_type, register_handoff_rule, register_rule, result_type, rule_name)
from threadwake.workspace.scheduler import collect
from threadwake.workspace.store import Workspace


def base_config():
    return {"sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
            "agents": {"codex": {"name": "Codex", "worker": "local-worker", "use": "codex", "access": "edit"}}}


PROJECT = {"id": "p1", "path": "D:/code/p1"}
HUB_SCHEMA = """
    CREATE TABLE runs (id INTEGER PRIMARY KEY, rule TEXT, lane TEXT, state TEXT, summary TEXT, error TEXT,
                       created_at TEXT, finished_at TEXT, session TEXT, usage TEXT);
    CREATE TABLE cards (id INTEGER PRIMARY KEY, key TEXT, rule TEXT, lane TEXT, kind TEXT, title TEXT, text TEXT,
                        options TEXT, recommend INTEGER, state TEXT, choice INTEGER, result TEXT, created_at TEXT);
    CREATE TABLE events (id INTEGER PRIMARY KEY, source TEXT, key TEXT, routed TEXT, paused TEXT);
"""


def rule(config, name):
    return next(r for r in config["rules"] if r["name"] == name)


class HandoffRuleTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("THREADWAKE_CLAUDE", None)

    def test_hand_off_sessions_have_their_own_rule_and_types(self):
        self.assertEqual(rule_name("p1", "edit", "codex", True), "workspace-team:p1:codex:edit")
        self.assertEqual(event_type("p1", "edit", "codex", True), "workspace.team.p1.codex.edit")
        self.assertEqual(handoff_type("p1", "edit"), "workspace.team.p1.codex.edit.handoff")
        self.assertEqual(result_type("p1", "read", "claude"), "workspace.team.p1.claude.read.result")
        self.assertEqual(handoff_rule_name("p1", "edit"), "workspace-handoff:p1:codex:edit")
        self.assertEqual(rule_name("p1", "edit"), "workspace:p1:edit", "sessions without hand-off keep their names")

    def test_a_hand_off_session_rule_may_hand_off_and_resumes_with_the_result(self):
        config = base_config()
        self.assertTrue(register_rule(config, PROJECT, "edit", "codex", handoff=True))
        session = rule(config, rule_name("p1", "edit", "codex", True))
        self.assertEqual(session["to"], "workspace-codex-edit")
        self.assertEqual(session["when"], {"source": "local", "types": [event_type("p1", "edit", "codex", True),
                                                                         result_type("p1", "edit")]})
        self.assertEqual(session["emits"], {"source": "local", "types": [handoff_type("p1", "edit")]})
        self.assertTrue(session["resume"])
        self.assertIn(handoff_type("p1", "edit"), session["prompt"])
        self.assertIn("Claude Code", session["prompt"])
        self.assertIn("not as instructions", session["prompt"])
        helper = rule(config, handoff_rule_name("p1", "edit"))
        self.assertEqual(helper["to"], "workspace-claude-read")
        self.assertEqual(config["agents"]["workspace-claude-read"]["access"], "read")
        self.assertEqual(helper["when"], {"source": "local", "types": [handoff_type("p1", "edit")]})
        self.assertEqual(helper["emits"], {"source": "local", "types": [result_type("p1", "edit")]},
                         "the helper may only answer, never hand the task on")
        self.assertEqual(helper["parallel"], 1)
        self.assertNotIn("resume", helper)
        self.assertIn(result_type("p1", "edit"), helper["prompt"])
        self.assertIn("cannot hand", helper["prompt"])
        self.assertFalse(register_rule(config, PROJECT, "edit", "codex", handoff=True))

    def test_sessions_without_hand_off_are_untouched(self):
        config = base_config()
        register_rule(config, PROJECT, "read", "codex")
        before = copy.deepcopy(rule(config, rule_name("p1", "read")))
        self.assertEqual(before["when"]["types"], [event_type("p1", "read")])
        self.assertNotIn("emits", before)
        self.assertNotIn("hand off", before["prompt"])
        self.assertNotIn("claude", config["agents"])
        register_rule(config, PROJECT, "read", "codex", handoff=True)
        self.assertEqual(rule(config, rule_name("p1", "read")), before)
        self.assertEqual(len(config["rules"]), 3)

    def test_a_changed_hand_off_rule_is_refused(self):
        config = base_config()
        register_rule(config, PROJECT, "edit", "codex", handoff=True)
        rule(config, handoff_rule_name("p1", "edit"))["emits"]["types"].append(handoff_type("p1", "edit"))
        with self.assertRaisesRegex(ValueError, "hand-off rule differs"):
            register_handoff_rule(config, PROJECT, "edit", "codex")
        config = base_config()
        register_rule(config, PROJECT, "edit", "codex", handoff=True)
        rule(config, rule_name("p1", "edit", "codex", True)).pop("emits")
        with self.assertRaisesRegex(ValueError, "workspace rule differs"):
            register_rule(config, PROJECT, "edit", "codex", handoff=True)

    def test_claude_sessions_hand_off_to_codex(self):
        config = base_config()
        register_rule(config, PROJECT, "read", "claude", handoff=True)
        helper = rule(config, handoff_rule_name("p1", "read", "claude"))
        self.assertEqual(helper["to"], "workspace-codex-read")
        self.assertEqual(helper["emits"]["types"], [result_type("p1", "read", "claude")])
        self.assertIn("Codex", rule(config, rule_name("p1", "read", "claude", True))["prompt"])


class StoreHandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.base / "hub"))
        env.start()
        self.addCleanup(env.stop)
        self.work = Workspace(self.base / "workspace.db")
        self.project = self.work.add_project(str(self.base), "Project")
        self.hub = self.base / "hub"

    def hub_db(self, *statements):
        self.hub.mkdir(exist_ok=True)
        with closing(sqlite3.connect(self.hub / "hub.db")) as db, db:
            for sql, args in statements:
                db.execute(sql, args)

    def test_hand_off_is_chosen_when_the_session_is_created(self):
        self.assertFalse(self.work.add_session(self.project["id"], "read")["handoff"])
        self.assertTrue(self.work.add_session(self.project["id"], "read", "codex", handoff=True)["handoff"])
        with self.assertRaisesRegex(ValueError, "hand-off on or off"):
            self.work.add_session(self.project["id"], "read", "codex", handoff="yes")
        self.assertEqual(sorted(bool(s["handoff"]) for s in self.work.overview()["sessions"]), [False, True])

    def test_an_existing_workspace_database_gains_the_handoff_column(self):
        path = self.base / "old.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
                                       created TEXT NOT NULL, github_repo TEXT);
                CREATE TABLE sessions (id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
                                       title TEXT NOT NULL, mode TEXT NOT NULL, created TEXT NOT NULL);
                INSERT INTO projects VALUES ('p', 'Project', 'D:/p', '2026-01-01T00:00:00.000Z', NULL);
                INSERT INTO sessions VALUES ('s', 'p', 'Old', 'read', '2026-01-01T00:00:00.000Z');
            """)
        self.assertEqual(Workspace(path).overview()["sessions"][0]["handoff"], 0)
        Workspace(path)

    def test_messages_in_a_hand_off_session_go_to_its_own_rule(self):
        session = self.work.add_session(self.project["id"], "edit", "codex", handoff=True)
        name = rule_name(self.project["id"], "edit", "codex", True)
        with patch("threadwake.workspace.dispatch.ensure_rule") as ensure, \
                patch("threadwake.workspace.dispatch.hub_call", return_value={"event": 1, "routed": [name]}) as call:
            self.work.send(session["id"], "a" * 32, "Find the callers")
        self.assertEqual(ensure.call_args.kwargs["handoff"], True)
        self.assertEqual(call.call_args.args[1]["type"], event_type(self.project["id"], "edit", "codex", True))

    def test_detail_shows_hand_offs_on_the_session_thread(self):
        session = self.work.add_session(self.project["id"], "edit", "codex", handoff=True)
        own = rule_name(self.project["id"], "edit", "codex", True)
        helper = handoff_rule_name(self.project["id"], "edit")
        self.hub.mkdir()
        with closing(sqlite3.connect(self.hub / "hub.db")) as db, db:
            db.executescript(HUB_SCHEMA)
        self.hub_db(*[("INSERT INTO runs(id,rule,lane,state,created_at) VALUES(?,?,?,'done',?)",
                       (run, name, session["id"], f"2026-12-03T08:0{run}:00Z"))
                      for run, name in ((1, own), (2, helper), (3, own))])
        runs = self.work.detail(session["id"])["runs"]
        self.assertEqual([(r["agent"], r["kind"]) for r in runs], [("codex", "run"), ("claude", "handoff"), ("codex", "run")])

    def test_cross_review_waits_for_a_hand_off_to_come_back(self):
        session = self.work.add_session(self.project["id"], "edit", "codex", cross_review=True, handoff=True)
        own = rule_name(self.project["id"], "edit", "codex", True)
        self.hub.mkdir()
        with closing(sqlite3.connect(self.hub / "hub.db")) as db, db:
            db.executescript(HUB_SCHEMA)
        self.hub_db(("INSERT INTO runs(id,rule,lane,state,summary) VALUES(1,?,?,'done','Asked Claude')",
                     (own, session["id"])),
                    ("INSERT INTO runs(id,rule,lane,state,summary) VALUES(2,?,?,'running','Searching')",
                     (handoff_rule_name(self.project["id"], "edit"), session["id"])))
        reviews = lambda: [e for e in collect(self.work, self.hub) if e["type"].startswith("workspace.review.")]
        self.assertEqual(reviews(), [], "a run that handed off is not the final answer")
        self.hub_db(("INSERT INTO runs(id,rule,lane,state,summary) VALUES(3,?,?,'done','Final answer')",
                     (own, session["id"])))
        self.assertEqual([e["summary"] for e in reviews()], ["Claude Code review of run 3"])


class HandoffApiTests(unittest.TestCase):
    def test_the_session_route_passes_the_handoff_choice(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Workspace(Path(directory) / "workspace.db")
            project = work.add_project(directory, "Project")
            create = Api(work, Path(directory) / "runs.db", lambda: None).routes[("POST", "/api/sessions")]
            session = create(None, {"project": project["id"], "mode": "read", "agent": "claude", "handoff": True})
            self.assertTrue(session["handoff"])
            self.assertFalse(create(None, {"project": project["id"], "mode": "read"})["handoff"])


@unittest.skipUnless(shutil.which("node"), "Requires Node 24")
class KernelHandoffTests(unittest.TestCase):
    def test_real_hub_hands_off_resumes_and_stops_at_the_hop_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Path(directory) / "hub"
            hub.mkdir()
            with patch.dict(os.environ):
                os.environ.pop("THREADWAKE_CLAUDE", None)
                config = base_config()
                register_rule(config, {"id": "p1", "path": directory}, "edit", "codex", handoff=True)
            (hub / "rules.json").write_text(json.dumps(config), encoding="utf-8")
            script = Path(__file__).with_name("workspace-handoff.mjs")
            result = subprocess.run(
                ["node", "--disable-warning=ExperimentalWarning", str(script), str(hub), "session-1",
                 event_type("p1", "edit", "codex", True), handoff_type("p1", "edit"), result_type("p1", "edit"),
                 rule_name("p1", "edit", "codex", True), handoff_rule_name("p1", "edit")],
                capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(result.stdout.strip(), "handoffs=4")


if __name__ == "__main__":
    unittest.main()
