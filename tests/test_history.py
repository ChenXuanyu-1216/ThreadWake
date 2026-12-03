import hashlib
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import runledger as rl
from threadwake.web.server import Server
from threadwake.workspace.store import Workspace

HOSTILE = '<script>alert("x")</script><img src=x onerror=alert(1)> & [click](javascript:alert(2))'
LONG_COMMAND = ('"C:\\WINDOWS\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -Command '
                "\"Get-ChildItem -Recurse -File 'D:\\我的项目\\RunLedger' | Select-String -Pattern "
                "'completeRun|finishRun|recordUsage' | ForEach-Object { $_.Path + ':' + $_.LineNumber }\"")


def make_fixture(path):
    """Create a demo database (never the real history) covering the dashboard's edge cases."""
    if Path(path).exists():
        raise FileExistsError(f"{path} already exists; fixtures are only written to a new file.")
    db = rl.connect(Path(path))
    rows = [
        ("2026-11-12 16:39:20", r"D:\我的项目\RunLedger", "Explain how runs are finalized.", None,
         "read-only", "failed", "019a-thread-one", "",
         "You've hit your usage limit. Visit https://chatgpt.com/settings/usage to check it.",
         [{"command": LONG_COMMAND, "exit_code": 0}], {"added": [], "removed": [], "modified": []}, None),
        ("2026-11-13 05:06:04", r"D:\我的项目\RunLedger", "Which file starts this app? Cite the path.", None,
         "read-only", "completed", "019a-thread-two",
         "The entry point is [runledger.py](D:\\我的项目\\RunLedger\\runledger.py:168).\n\n"
         "## How it starts\n\n1. `main()` parses arguments.\n2. It opens **SQLite**.\n   - nested detail\n\n"
         "```powershell\npython runledger.py show 2\n```\n\nSee https://example.com/docs for more.",
         "", [{"command": "git status --short", "exit_code": 0},
              {"command": "python -m unittest -v", "exit_code": 1}, {"command": LONG_COMMAND, "exit_code": None}],
         {"added": ["docs/new.md"], "removed": ["old.txt"], "modified": [r"src\very\long\path\module.py"]},
         {"input_tokens": 66803, "cached_input_tokens": 54656, "cache_write_input_tokens": 0,
          "output_tokens": 512, "reasoning_output_tokens": 6}),
        ("2026-11-13 05:07:55", r"D:\我的项目\RunLedger", "Which test would you run first, and why?", 2,
         "read-only", "completed", "019a-thread-two", "Run `test_run_resume_and_retrieve_evidence` first.",
         "", [], {"added": [], "removed": [], "modified": []}, {"input_tokens": 92701, "output_tokens": 649}),
        ("2026-11-13 06:00:00", "/home/me/web-app", HOSTILE, None, "workspace-write", "completed",
         "019a-thread-four", HOSTILE + "\n\n- [ok](https://example.com)\n- [bad](data:text/html,hi)",
         "", [{"command": "echo '<b>bold</b>'", "exit_code": 0}], None, None),
    ]
    with db:
        for created, repo, prompt, parent, access, state, thread, answer, error, cmds, changes, usage in rows:
            db.execute("""INSERT INTO runs(created,repo,prompt,parent,access,state,thread,answer,error,
                                           commands,changes,usage) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (created, repo, prompt, parent, access, state, thread, answer, error,
                        json.dumps(cmds), json.dumps(changes), json.dumps(usage)))
    db.close()


class HistoryApiTests(unittest.TestCase):
    """The History page's API: the 1.x dashboard's read-only guarantees, now inside the app server."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.db_path = self.base / "fixture.db"

    def serve(self, db_path):
        server = Server(0, Workspace(self.base / "workspace.db"), db_path)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.token = server.token
        return server.server_address[1]

    def fetch(self, port, path, headers=None, method="GET", token=True):
        headers = {**({"X-Threadwake-Token": self.token} if token else {}), **(headers or {})}
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def get_json(self, port, path):
        code, headers, body = self.fetch(port, path)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        return code, json.loads(body)

    def test_missing_database_is_reported_and_not_created(self):
        port = self.serve(self.db_path)
        code, status = self.get_json(port, "/api/history/status")
        self.assertEqual((code, status["ready"], status["code"]), (200, False, "missing_database"))
        code, body = self.get_json(port, "/api/history/runs")
        self.assertEqual((code, body["code"]), (503, "missing_database"))
        code, body = self.get_json(port, "/api/history/run?id=1")
        self.assertEqual((code, body["code"]), (503, "missing_database"))
        self.assertFalse(self.db_path.exists())
        self.assertEqual(self.fetch(port, "/", token=False)[0], 200)  # The page still loads to show setup steps.

    def test_database_without_runs_table(self):
        import sqlite3
        sqlite3.connect(self.db_path).close()
        port = self.serve(self.db_path)
        code, body = self.get_json(port, "/api/history/runs")
        self.assertEqual((code, body["code"]), (503, "missing_table"))

    def test_list_search_filter_and_pagination(self):
        make_fixture(self.db_path)
        port = self.serve(self.db_path)
        runs = lambda query="": self.get_json(port, "/api/history/runs" + query)[1]
        page = runs()
        self.assertEqual([r["id"] for r in page["runs"]], [4, 3, 2, 1])
        self.assertEqual(page["runs"][1]["parent"], 2)
        self.assertEqual(page["runs"][2]["repo_name"], "RunLedger")
        self.assertEqual(page["runs"][3]["created"], "2026-11-12 16:39:20")  # Stored value, unconverted.
        # Search covers prompts and answers (and repo paths, like `list --search`), case-insensitively.
        self.assertEqual([r["id"] for r in runs("?q=WHICH+FILE")["runs"]], [2])
        self.assertEqual([r["id"] for r in runs("?q=retrieve_evidence")["runs"]], [3])
        self.assertEqual([r["id"] for r in runs("?q=web-app")["runs"]], [4])
        page = runs("?state=failed")
        self.assertEqual(([r["id"] for r in page["runs"]], page["total"]), ([1], 1))
        self.assertEqual([r["id"] for r in runs("?state=completed&q=which")["runs"]], [3, 2])
        page = runs("?q=nothing-matches-this")
        self.assertEqual((page["runs"], page["total"], page["has_more"]), ([], 0, False))
        # Keyset pagination stays bounded and does not repeat rows.
        first = runs("?limit=3")
        self.assertEqual(([r["id"] for r in first["runs"]], first["has_more"], first["total"]), ([4, 3, 2], True, 4))
        second = runs(f"?limit=3&before={first['next_before']}")
        self.assertEqual(([r["id"] for r in second["runs"]], second["has_more"]), ([1], False))
        for bad in ("limit=0", "limit=999", "limit=abc", "before=-1"):
            self.assertEqual(self.get_json(port, "/api/history/runs?" + bad)[0], 400)
        _, status = self.get_json(port, "/api/history/status")
        self.assertEqual((status["total"], status["states"]), (4, {"completed": 3, "failed": 1}))

    def test_detail_matches_show_output_and_links_runs(self):
        make_fixture(self.db_path)
        port = self.serve(self.db_path)
        code, body = self.get_json(port, "/api/history/run?id=2")
        self.assertEqual(code, 200)
        db = rl.connect(self.db_path)
        self.addCleanup(db.close)
        self.assertEqual(body["run"], rl.get(db, 2))  # Same record `threadwake.py show 2` prints.
        self.assertEqual(body["children"], [3])
        self.assertEqual(body["run"]["commands"][1]["exit_code"], 1)
        self.assertIsNone(body["run"]["commands"][2]["exit_code"])
        _, child = self.get_json(port, "/api/history/run?id=3")
        self.assertEqual((child["run"]["parent"], child["parent_exists"]), (2, True))
        _, failed = self.get_json(port, "/api/history/run?id=1")
        self.assertIsNone(failed["run"]["usage"])
        self.assertEqual(failed["run"]["answer"], "")
        code, missing = self.get_json(port, "/api/history/run?id=999")
        self.assertEqual((code, missing["code"]), (404, "not_found"))
        self.assertEqual(self.fetch(port, "/api/history/run?id=abc")[0], 400)

    def test_corrupt_json_fields_are_returned_as_text(self):
        make_fixture(self.db_path)
        db = rl.connect(self.db_path)
        with db:
            db.execute("UPDATE runs SET usage='{not json' WHERE id=1")
        db.close()
        port = self.serve(self.db_path)
        code, body = self.get_json(port, "/api/history/run?id=1")
        self.assertEqual((code, body["run"]["usage"]), (200, "{not json"))

    def test_stored_html_is_inert_json(self):
        make_fixture(self.db_path)
        port = self.serve(self.db_path)
        code, headers, raw = self.fetch(port, "/api/history/run?id=4")
        self.assertEqual(code, 200)
        self.assertNotIn(b"<script", raw)
        self.assertNotIn(b"<img", raw)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(json.loads(raw)["run"]["prompt"], HOSTILE)  # Content is preserved exactly.
        _, page = self.get_json(port, "/api/history/runs?q=onerror")
        self.assertEqual([r["id"] for r in page["runs"]], [4])
        code, headers, html = self.fetch(port, "/", token=False)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
        self.assertIn(b'type="module" src="/js/main.js"', html)
        self.assertNotIn(b"__THREADWAKE_TOKEN__", html)
        self.assertIn(self.token.encode(), html)

    def test_history_is_read_only_and_requests_are_guarded(self):
        make_fixture(self.db_path)
        digest = hashlib.sha256(self.db_path.read_bytes()).hexdigest()
        port = self.serve(self.db_path)
        for path in ("/api/history/status", "/api/history/runs?q=x", "/api/history/run?id=1", "/api/history/run?id=999"):
            self.fetch(port, path)
        self.assertEqual(self.fetch(port, "/api/history/run?id=1", method="DELETE")[0], 405)
        self.assertEqual(self.fetch(port, "/api/history/runs", token=False)[0], 403)
        self.assertEqual(self.fetch(port, "/api/history/runs", headers={"Host": "evil.example"})[0], 421)
        self.assertEqual(self.fetch(port, "/api/history/runs", method="POST",
                                    headers={"Origin": "https://evil.example"})[0], 403)
        for path in ("/../threadwake.py", "/js/../../server.py", "/%2e%2e/threadwake.py", "/threadwake.py", "/static/js/main.js"):
            self.assertEqual(self.fetch(port, path, token=False)[0], 404, path)
        code, headers, _ = self.fetch(port, "/js/pages/history.js", token=False)
        self.assertEqual((code, headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        self.assertEqual(hashlib.sha256(self.db_path.read_bytes()).hexdigest(), digest)
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["fixture.db", "workspace.db"])

    def test_cli_dashboard_opens_history_without_creating_the_database(self):
        from unittest import mock
        missing = self.base / "nested" / "runs.db"
        for argv in (["--db", str(missing), "dashboard", "--no-browser"],
                     ["dashboard", "--db", str(missing), "--port", "9000", "--no-browser"]):
            with mock.patch("sys.argv", ["runledger.py", *argv]), \
                    mock.patch("threadwake.web.server.main", return_value=0) as app:
                self.assertEqual(rl.main(), 0)
            args = app.call_args.args[0]
            self.assertEqual(args[args.index("--db") + 1], str(missing))
            self.assertEqual(args[args.index("--page") + 1], "history")
            self.assertIn("--no-browser", args)
        self.assertEqual(args[args.index("--port") + 1], "9000")
        self.assertFalse(missing.parent.exists())

    def test_app_refuses_to_listen_beyond_loopback(self):
        from threadwake.web.server import main
        with self.assertRaises(SystemExit):
            main(["--host", "0.0.0.0", "--no-browser"])


if __name__ == "__main__":
    unittest.main()
