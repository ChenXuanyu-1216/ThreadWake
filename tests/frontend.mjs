// Frontend helpers under Node, with a tiny fake DOM: dates, paths, schedules, inline Markdown, the decision
// component, and every module's named imports. Run by tests/test_frontend.py. Prints "frontend ok: N checks".
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

process.env.TZ = "UTC";
const JS = resolve(dirname(fileURLToPath(import.meta.url)), "../threadwake/web/static/js");

// ---------- A fake DOM: just what dom.js, markdown.js and decision.js use ----------
class Node {
  remove() { this.parentNode?.childNodes.splice(this.parentNode.childNodes.indexOf(this), 1); this.parentNode = null; }
  replaceWith(...items) {
    const parent = this.parentNode;
    const at = parent.childNodes.indexOf(this);
    this.remove();
    parent.insert(at, items);
  }
}
class Text extends Node {
  constructor(data) { super(); this.data = String(data); this.parentNode = null; }
  get textContent() { return this.data; }
}
class Element extends Node {
  constructor(tag) {
    super();
    this.tagName = tag.toUpperCase();
    this.childNodes = [];
    this.attributes = new Map();
    this.dataset = {};
    this.listeners = {};
    this.className = "";
    this.parentNode = null;
  }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  insert(at, items) {
    const nodes = items.flatMap((item) => item instanceof Fragment ? item.childNodes.splice(0) : [item instanceof Node ? item : new Text(item)]);
    for (const node of nodes) { if (node.parentNode) node.remove(); node.parentNode = this; }
    this.childNodes.splice(at, 0, ...nodes);
  }
  append(...items) { this.insert(this.childNodes.length, items); }
  replaceChildren(...items) { for (const node of this.childNodes.splice(0)) node.parentNode = null; this.append(...items); }
  get textContent() { return this.childNodes.map((node) => node.textContent).join(""); }
  set textContent(value) { this.replaceChildren(String(value)); }
  get children() { return this.childNodes.filter((node) => node instanceof Element); }
  querySelectorAll(tag) {
    const found = [];
    const walk = (node) => { for (const child of node.children) { if (child.tagName === tag.toUpperCase()) found.push(child); walk(child); } };
    walk(this);
    return found;
  }
  querySelector(tag) { return this.querySelectorAll(tag)[0] || null; }
}
class Fragment extends Element { constructor() { super("#fragment"); } }

globalThis.Node = Node;
globalThis.document = {
  documentElement: { lang: "en" },
  createElement: (tag) => new Element(tag),
  createDocumentFragment: () => new Fragment(),
  querySelector: (selector) => (selector.includes("threadwake-token") ? { content: "test-token" } : null),
  getElementById: () => null,
};

/** Markup for assertions: tags, href and class, text escaped as a browser would. */
function html(node) {
  if (node instanceof Text) return node.data.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const inner = node.childNodes.map(html).join("");
  if (node instanceof Fragment) return inner;
  const tag = node.tagName.toLowerCase();
  const href = node.getAttribute("href");
  return `<${tag}${href ? ` href="${href}"` : ""}${node.className ? ` class="${node.className}"` : ""}>${inner}</${tag}>`;
}

let checks = 0;
const check = (name, fn) => {
  try { fn(); checks++; } catch (error) { error.message = `${name}: ${error.message}`; throw error; }
};

const dom = await import(pathToFileURL(join(JS, "dom.js")));
const { inline, markdown } = await import(pathToFileURL(join(JS, "markdown.js")));
const { decision } = await import(pathToFileURL(join(JS, "decision.js")));
const minutes = (n) => new Date(Date.now() + n * 60000).toISOString();

// ---------- Dates ----------
check("SQLite timestamps are UTC", () => {
  assert.equal(dom.parseTime("2026-12-18 08:00:00").toISOString(), "2026-12-18T08:00:00.000Z");
  assert.equal(dom.parseTime("not a date"), null);
});
check("relative dates are English, whatever the browser's language", () => {
  assert.equal(dom.ago(minutes(-5)), "5 minutes ago");
  assert.equal(dom.ago(minutes(5)), "in 5 minutes");
  assert.equal(dom.ago(minutes(-60 * 24)), "yesterday");
});
check("dates older than five weeks show the date", () => {
  assert.match(dom.ago("2026-01-01T09:30:00Z"), /^Jan 1, 2026, 9:30\sAM$/);
});

// ---------- When a schedule runs next ----------
check("a future run says when", () => {
  const parts = dom.due(minutes(10));
  assert.equal(parts[0], "Next ");
  assert.equal(parts[1].textContent, "in 10 minutes");
});
check("an overdue run says Due now, never Next ... ago", () => {
  const node = dom.due(minutes(-10));
  assert.equal(node.textContent, "Due now");
  assert.match(node.getAttribute("title"), /\d{4}/);
  assert.equal(dom.due(minutes(-10), "Next check ", "Check due now").textContent, "Check due now");
});

// ---------- Paths ----------
check("short paths stay whole", () => {
  assert.equal(dom.shortPath("D:\\code\\billing-service"), "D:\\code\\billing-service");
  assert.equal(dom.shortPath(undefined), "");
});
check("long paths keep their last folders", () => {
  const short = dom.shortPath("C:\\Users\\someone\\Documents\\projects\\clients\\acme\\billing-service", 30);
  assert.equal(short, "…\\clients\\acme\\billing-service");
  assert.ok(short.length <= 30);
  assert.equal(dom.shortPath("/home/me/very/long/path/to/some/project-folder", 30), "…/path/to/some/project-folder");
});

// ---------- Inline Markdown: text stays text ----------
check("HTML in agent text is text, not markup", () => {
  const node = inline("<img src=x onerror=alert(1)> use `x.py` and *care*");
  assert.equal(html(node), '<span class="inline-md">&lt;img src=x onerror=alert(1)&gt; use <code>x.py</code> and <em>care</em></span>');
});
check("safe links are links; other protocols are not", () => {
  assert.equal(inline("[docs](https://example.com/a)").querySelectorAll("a")[0].getAttribute("href"), "https://example.com/a");
  assert.equal(inline("[click](javascript:alert(1))").querySelectorAll("a").length, 0);
});
check("links can be turned into text for button labels", () => {
  const node = inline("see [docs](https://example.com) or https://example.org", { links: false });
  assert.equal(node.querySelectorAll("a").length, 0);
  assert.equal(node.textContent, "see docs or https://example.org");
});
check("block Markdown escapes HTML too", () => {
  assert.doesNotMatch(html(markdown("# Title\n\n<script>alert(1)</script>")), /<script>/);
});

// ---------- The decision component ----------
const card = { id: 7, kind: "ask", title: "Rename `guide.md`?", text: "Linked from **14** pages.",
               options: ["a.md", "[b.md](https://example.com)"], recommend: 1, state: "open" };
check("an open decision marks the recommended option", () => {
  const buttons = decision(card).querySelectorAll("button");
  assert.deepEqual(buttons.map((b) => b.className), ["small", "primary small"]);
  assert.equal(buttons[1].textContent, "b.mdRecommended");
  assert.equal(buttons[1].querySelectorAll("a").length, 0, "no link inside a button");
});
check("a decision renders its title and explanation as Markdown", () => {
  const node = decision(card, "Docs session");
  assert.equal(node.querySelector("h3").querySelector("code").textContent, "guide.md");
  assert.equal(node.querySelector("strong").textContent, "14");
  assert.equal(node.querySelector("p").textContent, "Docs session");
});
check("a closed decision shows the choice and no buttons", () => {
  const node = decision({ ...card, state: "closed", choice: 0, result: "Renamed." });
  assert.equal(node.querySelectorAll("button").length, 0);
  assert.match(node.textContent, /You chose a\.md/);
  assert.match(node.className, /is-closed/);
});
check("a notice card offers Mark handled", () => {
  const buttons = decision({ id: 8, kind: "fyi", title: "Done", state: "open" }).querySelectorAll("button");
  assert.deepEqual(buttons.map((b) => b.textContent), ["Mark handled"]);
});

const { agentOf, agentReady, app, hubSchedules } = await import(pathToFileURL(join(JS, "state.js")));
check("the hub's schedules leave out rules without a next run and Threadwake's own scheduler", () => {
  assert.deepEqual(hubSchedules(), [], "a stopped hub has no lines");
  app.model.hub = { online: true, lines: [
    { id: "workspace-scheduler", next: "2026-12-21T12:00:00Z" }, { id: "on-event" }, { id: "nightly", next: "2026-12-22T02:00:00Z" }] };
  assert.deepEqual(hubSchedules().map((line) => line.id), ["nightly"]);
  app.model.hub = { online: false };
});

check("who reviewed comes from the hub's list of agents", () => {
  app.model.hub = { online: true, agents: [{ id: "threadwake-pr-1", use: "codex" }, { id: "threadwake-pr-1-claude", use: "claude" },
    { id: "poller", use: "command" }] };
  assert.deepEqual(["threadwake-pr-1", "threadwake-pr-1-claude", "poller", "gone", undefined].map(agentOf),
    ["codex", "claude", undefined, undefined, undefined]);
  app.model.hub = { online: false };
  assert.equal(agentOf("threadwake-pr-1"), undefined);
});
check("Claude Code is offered only when it is ready", () => {
  for (const state of ["checking", "missing", "signed_out", "unavailable", "ready"]) {
    app.model.agents = { claude: { state, message: "" } };
    assert.equal(agentReady("claude"), state === "ready", state);
    assert.equal(agentReady("codex"), true);
  }
  app.model.agents = {};
});

const { resolveLanguage, t } = await import(pathToFileURL(join(JS, "language.js")));
check("system language and explicit overrides", () => {
  assert.equal(resolveLanguage("system", "zh-Hans-CN"), "zh-CN");
  assert.equal(resolveLanguage("system", "fr-FR"), "en");
  assert.equal(resolveLanguage("en", "zh-CN"), "en");
  assert.equal(resolveLanguage("zh-CN", "en-US"), "zh-CN");
});
check("changing language updates dates and labels but preserves agent words", () => {
  document.documentElement.lang = "zh-CN";
  assert.equal(dom.due(minutes(-1)).textContent, "现在到期");
  assert.match(dom.ago(minutes(5)), /分钟/);
  assert.equal(t("Run {0}", 17), "运行 17");
  const node = decision({ ...card, title: "Tasks", options: ["Cancel", "Send"] });
  assert.equal(node.querySelector("h3").textContent, "Tasks");
  assert.equal(node.querySelectorAll("button")[1].textContent, "Send推荐");
  document.documentElement.lang = "en";
  assert.equal(t("Run {0}", 17), "Run 17");
});

// ---------- Every module's named imports exist ----------
// A missing export only fails when the browser links the module, which node --check does not catch.
const modules = [...readdirSync(JS).map((f) => join(JS, f)), ...readdirSync(join(JS, "pages")).map((f) => join(JS, "pages", f))]
  .filter((file) => file.endsWith(".js"));
for (const file of modules) {
  const source = readFileSync(file, "utf8");
  for (const [, names, from] of source.matchAll(/^import \{([^}]+)\} from "([^"]+)";/gm)) {
    const target = resolve(dirname(file), from);
    const exported = await import(pathToFileURL(target));
    for (const name of names.split(",").map((part) => part.trim()).filter(Boolean)) {
      check(`${relative(JS, file)} imports ${name} from ${from}`, () => assert.ok(name in exported, `${from} has no export ${name}`));
    }
  }
}

console.log(`frontend ok: ${checks} checks`);
