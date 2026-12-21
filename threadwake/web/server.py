"""Loopback-only HTTP server for the Threadwake app.

Security model: the server binds 127.0.0.1, rejects foreign Host headers (DNS rebinding),
requires a per-launch token on every API call and a same-origin Origin on writes, and
serves a strict Content-Security-Policy. Stored and remote text is rendered as text.
"""
import argparse
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit
import webbrowser

from ..hub.messages import native_messages
from ..hub.rules import migrate
from ..ledger.history import HistoryError
from ..paths import runs_db
from ..workspace.store import Workspace
from .api import Api


STATIC = Path(__file__).with_name("static")
MEDIA = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
PAGES = ("sessions", "tasks", "reviews", "history", "github")
LOOPBACK = {"127.0.0.1", "localhost"}
HEADERS = {
    "Content-Security-Policy": ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def assets():
    """Map URL paths to static files once, so no request path ever reaches the filesystem."""
    found = {"/": STATIC / "index.html"}
    for path in STATIC.rglob("*"):
        if path.is_file() and path.suffix in MEDIA and path.name != "index.html":
            found["/" + path.relative_to(STATIC).as_posix()] = path
    return found


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second server silently share a busy port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port, workspace, history_db=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.workspace = workspace
        self.token = secrets.token_urlsafe(32)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.assets = assets()
        self.api = Api(workspace, Path(history_db or runs_db()), self.shutdown)


class Handler(BaseHTTPRequestHandler):
    server_version = "Threadwake"
    sys_version = ""

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def not_allowed(self):
        self.json(405, {"error": "Method not allowed."}, {"Allow": "GET, POST"})

    do_PUT = do_PATCH = do_DELETE = do_HEAD = not_allowed

    def respond(self, status, body, content_type, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in {**HEADERS, **(extra or {})}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, value, extra=None):
        # Escaping "<" keeps stored HTML-like text inert even if the JSON is misinterpreted.
        text = json.dumps(value, ensure_ascii=True).replace("<", "\\u003c")
        self.respond(status, text.encode("ascii"), "application/json", extra)

    def handle_request(self, method):
        server = self.server
        if self.headers.get("Host") != urlsplit(server.origin).netloc:
            self.json(421, {"error": "Unexpected Host header."})
            return
        url = urlsplit(self.path)
        if method == "GET" and url.path in server.assets:
            file = server.assets[url.path]
            content = file.read_bytes()
            if url.path == "/":
                content = content.replace(b"__THREADWAKE_TOKEN__", server.token.encode())
            self.respond(200, content, MEDIA[file.suffix])
            return
        if method == "GET" and url.path == "/health":
            self.json(200, {"app": "threadwake"})
            return
        if not url.path.startswith("/api/"):
            self.json(404, {"error": "No such page."})
            return
        if self.headers.get("X-Threadwake-Token") != server.token:
            self.json(403, {"error": "Open Threadwake from its own local page."})
            return
        if method == "POST" and self.headers.get("Origin") != server.origin:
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
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            token = native_messages.set(self.headers.get("X-Threadwake-Language") == "zh-CN")
            try:
                result = server.api.handle(method, url.path, query, data)
            finally:
                native_messages.reset(token)
            self.json(200, result)
        except HistoryError as exc:
            self.json(exc.status, {"error": exc.message, "code": exc.code})
        except sqlite3.Error as exc:
            self.json(500, {"error": f"Database error: {exc}", "code": "database_error"})
        except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            self.json(400, {"error": str(exc) or "Request failed."})


def running(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        return response.status == 200 and json.loads(response.read()).get("app") in {"threadwake",
                                                                                     "threadwake-workspace"}
    except (ValueError, OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def fail(message):
    if sys.stdout is None:  # pythonw: no console to print to.
        import tkinter.messagebox
        tkinter.messagebox.showerror("Threadwake", message)
        return 1
    raise OSError(message)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="threadwake app", description="Open the Threadwake app in your browser.")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--host", default="127.0.0.1", help="loopback only: 127.0.0.1 or localhost")
    parser.add_argument("--db", type=Path, help="run-history database for the History page")
    parser.add_argument("--page", choices=PAGES, default="sessions", help="page to open")
    parser.add_argument("--no-browser", action="store_true", help="only print the URL")
    args = parser.parse_args(argv)
    if args.host not in LOOPBACK:
        parser.error("Threadwake only listens on this computer (127.0.0.1). Anyone who can reach another "
                     "address could control your agents.")
    try:
        migrate()
    except (ValueError, OSError, subprocess.SubprocessError, json.JSONDecodeError):
        pass  # The Start hub action repeats the migration and reports problems.
    try:
        server = Server(args.port, Workspace(), args.db)
    except OSError:
        if running(args.port):
            webbrowser.open(f"http://127.0.0.1:{args.port}/#{args.page}")
            return 0
        return fail(f"Cannot open Threadwake on port {args.port}. Choose another port with --port.")
    url = f"{server.origin}/#{args.page}"
    if sys.stdout is not None:
        print(f"Threadwake: {url}\nPress Ctrl+C to stop.", flush=True)
    try:
        if not args.no_browser:
            webbrowser.open(url)
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
