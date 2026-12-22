"""`threadwake.py loop`: operate Threadwake's private Agent Autoloop instance."""
import argparse
import json
from pathlib import Path

from ..paths import GITHUB_DATA, profile
from .engine import engine
from .evidence import answers, read_turns
from .rules import migrate, setup


USAGE = """python threadwake.py loop <command>
  start [--repo PATH] [--port PORT]    Configure and start at Windows sign-in
  setup [--repo PATH] [--port PORT]    Configure a local Codex worker
  up                                 Run in the foreground
  try | status | answer ID CHOICE     Test, inspect or answer a decision
  run project-review                 Review local changes
  github setup|poll|runs|report      Automate public GitHub PR reviews
  evidence ID                        Show Codex commands across attempts
  service remove                     Stop and remove the login service
  engine-help                        List upstream commands"""


def github(args):
    from ..github.poll import repository
    from ..github.workflow import REVIEW_LANGUAGES, enable, rule_names, set_language, set_reviewer
    from .agents import AGENTS

    parser = argparse.ArgumentParser(prog="threadwake loop github")
    sub = parser.add_subparsers(dest="action", required=True)
    install = sub.add_parser("setup", help="register a public repository for automatic PR review")
    install.add_argument("repo", type=repository)
    install.add_argument("--every", type=int, choices=(15, 30, 60), default=15, help="polling interval in minutes")
    install.add_argument("--reviewer", choices=tuple(AGENTS),
                         help="who reviews: codex (the default) or claude; also changes a repository already watched")
    install.add_argument("--language", choices=tuple(REVIEW_LANGUAGES),
                         help="review language: en (the default) or zh-CN; also changes a repository already watched")
    install.add_argument("--data-dir", type=Path, default=GITHUB_DATA, help="directory for public PR evidence")
    sub.add_parser("poll", help="poll the repository now").add_argument("repo", type=repository)
    sub.add_parser("runs", help="show PR-review history").add_argument("repo", type=repository)
    sub.add_parser("report", help="read completed review answers from local worker logs").add_argument("run", type=int)
    options = parser.parse_args(args)
    if options.action == "report":
        for turn in answers(profile(), options.run):
            print(f"Run {options.run}, attempt {turn['attempt']}, turn {turn['turn']}\n{turn['answer']}\n")
        return 0
    poll_name, review_name = rule_names(options.repo)
    if options.action == "poll":
        return engine("run", poll_name)
    if options.action == "runs":
        return engine("runs", review_name)
    if not (profile() / "config.json").exists():
        code = setup(None, 3361)
        if code:
            return code
    _, data = enable(options.repo, options.every, options.data_dir, options.reviewer or "codex",
                     options.language or "en")
    if options.reviewer:
        set_reviewer(options.repo, options.reviewer)
    if options.language:
        set_language(options.repo, options.language)
    print(f"GitHub workflow: {options.repo}\nPoll rule: {poll_name}\nReview rule: {review_name}\nEvidence: {data}")
    print(f"After the hub reloads the rules, run: python threadwake.py loop github poll {options.repo}")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    command, *args = argv
    if command == "github":
        return github(args)
    if command in ("setup", "start"):
        parser = argparse.ArgumentParser(prog=f"threadwake loop {command}")
        parser.add_argument("--repo", type=Path, help="project for the initial review rule; this folder by default")
        parser.add_argument("--port", type=int, default=3361, help="hub port at first setup")
        options = parser.parse_args(args)
        if not 1 <= options.port <= 65535:
            parser.error("port must be between 1 and 65535")
        code = setup(options.repo, options.port)
        if not code:
            migrate()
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
