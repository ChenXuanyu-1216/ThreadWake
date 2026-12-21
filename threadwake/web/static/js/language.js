import { chinese } from "./zh-CN.js";

export function resolveLanguage(mode, preferred) {
  if (mode === "en" || mode === "zh-CN") return mode;
  return /^zh(?:-|$)/i.test(preferred) ? "zh-CN" : "en";
}

export function t(key, ...values) {
  const text = document.documentElement.lang === "zh-CN" && Object.hasOwn(chinese, key) ? chinese[key] : key;
  return values.length ? text.replace(/\{(\d+)\}/g, (_, index) => values[index]) : text;
}

// Only app-generated diagnostics have templates. Preserve paths and external error details.
export function diagnostic(message) {
  if (!message || document.documentElement.lang !== "zh-CN") return message;
  const missing = /^No Threadwake database exists at (.+)\.$/.exec(message);
  if (missing) return t("No Threadwake database exists at {0}.", missing[1]);
  const table = /^(.+) exists but has no Threadwake runs table yet\.$/.exec(message);
  if (table) return t("{0} exists but has no Threadwake runs table yet.", table[1]);
  const run = /^Run (\d+) does not exist in this database\.$/.exec(message);
  if (run) return t("Run {0} does not exist in this database.", run[1]);
  const log = /^No local worker output for loop run (\d+)\./.exec(message);
  if (log) return t("No local worker output for loop run {0}. Use loop why {0} for its timeline.", log[1]);
  const db = /^Database error: (.+)$/.exec(message);
  if (db) return t("Database error: {0}", db[1]);
  const hub = /^Hub returned HTTP (\d+)\.$/.exec(message);
  if (hub) return t("Hub returned HTTP {0}.", hub[1]);
  const access = /^The workspace's (.+) access configuration has changed\.$/.exec(message);
  if (access) return t("The workspace's {0} access configuration has changed.", access[1]);
  const file = /^Cannot (open|read) (.+)$/.exec(message);
  if (file) return t("Cannot " + file[1] + " {0}", file[2]);
  return t(message);
}

export function pollSummary(message) {
  const count = /^GitHub poll: (\d+) observations offered to the hub\.$/.exec(message);
  if (count) return t("GitHub poll: {0} observations offered to the hub.", count[1]);
  const error = /^GitHub poll incomplete: (.+)$/.exec(message);
  if (error) return t("GitHub poll incomplete: {0}", error[1]);
  return t(message);
}

// Capture the original shell once, before any project data or Markdown enters the page.
export function setupLanguage(select, storage, redraw) {
  const labels = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const original = node.data;
    const key = original.trim();
    if (key && Object.hasOwn(chinese, key)) labels.push(() => { node.data = original.replace(key, () => t(key)); });
  }
  for (const attr of ["aria-label", "placeholder", "title"]) {
    for (const element of document.querySelectorAll("[" + attr + "]")) {
      const key = element.getAttribute(attr);
      labels.push(() => element.setAttribute(attr, t(key)));
    }
  }
  function apply() {
    document.documentElement.lang = resolveLanguage(select.value, navigator.language);
    for (const update of labels) update();
  }
  select.value = storage("tw-language") || "system";
  apply();
  select.addEventListener("change", () => {
    storage("tw-language", select.value);
    apply();
    redraw();
  });
  window.addEventListener("languagechange", () => {
    if (select.value === "system") {
      apply();
      redraw();
    }
  });
}
