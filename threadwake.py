"""Threadwake command-line entry point: python threadwake.py <command>.

Hub rules and launchers reference this path, so keep it. The code lives in the threadwake package.
"""
import sys

from threadwake.cli import entrypoint


if __name__ == "__main__":
    sys.exit(entrypoint())
