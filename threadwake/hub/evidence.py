"""Read only Codex command evidence from the local worker's retained turn logs."""
import json
from pathlib import Path
import re


def read_turns(home: Path, run: int, *, include_answer=False):
    if run < 1:
        raise ValueError("Run ID must be positive.")
    paths = []
    for path in (home / "worker" / "runs").glob(f"{run}-*/stdout-*.log"):
        attempt = re.fullmatch(rf"{run}-([0-9]+)", path.parent.name)
        turn = re.fullmatch(r"stdout-([0-9]+)\.log", path.name)
        if attempt and turn:
            paths.append((int(attempt[1]), int(turn[1]), path))
    if not paths:
        raise ValueError(f"No local worker output for loop run {run}. Use loop why {run} for its timeline.")
    turns = []
    for attempt, turn, path in sorted(paths):
        record = {"attempt": attempt, "turn": turn, "thread": None, "commands": [], "exit_code": None}
        answer = None
        completed = False
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("type") == "thread.started":
                    record["thread"] = event.get("thread_id")
                item = event.get("item")
                if event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "command_execution":
                    record["commands"].append({"command": item.get("command"), "exit_code": item.get("exit_code")})
                if include_answer:
                    if event.get("type") == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
                        answer = item.get("text")
                    elif event.get("type") == "turn.completed":
                        completed = True
        exit_file = path.with_name(f"exit-{turn}")
        if exit_file.is_file():
            value = exit_file.read_text().strip()
            if re.fullmatch(r"-?\d+", value):
                record["exit_code"] = int(value)
        if include_answer:
            record["answer"] = answer if completed else None
        turns.append(record)
    return {"run": run, "turns": turns}


def answers(home: Path, run: int):
    """Completed Codex answers retained for a run, oldest first."""
    turns = [turn for turn in read_turns(home, run, include_answer=True)["turns"] if turn["answer"]]
    if not turns:
        raise ValueError("No completed Codex answers retained for this run.")
    return [{"attempt": turn["attempt"], "turn": turn["turn"], "answer": turn["answer"]} for turn in turns]
