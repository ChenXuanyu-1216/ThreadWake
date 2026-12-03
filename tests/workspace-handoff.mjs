// Hand-off through the real kernel: Codex hands a sub-task to Claude Code, which answers read-only on the same
// lane; Codex resumes its own conversation with the result. Repeating it, the hub's hop limit stops the chain.
import assert from "node:assert/strict";

const [, , home, lane, sessionType, handoffType, resultType, sessionRule, handoffRule] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute, one } = await import("../vendor/agent-autoloop/host/runtime.ts");
const claim = (id) => execute("claimNext", ["local-worker", id]);
const finish = (job, receipt) => execute("finish", [job.run, job.token, { outcome: "done", ...receipt }]);

try {
  assert.deepEqual(execute("ingest", ["local", { id: "message-1", type: sessionType, subject: lane,
    detail: "Find every caller of parse_date" }]).routed, [sessionRule]);
  let job = claim("first");
  assert.equal(job.agent.use, "codex");
  let handoffs = 0;
  for (let round = 1; round <= 10; round += 1) {
    finish(job, { summary: "Handing off", session: "codex-thread", events: [{ id: `handoff-${round}`, type: handoffType,
      subject: lane, summary: "Search", detail: `List callers of parse_date, round ${round}` }] });
    const helper = claim(`helper-${round}`);
    if (helper === null) break;
    handoffs += 1;
    assert.equal(helper.agent.use, "claude");
    assert.equal(helper.agent.access, "read");
    assert.equal(helper.session, null, "each hand-off starts a fresh conversation");
    assert.equal(helper.context.events[0].detail, `List callers of parse_date, round ${round}`);
    assert.deepEqual({ ...one("SELECT rule, lane FROM runs WHERE id = ?", [helper.run]) }, { rule: handoffRule, lane });
    finish(helper, { summary: "Found 3 callers", session: `claude-${round}`, events: [{ id: `result-${round}`,
      type: resultType, subject: lane, summary: "Callers", detail: "dates.py:12, api.py:40, cli.py:7" }] });
    job = claim(`resume-${round}`);
    assert.equal(job.session, "codex-thread", "the original agent resumes its own conversation");
    assert.equal(job.context.events[0].type, resultType);
    assert.equal(job.context.events[0].detail, "dates.py:12, api.py:40, cli.py:7");
  }
  console.log(`handoffs=${handoffs}`);
} finally {
  db.close();
}
