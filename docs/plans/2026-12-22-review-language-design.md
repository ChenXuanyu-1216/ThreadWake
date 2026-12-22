# PR reviews in Chinese

Status: scope approved by the owner on 2026-12-22 ("Start Chinese reviews").

## Problem

The app speaks English or Simplified Chinese, but the instructions for PR reviews end with "Answer in English". Review reports and decision cards are English even when everything around them is Chinese.

## Decision

Each watched repository has a review language, English or Simplified Chinese, next to its reviewer. Repositories already being watched stay in English until someone changes them.

- **On the page:** the form for adding a repository gets a **Review language** choice. It starts on the language the app is showing. A repository's header says who reviews it and in which language, and both can be changed there.
- **Command line:** `loop github setup owner/name --language zh-CN`. Without `--language`, a watched repository keeps its language.
- **From the next turn:** the engine sends the instructions on every turn, so a change also reaches a conversation that is under way. Finished reviews are not translated, and a PR is not reviewed again just because the language changed.
- **In Chinese:** the summary, the report, the card text and the card's three choices. The card title, its key and its reference stay exactly as they are, because the reviewer uses them to find its older cards. File names, code and quotations from the PR are not translated.
- **Your own instructions:** a review rule whose prompt someone has edited is never touched. The page says that the repository uses its own instructions and offers no language.

### In the code

The language is not stored separately. `threadwake/github/workflow.py` builds the prompt from one body and a closing paragraph per language, and recognises the language by comparing the prompt in `rules.json`. The English prompt stays exactly the same. The overview reads the language from `rules.json`, because the hub's state does not include prompts. `POST /api/reviews/language` changes it through `edit_rules`.

## Tests

- Registering in each language, changing it both ways, keeping it when the reviewer changes, and leaving customised prompts alone.
- The English prompt is byte for byte what it was. Both prompts are pinned, so changing one means recording the old one first; otherwise repositories that use it would look customised.
- Through the engine's real kernel: a conversation that started in English gets the Chinese instructions on its next turn.
- API validation, and the page in a browser in both languages.

## Risks

- **No real agent has written a Chinese review yet.** The instructions are clear, but a model may still mix languages or translate the card title. A translated title would leave an older card open. Section H of the real-agent checklist checks this.
- **GitNexus rates `register` and `change_reviewer` HIGH**, because the app and the command line both use them.

## Not included

- Translating the PR card's fixed title in the app.
- Other languages, and a language setting for sessions and tasks: those agents already answer in the language you write in.
