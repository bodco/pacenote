# PB-212 design review: HubSpot safe mode

Reviewed: commit f313dcf4 (updated after fix round 1). The gate has no screenshots for this task (native screens render only in the pre-release pass, rule L37), so this is a code, i18n and rules review.

## What was checked

- `HubSpotSafeModeSection` (Settings > Integrations > HubSpot > Tasks): a toggle, a list of held writes, a status line, a footer.
- Texts `hsafe.*` in `en.json` and `uk.json`; the toast for a held write in `HubSpotTasks.swift`.

## Against the owner UI rules

| Rule | Result |
|---|---|
| Square buttons | OK. Confirm uses `.pnSecondary`, Skip uses `.pnTertiary`, the design-system styles; no custom rounded buttons. |
| No NSAlert | OK. Held writes wait in the settings list; the toast and the status line carry messages. No alert or modal. |
| No red for actions | OK. Confirm and Skip are neutral. The held toast is a plain toast (not `isError`), so a held write is not shown as a failure. The status line uses `text3`. |
| US example names only | OK. No personal names in texts, docs or fixtures. |
| No em dash | OK. None in the i18n files or the docs EN/UK. |
| EN/UK parity | OK. All 23 keys exist in both files with the same meaning; `htask.st.*` keys used by the "set to {status}" row exist. |

## States

- Empty: "Nothing waits for your confirmation." shown only while safe mode is on. OK.
- Long text: the row title uses `fixedSize(vertical)`, the detail line is limited to 2 lines. A task subject wraps, a note's text is never shown. OK.
- Narrow window: the buttons sit in an HStack with a Spacer; a long title wraps in the VStack. Needs a look in the release pass.
- Error: a failed confirm keeps the write in the list with its error as the detail line, and `hsafe.offline` / `hsafe.noAnswer` tell what to do. OK.
- Busy: the spinner shows on the sending row and both buttons are disabled on every row. OK.

## Fix round 1 (re-checked)

- New text `hsafe.callGone` (a held note or task of a deleted call is not sent) shows in the status line, neutral `text3`, no alert, present in EN and UK. OK.
- `hsafe.noAnswer` and `hsafe.offline` give the next step (check HubSpot first, or try Confirm again). OK.
- The hold texts are read once when the store is created, so a language change shows in the held toast only after a restart. Minor, non-blocking.

## Non-blocking notes

1. The held toast has no action to open Settings; the text only names the path. A follow-up could add `openURL`-like navigation to the Tasks section.
2. The path in `hsafe.held` is repeated in three texts; if the settings structure changes, all three must be updated.
3. The section shows pending writes even when safe mode was switched off afterwards. This is right (they still wait), but the footer says nothing about it. Optional wording follow-up.

## Release pass: look at

- Settings > Integrations > HubSpot > Tasks, light and dark, EN and UK: the safe mode toggle at the top, footer wrapping.
- Empty list with safe mode on; list with a task create, a task status change, a delete and a note.
- A long task subject and a long UK text in a narrow Settings window: buttons must not clip.
- Confirm in progress (spinner, disabled buttons) and a failed confirm (error line, row stays).
- The held toast after a task is added from a commitment during a call.

## Verdict

PASS. No blocking items.
