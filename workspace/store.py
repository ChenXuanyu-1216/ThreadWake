"""Persistent project, session and message metadata; the hub owns execution history."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
import uuid

from autoloop.cli import profile
from autoloop.evidence import read_turns
from .runtime import dispatch, rule_name
from .github import repo_for


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def identifier():
    return uuid.uuid4().hex


class Workspace:
    def __init__(self, path=None):
        folder = profile()
        self.path = Path(path or folder.parent / (folder.name + "-workspace.db"))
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
            """)
            db.execute("BEGIN IMMEDIATE")
            if "github_repo" not in {row["name"] for row in db.execute("PRAGMA table_info(projects)")}:
                db.execute("ALTER TABLE projects ADD COLUMN github_repo TEXT")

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

    def add_session(self, project, mode):
        if mode not in {"read", "edit"}:
            raise ValueError("Choose read or edit access.")
        session = {"id": identifier(), "project": project, "title": "New session", "mode": mode, "created": now()}
        with closing(self.connect()) as db, db:
            self.find(db, "projects", project)
            db.execute("INSERT INTO sessions VALUES(:id,:project,:title,:mode,:created)", session)
        return session

    def overview(self):
        with closing(self.connect()) as db:
            return {
                "projects": [dict(row) for row in db.execute("SELECT * FROM projects ORDER BY created")],
                "sessions": [dict(row) for row in db.execute("SELECT * FROM sessions ORDER BY created DESC")],
                "schedules": [dict(row) for row in db.execute(
                    """SELECT schedules.*,sessions.project,sessions.mode FROM schedules
                       JOIN sessions ON sessions.id=schedules.session ORDER BY schedules.created DESC""")],
            }

    def schedule(self, data):
        from .runtime import ensure_rule, ensure_scheduler
        if any(not isinstance(data.get(field), str) for field in ("title", "prompt", "mode", "start", "project")):
            raise ValueError("Invalid task details.")
        title, prompt = data["title"].strip(), data["prompt"].strip()
        mode, interval = data["mode"], data["interval"]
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
        ensure_rule(project, mode)
        ensure_scheduler(self.path)
        session = identifier()
        task = {"id": identifier(), "session": session, "title": title, "prompt": prompt,
                "interval_minutes": interval, "next_at": start, "state": "active", "created": now()}
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (session, project["id"], title, mode, now()))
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
                    rule = rule_name(project["id"], session["mode"])
                    runs = [dict(row) for row in db.execute(
                        """SELECT id,state,summary,error,created_at,finished_at,session,usage
                           FROM runs WHERE rule=? AND lane=? ORDER BY id""", (rule, session_id))]
                    cards = [dict(row) for row in db.execute(
                        """SELECT id,kind,title,text,options,state,choice,result,created_at
                           FROM cards WHERE rule=? AND lane=? ORDER BY id""", (rule, session_id))]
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
            card["options"] = json.loads(card["options"] or "[]") if card["kind"] == "ask" else ["Acknowledge"]
        return {"session": session, "project": project, "messages": messages, "runs": runs, "cards": cards}
