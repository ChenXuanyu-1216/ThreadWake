import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const [, , home, once, recurring, paused, pausedRule, ...longTasks] = process.argv;
process.env.AGENT_AUTOLOOP_HOME = home;
delete process.env.AGENT_AUTOLOOP_RULES;
const { db, execute } = await import("../vendor/agent-autoloop/host/runtime.ts");
const { readMessage, resultFrom } = await import("../vendor/agent-autoloop/worker/contract.ts");
const claim = id => execute("claimNext", ["local-worker", id]);
const finish = (job, receipt) => execute("finish", [job.run, job.token, receipt]);

function tick(id) {
  execute("runRule", ["workspace-scheduler", "tester", {}]);
  const job = claim(id);
  const [program, ...args] = job.agent.command;
  const stdout = execFileSync(program, args, { cwd: job.cwd, encoding: "utf8" });
  const { result, problem } = resultFrom(readMessage(stdout), {});
  assert.equal(problem, undefined);
  finish(job, result);
  return result.events ?? [];
}

try {
  execute("pauseRule", [pausedRule, "tester", {}]);
  const initial = tick("scheduler-first");
  function finishTasks(events) {
    for (const event of events.filter(item => item.subject !== paused)) {
      const job = claim(event.id);
      assert.equal(job.agent.access, "read");
      assert.equal(job.context.events[0].detail, longTasks.includes(event.subject) ? "😀".repeat(4000) : "Summarize results");
      finish(job, { outcome: "done", summary: "Report ready" });
    }
  }
  finishTasks(initial);
  const next = tick("scheduler-next");
  assert.ok(next.length > 0);
  assert.deepEqual([...initial, ...next].map(event => event.subject).sort(), [once, recurring, paused, ...longTasks].sort());
  finishTasks(next);
  assert.deepEqual(tick("scheduler-acknowledge"), []);
  assert.equal(claim("unexpected-duplicate"), null);
} finally {
  db.close();
}
