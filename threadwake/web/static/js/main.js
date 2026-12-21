// App shell: hash routing, the hub status rail and the shared refresh loop.
"use strict";

import { t, setupLanguage } from "./language.js";

import { $, h } from "./dom.js";
import { AGENTS, api, app, notify, perform, storage } from "./state.js";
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

const setupGuides = {
  codex: { url: "https://developers.openai.com/codex/cli/", login: "codex login", status: "codex login status" },
  claude: { url: "https://code.claude.com/docs/en/quickstart", login: "claude auth login", status: "claude auth status" },
};

function renderAgent(id, agent) {
  const state = agent?.state || "checking";
  const name = AGENTS[id];
  const guide = setupGuides[id];
  const help = $(id + "-help");
  // Keep keyboard focus on the installation link across periodic overview refreshes.
  const key = document.documentElement.lang + ":" + state;
  if (help.dataset.key === key) return;
  help.dataset.key = key;
  const labels = { checking: "Checking {0}", ready: "{0} ready", missing: "{0} not found",
    signed_out: "{0} signed out", unavailable: "{0} unavailable" };
  $(id + "-dot").className = "dot " + ({ ready: "online", checking: "pending", signed_out: "warn" }[state] || "");
  $(id + "-status").textContent = t(labels[state], name);
  help.replaceChildren();
  if (state === "missing") {
    help.append(h("a", { href: guide.url, target: "_blank", rel: "noopener noreferrer" },
      t("Install {0}", id === "codex" ? "Codex CLI" : name)), h("p", {}, t("Then reopen Threadwake and sign in from a terminal.")));
  }
  if (state === "missing" || state === "signed_out") {
    if (state === "signed_out") help.append(t("Sign in from a terminal."));
    help.append(h("code", {}, guide.login));
  } else if (state === "unavailable") {
    help.append(t("Check in a terminal."), h("code", {}, guide.status));
  }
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
  count("count-sessions", cards.length - reviewing, t("waiting for you"));
  count("count-reviews", reviewing, t("review decisions waiting"));
  count("count-tasks", failed, failed === 1 ? t("delivery failed") : t("deliveries failed"));
  $("hub-dot").classList.toggle("online", Boolean(hub.online));
  $("hub-status").textContent = hub.online ? t("Hub running") : t("Hub stopped");
  for (const id of Object.keys(AGENTS)) renderAgent(id, app.model.agents[id]);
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
  if (changed) PAGES[page].load?.();
  document.title = page === "sessions" ? "Threadwake" : `${document.querySelector(`.nav a[data-page="${page}"]`).firstChild.textContent.trim()} - Threadwake`;
}

function setup() {
  setupLanguage($("language"), storage, () => {
    notify("");
    navigate();
    history.redrawDetail();
    app.refresh();
  });
  for (const page of Object.values(PAGES)) page.setup();
  document.querySelectorAll("[data-close]").forEach((node) =>
    node.addEventListener("click", () => $(node.dataset.close).close()));
  $("start-hub").addEventListener("click", () => {
    notify(t("Starting the hub and registering it to start when you sign in to Windows."));
    perform("/api/start", {}, () => notify(t("Hub running.")));
  });
  $("close-app").addEventListener("click", async () => {
    if (app.busy) return;
    try {
      await api("/api/shutdown", {});
      app.closed = true;
      document.body.replaceChildren(h("main", { class: "closed" },
        h("h1", {}, t("Threadwake is closed")),
        h("p", {}, t("The hub keeps running scheduled tasks and reviews. Open Threadwake again from its desktop launcher."))));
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
