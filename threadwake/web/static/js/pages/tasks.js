// Tasks: scheduled Codex or Claude Code work across projects, plus the hub's other schedules.
"use strict";

import { $, button, clear, empty, h, stateBadge, time } from "../dom.js";
import { agentName, app, claudeStatus, perform } from "../state.js";
import { openProjectDialog, openSession, project } from "./sessions.js";

const REPEATS = { 0: "Once", 15: "Every 15 minutes", 30: "Every 30 minutes", 60: "Every hour", 1440: "Every day", 10080: "Every week" };
const STATES = { active: "Scheduled", paused: "Paused", finished: "Sent", failed: "Delivery failed", cancelled: "Cancelled" };

function action(label, id, verb, native = false) {
  return button(label, () => perform(native ? "/api/automations/action" : "/api/schedules/action", { id, action: verb }), {
    class: "small", disabled: app.busy || ((native || verb === "run") && !app.model.hub.online),
  });
}

export function render() {
  const { schedules = [], projects, hub } = app.model;
  $("schedule-task").disabled = app.busy || !hub.online;
  clear($("task-list"), schedules.length ? schedules.map((task) => {
    const live = task.state === "active" || task.state === "paused";
    const name = projects.find((p) => p.id === task.project)?.name || "Unknown project";
    return h("article", { class: "row" },
      h("div", { class: "row-main" },
        h("h3", {}, task.title),
        h("p", { class: "meta" }, `${name}, ${agentName(task.agent)}, ${REPEATS[task.interval_minutes] || "custom"}, ${task.mode === "edit" ? "edits files" : "read only"}`),
        h("p", { class: "plain clamp" }, task.prompt)),
      h("div", { class: "row-side" },
        h("span", { class: `badge badge-${task.state}` }, STATES[task.state] || task.state),
        live ? h("small", { class: "meta" }, task.state === "paused" ? "Not running" : ["Next ", time(task.next_at)]) : null,
        h("div", { class: "actions" },
          button("Open session", () => openSession(task.project, task.session), { class: "small" }),
          action("Run now", task.id, "run"),
          live ? action(task.state === "paused" ? "Resume" : "Pause", task.id, task.state === "paused" ? "resume" : "pause") : null,
          live ? action("Cancel", task.id, "cancel") : null)));
  }) : empty("No scheduled tasks", "Schedule a recurring report, a nightly check or a one-off task for later."));

  const lines = (hub.lines || []).filter((line) => line.next && line.id !== "workspace-scheduler");
  clear($("native-task-list"), lines.length ? lines.map((line) => h("article", { class: "row" },
    h("div", { class: "row-main" },
      h("h3", {}, line.name || line.id),
      h("p", { class: "meta" }, line.every || ""),
      h("ul", { class: "line-list" }, (hub.runs || []).filter((run) => run.rule === line.id).slice(0, 3).map((run) =>
        h("li", {}, h("span", {}, `Run ${run.id}: ${run.summary || run.error || ""}`), stateBadge(run.state))))),
    h("div", { class: "row-side" },
      h("small", { class: "meta" }, line.paused ? "Paused" : ["Next ", time(line.next)]),
      h("div", { class: "actions" },
        action("Run now", line.id, "run", true),
        action(line.paused ? "Resume" : "Pause", line.id, line.paused ? "resume" : "pause", true)))))
    : h("p", { class: "meta" }, hub.online ? "No other schedules." : "Start the hub to see its schedules."));
}

export function setup() {
  $("schedule-task").addEventListener("click", () => {
    if (!app.model.projects.length) { openProjectDialog(); return; }
    clear($("task-project"), app.model.projects.map((item) => h("option", { value: item.id }, item.name)));
    if (project()) $("task-project").value = project().id;
    const start = new Date(Date.now() + 5 * 60 * 1000);
    start.setMinutes(start.getMinutes() - start.getTimezoneOffset());
    $("task-start").value = start.toISOString().slice(0, 16);
    const claude = claudeStatus();
    const option = $("task-agent").querySelector('option[value="claude"]');
    option.disabled = claude.state !== "ready";
    option.textContent = claude.state === "ready" ? "Claude Code" : `Claude Code (${claude.message})`;
    if (option.disabled) $("task-agent").value = "codex";
    $("schedule-dialog").showModal();
  });
  $("schedule-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const data = {
      project: $("task-project").value, title: $("task-title").value, prompt: $("task-prompt").value,
      start: new Date($("task-start").value).toISOString(), interval: Number($("task-repeat").value), mode: $("task-mode").value,
      agent: $("task-agent").value,
    };
    $("schedule-dialog").close();
    perform("/api/schedules", data, () => { $("task-title").value = ""; $("task-prompt").value = ""; });
  });
}
