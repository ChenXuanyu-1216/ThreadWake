// Shared app state and the API client. Pages import this module; it imports no page.
"use strict";

import { t, diagnostic } from "./language.js";

import { $ } from "./dom.js";

const token = document.querySelector('meta[name="threadwake-token"]').content;

export const app = {
  model: { projects: [], sessions: [], schedules: [], hub: { online: false }, reviews: [], history: {}, agents: {} },
  page: "sessions",
  busy: false,
  closed: false,
  render: () => {},   // set by main.js: re-render the current page from app.model
  refresh: async () => {},
};

export const AGENTS = { codex: "Codex", claude: "Claude Code" };
export const agentName = (agent) => AGENTS[agent] || AGENTS.codex;
/** Claude Code's availability from the last overview: checking, missing, signed_out, unavailable or ready. */
export const claudeStatus = () => app.model.agents?.claude || { state: "checking", message: "Checking Claude Code." };

export const agentReady = (agent) => agent !== "claude" || claudeStatus().state === "ready";
/** What an agent in rules.json runs on, from the hub's list: codex, claude, or undefined for anything else. */
export const agentOf = (id) => {
  const use = (app.model.hub.agents || []).find((agent) => agent.id === id)?.use;
  return use in AGENTS ? use : undefined;
};

/** Offer Claude Code in an agent list only when it is ready, and say why when it is not. */
export function offerClaude(select) {
  const ready = agentReady("claude");
  const option = select.querySelector('option[value="claude"]');
  const label = ready ? AGENTS.claude : `${AGENTS.claude} (${diagnostic(claudeStatus().message)})`;
  option.disabled = !ready;
  if (option.textContent !== label) option.textContent = label;  // rewriting it would close an open list
  if (!ready && select.value === "claude") select.value = "codex";
}

/** The hub's own schedules, without the scheduler that delivers Threadwake's tasks. */
export const hubSchedules = () => (app.model.hub.lines || []).filter((line) => line.next && line.id !== "workspace-scheduler");

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function api(path, data) {
  const post = data !== undefined;
  const response = await fetch(path, {
    method: post ? "POST" : "GET",
    headers: { "X-Threadwake-Token": token, "X-Threadwake-Language": document.documentElement.lang, ...(post ? { "Content-Type": "application/json" } : {}) },
    ...(post ? { body: JSON.stringify(data) } : {}),
  });
  let result = {};
  try { result = await response.json(); } catch { /* A non-JSON failure keeps the generic message. */ }
  if (!response.ok) throw new ApiError(result.error || t("Request failed (HTTP {0}).", response.status), response.status, result.code);
  return result;
}

let noticeTimer = null;

export function notify(text, kind = "info") {
  const node = $("notice");
  clearTimeout(noticeTimer);
  node.hidden = !text;
  node.textContent = kind === "error" ? diagnostic(text) : text || "";
  node.dataset.kind = kind;
  if (text && kind !== "error") noticeTimer = setTimeout(() => { node.hidden = true; }, 6000);
}

// Run one user action at a time, report its error, then refresh the model.
export async function perform(path, data, after) {
  if (app.busy) return undefined;
  app.busy = true;
  app.render();
  notify("");
  try {
    const result = await api(path, data);
    if (after) after(result);
    return result;
  } catch (error) {
    notify(error.message, "error");
    return undefined;
  } finally {
    app.busy = false;
    await app.refresh();
  }
}

export function storage(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch { /* Private windows can refuse storage; selection then lasts one visit. */ }
  return null;
}
