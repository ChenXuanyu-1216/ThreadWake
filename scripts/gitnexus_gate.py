"""GitNexus screening gate: re-index, map changes to symbols, check cycles, run tests.

Every commit must pass this gate (see AGENTS.md). Exit status 0 means that every
step ran and passed. Any step that cannot run is a failure, never a silent pass.

    python scripts/gitnexus_gate.py                       # staged changes (pre-commit)
    python scripts/gitnexus_gate.py --scope compare --base-ref main
    python scripts/gitnexus_gate.py --accept-risk "why HIGH risk is expected"
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.6.12"
TOOL = ROOT / ".gitnexus" / "tool"
CLI = TOOL / "node_modules" / "gitnexus" / "dist" / "cli" / "index.js"
REPORT = ROOT / ".gitnexus" / "gate-report.json"
TEST_DIRS = ["tests", "workspace"]
BLOCKING_RISK = {"high", "critical"}
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def run(command, timeout=900, cwd=ROOT):
    result = subprocess.run(command, cwd=cwd, capture_output=True, encoding="utf-8", errors="replace",
                            timeout=timeout, stdin=subprocess.DEVNULL,
                            env=dict(os.environ, NO_COLOR="1", FORCE_COLOR="0", PYTHONIOENCODING="utf-8"))
    output = ANSI.sub("", (result.stdout or "") + (result.stderr or ""))
    noise = ("DEP0190", "--trace-deprecation")
    return result.returncode, "\n".join(line for line in output.splitlines() if not any(n in line for n in noise))


def install():
    if CLI.is_file():
        return
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("npm is not on PATH, so GitNexus cannot be installed.")
    TOOL.mkdir(parents=True, exist_ok=True)
    code, output = run([npm, "install", "--prefix", str(TOOL), "--no-save", "--no-audit", "--no-fund",
                        f"gitnexus@{VERSION}"], timeout=900)
    if code or not CLI.is_file():
        raise RuntimeError("GitNexus installation failed:\n" + output[-2000:])


def gitnexus(*args, timeout=900):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is not on PATH.")
    return run([node, str(CLI), *args], timeout=timeout)


def git(*args):
    code, output = run(["git", *args], timeout=60)
    if code:
        raise RuntimeError(f"git {' '.join(args)} failed: {output.strip()}")
    return output.strip()


def parse_changes(output):
    """Turn detect-changes text into a verdict. Unknown output is an error, not a pass."""
    result = {"files": None, "symbols": None, "risk": None, "changed": [], "clean": False}
    counts = re.search(r"Changes:\s*(\d+)\s*files?,\s*(\d+)\s*symbols?", output)
    risk = re.search(r"Risk level:\s*([A-Za-z]+)", output)
    if counts:
        result.update(files=int(counts[1]), symbols=int(counts[2]))
    if risk:
        result["risk"] = risk[1].lower()
    result["changed"] = [line.strip() for line in output.splitlines()
                         if re.match(r"\s+(Function|Method|Class|Variable|Const|Interface|Property|File)\b", line)]
    if re.search(r"\b(partial|truncated)\b\s*[:=]?\s*true", output, re.I):
        result["note"] = "GitNexus reported a partial or truncated result. This is not a clean check."
        return result
    if risk:
        result["clean"] = True
    elif "no indexed symbols overlap" in output:
        result.update(risk="none", note="The diff touches no indexed symbols (docs, config or data). "
                                        "Not evidence that nothing is affected.", clean=True)
    elif re.search(r"no (changes|diff)", output, re.I):
        result.update(files=0, symbols=0, risk="none", note="No changes in scope.", clean=True)
    else:
        result["note"] = "Unrecognised detect-changes output."
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scope", choices=("staged", "unstaged", "all", "compare"), default="staged")
    parser.add_argument("--base-ref", default="main", help="base for --scope compare")
    parser.add_argument("--accept-risk", metavar="REASON", help="acknowledge a HIGH/CRITICAL risk verdict")
    parser.add_argument("--install-only", action="store_true", help="install the pinned GitNexus CLI and exit")
    args = parser.parse_args()
    steps = []
    report = {"gitnexus": VERSION, "scope": args.scope, "started": datetime.now(timezone.utc).isoformat(),
              "steps": steps}

    def step(name, ok, **details):
        steps.append({"step": name, "verdict": "pass" if ok else "fail", **details})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {details['summary']}" if details.get("summary") else ""),
              flush=True)
        return ok

    try:
        install()
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        step("install GitNexus", False, summary=str(exc))
        return finish(report, 1)
    if args.install_only:
        print(f"GitNexus {VERSION}: {CLI}")
        return 0

    try:
        report["head"] = git("rev-parse", "HEAD")
        if args.scope == "staged":
            report["tree"] = git("write-tree")
            unstaged = git("diff", "--name-only")
            if unstaged:
                step("staged tree matches working tree", False,
                     summary="Unstaged changes in tracked files mean that the tests would not cover what you "
                             "commit. Stage or stash them first.", files=unstaged.splitlines())
                return finish(report, 1)
            if not git("diff", "--cached", "--name-only"):
                step("staged changes present", False, summary="Nothing is staged.")
                return finish(report, 1)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        step("read git state", False, summary=str(exc))
        return finish(report, 1)

    ok = True
    try:
        code, output = gitnexus("analyze", "--skip-agents-md", "--skip-skills", str(ROOT))
        stats = re.search(r"([\d,]+) nodes \| ([\d,]+) edges", output)
        ok &= step("gitnexus analyze", code == 0,
                   summary=stats[0] if stats and code == 0 else output.strip()[-1500:])

        scope = ["--scope", args.scope] + (["--base-ref", args.base_ref] if args.scope == "compare" else [])
        code, output = gitnexus("detect-changes", *scope)
        changes = parse_changes(output)
        changes["output"] = output.strip()[-4000:]
        if code or not changes["clean"]:
            ok &= step("gitnexus detect-changes", False, summary=changes.get("note") or f"exit {code}", **changes)
        elif changes["risk"] in BLOCKING_RISK and not args.accept_risk:
            ok &= step("gitnexus detect-changes", False, summary=f"risk {changes['risk'].upper()}. Re-run with "
                       "--accept-risk REASON after reviewing the impact, and put the reason in the commit message.",
                       **changes)
        else:
            if changes["risk"] in BLOCKING_RISK:
                changes["accepted_risk"] = args.accept_risk
            summary = f"risk {changes['risk']}, {changes['symbols']} symbols in {changes['files']} files"
            ok &= step("gitnexus detect-changes", True, summary=summary + (f" ({changes['note']})"
                                                                         if changes.get("note") else ""), **changes)

        code, output = gitnexus("check", "--cycles", "--json")
        try:
            check = json.loads(output[output.index("{"):output.rindex("}") + 1])
        except ValueError:
            check = {"status": "unreadable", "output": output.strip()[-1500:]}
        ok &= step("gitnexus check --cycles", code == 0 and check.get("status") == "clean",
                   summary=f"{check.get('status')}, {check.get('cycleCount', '?')} cycles", result=check)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        ok &= step("gitnexus", False, summary=str(exc))

    for folder in TEST_DIRS:
        code, output = run([sys.executable, "-m", "unittest", "discover", "-s", folder, "-t", "."], timeout=900)
        ran = re.search(r"Ran (\d+) tests?", output)
        ok &= step(f"unittest {folder}", code == 0 and bool(ran),
                   summary=(f"{ran[1]} tests" if ran else "no tests ran") + ("" if code == 0 else " - FAILED"),
                   output=output.strip()[-3000:] if code else "")

    node = shutil.which("node")
    sources = [name for name in git("ls-files", "*.js", "*.mjs").splitlines() if not name.startswith("vendor/")]
    failures = []
    for name in sources:
        code, output = run([node, "--check", name], timeout=60) if node else (1, "node missing")
        if code:
            failures.append(f"{name}: {output.strip()[-300:]}")
    ok &= step("node --check", not failures, summary=f"{len(sources) - len(failures)}/{len(sources)} modules",
               failures=failures)
    return finish(report, 0 if ok else 1)


def finish(report, code):
    report["verdict"] = "pass" if code == 0 else "fail"
    report["finished"] = datetime.now(timezone.utc).isoformat()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"GitNexus gate: {report['verdict'].upper()} (report: {REPORT.relative_to(ROOT)})")
    return code


if __name__ == "__main__":
    sys.exit(main())
