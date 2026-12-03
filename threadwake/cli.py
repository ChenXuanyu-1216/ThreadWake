"""Threadwake CLI for event-driven automation and on-demand Codex evidence."""
import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from .ledger.runs import connect, execute, get
from .paths import runs_db


def main():
    if sys.argv[1:2] == ["app"]:
        from .web.server import main as app_main
        return app_main(sys.argv[2:])
    if sys.argv[1:2] == ["loop"]:
        from .hub.cli import main as loop_main
        return loop_main(sys.argv[2:])
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=runs_db())
    subs = cli.add_subparsers(dest="action", required=True)
    subs.add_parser("loop", help="operate the event-driven Agent Autoloop hub")
    subs.add_parser("app", help="open the Threadwake app in your browser")
    run = subs.add_parser("run")
    run.add_argument("--repo", type=Path, default=Path.cwd())
    run.add_argument("--edit", action="store_true")
    run.add_argument("prompt")
    resume = subs.add_parser("resume")
    resume.add_argument("id", type=int)
    resume.add_argument("prompt")
    subs.add_parser("show").add_argument("id", type=int)
    subs.add_parser("list").add_argument("--search", default="")
    dash = subs.add_parser("dashboard", help="open the app's read-only History page")
    dash.add_argument("--db", dest="dashboard_db", type=Path, metavar="PATH",
                      help="database to read (overrides the global --db)")
    dash.add_argument("--host", default="127.0.0.1", help="loopback only: 127.0.0.1 or localhost")
    dash.add_argument("--port", type=int, default=8765)
    dash.add_argument("--no-browser", action="store_true", help="only print the URL")
    args = cli.parse_args()
    if args.action in ("loop", "app"):
        cli.error(f"Put '{args.action}' first: python threadwake.py {args.action} ...")
    if args.action == "dashboard":  # Read-only: must not create the database via connect().
        from .web.server import main as app_main
        return app_main(["--page", "history", "--db", str(args.dashboard_db or args.db), "--port", str(args.port),
                         "--host", args.host, *(["--no-browser"] if args.no_browser else [])])
    db = connect(args.db)
    try:
        if args.action == "list":
            rows = db.execute("""SELECT id,created,repo,prompt,state FROM runs
                WHERE instr(lower(prompt || ' ' || coalesce(answer,'') || ' ' || repo),lower(?))>0
                ORDER BY id DESC""", (args.search,))
            print(json.dumps([dict(row) for row in rows], ensure_ascii=False, indent=2))
            return 0
        if args.action == "show":
            rid = args.id
        else:
            program = os.environ.get("THREADWAKE_CODEX") or os.environ.get("RUNLEDGER_CODEX") or shutil.which("codex")
            if not program:
                raise ValueError("Install Codex CLI or set THREADWAKE_CODEX to its executable path.")
            repo = getattr(args, "repo", Path.cwd())
            rid = execute(db, repo, args.prompt, [program], getattr(args, "id", None),
                          getattr(args, "edit", False))
        result = get(db, rid)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result["state"] == "failed")
    finally:
        db.close()


def entrypoint():
    try:
        return main()
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
