"""Loopback-only HTTP server for the Threadwake app."""
import argparse
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import threading
from urllib.parse import parse_qs, quote, urlsplit
import webbrowser

from ..github import account as github
from ..hub.client import hub_call
from ..hub.engine import run_loop
from ..hub.rules import migrate
from ..workspace.dispatch import SCHEDULER
from ..workspace.store import Workspace


STATIC = Path(__file__).with_name("static")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/styles.css": ("styles.css", "text/css")}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, workspace):
        super().__init__(("127.0.0.1", port), Handler)
        self.workspace = workspace
        self.token = secrets.token_urlsafe(32)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.start_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def respond(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, value):
        self.respond(status, json.dumps(value, ensure_ascii=True).encode("utf-8"), "application/json")

    def handle_request(self, method):
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self.json(403, {"error": "Invalid local host."})
            return
        path = urlsplit(self.path).path
        if method == "GET" and path in ASSETS:
            filename, media = ASSETS[path]
            content = (STATIC / filename).read_bytes()
            if path == "/":
                content = content.replace(b"__WORKSPACE_TOKEN__", self.server.token.encode())
            self.respond(200, content, media)
            return
        if method == "GET" and path == "/health":
            self.json(200, {"app": "threadwake-workspace"})
            return
        if self.headers.get("X-Threadwake-Token") != self.server.token:
            self.json(403, {"error": "Open the workspace from its own local page."})
            return
        if method == "POST" and self.headers.get("Origin") != self.server.origin:
            self.json(403, {"error": "Invalid request origin."})
            return
        try:
            data = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    raise ValueError("Invalid request size.")
                if self.headers.get_content_type() != "application/json":
                    raise ValueError("Expected JSON.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object.")
            result = self.action(method, path, data)
            self.json(200, result)
        except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            self.json(400, {"error": str(exc) or "Request failed."})

    def action(self, method, path, data):
        workspace = self.server.workspace
        if method == "GET":
            if path == "/api/overview":
                result = workspace.overview()
                try:
                    state = hub_call("/v1/state")
                    result["hub"] = {"online": True, "cards": state["cards"], "lines": state["lines"],
                                     "runs": state["runs"], "agents": state["agents"]}
                except (ValueError, OSError, KeyError) as exc:
                    result["hub"] = {"online": False, "error": str(exc)}
                return result
            if path == "/api/session":
                session = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
                return workspace.detail(session)
            if path == "/api/github":
                return github.account()
        elif path == "/api/projects":
            return workspace.add_project(data["path"], data.get("name"), data.get("github_repo"))
        elif path == "/api/sessions":
            return workspace.add_session(data["project"], data["mode"])
        elif path == "/api/messages":
            return workspace.send(data["session"], data["id"], data["prompt"])
        elif path == "/api/github/connect":
            return github.connect()
        elif path == "/api/schedules":
            return workspace.schedule(data)
        elif path == "/api/schedules/action":
            return workspace.schedule_action(data["id"], data["action"])
        elif path == "/api/automations/action":
            name, action = data["id"], data["action"]
            if action not in {"run", "pause", "resume"} or name == SCHEDULER:
                raise ValueError("Unknown automation action.")
            state = hub_call("/v1/state")
            if not any(line["id"] == name and line.get("next") for line in state["lines"]):
                raise ValueError("Unknown scheduled automation.")
            return hub_call(f"/v1/rules/{quote(name, safe='')}/{action}", {})
        elif path == "/api/start":
            with self.server.start_lock:
                try:
                    hub_call("/v1/state")
                except (ValueError, OSError):
                    migrate()
                    run_loop("start")
                hub_call("/v1/state")
                return {"online": True}
        elif path == "/api/answer":
            card = data["card"]
            choice = data.get("choice")
            if type(card) is not int or card < 1 or (choice is not None and (type(choice) is not int or choice < 0)):
                raise ValueError("Invalid decision.")
            body = {} if choice is None else {"choice": choice}
            return hub_call(f"/v1/cards/{card}/answer", body)
        elif path == "/api/stop":
            run = data["run"]
            if type(run) is not int or run < 1:
                raise ValueError("Invalid run.")
            return hub_call(f"/v1/runs/{run}/cancel", {})
        elif path == "/api/shutdown":
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return {"closed": True}
        raise ValueError("Unknown workspace action.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="threadwake app", description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    try:
        server = Server(args.port, Workspace())
    except OSError:
        # Double-clicking a second time should reopen the active workspace.
        connection = http.client.HTTPConnection("127.0.0.1", args.port, timeout=3)
        try:
            connection.request("GET", "/health")
            response = connection.getresponse()
            alive = response.status == 200 and json.loads(response.read()).get("app") == "threadwake-workspace"
        except (ValueError, OSError, http.client.HTTPException):
            alive = False
        finally:
            connection.close()
        if alive:
            webbrowser.open(f"http://127.0.0.1:{args.port}")
            return
        import tkinter.messagebox
        tkinter.messagebox.showerror("Threadwake Workspace", f"Cannot open the local workspace on port {args.port}.")
        return
    try:
        if not args.no_browser:
            webbrowser.open(server.origin)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
