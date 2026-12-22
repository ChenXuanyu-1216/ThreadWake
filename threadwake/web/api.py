"""Route table for the app's JSON API. Each handler takes (query, body) and returns JSON data."""
import threading
from urllib.parse import quote

from ..github import account as github
from ..github import reviews
from ..hub import codex
from ..hub.claude import Availability
from ..hub.client import hub_call, hub_state
from ..hub.engine import run_loop
from ..hub.rules import migrate
from ..ledger import history
from ..workspace.dispatch import SCHEDULER


def positive_int(value, message):
    if type(value) is not int or value < 1:
        raise ValueError(message)
    return value


def query_int(query, name):
    raw = query.get(name)
    if raw in (None, ""):
        return None
    if not raw.isdigit() or len(raw) > 18:
        raise ValueError(f"Invalid {name}.")
    return int(raw)


class Api:
    def __init__(self, workspace, history_db, shutdown):
        self.workspace = workspace
        self.history_db = history_db
        self.shutdown = shutdown
        self.start_lock = threading.Lock()
        self.codex = Availability(lambda: codex.check(codex.locate()), checking=codex.verdict("checking"))
        self.claude = Availability()
        self.routes = {
            ("GET", "/api/overview"): self.overview,
            ("GET", "/api/session"): lambda q, _: self.workspace.detail(q.get("id", "")),
            ("GET", "/api/github"): lambda q, _: github.account(),
            ("GET", "/api/history/status"): lambda q, _: history.status(self.history_db),
            ("GET", "/api/history/runs"): lambda q, _: history.query(self.history_db, q),
            ("GET", "/api/history/run"): lambda q, _: history.detail(self.history_db, q.get("id")),
            ("GET", "/api/reviews/runs"): lambda q, _: reviews.history(q.get("repo", ""), q.get("kind"),
                                                                         query_int(q, "before")),
            ("GET", "/api/reviews/report"): lambda q, _: reviews.report(query_int(q, "run")),
            ("POST", "/api/projects"): lambda _, d: self.workspace.add_project(d["path"], d.get("name"),
                                                                              d.get("github_repo")),
            ("POST", "/api/sessions"): lambda _, d: self.workspace.add_session(
                d["project"], d["mode"], d.get("agent", "codex"), d.get("cross_review", False), d.get("handoff", False)),
            ("POST", "/api/sessions/review"): lambda _, d: self.workspace.set_cross_review(d["session"], d["enabled"]),
            ("POST", "/api/messages"): lambda _, d: self.workspace.send(d["session"], d["id"], d["prompt"]),
            ("POST", "/api/schedules"): lambda _, d: self.workspace.schedule(d),
            ("POST", "/api/schedules/action"): lambda _, d: self.workspace.schedule_action(d["id"], d["action"]),
            ("POST", "/api/automations/action"): self.automation,
            ("POST", "/api/github/connect"): lambda _, d: github.connect(),
            ("POST", "/api/reviews/enable"): lambda _, d: reviews.add(d["repo"], d.get("every", 15),
                                                                         d.get("reviewer", "codex"), d.get("language", "en")),
            ("POST", "/api/reviews/reviewer"): lambda _, d: reviews.change_reviewer(d["repo"], d["reviewer"]),
            ("POST", "/api/reviews/language"): lambda _, d: reviews.change_language(d["repo"], d["language"]),
            ("POST", "/api/reviews/poll"): lambda _, d: reviews.poll_now(d["repo"]),
            ("POST", "/api/start"): self.start,
            ("POST", "/api/answer"): self.answer,
            ("POST", "/api/stop"): lambda _, d: hub_call(
                f"/v1/runs/{positive_int(d['run'], 'Invalid run.')}/cancel", {}),
            ("POST", "/api/shutdown"): self.close,
        }

    def handle(self, method, path, query, body):
        handler = self.routes.get((method, path))
        if handler is None:
            raise ValueError("Unknown action.")
        return handler(query, body)

    def overview(self, _query, _body):
        result = self.workspace.overview()
        state = hub_state()
        if state is None:
            result["hub"] = {"online": False}
        else:
            result["hub"] = {"online": True, "cards": state["cards"], "recent_cards": state.get("recentCards", []),
                             "lines": state["lines"], "runs": state["runs"], "agents": state["agents"]}
        result["reviews"] = reviews.repositories(state)
        result["history"] = history.status(self.history_db)
        result["agents"] = {"codex": self.codex.get(), "claude": self.claude.get()}
        return result

    def automation(self, _query, data):
        name, action = data["id"], data["action"]
        if action not in {"run", "pause", "resume"} or name == SCHEDULER:
            raise ValueError("Unknown automation action.")
        state = hub_call("/v1/state")
        if not any(line["id"] == name and line.get("next") for line in state["lines"]):
            raise ValueError("Unknown scheduled automation.")
        return hub_call(f"/v1/rules/{quote(name, safe='')}/{action}", {})

    def start(self, _query, _body):
        with self.start_lock:
            if hub_state() is None:
                migrate()
                run_loop("start")
            hub_call("/v1/state")
            return {"online": True}

    def answer(self, _query, data):
        card = positive_int(data["card"], "Invalid decision.")
        choice = data.get("choice")
        if choice is not None and (type(choice) is not int or choice < 0):
            raise ValueError("Invalid decision.")
        return hub_call(f"/v1/cards/{card}/answer", {} if choice is None else {"choice": choice})

    def close(self, _query, _body):
        threading.Thread(target=self.shutdown, daemon=True).start()
        return {"closed": True}
