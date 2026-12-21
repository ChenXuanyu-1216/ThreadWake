"""Whether the user's own Claude Code is installed and signed in. Threadwake keeps no Claude credentials.

The check runs `claude auth status`, as the engine's Claude Code plugin does, and keeps only a
ready / not-ready verdict: the command's output (which names the signed-in account) is never returned.
"""
import json
import os
import shutil
import subprocess
import threading
import time

PROGRAM_ENV = "THREADWAKE_CLAUDE"
MESSAGES = {
    "checking": "Checking Claude Code.",
    "missing": "Install Claude Code, or set THREADWAKE_CLAUDE to its executable.",
    "signed_out": "Sign in to Claude Code with: claude auth login",
    "ready": "Claude Code is ready.",
    "unavailable": "Could not check Claude Code. Run claude auth status in a terminal.",
}


def locate():
    """The command line that starts the user's Claude Code, or None when it is not installed."""
    configured = os.environ.get(PROGRAM_ENV)
    if configured:
        return [configured]
    found = shutil.which("claude")
    return [found] if found else None


def verdict(state):
    return {"state": state, "message": MESSAGES[state]}


def check(command):
    if not command:
        return verdict("missing")
    try:
        result = subprocess.run([*command, "auth", "status"], capture_output=True, encoding="utf-8",
                                errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return verdict("missing")
    except (OSError, subprocess.TimeoutExpired):
        return verdict("unavailable")
    try:
        status = json.loads(result.stdout)
    except ValueError:
        return verdict("signed_out")
    return verdict("ready" if isinstance(status, dict) and status.get("loggedIn") is True else "signed_out")


class Availability:
    """A cached check that refreshes in the background, so a slow CLI never holds up a page load."""

    def __init__(self, probe=None, ttl=60, checking=None):
        self.checking = checking or verdict("checking")
        self.probe = probe or (lambda: check(locate()))
        self.ttl = ttl
        self.lock = threading.Lock()
        self.value = None
        self.checked = 0.0
        self.thread = None

    def get(self):
        with self.lock:
            stale = self.value is None or time.monotonic() - self.checked > self.ttl
            if stale and (self.thread is None or not self.thread.is_alive()):
                self.thread = threading.Thread(target=self.refresh, daemon=True)
                self.thread.start()
            return self.value or self.checking

    def refresh(self):
        value = self.probe()
        with self.lock:
            self.value, self.checked = value, time.monotonic()

    def join(self, timeout=30):
        if self.thread:
            self.thread.join(timeout)
