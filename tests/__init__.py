"""Keep overview probes away from the developer's own CLI installations and accounts."""
import os
from pathlib import Path
import tempfile

os.environ["THREADWAKE_CLAUDE"] = str(Path(tempfile.gettempdir()) / "threadwake-tests-no-claude" / "claude.exe")
os.environ["THREADWAKE_CODEX"] = str(Path(tempfile.gettempdir()) / "threadwake-tests-no-codex" / "codex.exe")
