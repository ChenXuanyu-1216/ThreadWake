"""Filesystem locations and environment variables shared by every layer."""
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "threadwake.py"
GITHUB_DATA = ROOT / ".threadwake" / "github"


def profile():
    """The private Agent Autoloop profile: rules, hub database, credentials and worker output."""
    location = os.environ.get("THREADWAKE_LOOP_HOME") or os.environ.get("RUNLEDGER_LOOP_HOME")
    return Path(location or Path.home() / ".runledger" / "autoloop").resolve()


def runs_db():
    """The direct-run ledger written by `threadwake.py run`."""
    return Path.home() / ".runledger" / "runs.db"


def workspace_db():
    folder = profile()
    return folder.parent / (folder.name + "-workspace.db")


def python_program():
    """pythonw has no console; captured child output needs the matching python.exe."""
    python = Path(sys.executable)
    return python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python
