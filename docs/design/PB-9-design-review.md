# PB-9 design review (after code)

Scope: onboarding, sign-in, What's new and the Components window moved to the current layouts in all four styles.

## Evidence

- Gate screenshots: **not found**. `private/team/shots/` has no folder for PB-9 (no `pb9` set, no `diff/` folders), and this session could not browse outside the worktree. The pixels were therefore not judged.
- Diff checked instead (`git diff main...HEAD`, Swift files only).

Re-checked 2026-12-04 after fix round 1 (24b3e1b): `~/code/Bodco/Pacenote/private/team/shots/` is outside this session's allowed directories and a glob for `pb9*` PNGs in the worktree and team folders finds nothing. Still no pixels to judge.

Re-checked 2026-12-04 after fix round 2 (857b97d): reading `~/code/Bodco/Pacenote/private/team/shots/` is still blocked for this session (listing is limited to the worktree), and a glob for pb9 / PB-9 PNGs inside the worktree finds nothing. No pixels to judge. Fix round 2 added the install-step failure to the pb9 set and a check that shot fixtures use American names; that is a good sign for the US-names rule but is not a substitute for looking at the images.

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
