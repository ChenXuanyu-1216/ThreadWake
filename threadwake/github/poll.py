"""Read public GitHub PRs and emit durable observations for the local review rule.

Hub rules run this file directly as a script, so it must stay standard-library only
and must not import from the threadwake package.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import ssl
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


EVENT_TYPE = "github.pr.observed"
MAX_PATCH_CHARS = 250_000
PRS_PER_POLL = 3


def repository(value):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", value):
        raise ValueError("Use a GitHub repository in owner/name form.")
    if value.split("/")[1] in {".", ".."}:
        raise ValueError("Invalid repository name.")
    return value.lower()


def github_get(repo, resource):
    request = Request(f"https://api.github.com/repos/{repo}/{resource}", headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Threadwake",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read(12 * 1024 * 1024 + 1)
            if len(raw) > 12 * 1024 * 1024:
                raise ValueError("GitHub response exceeds the local evidence limit.")
            return json.loads(raw)
    except HTTPError as error:
        if error.code in (403, 429):
            raise OSError(f"GitHub HTTP {error.code}; rate limit or access restriction. Will retry on the next poll.") from error
        raise OSError(f"GitHub HTTP {error.code}.") from error
    except URLError as error:
        reason = error.reason
        if isinstance(reason, socket.gaierror):
            detail = "DNS lookup failed"
        elif isinstance(reason, ssl.SSLCertVerificationError):
            detail = "TLS certificate verification failed"
        elif isinstance(reason, TimeoutError):
            detail = "connection timed out"
        elif isinstance(reason, ConnectionRefusedError):
            detail = "connection refused"
        elif isinstance(reason, PermissionError):
            detail = "network access denied"
        else:
            detail = type(reason).__name__
        code = getattr(reason, "winerror", None) or getattr(reason, "errno", None)
        if isinstance(code, int):
            detail += f" (code {code})"
        raise OSError(f"Cannot reach GitHub API: {detail}.") from error


def pages(get, resource, field=None, page=1):
    separator = "&" if "?" in resource else "?"
    while True:
        result = get(f"{resource}{separator}per_page=100&page={page}")
        items = result[field] if field else result
        if not isinstance(items, list):
            raise ValueError("Expected a paginated GitHub list.")
        yield from items
        if len(items) < 100 or (field and page * 100 >= result["total_count"]):
            return
        page += 1


def revision(pr):
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    if any(not re.fullmatch(r"[0-9a-f]{40}", sha) for sha in (head, base)):
        raise ValueError("GitHub returned an invalid commit SHA.")
    return head, base


def ci_for(get, head):
    runs = [{"id": row["id"], "name": row["name"], "status": row["status"],
             "conclusion": row.get("conclusion")}
            for row in pages(get, f"commits/{head}/check-runs?filter=latest", "check_runs")]
    runs.sort(key=lambda row: row["id"])
    resource = f"commits/{head}/status"
    status = get(f"{resource}?per_page=100&page=1")
    count = status["total_count"]
    rows = status["statuses"]
    if len(rows) < count:
        rows = [*rows, *pages(get, resource, "statuses", page=2)]
    statuses = sorted(({"context": row["context"], "state": row["state"]} for row in rows),
                      key=lambda row: row["context"])
    combined = status["state"] if count else "missing"
    unsuccessful = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
    accepted = {"success", "neutral", "skipped"}
    completed = [row["conclusion"] for row in runs if row["status"] == "completed"]
    if (any(row["status"] != "completed" for row in runs) or combined == "pending"
            or any(row["state"] == "pending" for row in statuses)):
        state = "pending"
    elif any(value in unsuccessful for value in completed) or combined in {"failure", "error"}:
        state = "failed"
    elif any(value not in accepted for value in completed) or combined not in {"missing", "success"}:
        state = "unknown"
    elif "success" in completed or combined == "success":
        state = "passed"
    else:
        state = "no-success" if runs else "missing"
    return {"state": state, "check_runs": runs, "combined_status": combined, "status_count": count, "statuses": statuses}


def file_evidence(get, number, expected):
    files = []
    remaining = MAX_PATCH_CHARS
    incomplete = []
    for row in pages(get, f"pulls/{number}/files"):
        entry = {key: row[key] for key in ("filename", "status", "additions", "deletions")}
        if "previous_filename" in row:
            entry["previous_filename"] = row["previous_filename"]
        patch = row.get("patch")
        if isinstance(patch, str) and len(patch) <= remaining:
            entry["patch"] = patch
            remaining -= len(patch)
            lines = patch.splitlines()
            if (sum(line.startswith("+") for line in lines) != entry["additions"]
                    or sum(line.startswith("-") for line in lines) != entry["deletions"]):
                incomplete.append(entry["filename"])
        else:
            incomplete.append(entry["filename"])
        files.append(entry)
    return files, {"complete": len(files) == expected and not incomplete,
                   "expected_files": expected, "listed_files": len(files), "incomplete_files": incomplete}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        draft = Path(stream.name)
        json.dump(value, stream, ensure_ascii=True, indent=2)
    try:
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def save_observation(folder, repo, number, signature, snapshot, previous, now):
    version = previous["version"] + 1 if previous else 1
    marker = digest([repo, number, version, signature])
    filename = f"pr-{number}-{version}-{marker[:12]}.json"
    snapshot.update({"repository": repo, "number": number, "observed_at": now, "observation": marker})
    write_json(folder / filename, snapshot)
    latest = {"snapshot": filename, "signature": signature, "version": version,
              "state": snapshot["state"], "observed_at": now, "event_id": f"github-pr:{marker}"}
    write_json(folder / f"latest-pr-{number}.json", latest)
    return latest


def event_for(repo, number, latest):
    subject = f"{repo}#{number}"
    return {"id": latest["event_id"], "type": EVENT_TYPE,
            "subject": subject if len(subject) <= 100 else f"pr#{number}",
            "summary": f"PR #{number}: {latest['state']}",
            "detail": latest["snapshot"], "link": f"https://github.com/{repo}/pull/{number}"}


def observe(get, folder, repo, listed, previous, now):
    number = listed["number"]
    head, base = revision(listed)
    ci = ci_for(get, head)
    signature = digest([head, base, ci])
    if previous and previous["state"] == "open" and previous["signature"] == signature:
        return previous
    cached = read_json(folder / previous["snapshot"]) if previous and previous["state"] == "open" else None
    if cached and cached["pr"]["head"] == head and cached["pr"]["base"] == base:
        files, coverage = cached["files"], cached["coverage"]
    else:
        detail = get(f"pulls/{number}")
        if revision(detail) != (head, base) or detail["state"] != "open" or detail["draft"]:
            raise ValueError("PR changed while collecting evidence; waiting for next poll.")
        files, coverage = file_evidence(get, number, detail["changed_files"])
    detail = get(f"pulls/{number}")
    if revision(detail) != (head, base) or detail["state"] != "open" or detail["draft"]:
        raise ValueError("PR changed while collecting evidence; waiting for next poll.")
    snapshot = {"state": "open", "pr": {"head": head, "base": base, "base_ref": detail["base"]["ref"],
                                      "title": detail["title"], "body": detail.get("body")},
                "ci": ci, "files": files, "coverage": coverage}
    return save_observation(folder, repo, number, signature, snapshot, previous, now)


def poll(repo, folder, get=None):
    repo = repository(repo)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if get is None:
        def get(resource):
            return github_get(repo, resource)
    now = datetime.now(timezone.utc).isoformat()
    try:
        ready = {}
        for item in pages(get, "pulls?state=open"):
            number = item["number"]
            if not isinstance(number, int) or number < 1:
                raise ValueError("GitHub returned an invalid PR number.")
            if item["state"] == "open" and not item["draft"]:
                ready[number] = item
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [], [f"Cannot list open PRs: {error}"]
    latest = {}
    for path in folder.glob("latest-pr-*.json"):
        match = re.fullmatch(r"latest-pr-(\d+)\.json", path.name)
        if match:
            latest[int(match[1])] = read_json(path)
    order_file = folder / "poll-order.json"
    order = read_json(order_file) if order_file.is_file() else {}
    events, errors = [], []
    for number in sorted(ready, key=lambda n: order.get(str(n), ""))[:PRS_PER_POLL]:
        order[str(number)] = now
        try:
            item = observe(get, folder, repo, ready[number], latest.get(number), now)
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(f"PR #{number}: {error}")
            continue
        events.append(event_for(repo, number, item))
    # Open-list pages can shift during a scan. Verify omissions against the individual PR.
    missing = sorted((number for number, item in latest.items() if number not in ready and item["state"] == "open"),
                     key=lambda number: order.get(str(number), ""))
    confirmed = set()
    for number in missing[:PRS_PER_POLL]:
        order[str(number)] = now
        try:
            current = get(f"pulls/{number}")
            if current["state"] == "open" and not current["draft"]:
                continue
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(f"Cannot verify PR #{number}: {error}")
            continue
        item = save_observation(folder, repo, number, "unavailable",
                                {"state": "unavailable", "reason": "PR closed or converted to draft"},
                                latest[number], now)
        confirmed.add(number)
        events.append(event_for(repo, number, item))
    write_json(order_file, order)
    # Offer new transitions before retries so closed PRs cannot get stuck behind old observations.
    retries = sorted(((number, item) for number, item in latest.items()
                      if number not in ready and number not in confirmed and item["state"] == "unavailable"),
                     key=lambda entry: entry[1]["observed_at"], reverse=True)
    cutoff = datetime.fromisoformat(now)
    for number, item in retries[:100 - len(events)]:
        if (cutoff - datetime.fromisoformat(item["observed_at"])).total_seconds() >= 86400:
            break
        events.append(event_for(repo, number, item))
    return events, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    events, errors = poll(args.repo, args.folder)
    if errors:
        print("GitHub poll incomplete: " + "; ".join(errors)[:450])
    elif events:
        print(f"GitHub poll: {len(events)} observations offered to the hub.")
    else:
        print("NOTHING: No ready pull requests.")
    if events:
        print("```agent-autoloop")
        print(json.dumps({"events": events}, ensure_ascii=True))
        print("```")


if __name__ == "__main__":
    main()
