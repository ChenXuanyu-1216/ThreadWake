# Agent status in the sidebar

The sidebar only reports Claude Code. Codex can be absent or signed out independently of the hub.

1. Test the overview with different agent states and check that no CLI output reaches the browser.
2. Use independent background checks for each installed CLI, even while the hub is offline. Cache results for one minute. Distinguish an unsuccessful check from a missing program.
3. Render both status rows with localized text, an official installation link for a missing CLI and the terminal command for sign-in. Keep session and task permissions unchanged.
4. Verify both languages and the live local overview.

Risks include leaking account details, blocking refresh on a slow CLI and mistaking a local login for a working remote session. Only report local CLI status. Never run sign-in or installation on the user's behalf.
