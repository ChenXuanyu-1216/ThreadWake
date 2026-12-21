// DOM helpers. Every piece of stored or remote text goes through textContent, never innerHTML.
"use strict";

import { t } from "./language.js";

export const $ = (id) => document.getElementById(id);

export function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  append(node, children);
  return node;
}

function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
}

export function button(label, onclick, attrs = {}) {
  return h("button", { type: "button", onclick, ...attrs }, label);
}

export function clear(node, ...children) {
  node.replaceChildren();
  append(node, children);
  return node;
}

export function empty(title, text, action) {
  return h("div", { class: "empty" }, h("h3", {}, title), text ? h("p", {}, text) : null, action || null);
}

// SQLite CURRENT_TIMESTAMP values are UTC without a zone marker.
export function parseTime(value) {
  if (!value) return null;
  const text = /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(value) ? value.replace(" ", "T") + "Z" : value;
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

// Dates follow the page's language, not the browser's: an English page says "5 minutes ago" everywhere.
const formats = new Map();
function dates() {
  const lang = document.documentElement.lang;
  if (!formats.has(lang)) formats.set(lang, {
    relative: new Intl.RelativeTimeFormat(lang, { numeric: "auto" }),
    absolute: new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" }),
  });
  return formats.get(lang);
}

export function ago(value) {
  const date = parseTime(value);
  if (!date) return "";
  const seconds = Math.round((date.getTime() - Date.now()) / 1000);
  const steps = [[60, "second"], [3600, "minute"], [86400, "hour"], [604800, "day"], [3024000, "week"]];
  let unit = 1;
  for (const [limit, name] of steps) {
    if (Math.abs(seconds) < limit) return dates().relative.format(Math.round(seconds / unit), name);
    unit = limit;
  }
  return dates().absolute.format(date);
}

export function time(value, cls) {
  const date = parseTime(value);
  if (!date) return h("span", { class: cls }, value || "");
  return h("time", { datetime: date.toISOString(), title: dates().absolute.format(date), class: cls }, ago(value));
}

/**
 * When a schedule runs next: "Next in 5 minutes", or "Due now" once that moment has passed and the hub has not
 * run it yet (it runs at its next tick, or when the hub starts again), never "Next 5 minutes ago".
 */
export function due(value, prefix = t("Next "), overdue = t("Due now")) {
  const date = parseTime(value);
  if (date && date.getTime() <= Date.now()) return h("span", { title: dates().absolute.format(date) }, overdue);
  return [prefix, time(value)];
}

/** A long path shortened from the left, so the folder names that tell projects apart stay visible. */
export function shortPath(path, max = 36) {
  if (!path || path.length <= max) return path || "";
  const sep = path.includes("\\") ? "\\" : "/";
  const parts = path.split(sep);
  let tail = parts.pop();
  while (parts.length && tail.length + parts[parts.length - 1].length + 1 <= max - 2) tail = parts.pop() + sep + tail;
  return "…" + sep + tail;
}

export function stateBadge(state) {
  const labels = { claimed: "running", queued: "queued", done: "done", failed: "failed", open: "waiting",
                   completed: "completed", running: "running", unknown: "unknown", cancelled: "stopped" };
  return h("span", { class: `badge badge-${state || "unknown"}` }, t(labels[state] || state || "unknown"));
}

export function safeGithubUrl(raw) {
  try {
    const url = new URL(raw);
    return url.protocol === "https:" && url.hostname === "github.com" ? url.href : null;
  } catch {
    return null;
  }
}

export function plural(count, word, many = word + "s") {
  if (document.documentElement.lang === "zh-CN") return t("{0} " + many, count);
  return `${count} ${count === 1 ? word : many}`;
}
