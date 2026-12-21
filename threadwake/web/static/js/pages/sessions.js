// Sessions: projects, their Codex and Claude Code sessions, and each session drawn as one thread of events.
"use strict";

import { t, diagnostic } from "../language.js";

import { decision } from "../decision.js";
import { $, button, clear, due, empty, h, plural, shortPath, stateBadge, time } from "../dom.js";
import { inline, markdown } from "../markdown.js";
import { agentName, api, app, claudeStatus, notify, perform, storage } from "../state.js";

let projectId = storage("tw-project");
let sessionId = storage("tw-session");
let detail = null;
let signature = "";
const drafts = new Map();

export const project = () => app.model.projects.find((item) => item.id === projectId);
const session = () => app.model.sessions.find((item) => item.id === sessionId && item.project === projectId);

function keepSelection() {
  if (!project()) projectId = app.model.projects[0]?.id || null;
  if (!session()) sessionId = app.model.sessions.find((item) => item.project === projectId)?.id || null;
  storage("tw-project", projectId);
  storage("tw-session", sessionId);
}

export function openSession(project, id) {
  projectId = project;
  sessionId = id;
  detail = null;
  signature = "";
  location.hash = "#sessions";
  keepSelection();
  $("prompt").value = drafts.get(sessionId) || "";
  app.render();
  app.refresh();
}

export function selectProject(id) { openSession(id, null); }

export function openProjectDialog(repo) {
  $("folder").value = "";
  $("project-name").value = repo?.name || "";
  $("expected-repo").value = repo?.full_name || "";
  $("project-dialog").showModal();
}

// A session's state in the list. Idle has a mark but no word; an unknown state (the hub's data unreadable) has neither.
const STATES = { waiting: "Needs you", running: "Running", failed: "Failed", idle: "" };

function pick(title, subtitle, selected, onclick, { hint, state } = {}) {
  const known = state in STATES;
  return h("button", { type: "button", class: "pick" + (selected ? " selected" : ""), "aria-current": selected ? "true" : null, onclick, title: hint },
    h("span", { class: "pick-title" },
      known ? h("span", { class: "stitch", dataset: { state }, "aria-hidden": "true" }) : null, h("strong", {}, title)),
    h("small", {}, known && STATES[state] ? [h("span", { class: `pick-state state-${state}` }, t(STATES[state])), " "] : null, subtitle));
}

function sessionTitle(item) {
  return item?.title === "New session" ? t("New session") : item?.title;
}

function renderLists() {
  clear($("project-list"), app.model.projects.length ? app.model.projects.map((item) =>
    pick(item.name, item.github_repo || shortPath(item.path, 30), item.id === projectId, () => selectProject(item.id), { hint: item.path }))
    : h("p", { class: "meta pad" }, t("No projects yet.")));
  const sessions = app.model.sessions.filter((row) => row.project === projectId);
  clear($("session-list"), sessions.length ? sessions.map((item) =>
    pick(sessionTitle(item), `${agentName(item.agent)}, ${item.mode === "edit" ? t("edits files") : t("read only")}${item.handoff ? t(", hand-off") : ""}`, item.id === sessionId,
      () => openSession(projectId, item.id), { state: item.state }))
    : h("p", { class: "meta pad" }, projectId ? t("No sessions in this project.") : ""));
}

function renderHeader() {
  const current = session();
  $("session-title").textContent = sessionTitle(current) || (project() ? t("New session") : t("Start working"));
  $("session-meta").textContent = shortPath(project()?.path, 48);
  $("session-meta").title = project()?.path || "";
  $("access").hidden = !current;
  $("access").textContent = current?.mode === "edit" ? t("Edits files") : t("Read only");
  $("access").dataset.mode = current?.mode || "";
  $("agent-badge").hidden = !current;
  $("agent-badge").textContent = agentName(current?.agent);
  const toggle = $("cross-review-toggle");
  const reviewer = current?.agent === "claude" ? "codex" : "claude";
  $("handoff-badge").hidden = !current?.handoff;
  $("handoff-badge").title = t("{0} may pass sub-tasks to {1}, which answers read-only.", agentName(current?.agent), agentName(reviewer));
  toggle.hidden = !current;
  toggle.setAttribute("aria-checked", String(Boolean(current?.cross_review)));
  $("cross-review-label").textContent = t("Cross-review by {0}", agentName(reviewer));
  toggle.title = t("{0} checks each finished answer read-only.", agentName(reviewer));
  // Turning it on registers the reviewer with the hub, which must be running, and Claude Code must be ready.
  const reason = !current || current.cross_review ? ""
    : !app.model.hub.online ? t("Start the hub to turn it on.")
    : !agentReady(reviewer) ? diagnostic(claudeStatus().message) : "";
  toggle.disabled = app.busy || Boolean(reason);
  $("cross-review-reason").textContent = reason;
  $("cross-review-reason").hidden = !reason;
}

function commandsBlock(commands) {
  if (!commands?.length) return null;
  const unknown = (c) => c.exit_code === null || c.exit_code === undefined;
  const failed = commands.filter((c) => c.failed || (c.exit_code !== 0 && !unknown(c))).length;
  return h("details", { class: "commands" },
    h("summary", {}, plural(commands.length, "command") + (failed ? t(", {0} failed", failed) : "")),
    // Claude Code reports whether a command failed, not its exit code.
    h("ol", {}, commands.map((c) => h("li", { class: c.exit_code === 0 || (unknown(c) && c.failed === false) ? "" : "nonzero" },
      h("code", {}, c.command || t("command")),
      h("span", { class: "exit" }, !unknown(c) ? t("exit {0}", c.exit_code) : c.failed ? t("failed") : c.failed === false ? t("succeeded") : t("exit unknown"))))));
}

function knot(kind, head, body, extra) {
  return h("li", { class: `knot knot-${kind}` }, h("div", { class: "knot-head" }, head), body, extra);
}

function agentReady(agent) {
  return agent !== "claude" || claudeStatus().state === "ready";
}

function openSessionDialog() {
  const claude = claudeStatus();
  const ready = claude.state === "ready";
  $("agent-claude").disabled = !ready;
  if (!ready && $("agent-claude").checked) $("session-form").elements.agent.value = "codex";
  $("claude-choice-note").textContent = ready ? t("Your own Claude Code and its sign-in.") : diagnostic(claude.message);
  sessionNotes();
  $("session-dialog").showModal();
}

function sessionNotes() {
  const form = $("session-form").elements;
  $("claude-edit-note").hidden = !(form.agent.value === "claude" && form.mode.value === "edit");
  const reviewer = form.agent.value === "claude" ? "codex" : "claude";
  const box = $("cross-review-new");
  box.disabled = !agentReady(reviewer);
  if (box.disabled) box.checked = false;
  $("cross-review-note").textContent = box.disabled ? t("{0} is not available: {1}", agentName(reviewer), diagnostic(claudeStatus().message))
    : t("When {0} finishes, {1} checks the answer read-only. This uses more tokens.", agentName(form.agent.value), agentName(reviewer));
  const handoff = $("handoff-new");
  handoff.disabled = box.disabled;
  if (handoff.disabled) handoff.checked = false;
  $("handoff-note").textContent = handoff.disabled ? t("{0} is not available: {1}", agentName(reviewer), diagnostic(claudeStatus().message))
    : t("{0} may pass a sub-task to {1}, which answers read-only. ", agentName(form.agent.value), agentName(reviewer)) +
      t("Fixed for this session. This uses more tokens.");
}

function renderThread() {
  const area = $("thread");
  const atEnd = area.scrollHeight - area.scrollTop - area.clientHeight < 90;
  const scroll = area.scrollTop;
  if (!sessionId || !detail || detail.session.id !== sessionId || (!detail.messages.length && !detail.runs.length)) {
    area.classList.add("is-empty");
    clear(area, h("li", {}, empty(
      sessionId ? t("What should {0} work on?", agentName(session()?.agent)) : projectId ? t("Start a session") : t("Add your first project"),
      sessionId ? t("Send a task or question. Replies, commands and decisions appear here as one thread.")
        : projectId ? t("A session is one continuing conversation with Codex or Claude Code in this project.")
        : t("Point Threadwake at a local folder. Your agents work there, and the hub keeps working while this page is closed."),
      sessionId ? null : button(projectId ? t("New session") : t("Add project"),
        () => projectId ? openSessionDialog() : openProjectDialog(), { class: "primary" }))));
    return;
  }
  area.classList.remove("is-empty");
  const events = [
    ...detail.messages.map((row) => ({ kind: "user", stamp: row.created, row })),
    ...detail.runs.map((row) => ({ kind: "run", stamp: row.created_at, row })),
    ...detail.cards.map((row) => ({ kind: "card", stamp: row.created_at, row })),
  ].sort((a, b) => (a.stamp || "").localeCompare(b.stamp || ""));
  clear(area, events.map(({ kind, row }) => {
    if (kind === "user") {
      const failed = row.state === "failed";
      return knot(failed ? "failed" : "user", [h("strong", {}, t("You")), time(row.created), row.state === "sent" ? null : stateBadge(row.state)],
        h("p", { class: "plain" }, row.prompt),
        [row.error ? h("p", { class: "error-text" }, diagnostic(row.error)) : null,
         failed && !row.event ? button(t("Send again"), () => send(row.prompt, row.id), { class: "small" }) : null]);
    }
    if (kind === "run") {
      const active = row.state === "claimed" || row.state === "queued";
      const review = row.kind === "review";
      const handoff = row.kind === "handoff";
      const content = row.answer ? markdown(row.answer)
        : h("p", { class: "plain muted" }, row.summary ? inline(row.summary) : diagnostic(row.error) || (row.state === "claimed" ? t("Working on it.") : t("Waiting for a worker.")));
      return knot(active ? "active" : row.state === "failed" ? "failed" : review ? "review" : handoff ? "handoff" : "run",
        [h("strong", {}, `${agentName(row.agent)} ${t(review ? "review" : handoff ? "sub-task" : "run")} ${row.id}`), time(row.created_at), stateBadge(row.state)],
        content,
        [commandsBlock(row.commands), active ? button(t("Stop run"), () => perform("/api/stop", { run: row.id }), { class: "small" }) : null]);
    }
    return knot(row.state === "open" ? "decision" : "decided",
      [h("strong", {}, t("Decision")), time(row.created_at), stateBadge(row.state)], decision(row));
  }));
  area.scrollTop = atEnd ? area.scrollHeight : scroll;
}

/** Where a decision comes from: its session, which opens on click, or the repository a PR review belongs to. */
function origin(card) {
  if (card.rule?.startsWith("github-review:")) return t("PR review, {0}", card.rule.slice("github-review:".length));
  const owner = app.model.sessions.find((item) => item.id === card.lane);
  if (!owner || owner.id === sessionId) return null;
  const name = app.model.projects.find((item) => item.id === owner.project)?.name;
  return button(`${sessionTitle(owner)}${name ? ", " + name : ""}`, () => openSession(owner.project, owner.id), { class: "link" });
}

function renderActivity() {
  const hub = app.model.hub;
  const cards = hub.cards || [];
  clear($("decisions"), cards.length ? cards.map((card) => decision(card, origin(card)))
    : h("p", { class: "meta" }, hub.online ? t("Nothing needs your answer.") : t("Start the hub to see decisions.")));
  const lines = (hub.lines || []).filter((line) => line.id !== "workspace-scheduler" && line.next);
  $("automations-section").hidden = !lines.length;
  clear($("automations"), lines.length ? h("ul", { class: "line-list" }, lines.map((line) => h("li", {},
    h("span", {}, line.name || line.id), h("small", {}, line.paused ? t("Paused") : due(line.next)))))
    : null);
}

function controls() {
  const online = app.model.hub.online;
  $("new-session").disabled = app.busy || !projectId;
  $("add-project").disabled = app.busy;
  $("prompt").disabled = !sessionId;
  $("send").disabled = app.busy || !sessionId || !online || !$("prompt").value.trim();
  $("composer-hint").textContent = !sessionId ? t("Choose a project and start a session.")
    : !online ? t("Start the hub to send messages.")
    : app.busy ? t("Sending.") : t("Ctrl+Enter sends. {0} keeps working if you close this page.", agentName(session()?.agent));
}

export function render() {
  keepSelection();
  renderLists();
  renderHeader();
  renderThread();
  renderActivity();
  controls();
}

export const poll = () => load();

export async function load() {
  keepSelection();
  const id = sessionId;
  const next = id ? await api("/api/session?id=" + encodeURIComponent(id)) : null;
  if (id !== sessionId) return;
  const text = JSON.stringify(next);
  if (text !== signature) {
    signature = text;
    detail = next;
    renderThread();
  }
}

async function send(prompt, id) {
  const target = sessionId;
  if (!target) return;
  await perform("/api/messages", { session: target, id: id || crypto.randomUUID().replaceAll("-", ""), prompt }, () => {
    if (drafts.get(target)?.trim() === prompt.trim()) drafts.delete(target);
    if (sessionId === target && $("prompt").value.trim() === prompt.trim()) $("prompt").value = "";
  });
}

export function setup() {
  $("prompt").addEventListener("input", () => { if (sessionId) drafts.set(sessionId, $("prompt").value); controls(); });
  $("prompt").addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && !$("send").disabled) {
      event.preventDefault();
      $("composer").requestSubmit();
    }
  });
  $("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!$("send").disabled) send($("prompt").value.trim());
  });
  $("add-project").addEventListener("click", () => openProjectDialog());
  $("new-session").addEventListener("click", openSessionDialog);
  $("session-form").addEventListener("change", sessionNotes);
  $("cross-review-toggle").addEventListener("click", () => {
    const current = session();
    if (!current) return;
    perform("/api/sessions/review", { session: current.id, enabled: !current.cross_review }, (result) =>
      notify(result.cross_review ? t("Cross-review is on. The latest finished answer goes to the reviewer within a minute.") : t("Cross-review is off.")));
  });
  $("project-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const data = { path: $("folder").value, name: $("project-name").value, github_repo: $("expected-repo").value || null };
    $("project-dialog").close();
    perform("/api/projects", data, (result) => {
      notify(t("Added {0}.", result.name));
      openSession(result.id, null);
    });
  });
  $("session-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    $("session-dialog").close();
    perform("/api/sessions", { project: projectId, mode: form.get("mode"), agent: form.get("agent"),
      cross_review: $("cross-review-new").checked, handoff: $("handoff-new").checked }, (result) => openSession(projectId, result.id));
  });
}
