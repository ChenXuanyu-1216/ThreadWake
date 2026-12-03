// Cross-review through the real kernel: a session run finishes, the scheduler offers a review, the other agent's
// read-only rule takes it on the same lane, and the next tick offers nothing more.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const [, , home, session, sessionType, sessionRule, reviewRule] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute, one } = await import("../vendor/agent-autoloop/host/runtime.ts");
const { readMessage, resultFrom } = await import("../vendor/agent-autoloop/worker/contract.ts");
const claim = (id) => execute("claimNext", ["local-worker", id]);
const finish = (job, receipt) => execute("finish", [job.run, job.token, { outcome: "done", ...receipt }]);

function tick(id) {
  execute("runRule", ["workspace-scheduler", "tester", {}]);
  const job = claim(id);
  const [program, ...args] = job.agent.command;
  const stdout = execFileSync(program, args, { cwd: job.cwd, encoding: "utf8" });
  const { result, problem } = resultFrom(readMessage(stdout), {});
  assert.equal(problem, undefined, stdout);
  execute("finish", [job.run, job.token, result]);
  return (result.events ?? []).filter((event) => event.type.startsWith("workspace.review."));
}

try {
  assert.deepEqual(execute("ingest", ["local", { id: "e".repeat(32), type: sessionType, subject: session,
    detail: "Rename the helper" }]).routed, [sessionRule]);
  const work = claim("work");
  assert.equal(work.agent.use, "codex");
  finish(work, { summary: "Renamed the helper in utils.py", session: "codex-thread" });

  const offered = tick("tick-one");
  assert.equal(offered.length, 1);
  assert.equal(offered[0].subject, session);

  const review = claim("review");
  assert.equal(review.agent.use, "claude");
  assert.equal(review.agent.access, "read");
  assert.equal(review.session, null, "each review starts a fresh conversation");
  const detail = review.context.events[0].detail;
  assert.match(detail, /Rename the helper/);
  assert.match(detail, /Renamed the helper in utils\.py/);
  finish(review, { summary: "The rename is complete", session: "claude-review" });
  const row = one("SELECT rule, lane FROM runs WHERE id = ?", [review.run]);
  assert.deepEqual({ ...row }, { rule: reviewRule, lane: session });

  assert.deepEqual(tick("tick-two"), []);
  assert.equal(claim("nothing-left"), null);
} finally {
  db.close();
}
