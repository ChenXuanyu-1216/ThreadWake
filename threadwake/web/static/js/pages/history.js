// Run history: the read-only ledger of direct `threadwake.py run` calls.
"use strict";

import { $, clear, empty, h, parseTime, plural, stateBadge, time } from "../dom.js";
import { markdown } from "../markdown.js";
import { api, app } from "../state.js";

const PAGE = 50;
let list = { runs: [], total: 0, nextBefore: null };
let filters = { q: "", state: "" };
let selected = null;
let detail = null;
let detailError = null;
let listError = null;
let searchTimer = null;

export function route(param) {
  const id = /^\d{1,18}$/.test(param || "") ? Number(param) : null;
  if (id !== selected) {
    selected = id;
    detail = null;
    detailError = null;
    loadDetail();
  }
}

function params(before) {
  const search = new URLSearchParams({ limit: String(PAGE) });
  if (filters.q) search.set("q", filters.q);
  if (filters.state) search.set("state", filters.state);
  if (before) search.set("before", String(before));
  return search.toString();
}

async function loadList(before) {
  try {
    const page = await api("/api/history/runs?" + params(before));
    list = before ? { ...page, runs: [...list.runs, ...page.runs] } : page;
    list.nextBefore = page.next_before;
    listError = null;
  } catch (error) {
    listError = error;
    list = { runs: [], total: 0, nextBefore: null };
  }
  renderList();
}

async function loadDetail() {
  if (!selected) { renderDetail(); return; }
  const id = selected;
  try {
    const result = await api(`/api/history/run?id=${id}`);
    if (id === selected) { detail = result; detailError = null; }
  } catch (error) {
    if (id === selected) { detail = null; detailError = error; }
  }
  renderDetail();
}

function setupSteps(status) {
  return h("div", { class: "empty" },
    h("h3", {}, status.code === "missing_table" ? "This database has no runs yet" : "No run history yet"),
    h("p", {}, status.message || ""),
    h("p", {}, "Record a run from PowerShell in any Git project. It appears here automatically."),
    h("pre", { class: "snippet" }, h("code", {}, 'python threadwake.py run --repo "D:\\code\\my-project" "Which file starts this app?"')));
}

function renderList() {
  const status = app.model.history || {};
  const missing = listError && ["missing_database", "missing_table"].includes(listError.code);
  $("history-meta").textContent = listError && !missing ? listError.message
    : status.database ? `${plural(list.total, "run")}${filters.q || filters.state ? " match" : ""} in ${status.database}` : "";
  clear($("history-runs"), missing ? null : list.runs.map((run) => h("a", {
    href: `#history/${run.id}`, class: "pick" + (run.id === selected ? " selected" : ""), "aria-current": run.id === selected ? "true" : null,
  }, h("strong", {}, run.preview || "(empty prompt)"),
    h("small", {}, `Run ${run.id} in ${run.repo_name}`, " ", stateBadge(run.state), run.parent ? " follow-up" : ""))));
  if (!missing && !list.runs.length && !listError) {
    $("history-runs").append(h("p", { class: "meta pad" }, filters.q || filters.state ? "No runs match these filters." : "No runs recorded."));
  }
  $("history-more").hidden = !list.nextBefore;
  if (missing && !selected) clear($("history-detail"), setupSteps(status));
}

function field(label, value) {
  return h("div", {}, h("dt", {}, label), h("dd", {}, value ?? h("span", { class: "muted" }, "Not recorded")));
}

function changesBlock(changes) {
  if (!changes || typeof changes !== "object") return h("p", { class: "meta" }, typeof changes === "string" ? changes : "No file evidence recorded.");
  const groups = [["added", "Added"], ["modified", "Modified"], ["removed", "Removed"]];
  const total = groups.reduce((n, [k]) => n + (changes[k]?.length || 0), 0);
  if (!total) return h("p", { class: "meta" }, "No tracked files changed during this run.");
  return h("div", { class: "changes" }, groups.filter(([k]) => changes[k]?.length).map(([k, label]) =>
    h("section", {}, h("h4", {}, `${label} (${changes[k].length})`), h("ul", {}, changes[k].map((path) => h("li", {}, h("code", {}, path)))))));
}

function usageBlock(usage) {
  if (!usage) return h("p", { class: "meta" }, "Codex reported no usage for this run.");
  if (typeof usage !== "object") return h("pre", { class: "snippet" }, String(usage));
  return h("dl", { class: "figures" }, Object.entries(usage).map(([name, value]) =>
    h("div", {}, h("dt", {}, name.replaceAll("_", " ")), h("dd", {}, typeof value === "number" ? value.toLocaleString() : String(value)))));
}

function commandsBlock(commands) {
  if (!Array.isArray(commands)) return h("pre", { class: "snippet" }, String(commands ?? ""));
  if (!commands.length) return h("p", { class: "meta" }, "Codex ran no commands.");
  return h("ol", { class: "command-list" }, commands.map((c) => h("li", { class: c.exit_code === 0 ? "" : "nonzero" },
    h("code", {}, c.command || "command"),
    h("span", { class: "exit" }, c.exit_code === null || c.exit_code === undefined ? "exit unknown" : `exit ${c.exit_code}`))));
}

function renderDetail() {
  const area = $("history-detail");
  if (!selected) {
    if (!(listError && ["missing_database", "missing_table"].includes(listError.code))) {
      clear(area, empty("Choose a run", "Search prompts and answers on the left. Each run shows its answer, the commands Codex ran and the files that changed."));
    }
    return;
  }
  if (detailError) {
    clear(area, empty(detailError.status === 404 ? "Run not found" : "Cannot read this run", detailError.message,
      h("a", { href: "#history", class: "button" }, "Back to all runs")));
    return;
  }
  if (!detail) { clear(area, h("p", { class: "meta" }, "Loading.")); return; }
  const run = detail.run;
  const created = parseTime(run.created);
  clear(area,
    h("a", { href: "#history", class: "back" }, "All runs"),
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, `Run ${run.id}`, " ", stateBadge(run.state)),
        h("p", { class: "meta" }, `${detail.repo_name}, ${run.access || "unknown access"}, `, time(run.created),
          created ? ` (${run.created} UTC)` : ""))),
    h("section", {}, h("h2", {}, "Prompt"), h("p", { class: "plain quote" }, run.prompt || "")),
    run.error ? h("section", {}, h("h2", {}, "Error"), h("p", { class: "error-text plain" }, run.error)) : null,
    h("section", {}, h("h2", {}, "Answer"), run.answer ? markdown(run.answer) : h("p", { class: "meta" }, "No completed answer.")),
    h("section", {}, h("h2", {}, "Commands"), commandsBlock(run.commands)),
    h("section", {}, h("h2", {}, "File changes"), changesBlock(run.changes)),
    h("section", {}, h("h2", {}, "Thread"),
      h("dl", { class: "facts" },
        field("Folder", run.repo ? h("code", {}, run.repo) : null),
        field("Codex thread", run.thread ? h("code", {}, run.thread) : null),
        field("Follows", run.parent ? (detail.parent_exists ? h("a", { href: `#history/${run.parent}` }, `Run ${run.parent}`) : `Run ${run.parent} (deleted)`) : "Nothing, this run started the thread"),
        field("Follow-ups", detail.children.length ? detail.children.map((id) => h("a", { href: `#history/${id}`, class: "chip" }, `Run ${id}`)) : "None")),
      h("p", { class: "meta" }, "Continue this thread with ", h("code", {}, `python threadwake.py resume ${run.id} "..."`))),
    h("section", {}, h("h2", {}, "Usage"), usageBlock(run.usage)));
  area.scrollTop = 0;
}

export function render() {
  $("count-history").textContent = app.model.history?.total || "";
  renderList();
}

let seenTotal = null;

// Called on every refresh tick: reload the list only when the ledger changed.
export async function poll() {
  const total = app.model.history?.total ?? null;
  if (total !== seenTotal) {
    seenTotal = total;
    await loadList();
  }
}

export async function load() {
  seenTotal = app.model.history?.total ?? null;
  await loadList();
  if (selected && !detail && !detailError) await loadDetail();
  else if (!selected) renderDetail();
}

export function setup() {
  $("history-filters").addEventListener("submit", (event) => event.preventDefault());
  $("history-search").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { filters.q = $("history-search").value.trim(); loadList(); }, 250);
  });
  $("history-state").addEventListener("change", () => { filters.state = $("history-state").value; loadList(); });
  $("history-more").addEventListener("click", () => loadList(list.nextBefore));
  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && app.page === "history" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName)) {
      event.preventDefault();
      $("history-search").focus();
    }
  });
}

