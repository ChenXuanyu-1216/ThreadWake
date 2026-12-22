// PR reviews: public repositories polled by the hub, and Codex's or Claude Code's read-only reviews of their PRs.
"use strict";

import { t, diagnostic, pollSummary } from "../language.js";

import { $, button, clear, due, empty, h, plural, safeGithubUrl, stateBadge, time } from "../dom.js";
import { inline, markdown } from "../markdown.js";
import { agentName, agentOf, agentReady, api, app, claudeStatus, notify, offerClaude, perform, storage } from "../state.js";
import { decision } from "../decision.js";

let selected = storage("tw-review-repo");
let kind = "review";
let runs = null;        // { key, runs, nextBefore } for the selected repository and kind
let runsError = "";
let languageChosen = false;  // the form follows the app's language until the owner picks one
const chosen = new Map();   // repository -> reviewer just chosen, shown until the hub has reloaded its rules
const reports = new Map();  // run id -> { answers } | { error } | "loading"

const repos = () => app.model.reviews || [];
const current = () => repos().find((item) => item.repo === selected);
const key = () => `${document.documentElement.lang}:${selected}:${kind}`;

function keepSelection() {
  if (!current()) selected = repos()[0]?.repo || null;
  storage("tw-review-repo", selected);
}

function choose(repo) {
  selected = repo;
  runs = null;
  storage("tw-review-repo", selected);
  render();
  load();
}

function schedule(line) {
  if (!line) return t("Not scheduled");
  if (line.paused) return t("Polling paused");
  return [due(line.next, t("Next check "), t("Check due now")), line.every ? ` (${line.every})` : ""];
}

function reviewerOf(repo) {
  const current = agentOf(repo.review?.agent);
  if (chosen.get(repo.repo) === current) chosen.delete(repo.repo);
  return chosen.get(repo.repo) || current;
}

function switchReviewer(repo, next) {
  perform("/api/reviews/reviewer", { repo, reviewer: next }, () => {
    chosen.set(repo, next);
    notify(t("{0} takes over from the next review.", agentName(next)));
  });
}

function switchLanguage(repo, next) {
  perform("/api/reviews/language", { repo, language: next }, () =>
    notify(next === "zh-CN" ? t("Reviews are in Chinese from the next one.") : t("Reviews are in English from the next one.")));
}

/** Who reviews this repository and in which language, each with a way to change it. */
function reviewerLine(repo) {
  const reviewer = reviewerOf(repo);
  if (!reviewer) return null;
  const name = agentName(reviewer);
  const other = reviewer === "claude" ? "codex" : "claude";
  const locked = app.busy || !app.model.hub.online;
  const chinese = repo.language === "zh-CN";
  const known = chinese || repo.language === "en";
  return h("p", { class: "meta settings" },
    h("span", {}, chinese ? t("Reviewed by {0} in Chinese", name) : known ? t("Reviewed by {0} in English", name)
      : repo.language === "custom" ? t("Reviewed by {0} with your own instructions", name) : t("Reviewed by {0}", name)),
    agentReady(other) ? button(t("Switch to {0}", agentName(other)), () => switchReviewer(repo.repo, other), { class: "link", disabled: locked })
      : h("span", {}, t("{0} is not available: {1}", agentName(other), diagnostic(claudeStatus().message))),
    known ? button(chinese ? t("Review in English") : t("Review in Chinese"), () => switchLanguage(repo.repo, chinese ? "en" : "zh-CN"),
      { class: "link", disabled: locked }) : null);
}

function reportBlock(run) {
  const report = reports.get(run.id);
  if (!report) {
    return button(t("Read full report"), async () => {
      reports.set(run.id, "loading");
      render();
      try { reports.set(run.id, await api(`/api/reviews/report?run=${run.id}`)); }
      catch (error) { reports.set(run.id, { error: error.message }); }
      render();
    }, { class: "small" });
  }
  if (report === "loading") return h("p", { class: "meta" }, t("Reading the worker log."));
  if (report.error) return h("p", { class: "error-text" }, diagnostic(report.error));
  return h("div", { class: "report" }, report.answers.map((turn) => h("section", {},
    report.answers.length > 1 ? h("h4", {}, t("Attempt {0}, turn {1}", turn.attempt, turn.turn)) : null, markdown(turn.answer))));
}

function runRow(run) {
  const links = [...new Set([run.link, ...(run.events || []).map((e) => e.link)].map(safeGithubUrl).filter(Boolean))];
  const reviewer = kind === "review" ? agentOf(run.agent) : undefined;
  return h("li", { class: "run" },
    h("div", { class: "run-head" }, h("strong", {}, reviewer ? `${agentName(reviewer)} ${t("run")} ${run.id}` : t("Run {0}", run.id)), time(run.createdAt), stateBadge(run.state)),
    run.summary ? h("p", { class: "plain" }, inline(kind === "poll" ? pollSummary(run.summary) : run.summary)) : null,
    run.error ? h("p", { class: "error-text" }, diagnostic(run.error)) : null,
    links.length ? h("p", { class: "links" }, links.map((href) =>
      h("a", { href, target: "_blank", rel: "noopener noreferrer" }, href.replace("https://github.com/", "")))) : null,
    kind === "review" && run.state === "done" ? reportBlock(run) : null);
}

function renderMain() {
  const main = $("review-main");
  const repo = current();
  if (!app.model.hub.online && !repos().length) {
    clear(main, empty(t("Start the hub to review PRs"), t("PR reviews run in the background hub. Start it from the sidebar, then add a repository.")));
    return;
  }
  if (!repo) {
    clear(main, empty(t("Review pull requests automatically"),
      t("Add a public repository. The hub checks it for ready PRs, Codex or Claude Code reviews each new revision read-only, and you decide what happens next. Nothing is posted to GitHub.")));
    return;
  }
  const rule = `github-review:${repo.repo}`;
  const cards = (app.model.hub.cards || []).filter((card) => card.rule === rule);
  const paused = Boolean(repo.poll?.paused);
  const list = runs && runs.key === key() ? runs.runs : null;
  clear(main,
    h("header", { class: "page-head" },
      h("div", {}, h("h1", { id: "reviews-title" }, repo.repo), h("p", { class: "meta" }, schedule(repo.poll)), reviewerLine(repo)),
      h("div", { class: "actions" },
        button(t("Check now"), () => perform("/api/reviews/poll", { repo: repo.repo }, () => notify(t("Check queued. It appears under Checks."))),
          { class: "primary", disabled: app.busy || paused || !app.model.hub.online }),
        button(paused ? t("Resume checks") : t("Pause checks"), () => perform("/api/automations/action",
          { id: `github-poll:${repo.repo}`, action: paused ? "resume" : "pause" }), { disabled: app.busy || !app.model.hub.online }),
        h("a", { class: "button", href: safeGithubUrl(`https://github.com/${repo.repo}/pulls`), target: "_blank", rel: "noopener noreferrer" }, t("Open PRs")))),
    cards.length ? h("section", { class: "callout" }, h("h2", {}, plural(cards.length, "review decision") + t(" waiting")),
      cards.map((card) => decision(card))) : null,
    h("div", { class: "tabs", role: "group", "aria-label": t("Activity type") },
      ["review", "poll"].map((name) => button(name === "review" ? t("Reviews") : t("Checks"), () => { kind = name; runs = null; render(); load(); },
        { "aria-pressed": String(kind === name), class: kind === name ? "tab active" : "tab" }))),
    runsError ? h("p", { class: "error-text" }, diagnostic(runsError))
      : list === null ? h("p", { class: "meta" }, t("Loading."))
      : list.length ? h("ol", { class: "runs" }, list.map(runRow))
      : empty(kind === "review" ? t("No reviews yet") : t("No checks yet"),
          kind === "review" ? t("Reviews appear after a check finds a ready pull request.") : t("Choose Check now to look for ready pull requests.")),
    runs?.nextBefore && runs.key === key() ? button(t("Show older"), () => load(runs.nextBefore), { class: "quiet" }) : null);
}

export function render() {
  keepSelection();
  offerClaude($("review-agent"));
  if (!languageChosen) $("review-language").value = document.documentElement.lang;
  clear($("review-repos"), repos().length ? repos().map((item) => h("button", {
    type: "button", class: "pick" + (item.repo === selected ? " selected" : ""), "aria-current": item.repo === selected ? "true" : null,
    onclick: () => choose(item.repo),
  }, h("strong", {}, item.repo), h("small", {}, item.poll?.paused ? t("Paused") : item.poll?.every || t("Scheduled"))))
    : h("p", { class: "meta pad" }, t("No repositories yet.")));
  renderMain();
}

export const poll = () => load();

export async function load(before) {
  keepSelection();
  if (!selected || !app.model.hub.online) return;
  const wanted = key();
  try {
    const page = await api(`/api/reviews/runs?repo=${encodeURIComponent(selected)}&kind=${kind}${before ? "&before=" + before : ""}`);
    if (wanted !== key()) return;
    const previous = runs?.key === wanted ? runs.runs : [];
    const merged = new Map(previous.map((run) => [run.id, run]));
    for (const run of page.runs) merged.set(run.id, run);
    // A refresh updates the newest page and keeps older pages the user already opened.
    const keepOlder = !before && runs?.key === wanted && previous.length > page.runs.length;
    runs = { key: wanted, runs: [...merged.values()].sort((a, b) => b.id - a.id),
             nextBefore: keepOlder ? runs.nextBefore : page.nextBefore };
    runsError = "";
  } catch (error) {
    runsError = error.message;
  }
  renderMain();
}

export function setup() {
  $("review-language").addEventListener("change", () => { languageChosen = true; });
  $("review-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const repo = $("review-repo").value.trim();
    perform("/api/reviews/enable", { repo, every: Number($("review-every").value), reviewer: $("review-agent").value,
      language: $("review-language").value }, (result) => {
      $("review-repo").value = "";
      languageChosen = false;
      selected = result.repo;
      runs = null;
      notify(result.changed ? t("PR reviews enabled for {0}. The first check runs once the hub reloads its rules.", result.repo)
        : t("{0} is already being watched. Its settings stay the same.", result.repo));
    });
  });
}
