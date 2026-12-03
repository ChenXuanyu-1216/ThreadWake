"use strict";

const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="threadwake-token"]').content;
let model = { projects: [], sessions: [], hub: {} };
let projectId = localStorage.getItem("tw-project");
let sessionId = localStorage.getItem("tw-session");
let detail = null;
let busy = false;
let refreshing = false;
let detailSignature = "";
let closed = false;
const drafts = new Map();
let page = "sessions";
let githubAccount = {status: "loading", repositories: []};
let githubLoading = false;

async function api(path, data) {
  const response = await fetch(path, {
    method: data === undefined ? "GET" : "POST",
    headers: { "X-Threadwake-Token": token, ...(data === undefined ? {} : {"Content-Type": "application/json"}) },
    ...(data === undefined ? {} : {body: JSON.stringify(data)}),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed");
  return result;
}

function element(tag, value, cls) {
  const node = document.createElement(tag);
  if (value !== null && value !== undefined) node.textContent = value;
  if (cls) node.className = cls;
  return node;
}

function button(label, callback, cls) {
  const node = element("button", label, cls);
  node.type = "button";
  node.addEventListener("click", callback);
  return node;
}

function message(text) {
  $("notice").hidden = !text;
  $("notice").textContent = text || "";
}

function project() { return model.projects.find(item => item.id === projectId); }
function session() { return model.sessions.find(item => item.id === sessionId && item.project === projectId); }

function keepSelection() {
  if (!project()) projectId = model.projects[0]?.id || null;
  if (!session()) sessionId = model.sessions.find(item => item.project === projectId)?.id || null;
  if (projectId) localStorage.setItem("tw-project", projectId);
  if (sessionId) localStorage.setItem("tw-session", sessionId);
}

function selectProject(id) {
  showPage("sessions");
  projectId = id;
  sessionId = null;
  detail = null;
  detailSignature = "";
  keepSelection();
  $("prompt").value = drafts.get(sessionId) || "";
  renderNav();
  renderConversation();
  refresh();
}

function selectSession(id) {
  showPage("sessions");
  sessionId = id;
  detail = null;
  detailSignature = "";
  keepSelection();
  $("prompt").value = drafts.get(sessionId) || "";
  renderNav();
  renderConversation();
  refresh();
}

function navItem(title, subtitle, active, action) {
  const b = button("", action, "nav-item" + (active ? " selected" : ""));
  b.append(element("strong", title), element("small", subtitle));
  return b;
}

function renderNav() {
  $("projects").replaceChildren();
  for (const item of model.projects) {
    $("projects").append(navItem(item.name, item.github_repo || item.path, item.id === projectId, () => selectProject(item.id)));
  }
  $("sessions").replaceChildren();
  for (const item of model.sessions.filter(row => row.project === projectId)) {
    $("sessions").append(navItem(item.title, item.mode === "edit" ? "Workspace edits" : "Read & analyze",
      item.id === sessionId, () => selectSession(item.id)));
  }
  $("project-label").textContent = (page === "sessions" && project()?.name.toUpperCase()) || "WORKSPACE";
  $("project-path").textContent = page === "sessions" ? project()?.path || "" : "";
  $("session-title").textContent = page === "tasks" ? "Tasks" : page === "github" ? "GitHub" : session()?.title || "Start working";
  $("access-label").textContent = session()?.mode === "edit" ? "Workspace edits" : session() ? "Read-only" : "Local agent";
  controls();
}

function controls() {
  $("new-session").disabled = busy || !projectId;
  $("add-project").disabled = busy;
  $("send").disabled = busy || !sessionId || !model.hub.online || !$("prompt").value.trim();
  $("prompt").disabled = !sessionId;
  $("start").disabled = busy || model.hub.online;
  $("start").textContent = model.hub.online ? "Running" : "Start hub";
  $("schedule-task").disabled = busy || !model.hub.online;
  $("task-count").textContent = (model.schedules || []).filter(task => task.state === "active").length || "";
  $("composer-hint").textContent = !sessionId ? "Choose a workspace and start a session."
    : !model.hub.online ? "Start the hub to send messages."
    : busy ? "Sending…" : "Codex runs in the background.";
}

function showPage(next) {
  page = next;
  $("conversation").hidden = page !== "sessions";
  $("composer").hidden = page !== "sessions";
  $("task-page").hidden = page !== "tasks";
  $("github-page").hidden = page !== "github";
  for (const name of ["sessions", "tasks", "github"]) $("nav-" + name).classList.toggle("active", page === name);
  renderNav();
  if (page === "tasks") renderTasks();
  if (page === "github") {
    renderGithub();
    refreshGithub();
  }
}

function taskButton(label, id, action, native = false) {
  const node = button(label, () => perform(native ? "/api/automations/action" : "/api/schedules/action", {id, action}));
  node.disabled = busy || (native || action === "run") && !model.hub.online;
  return node;
}

function renderTasks() {
  const list = $("task-list");
  list.replaceChildren();
  if (!model.schedules?.length) list.append(element("p", "No tasks scheduled. Add your first task and choose when Codex should run it.", "muted"));
  const repeats = {0: "Once", 15: "Every 15 minutes", 30: "Every 30 minutes", 60: "Every hour", 1440: "Every 24 hours", 10080: "Every 7 days"};
  for (const task of model.schedules || []) {
    const node = element("article", null, "task-card");
    const name = model.projects.find(p => p.id === task.project)?.name || "Project";
    const status = {finished: "Dispatched", failed: "Scheduled delivery failed"}[task.state] || task.state;
    node.append(element("h3", task.title), element("p", name + " · " + repeats[task.interval_minutes] + " · " + status));
    if (task.state === "active" || task.state === "paused") node.append(element("p", "Next: " + new Date(task.next_at).toLocaleString()));
    node.append(element("p", task.prompt));
    const actions = element("div", null, "task-actions");
    actions.append(button("Open session", () => { projectId = task.project; selectSession(task.session); }),
      taskButton("Run now", task.id, "run"));
    if (task.state === "active" || task.state === "paused") {
      actions.append(taskButton(task.state === "paused" ? "Resume" : "Pause", task.id, task.state === "paused" ? "resume" : "pause"),
        taskButton("Cancel schedule", task.id, "cancel"));
    }
    node.append(actions);
    list.append(node);
  }
  const legacy = $("native-task-list");
  legacy.replaceChildren();
  const lines = (model.hub.lines || []).filter(line => line.next && line.id !== "workspace-scheduler");
  if (!lines.length) legacy.append(element("p", model.hub.online ? "No other scheduled rules." : "Start the hub to see existing automations.", "muted"));
  for (const line of lines) {
    const node = element("article", null, "task-card");
    node.append(element("h3", line.name || line.id),
      element("p", line.paused ? "Paused" : "Next: " + new Date(line.next).toLocaleString()));
    const actions = element("div", null, "task-actions");
    actions.append(taskButton("Run now", line.id, "run", true),
      taskButton(line.paused ? "Resume" : "Pause", line.id, line.paused ? "resume" : "pause", true));
    node.append(actions);
    for (const run of (model.hub.runs || []).filter(run => run.rule === line.id).slice(0, 3)) {
      node.append(element("p", "Run " + run.id + " · " + run.state + " · " + (run.summary || run.error || "")));
    }
    legacy.append(node);
  }
}

function renderGithub() {
  const connected = githubAccount.status === "connected";
  const connection = $("github-connection");
  connection.replaceChildren();
  connection.append(element("strong", connected ? `${githubAccount.name} · @${githubAccount.login}` : "GitHub account"));
  const status = {
    loading: "Checking local GitHub authentication…",
    install: "Install the official GitHub CLI once to connect your account.",
    connect: "Sign in with GitHub CLI to retrieve your repositories.",
    connected: "Authenticated with GitHub.",
    connecting: "Complete sign-in in the browser or the GitHub CLI window, then click Refresh."
  }[githubAccount.status] || "GitHub connection unavailable.";
  connection.append(element("p", githubAccount.error || status));
  if (!connected && githubAccount.status !== "loading") {
    connection.append(button(githubAccount.status === "install" ? "Install GitHub CLI" : "Connect GitHub", async () => {
      try {
        const result = await api("/api/github/connect", {});
        githubAccount = {...githubAccount, status: result.status};
        renderGithub();
      } catch (error) { message(error.message); }
    }, "primary"));
  }
  const list = $("repo-list");
  list.replaceChildren();
  for (const repo of githubAccount.repositories || []) {
    const node = element("article", null, "repo-card");
    node.append(element("h3", repo.name), element("p", (repo.private ? "Private" : "Public") + (repo.archived ? " · Archived" : "") + (repo.description ? " · " + repo.description : "")));
    const current = model.projects.find(p => p.github_repo?.toLowerCase() === repo.full_name.toLowerCase());
    const actions = element("div", null, "task-actions");
    actions.append(button(current ? "Open project" : "Link local folder", () => {
      if (!current) {
        openProjectDialog(repo);
        return;
      }
      perform("/api/projects", {path: current.path, name: current.name}, project => {
        if (project.github_repo?.toLowerCase() === repo.full_name.toLowerCase()) {
          selectProject(project.id);
        } else {
          message("The saved checkout's origin changed. Choose a matching local folder.");
          openProjectDialog(repo);
        }
      });
    }));
    const link = element("a", "View on GitHub");
    link.href = "https://github.com/" + repo.full_name.split("/").map(encodeURIComponent).join("/");
    link.target = "_blank"; link.rel = "noopener noreferrer";
    actions.append(link); node.append(actions); list.append(node);
  }
}

async function refreshGithub() {
  if (githubLoading || closed) return;
  githubLoading = true;
  try { githubAccount = await api("/api/github"); }
  catch (error) { githubAccount = {status: "connect", repositories: [], error: error.message}; }
  finally { githubLoading = false; renderGithub(); }
}

function textBlock(parent, author, state, content, cls) {
  const article = element("article", null, "message " + cls);
  article.append(element("div", author + (state ? " · " + state : ""), "message-head"));
  article.append(element("div", content, "message-content"));
  parent.append(article);
  return article;
}

function openProjectDialog(repo) {
  $("folder").value = "";
  $("project-name").value = repo?.name || "";
  $("expected-repo").value = repo?.full_name || "";
  $("project-dialog").showModal();
}

function renderConversation() {
  const area = $("conversation");
  const atEnd = area.scrollHeight - area.scrollTop - area.clientHeight < 90;
  const scroll = area.scrollTop;
  area.replaceChildren();
  if (!sessionId || !detail || detail.session.id !== sessionId ||
      (!detail.messages.length && !detail.runs.length)) {
    const empty = element("div", null, "empty");
    empty.append(element("h2", sessionId ? "What are we working on?" : projectId ? "Start a new session" : "Your work, connected."));
    empty.append(element("p", sessionId
      ? "Send Codex a question or a task. Your conversation, execution results and decisions will appear here."
      : projectId ? "Open a read-only or editing session in this workspace."
      : "Add a local project folder to manage its Codex sessions and background tasks."));
    if (!sessionId) empty.append(button(projectId ? "New session" : "Add workspace",
      () => projectId ? $("session-dialog").showModal() : openProjectDialog(), "primary"));
    area.append(empty);
    return;
  }
  const timeline = [
    ...detail.messages.map(row => ({kind: "user", stamp: row.created, row})),
    ...detail.runs.map(row => ({kind: "run", stamp: row.created_at, row})),
    ...detail.cards.filter(row => row.state !== "open").map(row => ({kind: "decision", stamp: row.created_at, row})),
  ].sort((a,b) => (a.stamp || "").localeCompare(b.stamp || ""));
  for (const item of timeline) {
    const row = item.row;
    if (item.kind === "user") {
      const card = textBlock(area, "You", row.state === "sent" ? "" : row.state, row.prompt, "user");
      if (row.state !== "sent") {
        if (row.error) card.append(element("p", row.error, "muted"));
        if (row.state === "failed" && !row.event) card.append(button("Retry message", () => send(row.prompt, row.id), "retry"));
      }
    } else if (item.kind === "run") {
      const content = row.answer || row.summary || row.error || (row.state === "claimed" ? "Working…" : "Waiting for a worker.");
      textBlock(area, "Codex · Run " + row.id, row.state, content, "run");
    } else {
      const chosen = row.choice !== null && row.choice !== undefined ? row.options[row.choice] : "";
      textBlock(area, "Decision", row.state, row.title + (chosen ? "\n" + chosen : "") + (row.result ? "\n" + row.result : ""), "run");
    }
  }
  area.scrollTop = atEnd ? area.scrollHeight : scroll;
}

function renderActivity() {
  const hub = model.hub;
  $("hub-dot").classList.toggle("online", !!hub.online);
  $("hub-status").textContent = hub.online ? "Hub online" : "Hub offline";
  $("running").textContent = (hub.runs || []).filter(row => row.rule !== "workspace-scheduler" && ["claimed","queued"].includes(row.state)).length;
  $("waiting").textContent = (hub.cards || []).length;
  const decisions = $("decision-list");
  decisions.replaceChildren();
  if (!hub.cards?.length) decisions.append(element("p", "No decisions waiting.", "muted"));
  for (const card of hub.cards || []) {
    const node = element("div", null, "card");
    node.append(element("strong", card.title), element("p", card.text));
    for (const [index, option] of (card.options || []).entries()) {
      node.append(button(option, () => perform("/api/answer", {card: card.id, choice: card.kind === "ask" ? index : null})));
    }
    decisions.append(node);
  }
  const runs = $("runs");
  const opened = new Set(Array.from(runs.querySelectorAll("details[open]"), node => node.dataset.id));
  runs.replaceChildren();
  if (!detail?.runs.length) runs.append(element("p", "Session runs appear here.", "muted"));
  for (const row of [...(detail?.runs || [])].reverse()) {
    const node = element("details");
    node.dataset.id = row.id;
    if (opened.has(String(row.id))) node.open = true;
    node.append(element("summary", "Run " + row.id + " · " + row.state));
    node.append(element("p", row.summary || row.error || row.created_at, "muted"));
    for (const command of row.commands || []) {
      node.append(element("pre", [command.command || "Command", "Exit " + (command.exit_code ?? "unknown")].join("\n")));
    }
    if (row.state === "claimed" || row.state === "queued") {
      node.append(button("Stop run", () => perform("/api/stop", {run: row.id})));
    }
    runs.append(node);
  }
  const workflows = $("automations");
  workflows.replaceChildren();
  const lines = (hub.lines || []).filter(row => row.id !== "workspace-scheduler" && (row.next || row.id.startsWith("github-")));
  if (!lines.length) workflows.append(element("p", "No scheduled automations.", "muted"));
  for (const line of lines) {
    const node = element("div", null, "card");
    node.append(element("strong", line.name || line.id));
    node.append(element("p", line.paused ? "Paused" : line.next ? "Next " + new Date(line.next).toLocaleString() : "Event-driven"));
    workflows.append(node);
  }
  controls();
}

async function refresh() {
  if (refreshing || closed) return;
  refreshing = true;
  try {
    model = await api("/api/overview");
    keepSelection();
    renderNav();
    const id = sessionId;
    const next = id ? await api("/api/session?id=" + encodeURIComponent(id)) : null;
    if (id === sessionId) {
      detail = next;
      const signature = JSON.stringify(next);
      if (signature !== detailSignature) {
        detailSignature = signature;
        renderConversation();
      }
    }
    renderActivity();
    if (page === "tasks") renderTasks();
    if (page === "github") renderGithub();
  } catch (error) {
    message(error.message);
  } finally { refreshing = false; }
}

async function perform(path, data, beforeRefresh) {
  if (busy) return;
  busy = true;
  controls();
  message("");
  try {
    const result = await api(path, data);
    if (beforeRefresh) beforeRefresh(result);
    return result;
  } catch (error) {
    message(error.message);
  } finally {
    busy = false;
    controls();
    await refresh();
  }
}

async function send(prompt, id) {
  const target = sessionId;
  if (!target) return;
  await perform("/api/messages", {session: target, id: id || crypto.randomUUID().replaceAll("-", ""), prompt},
    () => {
      if (drafts.get(target)?.trim() === prompt.trim()) drafts.delete(target);
      if (sessionId === target && $("prompt").value.trim() === prompt.trim()) $("prompt").value = "";
    });
}

$("prompt").addEventListener("input", () => { if (sessionId) drafts.set(sessionId, $("prompt").value); controls(); });
$("prompt").addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && !$("send").disabled) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
});
$("composer").addEventListener("submit", event => {
  event.preventDefault();
  if (!$("send").disabled) send($("prompt").value.trim());
});
$("add-project").addEventListener("click", () => openProjectDialog());
$("new-session").addEventListener("click", () => $("session-dialog").showModal());
document.querySelectorAll("[data-close]").forEach(node => node.addEventListener("click", () => $(node.dataset.close).close()));
$("project-form").addEventListener("submit", event => {
  event.preventDefault();
  const data = {path: $("folder").value, name: $("project-name").value, github_repo: $("expected-repo").value || null};
  $("project-dialog").close();
  perform("/api/projects", data, result => {
    projectId = result.id;
    sessionId = null;
    $("prompt").value = "";
    $("folder").value = "";
    $("project-name").value = "";
    $("expected-repo").value = "";
    showPage("sessions");
  });
});
$("session-form").addEventListener("submit", event => {
  event.preventDefault();
  const mode = new FormData(event.target).get("mode");
  $("session-dialog").close();
  perform("/api/sessions", {project: projectId, mode}, result => { sessionId = result.id; $("prompt").value = ""; });
});
$("start").addEventListener("click", () => perform("/api/start", {}));
$("nav-sessions").addEventListener("click", () => showPage("sessions"));
$("nav-tasks").addEventListener("click", () => showPage("tasks"));
$("nav-github").addEventListener("click", () => showPage("github"));
$("refresh-github").addEventListener("click", refreshGithub);
$("schedule-task").addEventListener("click", () => {
  if (!model.projects.length) { openProjectDialog(); return; }
  $("task-project").replaceChildren();
  for (const item of model.projects) {
    const option = element("option", item.name); option.value = item.id; $("task-project").append(option);
  }
  if (projectId) $("task-project").value = projectId;
  const start = new Date(Date.now() + 5 * 60 * 1000);
  start.setMinutes(start.getMinutes() - start.getTimezoneOffset());
  $("task-start").value = start.toISOString().slice(0, 16);
  $("schedule-dialog").showModal();
});
$("schedule-form").addEventListener("submit", event => {
  event.preventDefault();
  const data = {project: $("task-project").value, title: $("task-title").value,
    prompt: $("task-prompt").value, start: new Date($("task-start").value).toISOString(),
    interval: Number($("task-repeat").value), mode: $("task-mode").value};
  $("schedule-dialog").close();
  perform("/api/schedules", data, () => { $("task-title").value = ""; $("task-prompt").value = ""; });
});
$("refresh").addEventListener("click", refresh);
$("close").addEventListener("click", async () => {
  if (busy) return;
  try {
    await api("/api/shutdown", {});
    closed = true;
    document.body.replaceChildren(element("div", "Workspace closed. Your hub can continue background tasks.", "empty"));
  } catch (error) { message(error.message); }
});

renderNav();
renderConversation();
refresh();
setInterval(refresh, 3500);
