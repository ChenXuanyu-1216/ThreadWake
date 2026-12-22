"""The Reviews page: registered repositories, their poll and review history, and reports."""
from urllib.parse import quote

from ..hub.client import hub_call
from ..hub.evidence import answers
from ..hub.messages import translate_run
from ..paths import profile
from .poll import repository
from .workflow import enable, rule_names, set_reviewer


def repositories(state):
    """Registered repositories from the hub's rules, with their poll and review lines."""
    lines = {line["id"]: line for line in (state or {}).get("lines", [])}
    result = []
    for name in sorted(lines):
        if not name.startswith("github-poll:"):
            continue
        repo = name.removeprefix("github-poll:")
        poll, review = rule_names(repo)
        result.append({"repo": repo, "poll": lines[poll], "review": lines.get(review)})
    return result


def history(repo, kind, before=None):
    poll, review = rule_names(repository(repo))
    if kind not in {"review", "poll"}:
        raise ValueError("Choose reviews or polls.")
    path = f"/v1/runs?rule={quote(review if kind == 'review' else poll, safe='')}"
    if before is not None:
        if type(before) is not int or before < 1:
            raise ValueError("Invalid page.")
        path += f"&before={before}"
    page = hub_call(path)
    return {**page, "runs": [translate_run(run) for run in page.get("runs", [])]}


def poll_now(repo):
    poll, _ = rule_names(repository(repo))
    return hub_call(f"/v1/rules/{quote(poll, safe='')}/run", {})


def add(repo, every, reviewer="codex"):
    if every not in {15, 30, 60}:
        raise ValueError("Poll every 15, 30 or 60 minutes.")
    changed, folder = enable(repository(repo), every, reviewer=reviewer)
    return {"repo": repository(repo), "changed": changed, "evidence": str(folder)}


def change_reviewer(repo, reviewer):
    return {"repo": repository(repo), "reviewer": reviewer, "changed": set_reviewer(repo, reviewer)}


def report(run):
    if type(run) is not int or run < 1:
        raise ValueError("Invalid run.")
    return {"run": run, "answers": answers(profile(), run)}
