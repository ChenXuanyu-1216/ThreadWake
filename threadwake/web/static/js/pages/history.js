// Run history: the read-only ledger of direct `threadwake.py run` calls.
"use strict";

import { t, diagnostic } from "../language.js";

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
    h("h3", {}, status.code === "missing_table" ? t("This database has no runs yet") : t("No run history yet")),
    h("p", {}, diagnostic(status.message) || ""),
    h("p", {}, t("Record a run from PowerShell in any Git project. It appears here automatically.")),
    h("pre", { class: "snippet" }, h("code", {}, 'python threadwake.py run --repo "D:\\code\\my-project" "' + t("Which file starts this app?") + '"')));
}

function renderList() {
  const status = app.model.history || {};
  const missing = listError && ["missing_database", "missing_table"].includes(listError.code);
  $("history-meta").textContent = listError && !missing ? diagnostic(listError.message)
    : status.database ? t(filters.q || filters.state ? "{0} match in {1}" : "{0} in {1}", plural(list.total, "run"), status.database) : "";
  clear($("history-runs"), missing ? null : list.runs.map((run) => h("a", {
    href: `#history/${run.id}`, class: "pick" + (run.id === selected ? " selected" : ""), "aria-current": run.id === selected ? "true" : null,
  }, h("strong", {}, run.preview || t("(empty prompt)")),
    h("small", {}, t("Run {0} in {1}", run.id, run.repo_name), " ", stateBadge(run.state), run.parent ? t(" follow-up") : ""))));
  if (!missing && !list.runs.length && !listError) {
    $("history-runs").append(h("p", { class: "meta pad" }, filters.q || filters.state ? t("No runs match these filters.") : t("No runs recorded.")));
  }
  $("history-more").hidden = !list.nextBefore;
  if (missing && !selected) clear($("history-detail"), setupSteps(status));
}

function field(label, value) {
  return h("div", {}, h("dt", {}, label), h("dd", {}, value ?? h("span", { class: "muted" }, t("Not recorded"))));
}

function changesBlock(changes) {
  if (!changes || typeof changes !== "object") return h("p", { class: "meta" }, typeof changes === "string" ? changes : t("No file evidence recorded."));
  const groups = [["added", t("Added")], ["modified", t("Modified")], ["removed", t("Removed")]];
  const total = groups.reduce((n, [k]) => n + (changes[k]?.length || 0), 0);
  if (!total) return h("p", { class: "meta" }, t("No tracked files changed during this run."));
  return h("div", { class: "changes" }, groups.filter(([k]) => changes[k]?.length).map(([k, label]) =>
    h("section", {}, h("h4", {}, `${label} (${changes[k].length})`), h("ul", {}, changes[k].map((path) => h("li", {}, h("code", {}, path)))))));
}

function usageBlock(usage) {
  if (!usage) return h("p", { class: "meta" }, t("Codex reported no usage for this run."));
  if (typeof usage !== "object") return h("pre", { class: "snippet" }, String(usage));
  return h("dl", { class: "figures" }, Object.entries(usage).map(([name, value]) =>
    h("div", {}, h("dt", {}, t(name.replaceAll("_", " "))), h("dd", {}, typeof value === "number" ? value.toLocaleString(document.documentElement.lang) : String(value)))));
}

function commandsBlock(commands) {
  if (!Array.isArray(commands)) return h("pre", { class: "snippet" }, String(commands ?? ""));
  if (!commands.length) return h("p", { class: "meta" }, t("Codex ran no commands."));
  return h("ol", { class: "command-list" }, commands.map((c) => h("li", { class: c.exit_code === 0 ? "" : "nonzero" },
    h("code", {}, c.command || t("command")),
    h("span", { class: "exit" }, c.exit_code === null || c.exit_code === undefined ? t("exit unknown") : t("exit {0}", c.exit_code)))));
}

function renderDetail() {
  const area = $("history-detail");
  if (!selected) {
    if (!(listError && ["missing_database", "missing_table"].includes(listError.code))) {
      clear(area, empty(t("Choose a run"), t("Search prompts and answers on the left. Each run shows its answer, the commands Codex ran and the files that changed.")));
    }
    return;
  }
  if (detailError) {
    clear(area, empty(detailError.status === 404 ? t("Run not found") : t("Cannot read this run"), diagnostic(detailError.message),
      h("a", { href: "#history", class: "button" }, t("Back to all runs"))));
    return;
  }
  if (!detail) { clear(area, h("p", { class: "meta" }, t("Loading."))); return; }
  const run = detail.run;
  const created = parseTime(run.created);
  clear(area,
    h("a", { href: "#history", class: "back" }, t("All runs")),
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, t("Run {0}", run.id), " ", stateBadge(run.state)),
        h("p", { class: "meta" }, `${detail.repo_name}, ${t(run.access) || t("unknown access")}, `, time(run.created),
          created ? ` (${run.created} UTC)` : ""))),
    h("section", {}, h("h2", {}, t("Prompt")), h("p", { class: "plain quote" }, run.prompt || "")),
    run.error ? h("section", {}, h("h2", {}, t("Error")), h("p", { class: "error-text plain" }, diagnostic(run.error))) : null,
    h("section", {}, h("h2", {}, t("Answer")), run.answer ? markdown(run.answer) : h("p", { class: "meta" }, t("No completed answer."))),
    h("section", {}, h("h2", {}, t("Commands")), commandsBlock(run.commands)),
    h("section", {}, h("h2", {}, t("File changes")), changesBlock(run.changes)),
    h("section", {}, h("h2", {}, t("Thread")),
      h("dl", { class: "facts" },
        field(t("Folder"), run.repo ? h("code", {}, run.repo) : null),
        field(t("Codex thread"), run.thread ? h("code", {}, run.thread) : null),
        field(t("Follows"), run.parent ? (detail.parent_exists ? h("a", { href: `#history/${run.parent}` }, t("Run {0}", run.parent)) : t("Run {0} (deleted)", run.parent)) : t("Nothing, this run started the thread")),
        field(t("Follow-ups"), detail.children.length ? detail.children.map((id) => h("a", { href: `#history/${id}`, class: "chip" }, t("Run {0}", id))) : t("None"))),
      h("p", { class: "meta" }, t("Continue this thread with "), h("code", {}, `python threadwake.py resume ${run.id} "..."`))),
    h("section", {}, h("h2", {}, t("Usage")), usageBlock(run.usage)));
  area.scrollTop = 0;
}

export { renderDetail as redrawDetail };

export function render() {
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
