# One vocabulary

One name for one thing, on the Mac, on Windows, on the phone, in the console and in the docs. The Ukrainian list
is [docs/uk/vocabulary.md](../uk/vocabulary.md); both lists have the same rows. Texts use the term in the first
column; the last column is what a text must not say. `tools/tests/test_pb408_vocabulary.py` finds the forbidden words
in the string files and in the docs.

The names people see change here. Code identifiers, string keys, file names, folders, settings, API fields, headings
that code parses and the prompts sent to the model keep their old names (a file is still `<call>.brief.md`).

| Term | Use | Do not write |
|---|---|---|
| Prepare | The verb and the button that builds the Meeting Sheet. Prepare now and Prepare again are the same verb. | `Generate`, `Build`, `Make`, `Create` for the Meeting Sheet |
| Refresh | The button that remakes the Meeting Sheet from newer sources. | `Update`, `Redo`, `Rebuild`, `Regenerate` for the Meeting Sheet |
| Meeting Sheet | The prepared document before a call, in English and in Ukrainian texts (Ukrainian keeps the English name and does not decline it). | `Brief`, `Briefs`, `Prep doc`, `Preparation` as a noun |
| Start call | The screen and the button that begin a call. | `Begin call`, `Start meeting` |
| Tasks (Mine, Theirs) | The target name of the task lists of a call: Mine and Theirs. Not renamed yet: the shipped names On you, On me and On them stay until the owner confirms the change. | `My list`, `Their list` |
| Listening | The state while Pacenote follows a call and builds the transcript for it. | `Recording` for this state |
| Recording only | The name for a saved recording (the file kept after a call), never for the live transcript. | `Only recording`, `Record only`, `Recording` for the live transcript |
| your computer | Where a text is not about the Mac alone: Windows, the phone, the console and every text shared between clients say this computer or your computer. Mac-only features and the Mac docs may say Mac. | `this Mac`, `your Mac`, `macOS` in a text a Windows or phone user reads |

How to use it:

- A new text names a thing with the term above, or the row is changed here first.
- A shared Mac string (the keys in `win/app/src/i18n/shared.json`) is read by Windows users, so it never says Mac.
- Older CHANGELOG entries and release notes stay as they were written.
