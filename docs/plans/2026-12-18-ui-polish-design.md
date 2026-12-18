# UI polish and the Loom style: fix what is broken, show what needs you

Status: approved by the owner on 2026-12-18: all five steps, and a new visual style, Loom, chosen from three directions (Tidy, Loom, Night watch). Implemented and merged into `main` the same day.

## Problem

The owner asked for a better UI. Every page was screenshotted with demo data (a fake hub with decisions, a running run, a failed run, a cross-review, a hand-off, schedules, a watched repository and run history), in light and dark mode and at phone width. The visual identity holds up: the thread with its knots, the teal, saffron and madder palette and the Bahnschrift headings are only two weeks old and specific to Threadwake. The problems are in layout, consistency and what the app tells you at a glance:

1. **The phone layout is broken.** The session title wraps one letter per line because the badges beside it take the width, and the folder path wraps the same way.
2. **Two languages on one screen.** The interface is English, but relative times follow the browser's locale, so a Chinese Windows shows "49分钟前" and "Next 9分钟后" next to English labels.
3. **You cannot see which session needs you.** The session list shows title, agent and access only. Nothing says that a session is running, failed or waiting for your decision. The sidebar counts mean four different things: decisions waiting (Sessions), active schedules (Tasks), watched repositories (PR reviews) and total runs (Run history).
4. **Paths are cut at the wrong end.** Project rows show `C:\Users\ASUS\AppData\Local\Tem…`, which is the same for every project; the folder that tells them apart is cut off. The session header wraps the full path in the middle of a word.
5. **A decision looks different in the thread and in the side panel.** In the thread it loses its explanation and does not mark the recommended option. Decision texts and review summaries show raw Markdown backticks.
6. **The cross-review switch looks like a status badge.** When it is disabled it is nearly invisible and does not say why.
7. **The thread is narrow on a laptop.** Four columns (menu, lists, thread, activity) leave the thread about 650 px at 1440 px wide. The activity column's two figures repeat the sidebar count.

## Decision

Fix the problems above, in this order, and restyle the app as Loom (below):

1. **Fixes.** Header layout: title on its own line, agent, access, hand-off and cross-review in one row below it, path shortened from the left with the full path on hover. The same left-truncation in project rows. Relative times in the page's language (English). Decision texts and review summaries rendered as inline Markdown (code and emphasis only, through the existing safe renderer). Phone layout checked at 390 px.
2. **One decision component.** The thread and the side panel use the same decision view: title, explanation, options with the recommended one marked.
3. **Status in the session list.** Each session shows one state: running, waiting for you, failed or idle, with the same colours as the thread knots. The data comes from the hub database the session thread already reads, added to the overview response (read-only, no schema change). Sidebar counts change to things that need you or are in progress: Sessions shows decisions waiting, PR reviews shows review decisions waiting, Tasks shows failed deliveries, and Run history shows no count.
4. **A real switch for cross-review.** A labelled switch, with the reason shown in the header when it cannot be turned on.
5. **More room for the thread.** The activity column narrows, drops the duplicated figures, and folds below the thread under 1280 px instead of 1180 px.

## Style: Loom

The owner first approved the fixes with the current look, then asked for a new style and chose Loom. It takes the thread that the app is named after literally, and spends its boldness in one place, the thread:

- **The thread is woven.** The line that joins a session's events is two thin warp threads instead of one bar, and each event is a small diamond stitch instead of a dot. A running event's stitch breathes. Reviews and hand-offs are hollow, dashed stitches. The same diamonds mark each session's state in the session list.
- **Colours from natural dyes.** Indigo for the agents' work, links and the main action. Weld yellow only for what needs you. Madder red only for failures. The page is a cool, undyed grey, not cream. Each colour has a darker shade for text so labels meet 4.5:1 contrast. Dark mode uses the same dyes on an indigo-black.
- **Two typefaces, both shipped with Windows.** Headings in Sitka (a serif made for screens), everything else in Segoe UI, and code in Cascadia Mono. No web fonts, as AGENTS.md requires. Sitka falls back to Georgia.
- **Everything else stays quiet:** fewer borders, one main button per view, no decoration.

If the serif headings feel wrong in use, they can go back to Bahnschrift by changing one token.

## Risks

- **Overview cost.** Reading session states from the hub database on every 3.5-second refresh adds one indexed query per refresh. The hub database is opened read-only, as the thread already does.
- **Behaviour change.** Sidebar counts change meaning. Nothing else in the app or the hub reads them.
- **No new features, no backend writes.** Rules, the hub and the workspace schema are untouched.

## Not in this scope

- A theme switch inside the app. Light or dark follows the system setting.
- Renumbering runs per session. The thread keeps the hub's run numbers because `loop why` and `loop evidence` take them.
- Translating the interface into Chinese.

## Testing

- Python: the overview's session states (running, waiting, failed, idle) from a fake hub database, and an offline or missing hub database.
- Frontend: `node --check`, and before-and-after screenshots of every page in light and dark mode and at 390 px, with no script errors.
