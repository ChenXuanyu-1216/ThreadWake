"""Compatibility entry point for scripts that use the original RunLedger name."""
import sys

from threadwake import connect, delta, entrypoint, execute, get, main, snapshot


if __name__ == "__main__":
    sys.exit(entrypoint())
