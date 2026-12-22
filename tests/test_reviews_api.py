"""The PR reviews page's service and its HTTP routes, with the hub simulated."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from threadwake.github import reviews
from threadwake.github.workflow import review_prompt
from threadwake.web.server import Server
from threadwake.workspace.store import Workspace


STATE = {"lines": [
    {"id": "github-poll:alex/notes", "next": "2026-12-02T10:15:00.000Z", "every": "every 15 minutes", "paused": None},
    {"id": "github-review:alex/notes", "next": None},
    {"id": "github-poll:team/app", "next": "2026-12-02T10:30:00.000Z", "paused": {"by": "owner"}},
    {"id": "project-review", "next": None},
], "cards": [], "recentCards": [], "runs": [], "agents": []}


class ReviewServiceTests(unittest.TestCase):
    def setUp(self):  # the review language is read from rules.json: never from the owner's real profile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)

    def test_each_repository_says_its_review_language(self):
        def languages(text=None):
            if text is not None:
                (self.home / "rules.json").write_text(text, encoding="utf-8")
            return [r["language"] for r in reviews.repositories(STATE)]

        def rules(prompt):
            return json.dumps({"rules": [{"name": "github-review:alex/notes", "prompt": prompt}]})

        self.assertEqual(languages(), [None, None], "no rules file yet")
        self.assertEqual(languages("{ half written"), [None, None])
        for unfinished in ("[]", '{"rules": null}', '{"rules": [{}]}', '{"rules": ["x"]}',
                           '{"rules": [{"name": "github-review:alex/notes", "prompt": 5}]}'):
            self.assertEqual(languages(unfinished), [None, None], "a hand edit in progress must not break the page")
        for prompt, language in ((review_prompt("en"), "en"), (review_prompt("zh-CN"), "zh-CN"), ("Mine.", "custom")):
            self.assertEqual(languages(rules(prompt)), [language, None])

    def test_repositories_come_from_registered_poll_rules(self):
        repos = reviews.repositories(STATE)
        self.assertEqual([r["repo"] for r in repos], ["alex/notes", "team/app"])
        self.assertEqual(repos[0]["review"]["id"], "github-review:alex/notes")
        self.assertIsNone(repos[1]["review"], "a half-registered workflow still lists its poller")
        self.assertEqual(reviews.repositories(None), [])

    def test_history_poll_and_report_validate_input_before_calling_the_hub(self):
        with patch("threadwake.github.reviews.hub_call", return_value={"runs": []}) as hub:
            reviews.history("Alex/Notes", "review")
            reviews.history("alex/notes", "poll", 40)
            reviews.poll_now("alex/notes")
        self.assertEqual([c.args for c in hub.call_args_list], [
            ("/v1/runs?rule=github-review%3Aalex%2Fnotes",),
            ("/v1/runs?rule=github-poll%3Aalex%2Fnotes&before=40",),
            ("/v1/rules/github-poll%3Aalex%2Fnotes/run", {}),
        ])
        with patch("threadwake.github.reviews.hub_call") as hub:
            for call in (lambda: reviews.history("../etc", "review"), lambda: reviews.history("a/b", "comment"),
                         lambda: reviews.history("a/b", "poll", 0), lambda: reviews.poll_now("a b/c"),
                         lambda: reviews.add("a/b", 5), lambda: reviews.report(0), lambda: reviews.report(None)):
                with self.assertRaises(ValueError):
                    call()
            hub.assert_not_called()

    def test_enable_registers_through_the_checked_rules_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "autoloop"
            home.mkdir()
            (home / "rules.json").write_text(json.dumps({
                "sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
                "agents": {"codex": {"name": "Codex", "worker": "w", "use": "codex", "access": "edit"}},
            }), encoding="utf-8")
            with patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(home)), patch("threadwake.hub.rules.check") as check, \
                    patch("threadwake.github.workflow.GITHUB_DATA", Path(directory) / "evidence"):
                result = reviews.add("Alex/Notes", 30)
                again = reviews.add("alex/notes", 30)
            self.assertEqual((result["repo"], result["changed"], again["changed"]), ("alex/notes", True, False))
            self.assertEqual(check.call_count, 1)
            saved = json.loads((home / "rules.json").read_text(encoding="utf-8"))
            poll = next(r for r in saved["rules"] if r["name"] == "github-poll:alex/notes")
            self.assertEqual(poll["when"], {"cron": "*/30 * * * *"})
            poller = saved["agents"][poll["to"]]["command"]
            self.assertTrue(poller[1].endswith(os.path.join("threadwake", "github", "poll.py")))
            self.assertEqual(Path(poll["cwd"]).parent, (Path(directory) / "evidence").resolve())


class ReviewRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.base / "hub"))
        env.start()
        self.addCleanup(env.stop)
        self.server = Server(0, Workspace(self.base / "workspace.db"), self.base / "runs.db")
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None):
        headers = {"X-Threadwake-Token": self.server.token}
        data = None
        if body is not None:
            headers.update({"Content-Type": "application/json", "Origin": self.server.origin})
            data = json.dumps(body).encode()
        request = urllib.request.Request(self.server.origin + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_engine_language_is_per_request_and_defaults_to_english(self):
        original = "Codex 没有完成并留下实际结果"
        state = {**STATE, "runs": [{"summary": original}], "lines": [{"id": "timer", "every": "*/15 * * * *"}]}
        headers = {"X-Threadwake-Token": self.server.token, "X-Threadwake-Language": "zh-CN"}
        request = urllib.request.Request(self.server.origin + "/api/overview", headers=headers)
        with patch("threadwake.hub.client.hub_call", return_value=state):
            with urllib.request.urlopen(request, timeout=5) as response:
                hub = json.load(response)["hub"]
            self.assertEqual(hub["runs"][0]["summary"], original)
            self.assertEqual(hub["lines"][0]["every"], "每 15 分钟")
            _, body = self.call("/api/overview")
            self.assertEqual(body["hub"]["runs"][0]["summary"], "Codex didn't finish or leave a result")
            self.assertEqual(body["hub"]["lines"][0]["every"], "Every 15 minutes")

    def test_overview_reports_an_offline_hub_without_failing(self):
        code, body = self.call("/api/overview")
        self.assertEqual(code, 200)
        self.assertEqual((body["hub"], body["reviews"]), ({"online": False}, []))
        self.assertEqual(body["history"]["code"], "missing_database")

    def test_overview_lists_review_repositories_when_the_hub_is_online(self):
        with patch("threadwake.web.api.hub_state", return_value=STATE):
            _, body = self.call("/api/overview")
        self.assertTrue(body["hub"]["online"])
        self.assertEqual([r["repo"] for r in body["reviews"]], ["alex/notes", "team/app"])

    def test_review_routes(self):
        page = {"runs": [{"id": 7, "state": "done"}], "nextBefore": None}
        with patch("threadwake.github.reviews.hub_call", return_value=page) as hub:
            self.assertEqual(self.call("/api/reviews/runs?repo=alex/notes&kind=review"), (200, page))
            self.assertEqual(self.call("/api/reviews/poll", {"repo": "alex/notes"})[0], 200)
        self.assertEqual(hub.call_count, 2)
        self.assertEqual(self.call("/api/reviews/runs?repo=alex/notes&kind=review&before=x")[0], 400)
        code, body = self.call("/api/reviews/report?run=5")
        self.assertEqual(code, 400)
        self.assertIn("No local worker output", body["error"])
        self.assertEqual(self.call("/api/reviews/enable", {"repo": "not a repo"})[0], 400)
        self.assertEqual(self.call("/api/nope")[0], 400)

    def test_choosing_and_changing_the_reviewer_and_language(self):
        home = self.base / "hub"
        home.mkdir()
        (home / "rules.json").write_text(json.dumps({
            "sources": {"local": {"name": "Local"}}, "channels": {}, "rules": [],
            "agents": {"codex": {"name": "Codex", "worker": "w", "use": "codex", "access": "edit"}},
        }), encoding="utf-8")

        def reviewer():
            rules = json.loads((home / "rules.json").read_text(encoding="utf-8"))
            to = next(rule["to"] for rule in rules["rules"] if rule["name"] == "github-review:alex/notes")
            return rules["agents"][to]["use"]

        with patch("threadwake.hub.rules.check"), patch("threadwake.github.workflow.GITHUB_DATA", self.base / "evidence"):
            code, body = self.call("/api/reviews/reviewer", {"repo": "alex/notes", "reviewer": "claude"})
            self.assertEqual((code, body["error"]), (400, "This repository isn't being watched yet. Add it first."))
            code, body = self.call("/api/reviews/enable", {"repo": "alex/notes", "reviewer": "claude"})
            self.assertEqual((code, body["changed"], reviewer()), (200, True, "claude"))
            code, body = self.call("/api/reviews/enable", {"repo": "alex/notes"})
            self.assertEqual((code, body["changed"], reviewer()), (200, False, "claude"))
            code, body = self.call("/api/reviews/reviewer", {"repo": "Alex/Notes", "reviewer": "codex"})
            self.assertEqual((code, body), (200, {"repo": "alex/notes", "reviewer": "codex", "changed": True}))
            self.assertEqual(reviewer(), "codex")
            for data in ({"repo": "alex/notes", "reviewer": "gemini"}, {"repo": "alex/notes", "reviewer": ["codex"]},
                         {"repo": "alex/notes"}, {"repo": "not a repo", "reviewer": "codex"}):
                self.assertEqual(self.call("/api/reviews/reviewer", data)[0], 400, data)
            self.assertEqual(reviewer(), "codex")

            def language():
                with patch("threadwake.web.api.hub_state", return_value=STATE):
                    return self.call("/api/overview")[1]["reviews"][0]["language"]

            self.assertEqual(language(), "en")
            code, body = self.call("/api/reviews/language", {"repo": "Alex/Notes", "language": "zh-CN"})
            self.assertEqual((code, body), (200, {"repo": "alex/notes", "language": "zh-CN", "changed": True}))
            self.assertEqual(language(), "zh-CN")
            for data in ({"repo": "alex/notes", "language": "fr"}, {"repo": "alex/notes", "language": ["en"]},
                         {"repo": "alex/notes"}, {"repo": "team/app", "language": "en"}):
                self.assertEqual(self.call("/api/reviews/language", data)[0], 400, data)
            self.assertEqual(language(), "zh-CN")
            code, body = self.call("/api/reviews/enable", {"repo": "team/app", "language": "zh-CN"})
            self.assertEqual((code, body["changed"]), (200, True))
            with patch("threadwake.web.api.hub_state", return_value=STATE):
                overview = self.call("/api/overview")[1]
            self.assertEqual([r["language"] for r in overview["reviews"]], ["zh-CN", "zh-CN"])


if __name__ == "__main__":
    unittest.main()
