"""The two agents Threadwake runs work on, and the user's own agent of each kind in rules.json."""
import os

from .claude import PROGRAM_ENV

# The key is the agent id in rules.json and the engine's `use`.
AGENTS = {"codex": "Codex", "claude": "Claude Code"}


def check_agent(agent):
    if agent not in AGENTS:
        raise ValueError("Choose Codex or Claude Code.")
    return agent


def other_agent(agent):
    return "claude" if check_agent(agent) == "codex" else "codex"


def base_agent(config, agent):
    """The user's own agent of this kind. Claude Code is added from the Codex worker the first time it is used."""
    codex = config["agents"].get("codex")
    if not codex or codex.get("use") != "codex":
        raise ValueError("Initialize the local Codex worker first.")
    if agent == "codex":
        return codex
    base = config["agents"].get(agent)
    if base is None:
        base = {"name": AGENTS[agent], "worker": codex["worker"], "use": agent, "access": "edit"}
        if os.environ.get(PROGRAM_ENV):
            base["program"] = os.environ[PROGRAM_ENV]
        config["agents"][agent] = base
    elif base.get("use") != agent:
        raise ValueError(f"rules.json already has an agent named {agent} that is not {AGENTS[agent]}. Rename it first.")
    return base
