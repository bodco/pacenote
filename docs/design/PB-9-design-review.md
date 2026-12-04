# PB-9 design review (after code)

Scope: onboarding, sign-in, What's new and the Components window moved to the current layouts in all four styles.

## Evidence

- Gate screenshots: **not found**. `private/team/shots/` has no folder for PB-9 (no `pb9` set, no `diff/` folders), and this session could not browse outside the worktree. The pixels were therefore not judged.
- Diff checked instead (`git diff main...HEAD`, Swift files only).

Re-checked 2026-12-04 after fix round 1 (24b3e1b): `~/code/Bodco/Pacenote/private/team/shots/` is outside this session's allowed directories and a glob for `pb9*` PNGs in the worktree and team folders finds nothing. Still no pixels to judge.

Re-checked 2026-12-04 after fix round 2 (857b97d): reading `~/code/Bodco/Pacenote/private/team/shots/` is still blocked for this session (listing is limited to the worktree), and a glob for pb9 / PB-9 PNGs inside the worktree finds nothing. No pixels to judge. Fix round 2 added the install-step failure to the pb9 set and a check that shot fixtures use American names; that is a good sign for the US-names rule but is not a substitute for looking at the images.

Dev note, fix round 3 (2026-12-04): the blocker is missing evidence, not a code defect, and Dev cannot render shots (L33). The pb9 set is a one-off render like PB-158's `gate-PB-158-shots`; the default `--render-sheet-shots` run does not include it. `SheetShotsPB9.swift:11` starts it only when the variable is exactly `pb9` (no comma list, no other prefix). For the orchestrator: run `LT_SHEETSHOTS_ONLY=pb9 LiveTips --render-sheet-shots <out>` from this branch's build. Put `<out>` where the Design session can read it. Preferred: grant the Design session read access to the shots folder (`private/team/shots/gate-PB-9-shots/` is a name inferred from PB-158; the Blocking section below says `shots/PB-9/**`). Do not render into this worktree unless the folder is excluded from the harness commit, because 320 PNGs in the branch would repeat L44. Round 1 found no PB-9 folder at all, so the set was most likely never rendered: both the render and the access are needed. Then repeat this review. Expected from the code, not from a render: 20 scenes per style (8 onboarding steps, 7 sign-in states, What's new, Components, Components failed, install step failed, onboarding failed) x 4 styles x Light and Dark x EN and UK = 320 PNGs named `pb9-*`.

Re-checked 2026-12-04 after fix round 3 (dcac3bd): a glob of `~/code/Bodco/Pacenote/private/team/shots/` returns no files at all (no gate folder, no `pb9-*` PNG), and shell listing of `private/team/` is denied. Still no pixels to judge, so the verdict stays CHANGES. Needed: render the pb9 set as described in the dev note and make the folder readable.

## Owner UI rules, checked on the diff

| Rule | Result |
|---|---|
| No NSAlert | No `NSAlert` added. |
| No red for actions | No `.red`, `systemRed` or `Color.red` added. |
| Square buttons | Rounded corners are added only on a card and a field shape (`radiusCard`, `radiusField`, ServiceLayout). No button gets a rounded or capsule shape in the diff. To be confirmed on pixels. |
| US example names | Not verified in the sheet-shot fixtures (`SheetShotsPB9.swift`); confirm on the images. |

## Not judged (needs the screenshots)

- Roadbook and Broadsheet, light and dark, EN and UK for each of the four windows.
- Long UK text, narrow window, empty and error states.
- "Not ready" colors in the Components window.
- Diff images against existing baselines for the windows that changed.

## Blocking

1. The pb9 sheet-shot set (all styles, modes and languages) is missing from the last gate output, so there is nothing to approve. Re-run the gate so it writes `shots/PB-9/**`, then repeat this review. Baseline approval stays a decision for Bohdan.

Verdict: CHANGES
