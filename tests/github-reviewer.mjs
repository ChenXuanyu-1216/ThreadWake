// A repository's reviewer changes from Codex to Claude Code while a decision is open and a review is queued, through the
// real kernel: the queued review and the answer both go to Claude Code, and neither resumes Codex's conversation.
// Then the language changes, and the conversation under way gets the new instructions on its next turn.
import assert from "node:assert/strict";

const [, , home, repo, claudeRules, chineseRules] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute, one, reloadRules, rules, stateOf } = await import("../vendor/agent-autoloop/host/runtime.ts");
const { promptFor } = await import("../vendor/agent-autoloop/worker/contract.ts");
const claim = (id) => execute("claimNext", [worker, id]);
const finish = (job, receipt) => execute("finish", [job.run, job.token, { outcome: "done", ...receipt }]);
const poll = rules.rules.find((rule) => rule.name === `github-poll:${repo}`);
const worker = rules.agents[poll.to].worker;
const observe = (number, detail) => {
  execute("runRule", [poll.name, "tester", {}]);
  finish(claim(`poll-${detail}`), {
    events: [{ id: detail, type: "github.pr.observed", subject: `${repo}#${number}`, detail: `${detail}.json` }] });
};

try {
  observe(17, "pr-17-1-aaaaaaaaaaaa");
  const first = claim("codex-review");
  assert.equal(first.agent.use, "codex");
  finish(first, { summary: "Reviewed PR 17", session: "codex-thread",
    ask: [{ title: "PR #17 review: pr-17-1-aaaaaaaaaaaa.json", text: "CI passed.", options: ["Ready", "Defer"], key: "a" }] });

  observe(18, "pr-18-1-bbbbbbbbbbbb"); // queued for Codex when the reviewer changes
  assert.deepEqual(reloadRules(claudeRules), {});

  const queued = claim("claude-review");
  assert.equal(queued.context.events[0].detail, "pr-18-1-bbbbbbbbbbbb.json");
  assert.equal(queued.agent.use, "claude");
  assert.equal(queued.agent.access, "read");
  finish(queued, { summary: "Reviewed PR 18", session: "claude-thread" });

  const card = one("SELECT id FROM cards WHERE state = 'open' AND title LIKE 'PR #17 %'");
  assert.equal(execute("answer", [card.id, { choice: 1, by: "tester" }]).changed, true);
  const followup = claim("answer");
  assert.equal(followup.agent.use, "claude");
  assert.equal(followup.session, null, "Claude Code never opens Codex's conversation");
  assert.equal(followup.context.answers[0].chosen, "Defer");
  finish(followup, { summary: "Deferred", session: "claude-answer" });
  assert.equal(one("SELECT state FROM cards WHERE id = ?", [card.id]).state, "done");

  observe(17, "pr-17-2-cccccccccccc");
  const next = claim("claude-again");
  assert.equal(next.session, "claude-answer", "from then on it continues its own conversation");
  assert.match(promptFor(next, "context.json"), /Answer in English\./);
  finish(next, { summary: "Reviewed the new revision", session: "claude-answer" });

  assert.deepEqual(reloadRules(chineseRules), {});
  observe(17, "pr-17-3-dddddddddddd");
  const translated = claim("claude-chinese");
  assert.equal(translated.session, "claude-answer", "the same conversation continues");
  assert.match(promptFor(translated, "context.json"), /Answer in Simplified Chinese/);
  assert.doesNotMatch(promptFor(translated, "context.json"), /Answer in English/);
  finish(translated, { summary: "已审查新版本", session: "claude-answer" });

  // What the page uses to say who reviewed: each run's agent, and what that agent runs on.
  const state = stateOf();
  const use = (id) => state.agents.find((agent) => agent.id === id).use;
  const reviews = state.runs.filter((run) => run.rule === `github-review:${repo}`).sort((a, b) => a.id - b.id);
  assert.deepEqual(reviews.map((run) => use(run.agent)), ["codex", "claude", "claude", "claude", "claude"]);
  assert.equal(use(state.lines.find((line) => line.id === `github-review:${repo}`).agent), "claude");
} finally {
  db.close();
}
