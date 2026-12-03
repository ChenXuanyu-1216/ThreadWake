"""Read-only queries over the direct-run ledger for the History page.

Every call opens SQLite with mode=ro. Nothing here creates, migrates or changes runs.db.
"""
import json
import re
import sqlite3
from pathlib import Path

from . import runs as ledger


DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_QUERY = 500
PREVIEW_CHARS = 160


class HistoryError(Exception):
    """A failure with an HTTP status and a stable machine-readable code."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def resolve(path):
    return Path(path).expanduser().resolve()


def open_readonly(path):
    path = resolve(path)
    if not path.is_file():
        raise HistoryError(503, "missing_database", f"No Threadwake database exists at {path}.")
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        raise HistoryError(500, "database_error", f"Cannot open {path}: {exc}") from exc
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only = ON")
        table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runs'").fetchone()
    except sqlite3.Error as exc:
        db.close()
        raise HistoryError(500, "database_error", f"Cannot read {path}: {exc}") from exc
    if table is None:
        db.close()
        raise HistoryError(503, "missing_table", f"{path} exists but has no Threadwake runs table yet.")
    return db


def repo_name(repo):
    parts = [p for p in re.split(r"[\\/]+", repo or "") if p]
    return parts[-1] if parts else (repo or "")


def preview(text, limit=PREVIEW_CHARS):
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


def _filters(query="", state=""):
    where, params = [], []
    if query:
        # Same matching rule as `threadwake.py list --search`: prompt, answer and repository.
        where.append("instr(lower(coalesce(prompt,'') || ' ' || coalesce(answer,'') || ' ' || "
                     "coalesce(repo,'')), lower(?)) > 0")
        params.append(query)
    if state:
        where.append("state = ?")
        params.append(state)
    return where, params


def list_runs(db, query="", state="", limit=DEFAULT_LIMIT, before=None):
    """One page of run summaries, newest first, using keyset pagination."""
    where, params = _filters(query, state)
    total = db.execute("SELECT count(*) FROM runs" + (" WHERE " + " AND ".join(where) if where else ""),
                       params).fetchone()[0]
    if before is not None:
        where.append("id < ?")
        params.append(before)
    clause = " WHERE " + " AND ".join(where) if where else ""
    rows = db.execute(f"""SELECT id, created, repo, prompt, parent, state, thread,
                                 length(coalesce(error, '')) > 0 AS has_error
                          FROM runs{clause} ORDER BY id DESC LIMIT ?""", [*params, limit + 1]).fetchall()
    more = len(rows) > limit
    runs = [{
        "id": row["id"], "created": row["created"], "repo": row["repo"], "repo_name": repo_name(row["repo"]),
        "preview": preview(row["prompt"]), "parent": row["parent"], "state": row["state"],
        "has_error": bool(row["has_error"]),
    } for row in rows[:limit]]
    return {"runs": runs, "total": total, "has_more": more, "next_before": runs[-1]["id"] if more and runs else None}


def _decode_tolerant(row):
    data = dict(row)
    for field in ("commands", "changes", "usage"):
        raw = data.get(field)
        if isinstance(raw, str):
            try:
                data[field] = json.loads(raw)
            except ValueError:
                data[field] = raw  # Keep unreadable stored JSON visible as text.
    return data


def get_run(db, rid):
    """The record `threadwake.py show` prints, plus navigation metadata."""
    try:
        run = ledger.get(db, rid)
    except json.JSONDecodeError:
        run = _decode_tolerant(db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone())
    except ValueError:
        raise HistoryError(404, "not_found", f"Run {rid} does not exist in this database.")
    children = [r[0] for r in db.execute("SELECT id FROM runs WHERE parent=? ORDER BY id", (rid,))]
    parent_exists = None
    if run.get("parent") is not None:
        parent_exists = db.execute("SELECT 1 FROM runs WHERE id=?", (run["parent"],)).fetchone() is not None
    return {"run": run, "children": children, "parent_exists": parent_exists, "repo_name": repo_name(run.get("repo"))}


def status(path):
    path = resolve(path)
    info = {"database": str(path), "ready": False, "total": 0, "states": {}}
    try:
        db = open_readonly(path)
    except HistoryError as exc:
        info.update(code=exc.code, message=exc.message)
        return info
    try:
        rows = db.execute("SELECT coalesce(state, 'unknown'), count(*) FROM runs GROUP BY 1 ORDER BY 1")
        info["states"] = {state: count for state, count in rows}
        info["total"] = sum(info["states"].values())
        info["ready"] = True
    finally:
        db.close()
    return info


def int_param(raw, name, default, low, high):
    if raw in (None, ""):
        return default
    if not isinstance(raw, str) or not re.fullmatch(r"\d{1,18}", raw) or not low <= int(raw) <= high:
        raise HistoryError(400, "bad_request", f"{name} must be an integer from {low} to {high}.")
    return int(raw)


def query(path, params):
    """List runs for request parameters q, state, limit and before."""
    text = (params.get("q") or "").strip()
    state = (params.get("state") or "").strip()
    if len(text) > MAX_QUERY or len(state) > 64:
        raise HistoryError(400, "bad_request", "Search text is too long.")
    limit = int_param(params.get("limit"), "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
    before = int_param(params.get("before"), "before", None, 1, 10 ** 18)
    db = open_readonly(path)
    try:
        return list_runs(db, text, state, limit, before)
    finally:
        db.close()


def detail(path, raw_id):
    rid = int_param(raw_id, "id", None, 1, 10 ** 18)
    if rid is None:
        raise HistoryError(400, "bad_request", "Choose a run.")
    db = open_readonly(path)
    try:
        return get_run(db, rid)
    finally:
        db.close()
