"""Each session's state in the overview: waiting for you, running, failed or idle.

The states come from the hub's database (read-only) and the workspace's own message log. No agent runs.
"""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from threadwake.workspace.dispatch import handoff_rule_name, review_rule_name, rule_name
from threadwake.workspace.store import Workspace

HUB_SCHEMA = """
    CREATE TABLE runs (id INTEGER PRIMARY KEY, rule TEXT, lane TEXT, state TEXT, summary TEXT, error TEXT,
                       created_at TEXT, finished_at TEXT, session TEXT, usage TEXT);
    CREATE TABLE cards (id INTEGER PRIMARY KEY, key TEXT, rule TEXT, lane TEXT, kind TEXT, title TEXT, text TEXT,
                        options TEXT, recommend INTEGER, state TEXT, choice INTEGER, result TEXT, created_at TEXT);
"""


class SessionStateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.hub = self.base / "hub"
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.hub))
        env.start()
        self.addCleanup(env.stop)
        self.work = Workspace(self.base / "workspace.db")
        self.project = self.work.add_project(str(self.base), "Project")
        self.session = self.work.add_session(self.project["id"], "edit")
        self.rule = rule_name(self.project["id"], "edit")

    def hub_db(self, *rows):
        self.hub.mkdir(exist_ok=True)
        with closing(sqlite3.connect(self.hub / "hub.db")) as db, db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs'").fetchone():
                db.executescript(HUB_SCHEMA)
            for sql, args in rows:
                db.execute(sql, args)

    def run_row(self, run, state, rule=None, lane=None):
        return ("INSERT INTO runs(id,rule,lane,state) VALUES(?,?,?,?)", (run, rule or self.rule, lane or self.session["id"], state))

    def card(self, card, state="open", rule=None, lane=None):
        return ("INSERT INTO cards(id,rule,lane,kind,title,state) VALUES(?,?,?,'ask','Which one?',?)",
                (card, rule or self.rule, lane or self.session["id"], state))

    def state(self, session=None):
        target = (session or self.session)["id"]
        return next(row["state"] for row in self.work.overview()["sessions"] if row["id"] == target)

    def message(self, key, state):
        with closing(self.work.connect()) as db, db:
            db.execute("INSERT INTO messages VALUES(?,?,'Hi',?,?,NULL,NULL)",
                       (key * 32, self.session["id"], f"2026-12-18T08:0{len(key)}:00.000Z", state))

    def test_a_session_without_runs_is_idle_even_before_the_hub_has_a_database(self):
        self.assertEqual(self.state(), "idle")
        self.hub_db()
        self.assertEqual(self.state(), "idle")

    def test_the_latest_run_decides_between_running_failed_and_idle(self):
        self.hub_db(self.run_row(1, "done"), self.run_row(2, "claimed"))
        self.assertEqual(self.state(), "running")
        self.hub_db(("UPDATE runs SET state='queued' WHERE id=2", ()))
        self.assertEqual(self.state(), "running")
        self.hub_db(("UPDATE runs SET state='failed' WHERE id=2", ()))
        self.assertEqual(self.state(), "failed")
        self.hub_db(self.run_row(3, "done"))
        self.assertEqual(self.state(), "idle", "a later finished run clears a failure")

    def test_an_open_decision_comes_first(self):
        self.hub_db(self.run_row(1, "claimed"), self.card(1))
        self.assertEqual(self.state(), "waiting")
        self.hub_db(("UPDATE cards SET state='closed' WHERE id=1", ()))
        self.assertEqual(self.state(), "running")

    def test_reviews_and_hand_offs_on_the_session_lane_count(self):
        session = self.work.add_session(self.project["id"], "edit", "codex", cross_review=True, handoff=True)
        own = rule_name(self.project["id"], "edit", "codex", True)
        self.hub_db(self.run_row(1, "done", own, session["id"]),
                    self.run_row(2, "claimed", review_rule_name(self.project["id"], "claude"), session["id"]))
        self.assertEqual(self.state(session), "running")
        self.hub_db(("UPDATE runs SET state='done' WHERE id=2", ()),
                    self.run_row(3, "queued", handoff_rule_name(self.project["id"], "edit"), session["id"]))
        self.assertEqual(self.state(session), "running")
        self.hub_db(self.card(1, rule=handoff_rule_name(self.project["id"], "edit"), lane=session["id"]))
        self.assertEqual(self.state(session), "waiting")

    def test_other_sessions_and_other_rules_do_not_count(self):
        other = self.work.add_session(self.project["id"], "read")
        self.hub_db(self.run_row(1, "claimed", lane=other["id"]), self.card(1, lane=other["id"]),
                    self.run_row(2, "failed", rule="project-review"))
        self.assertEqual(self.state(), "idle")
        self.assertEqual(self.state(other), "idle", "the read session's rule is not the edit session's rule")

    def test_messages_the_hub_has_not_taken_yet(self):
        self.message("a", "pending")
        self.assertEqual(self.state(), "running")
        self.message("bb", "failed")
        self.assertEqual(self.state(), "failed", "the latest message decides")
        self.hub_db(self.run_row(1, "claimed"))
        self.assertEqual(self.state(), "running", "an active run outranks an undelivered message")
        self.hub_db(self.card(1))
        self.assertEqual(self.state(), "waiting")

    def test_a_failed_delivery_shows_even_when_the_hub_cannot_be_read(self):
        self.hub.mkdir()
        (self.hub / "hub.db").write_bytes(b"")
        self.message("a", "failed")
        self.assertEqual(self.state(), "failed")

    def test_an_unreadable_hub_database_leaves_the_state_unknown(self):
        self.hub.mkdir()
        (self.hub / "hub.db").write_bytes(b"")
        with closing(sqlite3.connect(self.hub / "hub.db")) as db:
            db.execute("CREATE TABLE unrelated (x)")
        self.assertIsNone(self.state())


    def test_a_decision_in_the_thread_carries_the_recommended_option(self):
        self.hub_db(("""INSERT INTO cards(id,rule,lane,kind,title,text,options,recommend,state,created_at)
                        VALUES(1,?,?,'ask','Which name?','Both are free.','["a.md","b.md"]',1,'open','2026-12-18')""",
                     (self.rule, self.session["id"])))
        card = self.work.detail(self.session["id"])["cards"][0]
        self.assertEqual((card["options"], card["recommend"]), (["a.md", "b.md"], 1))


if __name__ == "__main__":
    unittest.main()
