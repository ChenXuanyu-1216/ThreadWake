import assert from "node:assert/strict";

const [, , home, rule, type, session, other, use = "codex"] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute, one } = await import("../vendor/agent-autoloop/host/runtime.ts");
const submit = (id, subject, detail) => execute("ingest", ["local", { id, type, subject, detail }]);
const claim = id => execute("claimNext", ["local-worker", id]);
const finish = (job, receipt) => execute("finish", [job.run, job.token, { outcome: "done", ...receipt }]);
try {
  assert.deepEqual(submit("message-one", session, "Inspect project data").routed, [rule]);
  const first = claim("first");
  assert.equal(first.agent.access, "read");
  assert.equal(first.agent.use, use);
  assert.equal(first.context.events[0].detail, "Inspect project data");
  finish(first, {
    summary: "Choose a dataset", session: "workspace-thread",
    ask: [{title: "Choose dataset", key: "dataset", text: "Which dataset?", options: ["A", "B"]}]
  });
  const card = one("SELECT id FROM cards WHERE title = ?", ["Choose dataset"]);
  execute("answer", [card.id, {choice: 1, by: "tester"}]);
  const followup = claim("answer");
  assert.equal(followup.session, "workspace-thread");
  assert.equal(followup.context.answers[0].chosen, "B");
  finish(followup, {summary: "Reviewed B", session: "workspace-thread"});
  submit("message-two", session, "Summarize results");
  const next = claim("next");
  assert.equal(next.session, "workspace-thread");
  assert.equal(next.context.events[0].detail, "Summarize results");
  finish(next, {summary: "Summary", session: next.session});
  submit("other", other, "Independent task");
  const independent = claim("other");
  assert.equal(independent.session, null);
  finish(independent, {summary: "Done", session: "other-thread"});
} finally {
  db.close();
}
