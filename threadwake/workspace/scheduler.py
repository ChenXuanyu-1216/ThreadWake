"""Durable task scheduling and cross-review selection, driven by the hub's native minute tick.

Repeated receipts reuse the message or review ID until the hub's event log confirms delivery.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from ..hub.agents import AGENTS, other_agent
from ..hub.client import hub_database
from ..hub.evidence import read_turns
from .dispatch import handoff_rule_name, review_event_type, review_rule_name, session_event, session_rule
from .store import Workspace, stamp

# The hub refuses an event whose detail is longer than this, and with it the scheduler's whole receipt.
DETAIL_LIMIT = 4000
REQUEST_LIMIT = 800
COMMAND_LIMIT = 120
COMMAND_ROOM = 1000
REVIEWS_PER_TICK = 5


def review_key(run):
    return hashlib.sha256(f"cross-review:{run}".encode()).hexdigest()[:32]


def finished_answer(db, hub, run):
    """The run's final answer and commands: the app's cache, else the worker's retained log, else the hub's summary."""
    saved = db.execute("SELECT answer,commands FROM receipts WHERE run=?", (run["id"],)).fetchone()
    if saved:
        return saved["answer"], json.loads(saved["commands"])
    try:
        turns = read_turns(hub, run["id"], include_answer=True)["turns"]
    except (ValueError, OSError):
        turns = []
    answer = next((turn["answer"] for turn in reversed(turns) if turn["answer"]), None)
    return answer or run["summary"] or "(The agent left no answer.)", [c for turn in turns for c in turn["commands"]]


def clip(text, limit):
    if len(text) <= limit:
        return text
    note = " [truncated]"
    return text[:max(0, limit - len(note))] + note


def review_detail(db, hub, session, run):
    """What the reviewer reads, within the hub's limit: the request and commands are capped, the answer gets the rest."""
    author = AGENTS[session["agent"]]
    request = db.execute("SELECT prompt FROM messages WHERE session=? ORDER BY created DESC, rowid DESC LIMIT 1",
                         (session["id"],)).fetchone()
    answer, commands = finished_answer(db, hub, run)
    head = [f"Review {author} run {run['id']} in the session \"{session['title']}\".", "",
            "The user's latest request:", clip(request["prompt"] if request else "(none recorded)", REQUEST_LIMIT), "",
            f"{author}'s final answer:"]
    tail = []
    if commands:
        tail = ["", f"Commands {author} ran:"]
        for shown, command in enumerate(commands):
            outcome = (f"exit {command['exit_code']}" if command.get("exit_code") is not None
                       else "failed" if command.get("failed") else "outcome not reported")
            line = f"- {clip(command.get('command') or 'command', COMMAND_LIMIT)} ({outcome})"
            if sum(len(item) + 1 for item in tail) + len(line) > COMMAND_ROOM:
                tail.append(f"- and {len(commands) - shown} more commands")
                break
            tail.append(line)
    room = DETAIL_LIMIT - len("\n".join(head + [""] + tail))
    return clip("\n".join(head + [clip(answer, room)] + tail), DETAIL_LIMIT)


def reviews(db, facts, hub, created):
    """Offer each finished run of a cross-reviewed session to the other agent, once."""
    for row in db.execute("""SELECT cross_reviews.run,sessions.project,sessions.agent FROM cross_reviews
                             JOIN sessions ON sessions.id=cross_reviews.session
                             WHERE cross_reviews.state='pending'""").fetchall():
        event = facts.execute("SELECT routed FROM events WHERE source='local' AND key=?", (review_key(row["run"]),)).fetchone()
        if event:
            routed = review_rule_name(row["project"], other_agent(row["agent"])) in json.loads(event[0] or "[]")
            db.execute("UPDATE cross_reviews SET state=? WHERE run=?", ("sent" if routed else "failed", row["run"]))
    for session in db.execute("SELECT * FROM sessions WHERE cross_review=1").fetchall():
        rule = session_rule(session)
        # Only the session's own rule: a review never triggers another review.
        latest = facts.execute("SELECT id,state FROM runs WHERE rule=? AND lane=? ORDER BY id DESC LIMIT 1",
                               (rule, session["id"])).fetchone()
        if not latest or latest[1] != "done":
            continue
        # A run followed by a hand-off on its lane handed a sub-task off and is not the final answer: the run that
        # resumes with the result is. The hub's views do not say which events a run emitted, so this is the sign.
        helper = handoff_rule_name(session["project"], session["mode"], session["agent"])
        if session["handoff"] and facts.execute("SELECT 1 FROM runs WHERE rule=? AND lane=? AND id>?",
                                                (helper, session["id"], latest[0])).fetchone():
            continue
        if facts.execute("SELECT 1 FROM cards WHERE rule=? AND lane=? AND state='open'", (rule, session["id"])).fetchone():
            continue
        db.execute("INSERT OR IGNORE INTO cross_reviews(run,session,state,created) VALUES(?,?,'pending',?)",
                   (latest[0], session["id"], created))
    events = []
    for row in db.execute("""SELECT cross_reviews.run,sessions.* FROM cross_reviews
                             JOIN sessions ON sessions.id=cross_reviews.session WHERE cross_reviews.state='pending'
                             ORDER BY cross_reviews.created, cross_reviews.run LIMIT ?""", (REVIEWS_PER_TICK,)).fetchall():
        session = dict(row)
        run = facts.execute("SELECT id,summary FROM runs WHERE id=?", (row["run"],)).fetchone()
        if run is None:
            continue
        reviewer = other_agent(session["agent"])
        events.append({"id": review_key(row["run"]), "type": review_event_type(session["project"], reviewer),
                       "subject": session["id"], "summary": f"{AGENTS[reviewer]} review of run {row['run']}",
                       "detail": review_detail(db, hub, session, {"id": run[0], "summary": run[1]})})
    return events


def collect(work, hub, instant=None):
    moment = instant or datetime.now(timezone.utc)
    current = stamp(moment)
    # Run inside the hub's normal command worker. Read-only access observes durable
    # delivery acknowledgements; no rule or run is modified outside the hub.
    hub_db = (hub / "hub.db").resolve()
    with closing(hub_database(hub_db, timeout=5)) as facts:
        with closing(work.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute(
                """SELECT messages.id,sessions.project,sessions.mode,sessions.agent,sessions.handoff,schedule_outbox.schedule
                   FROM schedule_outbox JOIN messages ON messages.id=schedule_outbox.message
                   JOIN sessions ON sessions.id=messages.session WHERE messages.state='pending'""").fetchall()
            for row in pending:
                event = facts.execute("SELECT id,routed,paused FROM events WHERE source='local' AND key=?", (row["id"],)).fetchone()
                if event:
                    rule = session_rule(row)
                    error = None
                    if rule in json.loads(event[2] or "[]"):
                        error = "The project rule was paused. Resume the rule, then choose Run now in Tasks."
                    elif rule not in json.loads(event[1] or "[]"):
                        error = "The hub could not route this task. Check the project rule, then choose Run now in Tasks."
                    db.execute("UPDATE messages SET state=?,event=?,error=? WHERE id=?",
                               ("failed" if error else "sent", event[0], error, row["id"]))
                    if error:
                        db.execute("UPDATE schedules SET state='failed' WHERE id=? AND state='finished'", (row["schedule"],))
            due = db.execute("SELECT * FROM schedules WHERE state='active' AND next_at<=? ORDER BY next_at, rowid LIMIT 100", (current,)).fetchall()
            for task in due:
                key = hashlib.sha256((task["id"] + ":" + task["next_at"]).encode()).hexdigest()[:32]
                db.execute("INSERT OR IGNORE INTO messages(id,session,prompt,created,state) VALUES(?,?,?,?,'pending')",
                           (key, task["session"], task["prompt"], current))
                db.execute("INSERT OR IGNORE INTO schedule_outbox(message,schedule) VALUES(?,?)", (key, task["id"]))
                if task["interval_minutes"]:
                    slot = datetime.fromisoformat(task["next_at"].replace("Z", "+00:00"))
                    step = timedelta(minutes=task["interval_minutes"])
                    # Collapse missed recurring slots to one occurrence, then advance to the next slot.
                    next_at = stamp(slot + step * ((moment - slot) // step + 1))
                    db.execute("UPDATE schedules SET next_at=? WHERE id=?", (next_at, task["id"]))
                else:
                    db.execute("UPDATE schedules SET state='finished' WHERE id=?", (task["id"],))
            review_events = reviews(db, facts, hub, current)
            # Twenty 4,000-character prompts fit in 1 MiB even at twelve ASCII bytes per code point.
            pending = db.execute(
                """SELECT messages.id,messages.prompt,messages.session,sessions.project,sessions.mode,sessions.agent,
                          sessions.handoff
                   FROM schedule_outbox JOIN messages ON messages.id=schedule_outbox.message
                   JOIN sessions ON sessions.id=messages.session WHERE messages.state='pending'
                   ORDER BY messages.created, messages.rowid LIMIT 20""").fetchall()
            return [{"id": row["id"], "type": session_event(row), "subject": row["session"],
                     "summary": "Scheduled workspace message", "detail": row["prompt"]} for row in pending] + review_events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("hub", type=Path)
    args = parser.parse_args()
    events = collect(Workspace(args.database), args.hub)
    offered = sum(event["type"].startswith("workspace.review.") for event in events)
    print(f"Workspace scheduler: {len(events) - offered} pending task messages, {offered} cross-reviews")
    if events:
        print("```agent-autoloop")
        print(json.dumps({"events": events}, ensure_ascii=True))
        print("```")


if __name__ == "__main__":
    main()
