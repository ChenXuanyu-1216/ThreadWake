"""Durable task scheduling driven by the hub's native minute tick.

Repeated receipts reuse the message ID until the hub's event log confirms delivery.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from .dispatch import event_type, rule_name
from .store import Workspace


def collect(work, hub, instant=None):
    moment = instant or datetime.now(timezone.utc)
    stamp = moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    # Run inside the hub's normal command worker. Read-only access observes durable
    # delivery acknowledgements; no rule or run is modified outside the hub.
    hub_db = (hub / "hub.db").resolve()
    with closing(sqlite3.connect(hub_db.as_uri() + "?mode=ro", uri=True, timeout=5)) as facts:
        with closing(work.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute(
                """SELECT messages.id,sessions.project,sessions.mode,sessions.agent,schedule_outbox.schedule
                   FROM schedule_outbox JOIN messages ON messages.id=schedule_outbox.message
                   JOIN sessions ON sessions.id=messages.session WHERE messages.state='pending'""").fetchall()
            for row in pending:
                event = facts.execute("SELECT id,routed,paused FROM events WHERE source='local' AND key=?", (row["id"],)).fetchone()
                if event:
                    rule = rule_name(row["project"], row["mode"], row["agent"])
                    error = None
                    if rule in json.loads(event[2] or "[]"):
                        error = "The project rule was paused. Resume the rule, then choose Run now in Tasks."
                    elif rule not in json.loads(event[1] or "[]"):
                        error = "The hub could not route this task. Check the project rule, then choose Run now in Tasks."
                    db.execute("UPDATE messages SET state=?,event=?,error=? WHERE id=?",
                               ("failed" if error else "sent", event[0], error, row["id"]))
                    if error:
                        db.execute("UPDATE schedules SET state='failed' WHERE id=? AND state='finished'", (row["schedule"],))
            due = db.execute("SELECT * FROM schedules WHERE state='active' AND next_at<=? ORDER BY next_at, rowid LIMIT 100", (stamp,)).fetchall()
            for task in due:
                key = hashlib.sha256((task["id"] + ":" + task["next_at"]).encode()).hexdigest()[:32]
                db.execute("INSERT OR IGNORE INTO messages VALUES(?,?,?,?,'pending',NULL,NULL)",
                           (key, task["session"], task["prompt"], stamp))
                db.execute("INSERT OR IGNORE INTO schedule_outbox VALUES(?,?)", (key, task["id"]))
                if task["interval_minutes"]:
                    slot = datetime.fromisoformat(task["next_at"].replace("Z", "+00:00"))
                    step = timedelta(minutes=task["interval_minutes"])
                    # Collapse missed recurring slots to one occurrence, then advance to the next slot.
                    next_at = (slot + step * ((moment - slot) // step + 1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    db.execute("UPDATE schedules SET next_at=? WHERE id=?", (next_at, task["id"]))
                else:
                    db.execute("UPDATE schedules SET state='finished' WHERE id=?", (task["id"],))
            # Twenty 4,000-character prompts fit in 1 MiB even at twelve ASCII bytes per code point.
            pending = db.execute(
                """SELECT messages.id,messages.prompt,messages.session,sessions.project,sessions.mode,sessions.agent
                   FROM schedule_outbox JOIN messages ON messages.id=schedule_outbox.message
                   JOIN sessions ON sessions.id=messages.session WHERE messages.state='pending'
                   ORDER BY messages.created, messages.rowid LIMIT 20""").fetchall()
            return [{"id": row["id"], "type": event_type(row["project"], row["mode"], row["agent"]), "subject": row["session"],
                     "summary": "Scheduled workspace message", "detail": row["prompt"]} for row in pending]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("hub", type=Path)
    args = parser.parse_args()
    events = collect(Workspace(args.database), args.hub)
    print(f"Workspace scheduler: {len(events)} pending task messages")
    if events:
        print("```agent-autoloop")
        print(json.dumps({"events": events}, ensure_ascii=True))
        print("```")


if __name__ == "__main__":
    main()
