// App shell: hash routing, the hub status rail and the shared refresh loop.
"use strict";

import { $, h } from "./dom.js";
import { api, app, claudeStatus, notify, perform } from "./state.js";
import * as github from "./pages/github.js";
import * as history from "./pages/history.js";
import * as reviews from "./pages/reviews.js";
import * as sessions from "./pages/sessions.js";
import * as tasks from "./pages/tasks.js";

const PAGES = { sessions, tasks, reviews, history, github };
const REFRESH_MS = 3500;
let refreshing = false;

function parseHash() {
  const [page, param] = location.hash.replace(/^#\/?/, "").split("/");
  return { page: PAGES[page] ? page : "sessions", param };
}

function count(id, value, label) {
  $(id).textContent = value ? String(value) : "";
  $(id).title = value ? `${value} ${label}` : "";
}

function renderShell() {
  const { hub, schedules = [] } = app.model;
  for (const link of document.querySelectorAll(".nav a")) {
    const active = link.dataset.page === app.page;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  for (const [name, node] of Object.entries(PAGES)) $("page-" + name).hidden = name !== app.page || !node;
  // Each count is something that needs you: open decisions, review decisions, and tasks whose delivery failed.
  const cards = hub.cards || [];
  const reviewing = cards.filter((card) => card.rule?.startsWith("github-review:")).length;
  const failed = schedules.filter((task) => task.state === "failed").length;
  count("count-sessions", cards.length - reviewing, "waiting for you");
  count("count-reviews", reviewing, "review decisions waiting");
  count("count-tasks", failed, failed === 1 ? "delivery failed" : "deliveries failed");
  $("hub-dot").classList.toggle("online", Boolean(hub.online));
  $("hub-status").textContent = hub.online ? "Hub running" : "Hub stopped";
  const claude = claudeStatus();
  $("claude-dot").className = "dot " + ({ ready: "online", checking: "pending", signed_out: "warn" }[claude.state] || "");
  $("claude-status").textContent = { ready: "Claude Code ready", checking: "Checking Claude Code",
    signed_out: "Claude Code signed out", missing: "Claude Code not found" }[claude.state] || "Claude Code unavailable";
  $("claude-line").title = claude.message;
  $("start-hub").hidden = Boolean(hub.online);
  $("start-hub").disabled = app.busy;
  document.body.classList.toggle("is-busy", app.busy);
}

app.render = () => {
  renderShell();
  PAGES[app.page].render();
};

app.refresh = async () => {
  if (refreshing || app.closed) return;
  refreshing = true;
  try {
    app.model = await api("/api/overview");
    app.render();
    await PAGES[app.page].poll?.();
  } catch (error) {
    notify(error.message, "error");
  } finally {
    refreshing = false;
  }
};

function navigate() {
  const { page, param } = parseHash();
  const changed = page !== app.page;
  app.page = page;
  if (page === "history") history.route(param);
  app.render();
  if (changed) {
    PAGES[page].load?.();
    document.title = page === "sessions" ? "Threadwake" : `${document.querySelector(`.nav a[data-page="${page}"]`).firstChild.textContent.trim()} - Threadwake`;
  }
}

function setup() {
  for (const page of Object.values(PAGES)) page.setup();
  document.querySelectorAll("[data-close]").forEach((node) =>
    node.addEventListener("click", () => $(node.dataset.close).close()));
  $("start-hub").addEventListener("click", () => {
    notify("Starting the hub and registering it to start when you sign in to Windows.");
    perform("/api/start", {}, () => notify("Hub running."));
  });
  $("close-app").addEventListener("click", async () => {
    if (app.busy) return;
    try {
      await api("/api/shutdown", {});
      app.closed = true;
      document.body.replaceChildren(h("main", { class: "closed" },
        h("h1", {}, "Threadwake is closed"),
        h("p", {}, "The hub keeps running scheduled tasks and reviews. Open Threadwake again from its desktop launcher.")));
    } catch (error) { notify(error.message, "error"); }
  });
  window.addEventListener("hashchange", navigate);
}

setup();
app.page = parseHash().page;
navigate();
PAGES[app.page].load?.();
app.refresh();
setInterval(() => { if (!document.hidden) app.refresh(); }, REFRESH_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) app.refresh(); });
