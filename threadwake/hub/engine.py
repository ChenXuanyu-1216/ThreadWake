"""Launch the vendored Agent Autoloop engine with Threadwake's private profile."""
import os
import shutil
import subprocess

from ..paths import ENTRY, ROOT, profile, python_program
from .messages import translate


ENGINE = ROOT / "vendor" / "agent-autoloop" / "bin" / "agent-autoloop.ts"
RELEASE = "v1.10.1"
COMMIT = "62feecc7dbf9e8f5da3c1249bb9f5b84459d576b"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _command(args):
    node = shutil.which("node")
    if not node:
        raise ValueError("Install Node.js 24 or newer to run the loop.")
    major = subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], text=True,
                                    creationflags=NO_WINDOW)
    if int(major) < 24:
        raise ValueError("Agent Autoloop requires Node.js 24 or newer.")
    env = dict(os.environ, AGENT_AUTOLOOP_HOME=str(profile()), AGENT_AUTOLOOP_RELEASE=RELEASE,
               AGENT_AUTOLOOP_COMMIT=COMMIT)
    env.pop("AGENT_AUTOLOOP_RULES", None)
    return [node, "--disable-warning=ExperimentalWarning", str(ENGINE), *args], env


def engine(*args):
    """Run an engine command attached to this terminal and return its exit code."""
    command, env = _command(args)
    return subprocess.run(command, env=env).returncode


def check(path):
    """Validate a rules file with the engine; raise ValueError with its explanation."""
    command, env = _command(("check", str(path)))
    result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace",
                            stdin=subprocess.DEVNULL, timeout=120, creationflags=NO_WINDOW)
    if result.returncode:
        raise ValueError(translate(result.stderr.strip() or result.stdout.strip()) or "The rules check failed.")
    return result.stdout.strip()


def run_loop(*args):
    """Run `threadwake.py loop ...` in a child process, for callers without a console."""
    result = subprocess.run(
        [str(python_program()), str(ENTRY), "loop", *args], cwd=ROOT,
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
        env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=120, creationflags=NO_WINDOW,
    )
    if result.returncode:
        raise ValueError(translate(result.stderr.strip() or result.stdout.strip()) or "The loop command failed.")
    return result.stdout.strip()
