// One decision, drawn the same way in the thread, the activity column and PR reviews.
"use strict";

import { t } from "./language.js";

import { button, h } from "./dom.js";
import { inline, markdown } from "./markdown.js";
import { app, perform } from "./state.js";

/**
 * A card from the hub: its question, the agent's explanation, and the options with the recommended one marked.
 * `where` is an optional line naming the session or repository the decision belongs to.
 */
export function decision(card, where) {
  const ask = card.kind === "ask";
  const options = ask ? card.options || [] : [t("Mark handled")];
  const open = !card.state || card.state === "open";
  const chosen = ask && card.choice !== null && card.choice !== undefined ? options[card.choice] : null;
  return h("article", { class: "decision" + (open ? "" : " is-closed") },
    where ? h("p", { class: "decision-where" }, where) : null,
    h("h3", {}, inline(card.title)),
    card.text ? h("div", { class: "decision-text" }, markdown(card.text)) : null,
    open ? h("div", { class: "choices-row" }, options.map((option, index) => {
      const recommended = ask && card.recommend === index;
      return button([inline(option, { links: false }), recommended ? h("span", { class: "recommended" }, t("Recommended")) : null],
        () => perform("/api/answer", { card: card.id, choice: ask ? index : null }),
        { disabled: app.busy, class: recommended ? "primary small" : "small" });
    })) : null,
    chosen !== null ? h("p", { class: "meta" }, t("You chose "), h("strong", {}, inline(chosen))) : null,
    card.result ? h("p", { class: "meta" }, inline(card.result)) : null);
}
