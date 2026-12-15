# PB-207 design review (after code)

Scope: install step in plain words, ETA that never grows, permissions step with live status and the exact Settings pane.
Commit reviewed: 78dc3caf. Files: `PermissionsStep.swift`, `ComponentsChecklist.swift`, `Setup.swift`, `en.json`, `uk.json`.

## Screenshots
The gate folder has no screenshots for PB-207 (native screens render only in the pre-release pass, rule L37).
So this is a code, i18n and rules review. A missing screenshot is not a blocker.

## Owner UI rules
| Rule | Result |
|---|---|
| Square buttons | OK. Only `.pnSecondary` and `.pnTertiary` styles are used. The status pill is a label, not a button. |
| No NSAlert | OK. The step has no alerts. The macOS prompt comes from the system, and "Open in System Settings" opens a URL. |
| No red for actions | OK. Both buttons are neutral. Red (`PN.C.danger`) is used only for the "Turned off" status label, not for an action. See note 1. |
| US example names only | OK. No names in the new texts or code. |
| No em dash | OK in the new strings (EN and UK). |
| EN and UK together | OK. All 17 new keys exist in both files with the same meaning. |

## What is good
- The required install card says "REQUIRED · ABOUT {size} · USUALLY 5-10 MIN". Python, MLX Whisper and bge-m3 moved into a collapsed details block, so the main rows are plain.
- The loader names the part by its group ("Speech recognition"), not by its technical step. Failure rows are deduplicated per group.
- The ETA only goes down (`EtaHold`), so the number no longer jumps up.
- Each permission row shows a status word and an icon, so the state is not carried by color alone.
- Granted rows are quiet (no button, no pane line). Other rows show the exact path "System Settings > Privacy & Security > ...".
- Status is read again every 2 s and when the app comes back from System Settings.

## Notes (not blocking)
1. Red for the "Turned off" pill. It is a status, not an action, and it has an icon and a word. Acceptable. If the owner's "not ready" color rule covers statuses, switch it at the release pass.
2. A not-asked row has two buttons (ask, plus a tertiary "Open in System Settings"). In UK the long label "Відкрити в Системних налаштуваннях" next to the ask button can wrap or push the row. Check the narrow window.
3. The Screen Recording row says "Not allowed yet" even after a refusal, because macOS does not tell the two apart. The text is true in both cases. Accepted.
4. The ETA holds its value between progress events. In a long stall the old number stays and nothing says "still working". A hint can be a follow-up task.
5. The disclosure label reuses `onboarding.install.details`. Check at release that it reads well above the technical lines.

## Release pass: look at
- Install step, EN and UK, light and dark: header with size and minutes, three rows with plain names and no technical words, the collapsed details block, then expanded (Python, MLX Whisper, bge-m3 appear only here).
- Install step while running: loader line with the group name, the ETA never going up across two screenshots, a failed state with one row per group.
- Permissions step, light and dark, EN and UK: all not asked; microphone granted with system audio turned off (picture and screen note visible); all granted (no buttons, no pane lines).
- The longest UK strings in the narrowest onboarding window: the pane line, the Settings button, the two-button column. No clipping, no overlap with the status pill.
- The red pill (note 1) next to neutral buttons: no button reads as a red action.
- VoiceOver: the row reads title, status word, then buttons.

## Verdict
No blockers in code, texts or rules. The pre-release screenshot pass must confirm the items above.

Verdict: PASS
