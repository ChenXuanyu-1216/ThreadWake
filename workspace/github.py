"""Local GitHub account connection through the official GitHub CLI."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit
import webbrowser


def executable():
    found = shutil.which("gh")
    if found:
        return found
    for prefix in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if prefix:
            candidate = Path(prefix) / "GitHub CLI" / "gh.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def gh_json(program, *args):
    result = subprocess.run([program, *args], capture_output=True, encoding="utf-8",
                            errors="replace", stdin=subprocess.DEVNULL, timeout=30,
                            env=dict(os.environ, GH_PROMPT_DISABLED="1"),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError("GitHub CLI could not complete the request. Check its sign-in and your network.")
    return json.loads(result.stdout)


def account():
    disconnected = {"repositories": []}
    program = executable()
    if not program:
        return dict(disconnected, status="install")
    try:
        user = gh_json(program, "api", "--hostname", "github.com", "user")
    except (ValueError, OSError, subprocess.SubprocessError):
        return dict(disconnected, status="connect")
    identity = dict(disconnected, status="connected", login=user["login"], name=user.get("name") or user["login"])
    try:
        rows = gh_json(program, "api", "--hostname", "github.com", "--paginate", "--slurp",
                       "user/repos?per_page=100&sort=updated")
    except (ValueError, OSError, subprocess.SubprocessError):
        return dict(identity, error="Signed in, but repositories could not be retrieved.")
    repos = [{"name": row["name"], "full_name": row["full_name"], "private": bool(row["private"]),
              "description": row.get("description") or "", "archived": bool(row.get("archived"))}
             for page in rows for row in page]
    return dict(identity, repositories=repos)


def connect():
    program = executable()
    if not program:
        webbrowser.open("https://cli.github.com/")
        return {"status": "install"}
    subprocess.Popen([program, "auth", "login", "--hostname", "github.com", "--git-protocol", "https",
                      "--web", "--clipboard"], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    return {"status": "connecting"}


def repo_for(folder):
    """Recognize an existing local checkout without fetching or exposing credentials."""
    try:
        result = subprocess.run(["git", "-C", str(folder), "remote", "get-url", "origin"],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=5,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    remote = result.stdout.strip()
    if remote.startswith("git@github.com:"):
        path = remote.split(":", 1)[1]
    else:
        parsed = urlsplit(remote)
        if parsed.hostname != "github.com" or parsed.scheme not in {"https", "http", "ssh"}:
            return None
        path = parsed.path.strip("/")
    path = path.removesuffix(".git").rstrip("/")
    return path if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", path) else None
