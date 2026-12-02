# PB-167 design review (after code): built-in Notion mirror row

Reviewer: Design. Scope: Settings > Integrations > Notion > Local copy of Notion (`NotionMirrorRow.swift`, i18n `nmb.*`).

## Screenshots
No PB-167 gate folder or PNG exists under `~/code/Bodco/Pacenote/private/team/shots/` (Glob `**/*.png` finds nothing), so there are no `diff/` images to judge. The review is code and copy only. Light/dark, narrow window, long path and long error text in EN/UK are not visually verified; if the gate later produces diffs, re-run this step.

## Checked in code and copy
- Square buttons: Run now, Move into Pacenote, Move my mirror in…, Check, Set up sync are plain `Button`s with no custom rounding. OK.
- No NSAlert. The only modal is `NSOpenPanel`, a file picker, not an alert. Results go inline as `mirrorNote` captions. OK.
- No red for actions. `PN.C.danger` is only on status and error text (last run failed, plain errors). All buttons are neutral. OK.
- "Not ready" colors: running, paused, waiting use neutral text2. Stale, partial and skipped use `onMe` (amber), ok uses `turn`. Matches the existing status palette. OK.
- Plain-language errors: `nmb.err.*` say what happened and what to do. OK.
- US example names: no personal or non-US example names in the new strings. OK.
- Long/narrow states: captions use `fixedSize(vertical)`, so they wrap. The status line sits in an HStack with Spacer and 2-3 buttons, so at a narrow width the label can be squeezed. Needs the screenshot.

## Follow-up from commit d0efec9 (addresses the earlier notes)
- The status line now wraps at narrow width and the buttons are fixed-size, so the label is no longer squeezed.
- The mirror note (with the raw `launchctl bootout ...` command) is selectable.
- Still open, non-blocking: the folder path in `nmb.caption` should truncate in the middle if long; confirm when a screenshot exists.

## Follow-up from commit 270bf81
- External mode now shows a second plain, fixed-size button "Move my mirror in…" next to "Move into Pacenote". Square, neutral, no red, no alert. With the status line wrapping, three controls fit; width still a hand check.
- Runs that never start are shown as a failed last run with a plain-words reason (status text only, `danger` colour on text, not on actions). OK.
- Gate folder re-checked: still no PB-167 screenshots in `shots/`.

## Verdict
Code and copy comply with the owner UI rules (square buttons, no NSAlert, no red for actions, US example names). No visual diffs exist, so no unexpected visual change can be raised. Approvable; the visual check stays a hand check for Bohdan.

Blocking: none.

Verdict: PASS
