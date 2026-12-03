# CLAUDE.md

@AGENTS.md

## Claude Code specifics

- The rules in `AGENTS.md` (imported above) are binding: hard constraints, the Superpowers-style workflow and the GitNexus gate.
- Superpowers is not installed as a plugin here. Do not invoke `superpowers:*` skills or claim to have used them. Follow the workflow in `AGENTS.md` by hand.
- GitNexus has no MCP server configured for this repository. Use the CLI that the gate installs: `node .gitnexus/tool/node_modules/gitnexus/dist/cli/index.js`. If `.gitnexus/tool` is missing, run `python scripts/gitnexus_gate.py --install-only`.
- Commit on a feature branch, never directly on `main`. Every commit goes through the pre-commit gate. Never use `--no-verify`.
- When you report a gate result, quote the risk level and the verdict for each step from `.gitnexus/gate-report.json`. If a step did not run, say that it did not run.
