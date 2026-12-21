# Display language

The web app assumes English, even though the engine emits Chinese. Let the sidebar select English, Simplified Chinese or the browser's preferred language (the default). Use Simplified Chinese for Chinese locales and English otherwise. Store only the mode in local storage for this origin.

1. Check language resolution, date formatting and decision labels under Node. Keep agent text intact.
2. Translate static markup before rendering data. Translate dynamic UI strings explicitly and redraw in place so drafts survive changes.
3. Request the original engine messages for Chinese with a per-request header. Keep English as the API default. Verify that switching requests cannot change other clients or CLI behavior.
4. Check all five pages and dialogs in a browser and run the repository suite.

Risks include translating user content by accident, stale English in cached views and leaking language between requests. Limit markup translation to the original shell, refresh live data on a switch and scope the engine setting to each request.
