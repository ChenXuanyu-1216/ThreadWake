"""Compatibility module for scheduler rules created by Threadwake 1.x.

threadwake.hub.rules.migrate() rewrites those rules to run threadwake.workspace.scheduler.
"""
from threadwake.workspace.scheduler import collect, main

__all__ = ["collect", "main"]

if __name__ == "__main__":
    main()
