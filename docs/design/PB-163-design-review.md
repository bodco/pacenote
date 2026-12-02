# PB-163 design review (after code)

Task: a never-started call is no longer Up next after its end time; it shows as Missed in Recent calls; a prep failure names its reason.

## Screenshots
Round 2 re-check (gate `gate-dispatch-2026-12-02-PB-163-r2-dev-1925`, sha 9663886): steps denylist, swift, core, pytest only; `visual_review: false`; no appshots step, and `private/team/shots/` still does not exist. The `pb163` screenshot set added to `ShotMode.swift` was never rendered by a gate.

No PB-163 screenshots were found. `private/team/shots/` does not exist, and the only gate record (`runs/gate-0001.json`) is the baseline-main gate from 2026-11-20 with no appshots step. The visual states below were therefore judged from the diff only and are NOT verified.

## Review of the diff (code-level)
- Missed row (`MissedCallRow` and the Volya variant): reuses `HomeTag.notReady`, so the Missed tag follows the owner's "not ready" colours. No red. OK.
- No NSAlert. Delete is only in the context menu, with no confirm dialog. Acceptable because the call was never recorded; Open is the primary click. Nit: delete is discoverable only by right-click (the help text says so).
- No new buttons, so the square-button rule is not affected.
- Copy (EN): "Missed", "Not recorded, no notes", "Preparation failed: {why}". Short and neutral. UK keys were added (not read here).
- Prep failure reason: one line, max 160 chars, token-like runs masked. No `lineLimit` is visible on the status line in HomeWindow; a long reason could wrap or truncate in the hero. Needs a visual check.
- No personal names seen in the diff.

## States to check in the shots (missing)
1. Home, Recent calls with 1 and 3 Missed rows, light and dark, EN and UK.
2. Missed row with a long title; narrow window.
3. Past calls page: the Missed section head with count.
4. Hero/Up next card with "Preparation failed: <reason>", long reason, EN/UK.
5. Volya Home variant of the Missed row.

## Dev note, round 3 (why there are still no shots)
The missing shots are a harness gap, not a code gap. A Dev step cannot fix it (L33: agents never start the app).
- The dispatcher removes `appshots` and `webshots` from the plan unless the task has `shots` set (L37, `private/team/night.py` near line 245). The PB-163 round 3 task file has no `shots` key.
- When appshots does run, the gate renders `--shots` without `LT_SHOTS_ONLY` (`private/team/gate.py` near line 258), so only the default set is drawn and the `pb163` set is skipped.
- What is needed: bundle the branch, then call `appshots.render(exe, '--shots', <dir>, env_extra={'LT_SHOTS_ONLY': 'pb163'})`. By the code (`ShotMode.swift`, `pb163()`), this should write `pb163-home-1-*`, `pb163-home-3-*`, `pb163-narrow-*` and `pb163-past-*` for the default, Broadsheet and Volya styles, in dark and light, EN and UK. The set has never been rendered, so this is not verified. The menu bar is not in the set.
- Coverage of the states above: 1 = home-1 and home-3; 2 = home-3 (the long title is the second Missed row) and narrow (820 pt, Volya 680 pt); 3 = past; 4 = home-1 (short reason) and home-3 (reason at the 160-character cap); 5 = every file with the `volya` style.

## Round 4 re-check (2026-12-02)
`~/code/Bodco/Pacenote/private/team/shots/` was searched again (any PNG, any PB-163 folder): it is empty or missing. Still no rendered screenshots, so nothing changed since round 3. The code-level findings above stand (no red, no NSAlert, no new buttons, US-neutral copy, `HomeTag.notReady` colours).

## Round 5 re-check (2026-12-02)
`private/team/shots/` searched again for any PNG: none. Latest commit (74bf10a) only moves prep-failure masking into LiveTipsCore, no UI change. Findings above stand.

## Dev note, round 5 (escalation)
No code change in this round: the only blocker is the missing `pb163` render, and a Dev step cannot produce it (L33: agents never start the app). The harness files that decide it (`private/team/night.py`, `private/team/gate.py`, the PB-163 task file) are not in this worktree. The round 5 design note was committed by the harness as 481c566, so the "could not commit" remark is closed.
Two harness actions are needed before the next design review, by the orchestrator or Tech lead:
1. Set `shots` on the PB-163 task, so the dispatcher keeps the `appshots` step.
2. Pass `LT_SHOTS_ONLY=pb163` to the appshots render of this branch.
Another Dev fix round without these two changes will end with the same finding. The menu bar is not in the `pb163` set, so it stays a code-only check.

## Round 6 re-check (2026-12-02)
`~/code/Bodco/Pacenote/private/team/shots/` searched for any PNG: none, and no PB-163 gate folder exists. Nothing changed since round 5; the two harness actions (set `shots` on the task, pass `LT_SHOTS_ONLY=pb163`) are still open. Code-level findings stand (no red, no NSAlert, no new buttons, US-neutral copy).

## Dev note, round 6 (escalation: external blocker)
Root cause of the repeating finding: the dispatcher drops screenshot steps for this task, and the render does not select the `pb163` set. Both live outside this worktree (read this round, not changed):
- `private/team/night.py:245-246`: `if not task.get('shots')` removes `appshots` and `webshots` from the plan. Per the design finding, `shots` is not set on PB-163 (the task file was not read here).
- `private/team/gate.py:256-258`: `appshots.render(exe, mode, shots)` is called without `LT_SHOTS_ONLY`. In `ShotMode.swift:148` every named set, `pb163` included, is opt-in by that variable, the same as `p085`, `r4` and the other sets, so adding `pb163` to the default render would break that pattern.
A Dev round cannot close this (L33: agents never start the app). Next owner: Tech lead / orchestrator, to set `shots` on PB-163 and pass `env_extra={'LT_SHOTS_ONLY': 'pb163'}` (a parameter of `appshots.render`, `appshots.py:22`) for this branch. The round 6 re-check above was committed by the harness as 798ba3c.
Code change this round: the menu bar Up next card now shows the prep failure reason under the title (`MenuBarPanel.swift` `nextCard` and `VolyaMenuBar.swift` `volyaNextCard`), the same masked text as on Home. `pb163()` in `ShotMode.swift` captures Home and All past calls only, so this line is a code-only check.

## Round 7 re-check (2026-12-02)
`private/team/shots/` searched for any PNG: none. The menu bar prep-failure line added in d4f4351 (`nextCard`, `volyaNextCard`) is also not in any shot set. Code-level findings stand: no red, no NSAlert, no new buttons, US-neutral copy. The two harness actions (set `shots`, pass `LT_SHOTS_ONLY=pb163`) are still open.

## Verdict
CHANGES. Blocking: the gate produced no appshots for PB-163, so the Missed row, the Past calls section and the prep-failure line were never visually verified in light/dark, EN/UK and a narrow window. Re-run the gate with these states, then re-review. No design flaw was found in the code itself.
