"""Report local Codex CLI login state without exposing the authentication mode or account."""
import os
import shutil
import subprocess

MESSAGES = {
    "checking": "Checking Codex.",
    "missing": "Install Codex CLI, or set THREADWAKE_CODEX to its executable.",
    "signed_out": "Sign in to Codex with: codex login",
    "ready": "Codex is ready.",
    "unavailable": "Could not check Codex. Run codex login status in a terminal.",
}


def locate():
    program = os.environ.get("THREADWAKE_CODEX") or os.environ.get("RUNLEDGER_CODEX") or shutil.which("codex")
    return [program] if program else None


def verdict(state):
    return {"state": state, "message": MESSAGES[state]}


def check(command):
    if not command:
        return verdict("missing")
    try:
        result = subprocess.run([*command, "login", "status"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return verdict("missing")
    except (OSError, subprocess.TimeoutExpired):
        return verdict("unavailable")
    if result.returncode == 0:
        return verdict("ready")
    return verdict("signed_out" if "not logged in" in result.stdout.lower() else "unavailable")
