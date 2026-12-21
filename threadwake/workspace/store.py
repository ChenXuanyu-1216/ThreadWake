"""Persistent project, session and message metadata; the hub owns execution history."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
import uuid

from ..github.account import repo_for
from ..hub.evidence import read_turns
from ..hub.messages import is_engine_card, translate, translate_card, translate_run
from ..paths import profile, workspace_db
from .dispatch import (check_agent, dispatch, ensure_review_rule, ensure_rule, ensure_scheduler, handoff_rule_name,
                       other_agent, review_rule_name, session_rule)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def lane_rules(session):
    """The hub rules that act on a session's lane: its own, the other agent's reviews, and its sub-tasks."""
    rules = [session_rule(session), review_rule_name(session["project"], other_agent(session["agent"]))]
    if session["handoff"]:
        rules.append(handoff_rule_name(session["project"], session["mode"], session["agent"]))
    return rules


def session_state(session, facts, last_message):
    """waiting (a decision is open), running, failed, idle, or None when the hub's database cannot be read."""
    keys = [(rule, session["id"]) for rule in lane_rules(session)]
    if facts and any(key in facts["open"] for key in keys):
        return "waiting"
    if last_message == "pending" or (facts and any(key in facts["active"] for key in keys)):
        return "running"
    if last_message == "failed":
        return "failed"
    if facts is None:
        return None
    latest = max((facts["latest"][key] for key in keys if key in facts["latest"]), default=None)
    return "failed" if latest and latest[1] == "failed" else "idle"


def identifier():
    return uuid.uuid4().hex


class Workspace:
    def __init__(self, path=None):
        self.path = Path(path or workspace_db())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.submit_lock = threading.Lock()
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL UNIQUE, created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
                    title TEXT NOT NULL, mode TEXT NOT NULL, created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id), prompt TEXT NOT NULL,
                    created TEXT NOT NULL, state TEXT NOT NULL, error TEXT, event INTEGER
                );
                CREATE TABLE IF NOT EXISTS receipts (
                    run INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id),
                    answer TEXT NOT NULL, commands TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id),
                    title TEXT NOT NULL, prompt TEXT NOT NULL, interval_minutes INTEGER NOT NULL,
                    next_at TEXT NOT NULL, state TEXT NOT NULL, created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS schedule_outbox (
                    message TEXT PRIMARY KEY REFERENCES messages(id), schedule TEXT NOT NULL REFERENCES schedules(id)
                );
                CREATE TABLE IF NOT EXISTS cross_reviews (
                    run INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(id),
                    state TEXT NOT NULL, created TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            if "github_repo" not in {row["name"] for row in db.execute("PRAGMA table_info(projects)")}:
                db.execute("ALTER TABLE projects ADD COLUMN github_repo TEXT")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(sessions)")}
            if "agent" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN agent TEXT NOT NULL DEFAULT 'codex'")
            if "cross_review" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN cross_review INTEGER NOT NULL DEFAULT 0")
            if "handoff" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN handoff INTEGER NOT NULL DEFAULT 0")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def find(db, table, key):
        row = db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown {table.rstrip('s')}.")
        return dict(row)

    def add_project(self, path, name, expected_repo=None):
        if not isinstance(path, str) or not path.strip():
            raise ValueError("Choose a local folder.")
        folder = Path(path).expanduser().resolve(strict=True)
        if not folder.is_dir():
            raise ValueError("A workspace must be a directory.")
        name = name.strip() if isinstance(name, str) else ""
        remote = repo_for(folder)
        if expected_repo and (not isinstance(expected_repo, str) or (remote or "").lower() != expected_repo.lower()):
            raise ValueError("Choose a checkout whose GitHub origin matches the selected repository.")
        project = {"id": identifier(), "name": name[:80] or folder.name, "path": str(folder), "created": now(),
                   "github_repo": remote}
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO projects(id,name,path,created,github_repo)
                          VALUES(:id,:name,:path,:created,:github_repo)
                          ON CONFLICT(path) DO UPDATE SET github_repo=excluded.github_repo""", project)
            return dict(db.execute("SELECT * FROM projects WHERE path=?", (str(folder),)).fetchone())

    def add_session(self, project, mode, agent="codex", cross_review=False, handoff=False):
        """Agent, access and hand-off are fixed for the life of a session: each picks the rule that resumes it."""
        if mode not in {"read", "edit"}:
            raise ValueError("Choose read or edit access.")
        if type(cross_review) is not bool:
            raise ValueError("Turn cross-review on or off.")
        if type(handoff) is not bool:
            raise ValueError("Turn hand-off on or off.")
        session = {"id": identifier(), "project": project, "title": "New session", "mode": mode, "created": now(),
                   "agent": check_agent(agent), "cross_review": int(cross_review), "handoff": int(handoff)}
        with closing(self.connect()) as db, db:
            self.find(db, "projects", project)
            db.execute("""INSERT INTO sessions(id,project,title,mode,created,agent,cross_review,handoff)
                          VALUES(:id,:project,:title,:mode,:created,:agent,:cross_review,:handoff)""", session)
        return session

    def set_cross_review(self, session_id, enabled):
        """Turn cross-review on or off. Turning it on registers the reviewer first, so the hub must be running."""
        if type(enabled) is not bool:
            raise ValueError("Turn cross-review on or off.")
        with closing(self.connect()) as db:
            session = self.find(db, "sessions", session_id)
            project = self.find(db, "projects", session["project"])
        if enabled:
            ensure_review_rule(project, other_agent(session["agent"]))
            ensure_scheduler(self.path)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE sessions SET cross_review=? WHERE id=?", (int(enabled), session_id))
            return self.find(db, "sessions", session_id)

    def overview(self):
        with closing(self.connect()) as db:
            result = {
                "projects": [dict(row) for row in db.execute("SELECT * FROM projects ORDER BY created")],
                "sessions": [dict(row) for row in db.execute("SELECT * FROM sessions ORDER BY created DESC")],
                "schedules": [dict(row) for row in db.execute(
                    """SELECT schedules.*,sessions.project,sessions.mode,sessions.agent FROM schedules
                       JOIN sessions ON sessions.id=schedules.session ORDER BY schedules.created DESC""")],
            }
            latest = {row["session"]: row["state"] for row in db.execute(
                """SELECT session,state FROM messages AS m WHERE rowid=(SELECT rowid FROM messages
                   WHERE session=m.session ORDER BY created DESC, rowid DESC LIMIT 1)""")}
        facts = self.hub_facts()
        for session in result["sessions"]:
            session["state"] = session_state(session, facts, latest.get(session["id"]))
        return result

    @staticmethod
    def hub_facts():
        """What the hub knows about every lane, read-only: open decisions, active runs and each rule's latest run.

        Returns empty facts before the hub has a database and None when its database cannot be read."""
        hub_path = profile() / "hub.db"
        if not hub_path.is_file():
            return {"open": set(), "active": set(), "latest": {}}
        try:
            with closing(sqlite3.connect(hub_path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
                return {
                    "open": set(db.execute("SELECT DISTINCT rule,lane FROM cards WHERE state='open'")),
                    # The engine counts a run whose outcome it lost ('unknown') as active too.
                    "active": set(db.execute(
                        "SELECT DISTINCT rule,lane FROM runs WHERE state IN ('queued','claimed','unknown')")),
                    "latest": {(rule, lane): (run, state) for run, rule, lane, state in db.execute(
                        "SELECT id,rule,lane,state FROM runs WHERE id IN (SELECT MAX(id) FROM runs GROUP BY rule,lane)")},
                }
        except sqlite3.OperationalError:
            # A first-time or restarting hub may not have created its views yet.
            return None

    def schedule(self, data):
        if any(not isinstance(data.get(field), str) for field in ("title", "prompt", "mode", "start", "project")):
            raise ValueError("Invalid task details.")
        title, prompt = data["title"].strip(), data["prompt"].strip()
        mode, interval = data["mode"], data["interval"]
        agent = check_agent(data.get("agent", "codex"))
        if not title or len(title) > 80 or not prompt or len(prompt) > 4000:
            raise ValueError("Enter a task name and a task of up to 4,000 characters.")
        if mode not in {"read", "edit"} or type(interval) is not int or interval not in {0, 15, 30, 60, 1440, 10080}:
            raise ValueError("Choose a supported schedule and access mode.")
        start = datetime.fromisoformat(data["start"].replace("Z", "+00:00"))
        if start.tzinfo is None:
            raise ValueError("The start time must include a timezone.")
        start = start.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        with closing(self.connect()) as db:
            project = self.find(db, "projects", data["project"])
        ensure_rule(project, mode, agent)
        ensure_scheduler(self.path)
        session = identifier()
        task = {"id": identifier(), "session": session, "title": title, "prompt": prompt,
                "interval_minutes": interval, "next_at": start, "state": "active", "created": now()}
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO sessions(id,project,title,mode,created,agent) VALUES(?,?,?,?,?,?)",
                       (session, project["id"], title, mode, now(), agent))
            db.execute("INSERT INTO schedules VALUES(:id,:session,:title,:prompt,:interval_minutes,:next_at,:state,:created)", task)
        return task

    def schedule_action(self, key, action):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            task = self.find(db, "schedules", key)
            if action in {"pause", "resume", "cancel"}:
                if task["state"] in {"finished", "failed", "cancelled"}:
                    raise ValueError("This schedule has already ended.")
                state = {"pause": "paused", "resume": "active", "cancel": "cancelled"}[action]
                db.execute("UPDATE schedules SET state=? WHERE id=?", (state, key))
                return self.find(db, "schedules", key)
        if action == "run":
            return self.send(task["session"], identifier(), task["prompt"])
        raise ValueError("Unknown schedule action.")

    def send(self, session_id, key, prompt):
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
            raise ValueError("Invalid message identifier.")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
            raise ValueError("Enter a message of 1–4,000 characters.")
        with self.submit_lock:
            with closing(self.connect()) as db, db:
                session = self.find(db, "sessions", session_id)
                project = self.find(db, "projects", session["project"])
                row = db.execute("SELECT * FROM messages WHERE id=?", (key,)).fetchone()
                if row:
                    if row["session"] != session_id or row["prompt"] != prompt:
                        raise ValueError("This message ID already identifies different text.")
                    if row["state"] == "sent":
                        return dict(row)
                else:
                    db.execute("INSERT INTO messages VALUES(?,?,?,?,'pending',NULL,NULL)",
                               (key, session_id, prompt, now()))
                    db.execute("UPDATE sessions SET title=? WHERE id=? AND title='New session'",
                               (" ".join(prompt.split())[:72], session_id))
                message = self.find(db, "messages", key)
            try:
                if session["cross_review"]:
                    ensure_review_rule(project, other_agent(session["agent"]))
                    ensure_scheduler(self.path)
                event = dispatch(project, session, message)
            except (ValueError, OSError) as exc:
                with closing(self.connect()) as db, db:
                    db.execute("UPDATE messages SET state='failed',error=? WHERE id=?", (str(exc), key))
                raise
            with closing(self.connect()) as db, db:
                db.execute("UPDATE messages SET state='sent',error=NULL,event=? WHERE id=?", (event, key))
                return self.find(db, "messages", key)

    def detail(self, session_id):
        with closing(self.connect()) as db:
            session = self.find(db, "sessions", session_id)
            project = self.find(db, "projects", session["project"])
            messages = [dict(row) for row in db.execute(
                "SELECT * FROM messages WHERE session=? ORDER BY created, rowid", (session_id,))]
        runs, cards = [], []
        hub_path = profile() / "hub.db"
        if hub_path.is_file():
            try:
                with closing(sqlite3.connect(hub_path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
                    db.row_factory = sqlite3.Row
                    # The session's own rule, and the other agent's reviews and sub-tasks for it on the same lane.
                    helper = other_agent(session["agent"])
                    rules = {session_rule(session): (session["agent"], "run"),
                             review_rule_name(project["id"], helper): (helper, "review")}
                    if session["handoff"]:
                        rules[handoff_rule_name(project["id"], session["mode"], session["agent"])] = (helper, "handoff")
                    marks = ",".join("?" * len(rules))
                    runs = [translate_run(row) for row in db.execute(
                        f"""SELECT id,rule,state,summary,error,created_at,finished_at,session,usage
                            FROM runs WHERE rule IN ({marks}) AND lane=? ORDER BY id""", (*rules, session_id))]
                    cards = [translate_card(card, is_engine_card(card["key"], card)) for card in map(dict, db.execute(
                        f"""SELECT id,key,kind,title,text,options,recommend,state,choice,result,created_at
                            FROM cards WHERE rule IN ({marks}) AND lane=? ORDER BY id""", (*rules, session_id)))]
                    for run in runs:
                        run["agent"], run["kind"] = rules[run.pop("rule")]
            except sqlite3.OperationalError:
                # A first-time or restarting hub may not have created its views yet.
                runs, cards = [], []
        with closing(self.connect()) as db, db:
            for run in runs:
                saved = db.execute("SELECT answer,commands FROM receipts WHERE run=? AND session=?",
                                   (run["id"], session_id)).fetchone()
                run["answer"], run["commands"] = (saved["answer"], json.loads(saved["commands"])) if saved else ("", [])
                if saved and run["state"] == "done":
                    continue
                try:
                    turns = read_turns(profile(), run["id"], include_answer=True)["turns"]
                except (ValueError, OSError):
                    continue
                run["commands"] = [command for turn in turns for command in turn["commands"]]
                run["answer"] = next((turn["answer"] for turn in reversed(turns) if turn["answer"]), run["answer"])
                if run["state"] == "done" and run["answer"]:
                    db.execute("INSERT OR REPLACE INTO receipts VALUES(?,?,?,?)",
                               (run["id"], session_id, run["answer"], json.dumps(run["commands"])))
        for card in cards:
            del card["key"]
            card["options"] = json.loads(card["options"] or "[]") if card["kind"] == "ask" else ["Acknowledge"]
        for message in messages:
            message["error"] = translate(message.get("error"))  # a hub error saved before it was translated
        return {"session": session, "project": project, "messages": messages, "runs": runs, "cards": cards}
