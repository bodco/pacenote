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

## Dev note, round 7 (escalation)
Code change this round:
- The menu bar is now in the `pb163` set: `pb163Menu()` in `ShotMode.swift` writes `pb163-menubar-short-<style>-<tt>` (after home-1, short reason) and `pb163-menubar-long-<style>-<tt>` (after home-3, the reason at the 160-character cap), for default, Broadsheet and Volya, dark and light, EN and UK. Up next and Later come from `AheadCall.list()` through a copy of the `fillPanel` mapping (`MenuBar.swift` is not touched, PB-164), so the shot shows the real rule (the 1 or 3 missed calls must not be Up next) and the reason line.
- Volya menu bar: the reason line had no line limit (`VolyaCaption` is `fixedSize` vertically), so a 160-character reason grew the card. It is now 2 lines like the default panel, with the full text in the help.
- Default Home hero: the reason line (`HomeTagView` sub, 2 lines) had no help; it now has the full line as help, like Broadsheet, Volya and both menu bars.

Still open, outside this worktree (read this round, not changed). Without a decision here the next design review ends the same way:
1. `private/team/night.py:245-246` drops `appshots` unless the task JSON (read at `night.py:135`) has a truthy `shots`. The comment there is owner rule L37 (screenshot steps only before a release), so this is a policy call, not a missing key. Options for the Tech lead: (a) an exception for PB-163, set `shots`; (b) defer the visual check to the pre-release gate and close the design finding as code-reviewed, with the states listed above as the release check list. Recommendation: (b), it keeps L37 and the code-level review found no flaw.
2. If shots run: do not add `LT_SHOTS_ONLY` to the existing `--shots` call at `private/team/gate.py:256-263`. That call renders into `app-win` and compares with `baselines/app-win`, so with `pb163` only, every baseline would show as missing. Add a second render instead, `appshots.render(exe, '--shots', TEAM + '/shots/' + name + '/app-pb163', env_extra={'LT_SHOTS_ONLY': 'pb163'})`, with no baseline compare (the set is new). `appshots.render` already takes `env_extra` (`appshots.py:22`).
Owner: Tech lead / orchestrator (the stuck rule). A Dev round cannot close either point.

## Round 8 re-check (2026-12-03)
No PNG under `private/team/shots/` and no `*pb163*` file under `private/team/`. The Swift changes of commit 63872a1 were read (CHANGELOG and docs hunks and the UK strings were not opened); `MenuBarPanel.swift:217` also has `lineLimit(2)` and the full reason in the help:
- Fixtures in `pb163Seed` use US example names only (Emily Clark, David Kim, mike.johnson@gmail.example, "Vendor sync", "Team retro"). OK.
- Volya menu bar reason: `lineLimit(2)` plus the full text in the help. Default Home hero reason: full text in the help. No new colours (no red), no new buttons, no NSAlert. OK.
- `night.py:245` confirms the missing render is owner rule L37 (screenshot steps only before a release): a policy, not a defect. A Dev round cannot change it.

NOTHING WAS VISUALLY VERIFIED. This review is code-level only.

## Pre-release appshots checklist (second render with `LT_SHOTS_ONLY=pb163`, no baseline compare)
1. Home, Recent calls with 1 and 3 Missed rows, light and dark, EN and UK (`pb163-home-1-*`, `pb163-home-3-*`).
2. Long Missed title, narrow window 820 pt, Volya 680 pt (`pb163-narrow-*`).
3. Past calls, Missed section head with count (`pb163-past-*`).
4. Hero "Preparation failed: <reason>", short and at the 160-character cap, EN/UK (home-1, home-3).
5. Menu bar Up next with the reason, short and long (`pb163-menubar-short-*`, `pb163-menubar-long-*`); the missed calls must not be Up next.
6. All of the above for default, Broadsheet and Volya styles.
Follow-up for Tech lead / orchestrator: this check is not wired. The `pb163` set is opt-in via `LT_SHOTS_ONLY` in `ShotMode.swift`, so a normal pre-release `--shots` render skips it. Add the second render or the checklist will never run.
An unexpected diff there becomes a Bug task and the branch goes back to In progress.

## Verdict
PASS at code level (approvable for QA and merge). No design flaw found: no red, no NSAlert, no new buttons, US-only names, "not ready" colours reused, reason lines capped and with help. The visual states are deferred to the pre-release gate checklist above (owner rule L37) and are not verified here.
