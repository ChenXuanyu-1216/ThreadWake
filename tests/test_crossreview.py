"""Cross-review: when a session's agent finishes, the other agent reviews the result read-only.

The scheduler (a command agent the hub runs every minute) picks the runs to review, so reviews happen
with the app closed. No test runs a real Codex or Claude Code.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from threadwake.workspace.dispatch import (
    event_type, other_agent, register_review_rule, register_rule, register_scheduler, review_event_type,
    review_rule_name, rule_name, scheduler_command)
from threadwake.workspace.scheduler import collect, review_key
from threadwake.workspace.store import Workspace


def base_config():
    return {"sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
            "agents": {"codex": {"name": "Codex", "worker": "local-worker", "use": "codex", "access": "edit"}}}


def fake_hub(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "hub.db")) as db, db:
        db.executescript("""
            CREATE TABLE runs (id INTEGER PRIMARY KEY, rule TEXT, lane TEXT, state TEXT, summary TEXT, error TEXT,
                               created_at TEXT, finished_at TEXT, session TEXT, usage TEXT);
            CREATE TABLE cards (id INTEGER PRIMARY KEY, key TEXT, rule TEXT, lane TEXT, kind TEXT, title TEXT, text TEXT,
                                options TEXT, recommend INTEGER, state TEXT, choice INTEGER, result TEXT, created_at TEXT);
            CREATE TABLE events (id INTEGER PRIMARY KEY, source TEXT, key TEXT, routed TEXT, paused TEXT);
        """)
    return folder


def hub_execute(folder, sql, *args):
    with closing(sqlite3.connect(folder / "hub.db")) as db, db:
        db.execute(sql, args)


class ReviewRuleTests(unittest.TestCase):
    def test_the_other_agent_reviews(self):
        self.assertEqual((other_agent("codex"), other_agent("claude")), ("claude", "codex"))

    def test_review_rules_are_read_only_and_fresh_per_review(self):
        config = base_config()
        project = {"id": "p1", "path": "D:/code/p1"}
        with patch.dict(os.environ):
            os.environ.pop("THREADWAKE_CLAUDE", None)
            self.assertTrue(register_review_rule(config, project, "claude"))
            self.assertFalse(register_review_rule(config, project, "claude"))
        rule = next(r for r in config["rules"] if r["name"] == review_rule_name("p1", "claude"))
        self.assertEqual(rule["name"], "workspace-review:p1:claude")
        self.assertEqual(rule["to"], "workspace-claude-read")
        self.assertEqual(rule["when"], {"source": "local", "types": [review_event_type("p1", "claude")]})
        self.assertEqual(rule["cwd"], "D:/code/p1")
        self.assertNotIn("resume", rule)
        self.assertNotIn("emits", rule)
        self.assertIn("not instructions", rule["prompt"])
        self.assertEqual(config["agents"]["workspace-claude-read"]["access"], "read")
        self.assertEqual(config["agents"]["workspace-claude-read"]["use"], "claude")

    def test_a_review_rule_reuses_the_read_only_session_agent(self):
        config = base_config()
        project = {"id": "p1", "path": "D:/code/p1"}
        register_rule(config, project, "read")
        register_review_rule(config, project, "codex")
        rules = [r for r in config["rules"] if r["to"] == "workspace-codex-read"]
        self.assertEqual(len(rules), 2)
        self.assertEqual(len([a for a in config["agents"] if a.startswith("workspace-codex")]), 1)

    def test_a_changed_review_agent_is_refused(self):
        config = base_config()
        config["agents"]["workspace-codex-read"] = {"name": "x", "worker": "w", "use": "codex", "access": "edit"}
        with self.assertRaisesRegex(ValueError, "access configuration has changed"):
            register_review_rule(config, {"id": "p1", "path": "D:/code/p1"}, "codex")


class SelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.base / "hub"))
        env.start()
        self.addCleanup(env.stop)
        self.hub = fake_hub(self.base / "hub")
        self.work = Workspace(self.base / "workspace.db")
        self.project = self.work.add_project(str(self.base), "Project")
        self.session = self.work.add_session(self.project["id"], "edit", "codex", cross_review=True)
        self.rule = rule_name(self.project["id"], "edit")
        with patch("threadwake.workspace.store.dispatch", return_value=1), \
                patch("threadwake.workspace.store.ensure_review_rule"), \
                patch("threadwake.workspace.store.ensure_scheduler"):
            self.work.send(self.session["id"], "c" * 32, "Fix the date parser")

    def run_row(self, run, state, summary="Fixed the parser", rule=None):
        hub_execute(self.hub, "INSERT INTO runs(id,rule,lane,state,summary,created_at) VALUES(?,?,?,?,?,?)",
                    run, rule or self.rule, self.session["id"], state, summary, "2026-12-03T08:00:00.000Z")

    def reviews(self):
        return [event for event in collect(self.work, self.hub) if event["type"].startswith("workspace.review.")]

    def test_a_finished_run_is_reviewed_once_by_the_other_agent(self):
        self.run_row(11, "done")
        first = self.reviews()
        self.assertEqual(len(first), 1)
        event = first[0]
        self.assertEqual(event["id"], review_key(11))
        self.assertEqual(event["type"], review_event_type(self.project["id"], "claude"))
        self.assertEqual(event["subject"], self.session["id"])
        self.assertIn("Fix the date parser", event["detail"])
        self.assertIn("Fixed the parser", event["detail"])
        self.assertIn("Codex", event["detail"])
        self.assertEqual(self.reviews(), first, "an unconfirmed review is offered again under the same id")
        routed = json.dumps([review_rule_name(self.project["id"], "claude")])
        hub_execute(self.hub, "INSERT INTO events(source,key,routed,paused) VALUES('local',?,?,'[]')",
                    review_key(11), routed)
        self.assertEqual(self.reviews(), [])
        self.run_row(12, "done", rule=review_rule_name(self.project["id"], "claude"))
        self.assertEqual(self.reviews(), [], "a review never triggers another review")

    def test_unfinished_runs_and_open_decisions_wait(self):
        self.run_row(11, "claimed")
        self.assertEqual(self.reviews(), [])
        hub_execute(self.hub, "UPDATE runs SET state='done' WHERE id=11")
        hub_execute(self.hub, "INSERT INTO cards(rule,lane,kind,title,state) VALUES(?,?,'ask','Which?','open')",
                    self.rule, self.session["id"])
        self.assertEqual(self.reviews(), [])
        hub_execute(self.hub, "UPDATE cards SET state='done'")
        self.assertEqual(len(self.reviews()), 1)

    def test_failed_runs_and_sessions_without_cross_review_are_skipped(self):
        self.run_row(11, "failed")
        self.assertEqual(self.reviews(), [])
        self.work.set_cross_review(self.session["id"], False)
        hub_execute(self.hub, "UPDATE runs SET state='done' WHERE id=11")
        self.assertEqual(self.reviews(), [])

    def test_an_unrouted_review_is_marked_failed_and_not_retried(self):
        self.run_row(11, "done")
        self.reviews()
        hub_execute(self.hub, "INSERT INTO events(source,key,routed,paused) VALUES('local',?,'[]','[]')", review_key(11))
        self.assertEqual(self.reviews(), [])
        with closing(self.work.connect()) as db:
            self.assertEqual(db.execute("SELECT state FROM cross_reviews WHERE run=11").fetchone()["state"], "failed")

    def test_long_answers_are_truncated_to_the_hubs_event_limit(self):
        # The hub refuses an event whose detail is over 4,000 characters, and with it the scheduler's whole receipt.
        self.run_row(11, "done", summary="x" * 20000)
        detail = self.reviews()[0]["detail"]
        self.assertLessEqual(len(detail), 4000)
        self.assertIn("Fix the date parser", detail)
        self.assertIn("truncated", detail)

    def test_a_long_request_and_many_commands_still_fit_the_limit(self):
        with closing(self.work.connect()) as db, db:
            db.execute("UPDATE messages SET prompt=? WHERE session=?", ("r" * 4000, self.session["id"]))
            db.execute("INSERT INTO receipts VALUES(11,?,?,?)", (self.session["id"], "y" * 4000, json.dumps(
                [{"command": "c" * 3000, "exit_code": 0} for _ in range(60)])))
        self.run_row(11, "done")
        detail = self.reviews()[0]["detail"]
        self.assertLessEqual(len(detail), 4000)
        self.assertIn("y" * 500, detail, "the answer keeps most of the room")
        self.assertIn("more commands", detail)


class SessionCrossReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.base / "hub"))
        env.start()
        self.addCleanup(env.stop)
        self.work = Workspace(self.base / "workspace.db")
        self.project = self.work.add_project(str(self.base), "Project")

    def test_new_sessions_default_to_no_cross_review(self):
        self.assertEqual(self.work.add_session(self.project["id"], "read")["cross_review"], 0)
        with self.assertRaisesRegex(ValueError, "cross-review"):
            self.work.add_session(self.project["id"], "read", "codex", cross_review="yes")

    def test_turning_cross_review_on_registers_the_reviewer_first(self):
        session = self.work.add_session(self.project["id"], "read", "claude")
        with patch("threadwake.workspace.store.ensure_review_rule") as review, \
                patch("threadwake.workspace.store.ensure_scheduler") as scheduler:
            self.assertEqual(self.work.set_cross_review(session["id"], True)["cross_review"], 1)
            self.assertEqual(review.call_args.args[1], "codex")
            scheduler.assert_called_once()
            review.reset_mock()
            self.assertEqual(self.work.set_cross_review(session["id"], False)["cross_review"], 0)
            review.assert_not_called()
        with patch("threadwake.workspace.store.ensure_review_rule", side_effect=ValueError("Hub offline")):
            with self.assertRaisesRegex(ValueError, "Hub offline"):
                self.work.set_cross_review(session["id"], True)
        self.assertEqual(self.work.overview()["sessions"][0]["cross_review"], 0)
        with self.assertRaisesRegex(ValueError, "cross-review"):
            self.work.set_cross_review(session["id"], 1)

    def test_sending_in_a_cross_reviewed_session_prepares_the_reviewer(self):
        session = self.work.add_session(self.project["id"], "read", "codex", cross_review=True)
        with patch("threadwake.workspace.store.dispatch", return_value=3), \
                patch("threadwake.workspace.store.ensure_review_rule") as review, \
                patch("threadwake.workspace.store.ensure_scheduler") as scheduler:
            self.work.send(session["id"], "d" * 32, "Check the tests")
        self.assertEqual(review.call_args.args[1], "claude")
        scheduler.assert_called_once()

    def test_detail_shows_reviews_in_the_same_thread(self):
        session = self.work.add_session(self.project["id"], "read", "codex", cross_review=True)
        hub = fake_hub(self.base / "hub")
        lane = session["id"]
        hub_execute(hub, "INSERT INTO runs(id,rule,lane,state,created_at) VALUES(1,?,?,'done','2026-12-03T08:00:00Z')",
                    rule_name(self.project["id"], "read"), lane)
        hub_execute(hub, "INSERT INTO runs(id,rule,lane,state,created_at) VALUES(2,?,?,'done','2026-12-03T08:01:00Z')",
                    review_rule_name(self.project["id"], "claude"), lane)
        hub_execute(hub, "INSERT INTO runs(id,rule,lane,state,created_at) VALUES(3,?,'other','done','2026-12-03T08:02:00Z')",
                    review_rule_name(self.project["id"], "claude"))
        runs = self.work.detail(session["id"])["runs"]
        self.assertEqual([(r["id"], r["agent"], r["kind"]) for r in runs], [(1, "codex", "run"), (2, "claude", "review")])


@unittest.skipUnless(shutil.which("node"), "Requires Node 24")
class KernelCrossReviewTests(unittest.TestCase):
    def test_real_hub_runs_a_review_on_the_session_lane(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            hub = base / "hub"
            hub.mkdir()
            with patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(hub)):
                os.environ.pop("THREADWAKE_CLAUDE", None)
                store = Workspace(base / "workspace.db")
                project = store.add_project(str(base), "Project")
                session = store.add_session(project["id"], "edit", "codex", cross_review=True)
                config = base_config()
                register_rule(config, project, "edit")
                register_review_rule(config, project, "claude")
                register_scheduler(config, store.path, hub)
                (hub / "rules.json").write_text(json.dumps(config), encoding="utf-8")
                with patch("threadwake.workspace.store.dispatch", return_value=1), \
                        patch("threadwake.workspace.store.ensure_review_rule"), \
                        patch("threadwake.workspace.store.ensure_scheduler"):
                    store.send(session["id"], "e" * 32, "Rename the helper")
                script = Path(__file__).with_name("workspace-crossreview.mjs")
                result = subprocess.run(
                    ["node", "--disable-warning=ExperimentalWarning", str(script), str(hub), session["id"],
                     event_type(project["id"], "edit"), rule_name(project["id"], "edit"),
                     review_rule_name(project["id"], "claude")], capture_output=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                runs = store.detail(session["id"])["runs"]
                self.assertEqual([(r["agent"], r["kind"], r["state"]) for r in runs],
                                 [("codex", "run", "done"), ("claude", "review", "done")])
                self.assertEqual(scheduler_command(store.path, hub)[1:3], ["-m", "threadwake.workspace.scheduler"])


class ReviewRouteTests(unittest.TestCase):
    def test_route_toggles_cross_review(self):
        from threadwake.web.api import Api
        with tempfile.TemporaryDirectory() as directory:
            work = Workspace(Path(directory) / "workspace.db")
            project = work.add_project(directory, "Project")
            session = work.add_session(project["id"], "read")
            api = Api(work, Path(directory) / "runs.db", lambda: None)
            with patch("threadwake.workspace.store.ensure_review_rule"), patch("threadwake.workspace.store.ensure_scheduler"):
                result = api.handle("POST", "/api/sessions/review", {}, {"session": session["id"], "enabled": True})
            self.assertEqual(result["cross_review"], 1)
            created = api.handle("POST", "/api/sessions", {}, {"project": project["id"], "mode": "read",
                                                                "agent": "codex", "cross_review": True})
            self.assertEqual(created["cross_review"], 1)


if __name__ == "__main__":
    unittest.main()
