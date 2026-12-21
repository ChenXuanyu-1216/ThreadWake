// GitHub: the signed-in GitHub CLI account and linking repositories to local checkouts.
"use strict";

import { t, diagnostic } from "../language.js";

import { $, button, clear, empty, h } from "../dom.js";
import { api, app, notify, perform } from "../state.js";
import { openProjectDialog, selectProject } from "./sessions.js";

let account = { status: "loading", repositories: [] };
let loading = false;

const STATUS = {
  loading: "Checking GitHub CLI sign-in.",
  install: "Install the official GitHub CLI once to connect your account.",
  connect: "Sign in with GitHub CLI to list your repositories.",
  connected: "Signed in with GitHub CLI.",
  connecting: "Finish signing in in your browser or the GitHub CLI window, then choose Refresh.",
};

export function render() {
  const connected = account.status === "connected";
  clear($("github-connection"),
    h("strong", {}, connected ? `${account.name} (@${account.login})` : t("GitHub account")),
    h("p", { class: "meta" }, diagnostic(account.error) || t(STATUS[account.status]) || t("GitHub is unavailable.")),
    !connected && account.status !== "loading" ? button(account.status === "install" ? t("Install GitHub CLI") : t("Connect GitHub"), async () => {
      try {
        const result = await api("/api/github/connect", {});
        account = { ...account, status: result.status };
        render();
      } catch (error) { notify(error.message, "error"); }
    }, { class: "primary" }) : null);
  const repos = account.repositories || [];
  clear($("repo-list"), repos.length ? repos.map((repo) => {
    const linked = app.model.projects.find((p) => p.github_repo?.toLowerCase() === repo.full_name.toLowerCase());
    const link = h("a", { href: "https://github.com/" + repo.full_name.split("/").map(encodeURIComponent).join("/"),
                          target: "_blank", rel: "noopener noreferrer" }, t("Open on GitHub"));
    return h("article", { class: "row" },
      h("div", { class: "row-main" },
        h("h3", {}, repo.full_name),
        h("p", { class: "meta" }, [repo.private ? t("Private") : t("Public"), repo.archived ? t("archived") : null].filter(Boolean).join(", ")),
        repo.description ? h("p", { class: "plain" }, repo.description) : null),
      h("div", { class: "row-side" }, h("div", { class: "actions" },
        button(linked ? t("Open project") : t("Link local folder"), () => {
          if (!linked) { openProjectDialog(repo); return; }
          perform("/api/projects", { path: linked.path, name: linked.name }, (result) => {
            if (result.github_repo?.toLowerCase() === repo.full_name.toLowerCase()) selectProject(result.id);
            else { notify(t("That folder's origin no longer matches. Choose a matching checkout."), "error"); openProjectDialog(repo); }
          });
        }, { class: "small" }), link)));
  }) : connected ? empty(t("No repositories"), t("This account has no repositories yet.")) : null);
}

export async function load() {
  if (loading || app.closed) return;
  loading = true;
  try { account = await api("/api/github"); }
  catch (error) { account = { status: "connect", repositories: [], error: error.message }; }
  finally { loading = false; render(); }
}

export function setup() {
  $("refresh-github").addEventListener("click", load);
}
