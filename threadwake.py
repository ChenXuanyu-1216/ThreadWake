"""Threadwake CLI and public run-history helpers."""
import sqlite3
import subprocess
import sys

from ledger.cli import main
from ledger.evidence import connect, delta, execute, get, snapshot


def entrypoint():
    try:
        return main()
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    sys.exit(entrypoint())
