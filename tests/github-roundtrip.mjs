import assert from "node:assert/strict";

const [, , home, repo] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute, rules, one } = await import("../vendor/agent-autoloop/host/runtime.ts");
try {
  const poll = rules.rules.find((rule) => rule.name === `github-poll:${repo}`);
  const reviewer = rules.rules.find((rule) => rule.name === `github-review:${repo}`);
  assert.deepEqual(reviewer.channels, ["desktop"]);
  assert.equal(poll.when.cron, "*/15 * * * *");
  const worker = rules.agents[poll.to].worker;
  execute("runRule", [poll.name, "tester", {}]);
  const pollJob = execute("claimNext", [worker, "poll"]);
  assert.equal(pollJob.agent.use, "command");
  const event = {
    id: "github-fixture-17", type: "github.pr.observed",
    subject: `${repo}#17`, detail: "fixture-17.json",
  };
  execute("finish", [pollJob.run, pollJob.token, { outcome: "done", events: [event] }]);
  const reviewJob = execute("claimNext", [worker, "review"]);
  assert.equal(reviewJob.rule.name, reviewer.name);
  assert.equal(reviewJob.agent.access, "read");
  assert.equal(reviewJob.context.events[0].detail, "fixture-17.json");
  execute("finish", [reviewJob.run, reviewJob.token, {
    outcome: "done", summary: "Reviewed PR 17", session: "pr-review-thread",
    ask: [{ title: "PR 17 decision", text: "Observed checks passed.",
      options: ["Ready for manual review", "Needs changes", "Defer"], key: "observation-17" }],
  }]);
  assert.equal(execute("claimNext", [worker, "waiting"]), null);
  const card = one("SELECT id FROM cards WHERE title = ?", ["PR 17 decision"]);
  assert.equal(execute("answer", [card.id, { choice: 2, by: "tester" }]).changed, true);
  const followup = execute("claimNext", [worker, "followup"]);
  assert.equal(followup.session, "pr-review-thread");
  assert.equal(followup.context.answers[0].chosen, "Defer");
  execute("finish", [followup.run, followup.token, {
    outcome: "done", summary: "Deferred for manual review", session: followup.session,
  }]);
  assert.equal(one("SELECT state FROM cards WHERE id = ?", [card.id]).state, "done");
  execute("runRule", [poll.name, "tester", {}]);
  const repeat = execute("claimNext", [worker, "poll-repeat"]);
  execute("finish", [repeat.run, repeat.token, { outcome: "done", events: [event] }]);
  assert.equal(execute("claimNext", [worker, "duplicate"]), null);
} finally {
  db.close();
}
