// A fixture supplies Codex's two receipts. Separate processes reopen the same hub database.
import assert from "node:assert/strict";

const [, , phase, home] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute, rules, one } = await import("../vendor/agent-autoloop/host/runtime.ts");
const worker = rules.agents["threadwake-reader"].worker;
const claim = (id) => execute("claimNext", [worker, id]);
const finish = (job, receipt) => execute("finish", [job.run, job.token, { outcome: "done", ...receipt }]);

try {
  if (phase === "ask") {
    const event = { id: "local-test", type: "project.review", subject: "project" };
    assert.deepEqual(execute("ingest", ["local", event]).routed, ["project-review"]);
    assert.equal(execute("ingest", ["local", event]).duplicate, true);
    const job = claim("first-claim");
    assert.equal(job.agent.access, "read");
    finish(job, {
      summary: "Pick a review focus", session: "fixture-thread",
      ask: [{ title: "Choose focus", key: "scope", text: "Which changes?", options: ["Staged", "All"] }],
    });
    assert.equal(claim("while-waiting"), null);
  } else {
    const card = one("SELECT id FROM cards WHERE title = ?", ["Choose focus"]);
    assert.equal(execute("answer", [card.id, { choice: 1, by: "tester" }]).changed, true);
    const job = claim("second-claim");
    assert.equal(job.session, "fixture-thread");
    assert.equal(job.context.answers[0].chosen, "All");
    finish(job, { summary: "Reviewed all changes", session: job.session });
    assert.equal(one("SELECT state FROM cards WHERE id = ?", [card.id]).state, "done");
    assert.equal(claim("after-completion"), null);
  }
} finally {
  db.close();
}
