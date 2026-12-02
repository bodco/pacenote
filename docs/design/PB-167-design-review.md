# PB-167 design review (after code): built-in Notion mirror row

Reviewer: Design. Scope: Settings > Integrations > Notion > Local copy of Notion (`NotionMirrorRow.swift`, i18n `nmb.*`).

## Screenshots
Not judged. The gate folder `~/code/Bodco/Pacenote/private/team/shots/` is outside this session's allowed directories (listing and Glob both refused), and the worktree has no copy. This review is code and copy only. Visual checks (light/dark, narrow window, long path in the caption, long error text, EN/UK) are still open.

## Checked in code and copy
- Square buttons: Run now, Move into Pacenote, Move my mirror in…, Check, Set up sync are plain `Button`s with no custom rounding. OK.
- No NSAlert. The only modal is `NSOpenPanel`, a file picker, not an alert. Results go inline as `mirrorNote` captions. OK.
- No red for actions. `PN.C.danger` is only on status and error text (last run failed, plain errors). All buttons are neutral. OK.
- "Not ready" colors: running, paused, waiting use neutral text2. Stale, partial and skipped use `onMe` (amber), ok uses `turn`. Matches the existing status palette. OK.
- Plain-language errors: `nmb.err.*` say what happened and what to do. OK.
- US example names: no personal or non-US example names in the new strings. OK.
- Long/narrow states: captions use `fixedSize(vertical)`, so they wrap. The status line sits in an HStack with Spacer and 2-3 buttons, so at a narrow width the label can be squeezed. Needs the screenshot.

## Notes (non-blocking)
- `nmb.move.done` shows a raw `launchctl bootout ...` command in a caption. Fine for a technical user. Consider making it selectable text.
- `nmb.caption` embeds the full folder path. Check truncation in the screenshot (middle truncation is preferable to wrapping).

## Verdict
Code and copy comply with the owner UI rules. Visual diffs could not be reviewed.

Blocking: (1) the screenshots of the last gate are not readable from this session. Provide them (or a copy inside the worktree) and re-run this review, or Bohdan accepts the visual part by hand.

Verdict: CHANGES
