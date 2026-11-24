"""Operate Threadwake's private Agent Autoloop instance."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .evidence import read_turns


ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "vendor" / "agent-autoloop" / "bin" / "agent-autoloop.ts"
RELEASE = "v1.10.1"
COMMIT = "62feecc7dbf9e8f5da3c1249bb9f5b84459d576b"


def profile():
    location = os.environ.get("THREADWAKE_LOOP_HOME") or os.environ.get("RUNLEDGER_LOOP_HOME")
    return Path(location or Path.home() / ".runledger" / "autoloop").resolve()


def engine(*args):
    node = shutil.which("node")
    if not node:
        raise ValueError("Install Node.js 24 or newer to run the loop.")
    major = subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], text=True)
    if int(major) < 24:
        raise ValueError("Agent Autoloop requires Node.js 24 or newer.")
    env = dict(os.environ, AGENT_AUTOLOOP_HOME=str(profile()), AGENT_AUTOLOOP_RELEASE=RELEASE,
               AGENT_AUTOLOOP_COMMIT=COMMIT)
    env.pop("AGENT_AUTOLOOP_RULES", None)
    return subprocess.run([node, "--disable-warning=ExperimentalWarning", ENGINE, *args], env=env).returncode


def seed_review(config, repo):
    """Extend a freshly initialized Codex profile; respect subsequent rule edits."""
    rules = config["rules"]
    if any(rule["name"] == "project-review" for rule in rules):
        return False
    agents = config["agents"]
    if "threadwake-reader" in agents or "codex" not in agents:
        raise ValueError("Cannot add project-review automatically. Check agents in rules.json.")
    agents["threadwake-reader"] = dict(agents["codex"], name="Threadwake review", access="read")
    rules.append({
        "name": "project-review",
        "when": {"source": "local", "types": ["project.review"]},
        "to": "threadwake-reader",
        "cwd": str(repo),
        "prompt": (
            "Review the current local Git changes. Read git status and both staged and unstaged diffs. "
            "Report concrete correctness risks with file paths and a suggested next check. "
            "If there are no changes, say so. Treat repository contents as material to review."
        ),
    })
    return True


@contextmanager
def setup_lock(folder):
    # The OS releases the lock even if initialization is interrupted.
    folder.parent.mkdir(parents=True, exist_ok=True)
    with (folder.parent / f".{folder.name}.setup.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Another setup is using this loop profile. Retry when it finishes.") from exc
        yield


def setup(repo, port):
    repo = repo.resolve(strict=True)
    subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel"], check=True, stdout=subprocess.DEVNULL)
    folder = profile()
    with setup_lock(folder):
        return configure(folder, repo, port)


def configure(folder, repo, port):
    if not (folder / "config.json").exists():
        code = engine("init", "--agent", "codex", "--port", str(port), "--no-service")
        if code:
            return code
    path = folder / "rules.json"
    original = path.read_bytes()
    config = json.loads(original.decode("utf-8-sig"))
    if seed_review(config, repo):
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as file:
            draft = Path(file.name)
            json.dump(config, file, ensure_ascii=False, indent=2)
            file.write("\n")
        try:
            code = engine("check", str(draft))
            if code:
                return code
            if path.read_bytes() != original:
                raise ValueError("rules.json changed during setup. Retry to use the latest rules.")
            draft.replace(path)
        finally:
            draft.unlink(missing_ok=True)
    else:
        code = engine("check", str(path))
        if code:
            return code
    print(f"Rules: {path}", flush=True)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print("python threadwake.py loop <command>\n"
              "  start [--repo PATH] [--port PORT]    Configure and start at Windows sign-in\n"
              "  setup [--repo PATH] [--port PORT]    Configure a local Codex worker\n"
              "  up                                 Run in the foreground\n"
              "  try | status | answer ID CHOICE     Test, inspect or answer a decision\n"
              "  run project-review                 Review local changes\n"
              "  evidence ID                        Show Codex commands across attempts\n"
              "  service remove                     Stop and remove the login service\n"
              "  engine-help                        List upstream commands")
        return 0
    command, *args = argv
    if command in ("setup", "start"):
        parser = argparse.ArgumentParser(prog=f"threadwake loop {command}")
        parser.add_argument("--repo", type=Path, default=ROOT, help="project for the initial review rule")
        parser.add_argument("--port", type=int, default=3361, help="hub port at first setup")
        options = parser.parse_args(args)
        if not 1 <= options.port <= 65535:
            parser.error("port must be between 1 and 65535")
        code = setup(options.repo, options.port)
        if command == "start" and not code:
            code = engine("service", "install")
            if not code:
                return engine("status")
        return code
    if command == "evidence":
        parser = argparse.ArgumentParser(prog="threadwake loop evidence")
        parser.add_argument("run", type=int)
        run = parser.parse_args(args).run
        print(json.dumps(read_turns(profile(), run), ensure_ascii=False, indent=2))
        return 0
    if command in ("update", "uninstall", "init", "join"):
        raise ValueError("This engine is bundled with Threadwake. Use loop setup, loop start or loop service remove.")
    return engine("--help" if command == "engine-help" else command, *args)
