"""Compatibility entry point for GitHub poller rules created by Threadwake 1.x.

threadwake.hub.rules.migrate() rewrites those rules to run threadwake/github/poll.py directly.
"""
from pathlib import Path
import runpy

POLLER = Path(__file__).resolve().parents[1] / "threadwake" / "github" / "poll.py"

if __name__ == "__main__":
    runpy.run_path(str(POLLER), run_name="__main__")
