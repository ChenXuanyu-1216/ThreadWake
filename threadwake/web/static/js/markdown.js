// A small, safe Markdown subset for Codex answers. Links allow only http, https and mailto.
"use strict";

import { t } from "./language.js";
import { h } from "./dom.js";

const LIST_RE = /^( *)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/;
const FENCE_RE = /^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)[^`]*$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;
const SAFE_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);

function indentOf(line) { return line.length - line.replace(/^ +/, "").length; }
function expandTabs(line) { return line.replace(/^\t+/, (t) => "    ".repeat(t.length)); }

function isBlockStart(line, next) {
  return FENCE_RE.test(line) || /^ {0,3}#{1,6}\s/.test(line) || /^ {0,3}>/.test(line) ||
    LIST_RE.test(line) || /^ {0,3}([-*_])( *\1){2,} *$/.test(line) ||
    (line.includes("|") && next !== undefined && TABLE_SEP_RE.test(next));
}

function safeUrl(raw) {
  try {
    const url = new URL(raw.trim());
    return SAFE_PROTOCOLS.has(url.protocol) ? url.href : null;
  } catch (err) {
    return null;
  }
}

function renderMarkdown(source) {
  const frag = document.createDocumentFragment();
  const lines = String(source).replace(/\r\n?/g, "\n").split("\n").map(expandTabs);
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }

    let m = FENCE_RE.exec(line);
    if (m) {
      const fence = m[1];
      const body = [];
      const indent = indentOf(line);
      i++;
      while (i < lines.length && !(lines[i].trim().startsWith(fence[0].repeat(fence.length)) && /^[`~]+\s*$/.test(lines[i].trim()))) {
        body.push(lines[i].slice(Math.min(indent, indentOf(lines[i]))));
        i++;
      }
      i++; // closing fence (or end of input)
      frag.append(codeBlock(body.join("\n"), m[2]));
      continue;
    }

    m = /^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/.exec(line);
    if (m) {
      // Page headings are h1/h2, so answer headings start at h3.
      frag.append(h(`h${Math.min(m[1].length + 2, 6)}`, {}, renderInline(m[2])));
      i++; continue;
    }

    if (/^ {0,3}([-*_])( *\1){2,} *$/.test(line)) { frag.append(h("hr")); i++; continue; }

    if (/^ {0,3}>/.test(line)) {
      const quoted = [];
      while (i < lines.length && /^ {0,3}>/.test(lines[i])) {
        quoted.push(lines[i].replace(/^ {0,3}> ?/, ""));
        i++;
      }
      frag.append(h("blockquote", {}, renderMarkdown(quoted.join("\n"))));
      continue;
    }

    if (LIST_RE.test(line)) {
      const [list, next] = parseList(lines, i);
      frag.append(list);
      i = next; continue;
    }

    if (line.includes("|") && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1])) {
      const [table, next] = parseTable(lines, i);
      frag.append(table);
      i = next; continue;
    }

    const para = [line.trim()];
    i++;
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i], lines[i + 1])) {
      para.push(lines[i].trim());
      i++;
    }
    const p = h("p");
    para.forEach((text, idx) => {
      if (idx) p.append(h("br"));
      p.append(renderInline(text));
    });
    frag.append(p);
  }
  return frag;
}

function parseList(lines, start) {
  const first = LIST_RE.exec(lines[start]);
  const base = first[1].length;
  const ordered = /\d/.test(first[2]);
  const list = h(ordered ? "ol" : "ul");
  if (ordered) {
    const n = parseInt(first[2], 10);
    if (n !== 1) list.setAttribute("start", String(n));
  }
  let i = start;
  while (i < lines.length) {
    const m = LIST_RE.exec(lines[i]);
    if (!m || m[1].length !== base || /\d/.test(m[2]) !== ordered) break;
    const contentIndent = base + m[2].length + 1;
    const body = [m[3]];
    i++;
    while (i < lines.length) {
      const l = lines[i];
      if (!l.trim()) {
        let j = i + 1;
        while (j < lines.length && !lines[j].trim()) j++;
        if (j < lines.length && indentOf(lines[j]) > base) { body.push(""); i++; continue; }
        break;
      }
      const ind = indentOf(l);
      if (ind > base) { body.push(l.slice(Math.min(ind, contentIndent))); i++; continue; }
      if (body[body.length - 1] !== "" && !isBlockStart(l, lines[i + 1])) { body.push(l.trim()); i++; continue; }
      break;
    }
    list.append(h("li", {}, renderMarkdown(body.join("\n"))));
  }
  return [list, i];
}

function splitRow(line) {
  let row = line.trim();
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|")) row = row.slice(0, -1);
  return row.split("|").map((cell) => cell.trim());
}

function parseTable(lines, start) {
  const header = splitRow(lines[start]);
  const aligns = splitRow(lines[start + 1]).map((c) =>
    c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : null);
  const thead = h("thead", {}, h("tr", {}, header.map((c, k) => h("th", { scope: "col", align: aligns[k] }, renderInline(c)))));
  const tbody = h("tbody");
  let i = start + 2;
  while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
    const cells = splitRow(lines[i]);
    tbody.append(h("tr", {}, header.map((_, k) => h("td", { align: aligns[k] }, renderInline(cells[k] || "")))));
    i++;
  }
  return [h("div", { class: "table-wrap" }, h("table", {}, thead, tbody)), i];
}

const INLINE_SOURCE = [
  "(`+)([^`]|[^`][\\s\\S]*?[^`])\\1(?!`)",                               // 1,2 code span
  "\\[([^\\]\\n]+)\\]\\((<[^>\\n]+>|[^\\s()]+(?:\\([^\\s()]*\\)[^\\s()]*)*)(?:\\s+\"[^\"\\n]*\")?\\)", // 3,4 link
  "<((?:https?|mailto):[^\\s<>]+)>",                                     // 5 autolink
  "\\b(https?:\\/\\/[^\\s<>\"'`]*[^\\s<>\"'`.,;:!?)\\]])",               // 6 bare URL
  "\\*\\*(?=\\S)([^*\\n]*?\\S)\\*\\*",                                    // 7 bold
  "(?<![\\w*])\\*(?=[^\\s*])([^*\\n]*?[^\\s*])\\*(?![\\w*])",            // 8 emphasis
].join("|");

function link(href, label) {
  return h("a", { href, target: "_blank", rel: "noopener noreferrer nofollow" }, label);
}

function renderInline(text) {
  const frag = document.createDocumentFragment();
  let last = 0;
  // A fresh regex per call: link labels and bold text recurse into renderInline,
  // and a shared global regex would have its lastIndex reset underneath us.
  const re = new RegExp(INLINE_SOURCE, "g");
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) frag.append(text.slice(last, m.index));
    if (m[1] !== undefined) {
      const code = m[2].length > 2 && m[2].startsWith(" ") && m[2].endsWith(" ") ? m[2].slice(1, -1) : m[2];
      frag.append(h("code", {}, code));
    } else if (m[3] !== undefined) {
      let target = m[4];
      if (target.startsWith("<") && target.endsWith(">")) target = target.slice(1, -1);
      const href = safeUrl(target);
      if (href) {
        frag.append(link(href, renderInline(m[3])));
      } else {
        // File references and disallowed protocols stay readable as text, never as links.
        const span = h("span", { class: "fileref", title: target }, renderInline(m[3]));
        if (target.trim() && target.trim() !== m[3].trim()) {
          span.append(" ", h("span", { class: "fileref-path" }, `(${target})`));
        }
        frag.append(span);
      }
    } else if (m[5] !== undefined || m[6] !== undefined) {
      const raw = m[5] || m[6];
      const href = safeUrl(raw);
      frag.append(href ? link(href, raw) : raw);
    } else if (m[7] !== undefined) {
      frag.append(h("strong", {}, renderInline(m[7])));
    } else if (m[8] !== undefined) {
      frag.append(h("em", {}, renderInline(m[8])));
    }
    last = re.lastIndex;
    if (m[0].length === 0) re.lastIndex++; // Defensive: never loop on an empty match.
  }
  if (last < text.length) frag.append(text.slice(last));
  return frag;
}


function codeBlock(code, lang) {
  const copy = h("button", { type: "button", class: "quiet small", onclick: async () => {
    try { await navigator.clipboard.writeText(code); copy.textContent = t("Copied"); }
    catch { copy.textContent = t("Copy failed"); }
    setTimeout(() => { copy.textContent = t("Copy"); }, 1500);
  } }, t("Copy"));
  return h("div", { class: "codeblock" },
    h("div", { class: "codeblock-bar" }, h("span", {}, lang || t("code")), copy),
    h("pre", { tabindex: "0", "aria-label": lang ? t("{0} block", lang) : t("Code block") }, h("code", {}, code)));
}

export function markdown(source) {
  return h("div", { class: "prose" }, renderMarkdown(source || ""));
}

/**
 * One line of Markdown (code, emphasis, links) for titles and short texts. Block syntax stays as text.
 * With links: false, links become their text: for button labels, where a link inside the button would be invalid.
 */
export function inline(source, { links = true } = {}) {
  const span = h("span", { class: "inline-md" }, renderInline(String(source || "")));
  if (!links) for (const anchor of span.querySelectorAll("a")) anchor.replaceWith(anchor.textContent);
  return span;
}
