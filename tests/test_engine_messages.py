"""The engine's Chinese messages reach the English app translated, and agent text stays as written.

The coverage test reads every Chinese string in the engine files whose text can reach the app, straight from vendor/.
When an engine update adds a message, it fails until threadwake/hub/messages.py translates it.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from threadwake.hub import client, engine
from threadwake.hub.messages import describe_schedule, is_engine_card, native_messages, translate, translate_card
from threadwake.workspace.dispatch import session_rule
from threadwake.workspace.store import Workspace

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "agent-autoloop"
HAN = re.compile(r"[\u4e00-\u9fff]")
CHINESE = re.compile(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")  # characters and Chinese punctuation

# The engine files whose messages can reach the app: run errors and summaries, the engine's own cards, schedules,
# hub API errors, the rules check and `loop start`. Terminal-only commands and plugins Threadwake doesn't use are out.
# The command line is in only for what `check` and `start` (init, service install) can print.
FILES = [
    "kernel/decide.ts", "kernel/http.ts", "kernel/cron.ts", "kernel/store.ts", "kernel/query.ts",
    "worker/worker.ts", "worker/contract.ts", "worker/run.ts", "worker/agents.ts",
    "plugins/codex/agent.ts", "plugins/claude/agent.ts", "plugins/command/agent.ts",
    "protocol/rules.ts", "protocol/validate.ts", "protocol/schema.ts", "protocol/client.ts",
    "host/config.ts", "host/service.ts", "host/server.ts", "host/http.ts", "host/runtime.ts", "host/up.ts",
    "host/command.ts", "host/plugins.ts", "host/version.ts", "cli/main.ts",
]
# (first line, line after the last) of the only parts of a file that count.
ONLY = {"cli/main.ts": [(r"^async function agentsToUse", r"^async function join"),
                        (r"^function checkRulesFile", r"^async function key"),
                        (r"^async function waitForHub", r"^function addPlugin")]}

# Chinese text that is not a message: instructions the engine gives agents, and a file it writes. Marked by the code
# around it, not by line numbers, so an engine update moves them without breaking this list.
SPANS = {
    # (first line, line after the last): the receipt contract and the repair prompt sent to agents.
    "worker/contract.ts": [(r"^function describeEvent", r"^export function fit")],
    # The preface of every Codex prompt.
    "plugins/codex/agent.ts": [(r"^  command: ", r"^  read\(")],
    # The kinds of decision agents must ask about first, which go into their prompts.
    "protocol/rules.ts": [(r"^const ASK_FIRST", r"^const NOT_EMPTY")],
}
PREFIXES = {"host/service.ts": ["[Unit]"]}  # the systemd unit file the engine writes


def literals(source):
    """Each string and template literal with its line, `${...}` as {}; pieces joined by + become one message."""
    out, n = [], len(source)
    # A / after one of these starts a regular expression; after a name, a number or a bracket it divides.
    before_regex = set("(,=:[!&|?{};+-*%<>~^")

    def string(i):
        quote, j = source[i], i + 1
        while j < n and source[j] != quote and source[j] != "\n":
            j += 2 if source[j] == "\\" else 1
        return j + 1, source[i + 1:j]

    def template(i):
        i, text = i + 1, []
        while i < n:
            if source[i] == "\\":
                text.append(source[i:i + 2])
                i += 2
            elif source[i] == "`":
                return i + 1, "".join(text)
            elif source.startswith("${", i):
                i = code(i + 2, nested=True)
                text.append("{}")
            else:
                text.append(source[i])
                i += 1
        return i, "".join(text)

    def regex(i):
        j, in_class = i + 1, False
        while j < n and source[j] != "\n":
            if source[j] == "\\":
                j += 1
            elif source[j] in "[]":
                in_class = source[j] == "["
            elif source[j] == "/" and not in_class:
                return j + 1
            j += 1
        return j

    def code(i, nested):
        """Scan code from i to the end, or for a ${...} to just past its closing brace."""
        depth, last = 0, ""
        while i < n:
            char = source[i]
            if source.startswith("//", i):
                i = source.find("\n", i)
                i = n if i < 0 else i
            elif source.startswith("/*", i):
                i = source.find("*/", i) + 2
            elif char == "/" and (not last or last in before_regex):
                i, last = regex(i), ")"
            elif char in "\"'`":
                start = i
                i, text = (template if char == "`" else string)(i)
                out.append((start, text, i, nested))
                last = ")"
            else:
                if char == "{":
                    depth += 1
                elif char == "}":
                    if nested and depth == 0:
                        return i + 1
                    depth -= 1
                last = last if char.isspace() else char
                i += 1
        return i

    code(0, nested=False)
    merged = []  # top-level literals only: a literal nested in a template sits between them in the source
    for start, text, end, _ in sorted(entry for entry in out if not entry[3]):
        if merged and source[merged[-1][2]:start].strip() == "+":
            merged[-1] = (merged[-1][0], merged[-1][1] + text, end)
        else:
            merged.append((start, text, end))
    nested = [(start, text, end) for start, text, end, inner in out if inner]
    return [(source.count("\n", 0, start) + 1, text) for start, text, _ in sorted(merged + nested)]


def runtime(text):
    """A literal as the engine prints it: escapes resolved."""
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), text)


def lines_of(lines, spans):
    found = set()
    for first, after in spans:
        start = next(i for i, line in enumerate(lines, 1) if re.search(first, line))
        end = next(i for i, line in enumerate(lines, 1) if i > start and re.search(after, line))
        found.update(range(start, end))
    return found


def engine_messages():
    for name in FILES:
        source = (VENDOR / name).read_text(encoding="utf-8")
        lines = source.splitlines()
        skipped = lines_of(lines, SPANS.get(name, []))
        only = lines_of(lines, ONLY[name]) if name in ONLY else None
        for line, text in literals(source):
            text = runtime(text)
            if (HAN.search(text) and line not in skipped and (only is None or line in only)
                    and not any(text.startswith(p) for p in PREFIXES.get(name, []))):
                yield name, line, text


class CoverageTests(unittest.TestCase):
    def test_every_engine_message_that_can_reach_the_app_has_an_english_translation(self):
        messages = list(engine_messages())
        self.assertGreater(len(messages), 250, "the extractor found too few messages: check FILES and the parser")
        for name, line, text in messages:
            sample = text.replace("{}", "7")
            with self.subTest(f"{name}:{line}", text=text):
                english = translate(sample, nested=True)
                self.assertIsNone(CHINESE.search(english), english)

    def test_the_exceptions_are_still_where_they_were(self):
        # If the engine moves its prompt text, these markers go missing and the exceptions would silently stop applying.
        for name, spans in [*SPANS.items(), *ONLY.items()]:
            source = (VENDOR / name).read_text(encoding="utf-8")
            for first, after in spans:
                self.assertRegex(source, re.compile(first, re.M))
                self.assertRegex(source, re.compile(after, re.M))


class TranslationTests(unittest.TestCase):
    def test_whole_engine_messages_are_translated(self):
        self.assertEqual(translate("Codex 没有完成并留下实际结果"), "Codex didn't finish or leave a result")
        self.assertEqual(translate("连续 3 次没跑成，不再自动重试"), "Didn't complete 3 times in a row; no more automatic retries")
        self.assertEqual(translate("超过 30 分钟还没结束，已停止"), "Still running after 30 minutes, so it was stopped")

    def test_a_message_without_its_final_full_stop(self):
        # The engine drops a run error's final 。
        self.assertEqual(translate("停止信号发出后没能确认进程组已结束：这一轮按没跑成记，不再重试，进程可能还在"),
                         "After the stop signal, the process group couldn't be confirmed as ended. The run counts as "
                         "not completed and won't be retried; the process may still be running.")

    def test_composed_messages_translate_each_part(self):
        self.assertEqual(translate("Codex 没跑完这一轮（完整原因：agent-autoloop why 12）"),
                         "Codex didn't finish this run (full reason: agent-autoloop why 12)")
        self.assertEqual(
            translate("规则「github-poll:a/b」不在了（删掉或改名了），排着的这一轮不再派发。还要做的话重新触发这件事。"),
            "Rule “github-poll:a/b” no longer exists (it was deleted or renamed), so the queued run won't be dispatched. "
            "To do it anyway, trigger it again.")

    def test_the_rules_check_lists_each_problem_in_english(self):
        problem = ("rules.json 有问题：\n规则「x」的 when 的 cron 不是有效的 cron\n规则「x」缺少 to\n"
                   "Agent codex 的 worker 只能用小写字母、数字和 -\n规则「y」的 channels 不是已登记的通道：a")
        self.assertEqual(translate(problem), "rules.json has problems:\n"
                         "Rule “x”, when: cron isn't a valid cron\n"
                         "Rule “x” is missing to\n"
                         "Agent codex: worker can only use lowercase letters, digits and -\n"
                         "Rule “y”: channels isn't a registered channel: a")

    def test_lists_use_english_commas(self):
        self.assertEqual(translate("不认识的字段：a、b"), "Unknown fields: a, b")

    def test_agent_text_stays_as_written(self):
        for text in ["我觉得 Codex 没有完成并留下实际结果，原因在日志里。",  # an engine phrase inside a sentence
                     "函数缺少 return",                                   # a generic template with an unknown part
                     "修改 dates.py 的 parse_week 函数",                 # looks like "where: field problem"
                     "一", "已经修好了。", "Fixed the test.", "", None]:
            self.assertEqual(translate(text), text)

    def test_short_templates_apply_only_inside_a_message(self):
        self.assertEqual(translate("7的 when ", nested=True), "7, when")
        self.assertEqual(translate("7的 when "), "7的 when ")
        self.assertEqual(translate("要本人自己的密钥"), "Needs the owner's own key")
        self.assertEqual(translate("本人"), "本人", "a label is translated only inside its message")

    def test_schedules(self):
        cases = {"每天 09:00": "Every day at 09:00", "每周一 06:00": "Every Monday at 06:00",
                 "每周日 06:00": "Every Sunday at 06:00", "工作日 09:00": "Weekdays at 09:00",
                 "每月 1 日 04:00": "Monthly on day 1 at 04:00", "*/15 * * * *": "Every 15 minutes",
                 "0 * * * *": "Every hour", "* * * * *": "Every minute", "0 */2 * * *": "Every 2 hours",
                 "5 4 * * 0,6": "5 4 * * 0,6", None: None}
        for given, expected in cases.items():
            self.assertEqual(describe_schedule(given), expected, given)

    def test_only_the_engines_own_cards_are_translated(self):
        engine_card = {"id": 1, "kind": "notice", "title": "Agent 用量到上限", "text": "已停止", "result": "改好了"}
        agent_card = {"id": 2, "kind": "ask", "title": "已停止", "text": "要不要重试？", "result": "已停止"}
        self.assertEqual(translate_card(engine_card, "limit:2026-12-21T10:00:00.000Z"),
                         {**engine_card, "title": "Agent usage limit reached", "text": "Stopped", "result": "Fixed"})
        self.assertEqual(translate_card(agent_card, "thread:r:l:abc"), agent_card)
        self.assertEqual(translate_card(engine_card, None), engine_card)

    def test_a_card_named_after_a_rule_gets_a_readable_title_in_the_requests_language(self):
        card = {"id": 1, "kind": "notice", "title": "workspace:p:edit", "text": "已停止"}
        self.assertEqual(translate_card(card, "run:3:stopped"),
                         {**card, "title": "Codex run 3 failed and won't retry", "text": "Stopped"})
        asked = {**card, "kind": "ask"}
        self.assertEqual(translate_card(asked, "thread:r:l:abc"), asked, "an agent's card keeps its own title")
        token = native_messages.set(True)
        try:
            self.assertEqual(translate_card(card, "run:3:stopped"),
                             {**card, "title": "Codex 运行 3 失败，不再重试"})
        finally:
            native_messages.reset(token)

    def test_which_cards_the_engine_wrote(self):
        for key in ["hops:local:1", "run:3:failing", "worker:pc:offline:never", "limit:2026-12-21T10:00:00.000Z",
                    "timer:4:rule-gone", "rules:abc"]:
            self.assertTrue(is_engine_card(key, {"kind": "notice", "title": "x"}), key)
        for key in ["thread:r:l:abc", "elsewhere-ask:t:abc", "source:local:k", "elsewhere:t:k", None]:
            self.assertFalse(is_engine_card(key, {"kind": "notice", "title": "x"}), key)
        # The notice the engine adds to an agent's receipt carries the agent's key.
        unreadable = {"kind": "notice", "title": "「workspace:p:edit」的回执读不懂"}
        self.assertTrue(is_engine_card("thread:r:l:abc", unreadable))
        self.assertFalse(is_engine_card("thread:r:l:abc", {**unreadable, "kind": "ask"}))


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.hub = Path(tmp.name) / "hub"
        self.hub.mkdir()
        (self.hub / "config.json").write_text(json.dumps({"url": "http://127.0.0.1:9", "owner": "o"}), encoding="utf-8")
        env = patch.dict(os.environ, THREADWAKE_LOOP_HOME=str(self.hub))
        env.start()
        self.addCleanup(env.stop)

    def hub_db(self, cards=(), runs=()):
        with closing(sqlite3.connect(self.hub / "hub.db")) as db, db:
            db.executescript("""
                CREATE TABLE runs (id INTEGER PRIMARY KEY, rule TEXT, lane TEXT, state TEXT, summary TEXT, error TEXT,
                                   created_at TEXT, finished_at TEXT, session TEXT, usage TEXT);
                CREATE TABLE cards (id INTEGER PRIMARY KEY, key TEXT, rule TEXT, lane TEXT, kind TEXT, title TEXT,
                                    text TEXT, options TEXT, recommend INTEGER, state TEXT, choice INTEGER, result TEXT,
                                    created_at TEXT);""")
            db.executemany("INSERT INTO cards(id,key,rule,lane,kind,title,text,options,state,created_at) "
                           "VALUES(?,?,?,?,?,?,?,'[]','open','2026-12-21')", cards)
            db.executemany("INSERT INTO runs(id,rule,lane,state,summary,error,created_at) "
                           "VALUES(?,?,?,?,?,?,'2026-12-21')", runs)

    def test_hub_errors(self):
        class Response:
            status = 404
            def read(self):
                return json.dumps({"error": "没有这张卡片"}).encode()

        class Connection:
            def __init__(self, *args, **kwargs): pass
            def request(self, *args, **kwargs): pass
            def getresponse(self): return Response()
            def close(self): pass

        with patch.object(client.http.client, "HTTPConnection", Connection):
            with self.assertRaisesRegex(ValueError, "^No such card$"):
                client.hub_call("/v1/cards/9/answer", {})

    def test_rules_check_and_loop_start_errors(self):
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="rules.json 有问题：\n规则「x」缺少 to\n")
        with patch.object(engine, "_command", return_value=(["node"], {})), \
                patch.object(engine.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(ValueError, "^rules.json has problems:\nRule “x” is missing to$"):
                engine.check("rules.json")
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="已经在跑了（进程 42）")
        with patch.object(engine.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(ValueError, r"^Already running \(process 42\)$"):
                engine.run_loop("start")

    def test_hub_state(self):
        self.hub_db(cards=[(1, "limit:2026-12-21T10:00:00Z", None, None, "notice", "x", "x"),
                           (2, "thread:workspace:p:edit:s1:abc", None, None, "ask", "x", "x"),
                           (3, "run:5:unknown", None, None, "notice", "x", "x")])
        state = {"cards": [{"id": 1, "kind": "notice", "title": "Agent 用量到上限", "text": "已停止", "options": ["已处理"]},
                           {"id": 2, "kind": "ask", "title": "已停止", "text": "要不要重试？", "options": ["是", "否"]}],
                 "recentCards": [{"id": 3, "kind": "notice", "title": "workspace:p:claude:read", "text": "x"}],
                 "lines": [{"id": "r", "every": "每天 09:00"}, {"id": "p", "every": "*/30 * * * *"}],
                 "runs": [{"id": 5, "summary": "已停止", "error": "Codex 没有完成并留下实际结果"},
                          {"id": 6, "summary": "我修好了", "error": None}],
                 "agents": []}
        with patch.object(client, "hub_call", return_value=state):
            result = client.hub_state()
        self.assertEqual([c["title"] for c in result["cards"]], ["Agent usage limit reached", "已停止"])
        self.assertEqual(result["cards"][1]["options"], ["是", "否"])
        self.assertEqual(result["recentCards"][0]["title"], "Claude Code run 5 stopped responding")
        self.assertEqual([line["every"] for line in result["lines"]], ["Every day at 09:00", "Every 30 minutes"])
        self.assertEqual([(r["summary"], r["error"]) for r in result["runs"]],
                         [("Stopped", "Codex didn't finish or leave a result"), ("我修好了", None)])
        self.assertEqual(state["runs"][0]["summary"], "已停止", "the hub's own data is not modified")

    def test_hub_state_without_a_readable_database_translates_no_card(self):
        state = {"cards": [{"id": 1, "kind": "notice", "title": "Agent 用量到上限", "text": ""}], "recentCards": [],
                 "lines": [], "runs": [], "agents": []}
        with patch.object(client, "hub_call", return_value=state):
            self.assertEqual(client.hub_state()["cards"][0]["title"], "Agent 用量到上限")

    def test_session_thread(self):
        work = Workspace(self.hub.parent / "workspace.db")
        project = work.add_project(str(self.hub.parent), "Project")
        session = work.add_session(project["id"], "edit")
        rule = session_rule(session)
        self.hub_db(cards=[(1, "run:3:failing", rule, session["id"], "notice", rule,
                            "连续 3 次自动处理没跑完（卡在：Codex 没跑完这一轮），12:00 会自动再试。"),
                           (2, f"thread:{rule}:{session['id']}:abc", rule, session["id"], "ask", "已停止", "要不要重试？")],
                    runs=[(3, rule, session["id"], "failed", "", "超过 30 分钟还没结束，已停止")])
        detail = work.detail(session["id"])
        self.assertEqual(detail["runs"][0]["error"], "Still running after 30 minutes, so it was stopped")
        self.assertEqual([(c["title"], c["text"]) for c in detail["cards"]], [
            ("Codex run 3 keeps failing", "Automatic handling didn't finish 3 times in a row (stuck on: Codex didn't finish this run). "
                        "It tries again at 12:00."),
            ("已停止", "要不要重试？")])

    def test_pr_review_runs(self):
        from threadwake.github import reviews
        page = {"runs": [{"id": 7, "summary": "", "error": "退出码 1：没留下原因"}], "nextBefore": None}
        with patch.object(reviews, "hub_call", return_value=page):
            result = reviews.history("acme/billing-service", "review")
        self.assertEqual(result["runs"][0]["error"], "Exit code 1: No reason given")


if __name__ == "__main__":
    unittest.main()
