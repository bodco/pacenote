# PB-253-D design review: agenda window with list-item points

Reviewer: Design role. Scope: `app/Resources/tips/{feed.js,tips.js,tips.css}`, docs EN/UK, CHANGELOG.
The gate has no screenshots for this task (the agenda window is WebView content; native screens render only in the
pre-release pass, rule L37). The review is of the code against the spec and the owner UI rules.

## Owner rules
- Square buttons: no new buttons. Points are plain list rows, not clickable (the docs say so). The item row keeps its existing button. PASS.
- No NSAlert: none added. PASS.
- No red for actions: the covered mark uses `--k-turn`, not a red token, and it is not an action. PASS.
- US example names only: no other names found in the diff. PASS.
- No em dash in the changed text. PASS.
- EN/UK: `agPoints` ("k of n" / "k з n") and `agPointState` exist in both languages; docs EN and UK changed together. PASS.

## Findings (non-blocking)
1. Points carry `aria-label` on a plain `li` with no role; some screen readers ignore it. Add a role or visually hidden "covered" text so the state is announced. Follow-up.
2. Covered state is a check glyph plus muted text (`--text-3`), so it is not colour-only. Check contrast of `--text-3` at 11 to 12 px in the dark theme at the release pass.
3. "k of n" is `flex:none` and right-aligned inside the item button; on the narrowest window a long item title may be squeezed. Check at the release pass.

## Release pass: look at
- Opened agenda (light and dark, EN and UK): an item "3 to confirm" with "1 of 3", its points, one covered (check, muted text), two open.
- A plain item without points: unchanged row, no "k of n".
- The line under the call bar: "Agenda 2 of 8 · item (1 of 3)" in the narrow window; a long title truncates, does not overflow.
- A very long point text and 10+ points: the scroll of the opened list keeps its position while it updates.
- All points covered: the item state and "3 of 3" read consistently.
- The "N min left" card counts down from the engine budget without flicker when a new record arrives.

## Fix round 1 re-check
Commit 79fbee7a changes only the minutes-left logic (`minutesLeft`, `BETTER_THAN_CALENDAR`), tests and docs EN/UK. No markup,
CSS or i18n change, so the points above still hold. The docs say plainly which budget wins (sheet plan or said time first,
then the calendar end). Release pass: the "N min left" card must agree with the calendar end when there is no sheet plan
and no time said on the call.

## Verdict
No blockers. Findings 1 and 3 are follow-ups.

Verdict: PASS
