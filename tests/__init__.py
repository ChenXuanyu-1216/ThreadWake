"""Test package. No test may start the developer's own Claude Code or use their Claude account.

The app checks Claude Code in the background whenever a page loads. Point that check at a program
that cannot exist, so a suite run never executes a real `claude`. Tests that need Claude Code
behaviour use fixture programs and logs instead (see test_claude.py).
"""
import os
from pathlib import Path
import tempfile

os.environ["THREADWAKE_CLAUDE"] = str(Path(tempfile.gettempdir()) / "threadwake-tests-no-claude" / "claude.exe")
