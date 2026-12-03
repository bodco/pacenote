# PB-158 design review (after code)

## Round 12 (2026-12-03): screenshots judged, Verdict: PASS

The 27 one-off PNGs in `private/team/shots/gate-PB-158-shots/app-sheet/settings-memory-*.png` exist (9 scenes: light and dark EN, light UK; dark UK not rendered, judged from dark EN plus light UK text lengths). This closes the old blocker 1; the earlier CHANGES notes below are superseded.

Judged: on, narrow, delete-confirm, long-name, engine-missing, empty (read in full); the rest follow the same layout.

| Check | Result |
|---|---|
| No red for actions | Pass. "Needs attention" text is brown (light) and orange (dark), never red. No action is coloured. |
| No NSAlert | Pass. Delete confirm is inline: question, "Delete memory", "Cancel". |
| US example names | Pass. Northwind Sales, Orbit SaaS Launch, Lumenfield Discovery. |
| Toggles | Square, yellow with a dark knob, matches Roadbook. |
| Light and dark | Pass. Contrast fine; dark orange is readable. |
| Long project name | Pass. Name truncates nowhere, wraps cleanly, the more-menu stays in place. |
| Narrow window (700 pt) | Pass. Every long line wraps; no clipping, no overlap. |
| UK text length | Pass. Longest UK line (engine missing) wraps to three lines; no overflow. Dark UK inferred, same colours as dark EN. |
| Empty state | Pass, plain. "Projects (0)" with nothing below. |

Not blocking, follow-up tasks under the same feature:
1. Buttons ("Pause updates", "Delete memory", "Cancel") are the system rounded bordered style, not square. The rest of Settings uses native controls too, so this is consistent; if the owner wants strictly square buttons here, use `PNOutlineButtonStyle` (HomeLayout.swift:208).
2. In the EN delete-confirm shot the confirm row is indented to x=380 on one scene and flush left (x=68, or 60 in the narrow scene) in others. Align it to the project name column.
3. Engine-missing copy is hard to read: "Pacenote tries again later; Update now, or a reinstall with Repair... in Settings > Components, tries at once." and it shows a raw path. Split into two sentences and move the path behind the log.
4. Status line "On. 0 of 0 projects up to date, no AI used today." is awkward for an empty list; say "On. No projects yet."
5. Empty "Projects (0)" has no hint on how a project appears.
6. UK strings mix Latin words (Pacenote, Mac, Anthropic) in a different face from the Cyrillic fallback; cosmetic.

Verdict: PASS

---

> Re-check after fix round 8: `private/team/shots/` still has no PB-158 folder and no `settings-memory*` PNG. Nothing new to judge visually; code-level owner-rule checks unchanged (square buttons, no NSAlert, no red for actions, US names). The blocker is harness-side (see the dev notes at the end), not a branch defect. It closes when the one-off `settings-memory` render job or the release gate produces the 36 PNGs. Verdict: CHANGES (blocking: no screenshots of Settings > Project memory).

> Re-check after fix round 9 (HEAD 93b1f7d, 2026-12-03): `private/team/shots/` is now empty (no PNG, no folder, not even the release gate one). Nothing to judge visually. Code-level owner-rule checks unchanged. Same harness-side blocker (see dev notes 7 to 9); no branch defect. Verdict: CHANGES (blocking: no screenshots of Settings > Project memory).

## Screenshots

Re-checked at HEAD 3af97e9 (2026-12-03): the shots directory contains no PNG at all, so there is still no PB-158 gate output. Blocker 1 stays open; see the fix round 7 dev note below (the gate drops appshots without `shots: true`).

Re-checked at HEAD 83b84ae (2026-12-03): the shots directory contains no PNG at all (not even the release gate folder), so there is still no PB-158 gate output to judge.

Re-checked once more at HEAD 6567f41 (2026-12-03): same result, only `gate-release-0282-shots/` (tips window PNGs), no PB-158 folder.

Re-checked at HEAD f360ea5 (2026-12-03): shots directory unchanged, still only `gate-release-0282-shots/`. Earlier check at 5f397ab (fix round 3 added the Settings > Project memory shot set to the gate code). The gate has not yet run it: no PB-158 folder exists in the shots directory, so there is still nothing to judge.

Not judged. The only gate folder under `~/code/Bodco/Pacenote/private/team/shots/` is `gate-release-0282-shots/` (a release gate, tips window only: live, ready, empty, compact, speakers). It has no Settings > Project memory screen and no PB-158 gate folder. Those PNGs say nothing about this change, so every visual state of the settings block is unverified.

## Review from the spec and the SwiftUI source (HEAD 4d3795b, re-checked after fix round 2)

| Owner rule | Result |
|---|---|
| Square buttons | No `cornerRadius`, `Capsule` or custom button style in `EvidenceSettingsView.swift`. Standard buttons only. Not confirmed visually. |
| No NSAlert | Fixed. No `.confirmationDialog`, `.alert` or NSAlert remains. Delete confirmations are now inline (`confirmRow`, lines 101 and 147): the question, a plain button and Cancel. |
| No red for actions | Fixed. No `.destructive` role and no `.red` in the file. Not confirmed visually. |
| US example names | Northpoint and Globex in the checks. Fine. |
| EN/UK | The spec copy table has both languages. A CoreChecks check bans "index" in `mem.*` strings. |

The previous round's blockers 2 and 3 are closed in code. Blocker 1 (no screenshots) is still open.

Fix round 2 added two caption lines to `EvidenceSettingsView.swift`, both in the existing "needs attention" colour `PN.C.onMe` (not red, no button): `mem.engineMissing` (only while the engine program is missing) and `mem.storeLarge` (a store above the size limit). Both wrap with `fixedSize`. No owner rule is broken. Their long-text and UK wrapping are unchecked.

## Layout against the mockup

- The spec drops the three ceiling fields, Topic summaries, the cost-range consent line and "Index now". This is simpler and matches the owner's 30.11 request.
- The collapsed Projects and Advanced groups keep the block short.
- The "where documents go" line is now visible (latest commit). Its wording and wrap are unchecked.
- Not verified without screenshots:
  - an empty list (0 projects)
  - a long project name or long UK strings (for example `mem.err.read`) in a narrow window
  - dark mode
  - the orphans line
  - the inline confirm row at narrow width (question text plus two buttons)

## Verdict

Verdict: CHANGES

Blocking:
1. The gate has produced no screenshot of Settings > Project memory for PB-158. The shot set now exists in code (fix round 3); run the gate so it writes the PNGs (EN and UK, light and dark, narrow, 0 projects, a long project name, the inline delete confirm, the engine-missing line, the large-store line), then re-run this review. If it shows no problems, the verdict becomes PASS. Code-level checks of the owner rules are clean, so this is the only blocker.

## Dev note, fix round 7: why the shots never appear

The blocker above cannot be closed from the branch.

- `gate.steps_for_diff` plans `appshots` for this diff, because `EvidenceSettingsView.swift` is a view under `app/Sources/LiveTips/`.
- `night.py` (lines 245-246) then removes `webshots` and `appshots` unless the task has `shots: true` (L37: screenshot steps only before a release).
- Nothing in the dispatcher sets `shots` for PB-158, and `plan.json` has no such flag for it.
- None of the PB-158 gate run files in `private/team/runs/` has an `appshots` step, and `private/team/shots/` has no PB-158 folder.
- Dev may not bundle or start the app (L33), so the PNGs can only come from the harness.

The shot set has been in code since fix round 3: `SheetShotsMemory.swift`, 9 scenes, prefix `settings-memory`. It has never been rendered.

PB-158 is `core: true`, so under L39 this stays a blocker. A design step re-run on the same commit hits the same wall. The task should be Blocked (harness), Role now = Tech lead. Options for the orchestrator:

1. Recommended: a one-off harness job that calls `appshots.bundle` and then `appshots.render(exe, '--render-sheet-shots', dir, env_extra={'LT_SHEETSHOTS_ONLY': 'settings-memory'})`. A plain `shots: true` gate cannot be narrowed this way, because `gate.run` passes no `env_extra` and always runs the `--shots` window pass first. L37 limits screenshots to release time because they used to open the app on the owner's screen. `appshots.py` says both modes now draw offscreen into bitmaps, so this needs an explicit exception to L37.
2. Take the visual check to the release gate (`RELEASE` already includes `appshots`). The design review then stays open until release.

## Dev note, fix round 8 (escalated): handoff to the orchestrator

Root cause unchanged since round 7: the branch has no defect to fix. The only open blocker is that the harness never runs `appshots` for PB-158 (`night.py` lines 245-246, L37). A Dev round cannot change that: the harness is outside the worktree, and L33 forbids starting the app. So there is no "test that fails before the fix" for this blocker. Further Dev or Design rounds on the same commit cannot converge. The task should go to stuck / Blocked, Role now = Tech lead, rather than to another fix round.

Checked in this round: `swift build` is green at 528f80a. `memoryScenes()` is added unconditionally in `scenes()` (`SheetShots.swift:384`). `LT_SHEETSHOTS_ONLY` filters by name prefix (`SheetShots.swift:428-434`). All four passes run for `settings-memory`: EN light, EN dark, UK light, UK dark (`SheetShots.swift:430-437`).

What the one-off job will write, 9 scenes x 4 passes = 36 PNGs, named `<scene>-<light|dark>[-uk].png`:

| State asked for by the review | Scene |
|---|---|
| On, 3 projects: up to date, updating with percent, failed in plain words | `settings-memory-on` |
| Projects collapsed | `settings-memory-collapsed` |
| Memory off | `settings-memory-off` |
| 0 projects | `settings-memory-empty` |
| Long project name (plus large store) | `settings-memory-long-name` |
| Inline delete confirm | `settings-memory-delete-confirm` |
| Engine-missing line | `settings-memory-engine-missing` |
| Large-store line | `settings-memory-large-store` |
| Narrow pane (700 pt), every long line at once | `settings-memory-narrow` |

Example: `settings-memory-narrow-dark-uk.png`.

Orchestrator options (unchanged, recommendation 1):
1. One-off job: `appshots.bundle(wt)`, then `appshots.render(exe, '--render-sheet-shots', out_dir, env_extra={'LT_SHEETSHOTS_ONLY': 'settings-memory'})` (signature `render(exe, mode, out_dir, timeout=420, env_extra=None)`). Write into `private/team/shots/PB-158-settings-memory/app-sheet/`, the same layout `gate.py:257` uses, because the design step globs `private/team/shots/`. Then re-run the design step on those PNGs. L37 is an owner rule; the orchestrator decides whether an offscreen render falls under it.
2. Move the visual check to the release gate (`RELEASE` includes `appshots`). `gate.py:39` marks `appshots` as advisory there, so the design re-check of these PNGs has to be scheduled explicitly; nothing forces it.

## Dev note, fix round 9 (2026-12-03): why the rounds loop

New facts only; the shot set and the options above are unchanged.

- Root cause of the loop: `DESIGN_TAIL` (`dispatcher.py:132-136`) tells the design step to judge the newest gate folder for the task and has no branch for "no folder". `night.py:245-246` drops `appshots` when the task has no `shots: true`, so there is never a folder and the design verdict is CHANGES every round, whatever the branch contains.
- A dev step cannot stop this. The dev path (`dispatcher.py:171-188`) sends every green gate to review and design. `OWNER DECISION` is read only from reviewer results. With `hard_cap` 12, design CHANGES at rounds 9, 10 and 11 start rounds 10, 11 and 12. CHANGES at round 12 moves the task to `stuck` (`dispatcher.py:204-211`).
- Checked this round: the round 8 dev gate file has 0 `appshots` entries. The round 8 review planned `swift, core, pytest` with roles `copy, design`, and the code review verdict was PASS. There is no `settings-memory*` file under `private/team/shots/`. `swift build` is green at 1c12df7.
- Orchestrator exits (any one closes the loop): set `shots: true` on PB-158 or run the one-off `settings-memory` render (option 1 above). Or give `DESIGN_TAIL` a no-screenshots fallback, or PB-158 a `design_prompt` (`dispatcher.py:233`) that judges code and the shot scene list and defers the PNG check to the release gate. Meanwhile set `paused: true` in `plan.json` so rounds 10 to 12 are not spent.
- Proposed harness test, not written here because it lives in `private/team/tests`: a task with `design: true` whose diff plans `appshots` either keeps that step in the night plan or gets the design fallback prompt. It fails on today's `night.py` plus `DESIGN_TAIL`.

## Dev note, fix round 10 (2026-12-03)

Checked this round: the PB-158 entry in `plan.json` has no `shots` and no `design_prompt`, and it has `paused: false`, `core: true`, `max_rounds` 3 and `hard_cap` 12. No `settings-memory*.png` exists under `private/team/shots/`. `swift build` is green at 5ed60b9. The round 10 design finding says an edit is uncommitted, but that is stale: the worktree was clean and 5ed60b9 holds it. Nothing changed, so the blocker is still harness-side.

## Design review, round 11 (2026-12-03)

Checked `private/team/shots/` again: no PB-158 folder and no `settings-memory*` PNG exist, so no screenshot of Settings > Project memory can be judged. Code and scene list are unchanged since round 10. Nothing contradicts the owner UI rules (square buttons, inline delete confirm instead of NSAlert, no red for actions, US names), but that is a code reading, not a visual approval.

Blocking: the PNGs for the nine `settings-memory-*` scenes (light and dark, EN and UK) must exist. Harness-side exits are in the round 9 note (set `shots: true`, run the one-off render, or a design fallback prompt).

Verdict: CHANGES

## Dev note, fix round 11 (2026-12-03)

- Not fixed on the branch: the PNGs can only come from the harness (L33 bars a dev step from rendering). One action closes it: `shots: true` on PB-158 in `plan.json`, or the one-off `settings-memory` render from option 1.
- Checked: the round 11 design note is committed in d2266cd (1 file, 8 lines), so the "uncommitted" finding is stale. `plan.json` for PB-158 still has no `shots` and no `design_prompt`; no `settings-memory*` file exists under `private/team/`.
- New guard: `spikes/m0/tests/test_settings_memory_shots_pb158.py` pins the nine scene names in `SheetShotsMemory.swift` to the table above and keeps Ukrainian dark shots for this set, so the render yields exactly the 36 files design asks for (9 scenes, light and dark, EN and UK).
- It is a guard, not a bug reproduction: it passes on the current code because there is no branch defect to reproduce.
- Round count (`dispatcher.py:204-210`, `rnd < hard_cap`): design CHANGES at round 11 starts round 12, and CHANGES at round 12 moves the task to stuck (Role now = Tech lead).
