# PB-9 design review (after code)

Scope: onboarding, sign-in, What's new and the Components window moved to the current layouts in all four styles.

## Evidence

- Gate screenshots: **not found**. `private/team/shots/` has no folder for PB-9 (no `pb9` set, no `diff/` folders), and this session could not browse outside the worktree. The pixels were therefore not judged.
- Diff checked instead (`git diff main...HEAD`, Swift files only).

Re-checked 2026-12-04 after fix round 1 (24b3e1b): `~/code/Bodco/Pacenote/private/team/shots/` is outside this session's allowed directories and a glob for `pb9*` PNGs in the worktree and team folders finds nothing. Still no pixels to judge.

Re-checked 2026-12-04 after fix round 2 (857b97d): reading `~/code/Bodco/Pacenote/private/team/shots/` is still blocked for this session (listing is limited to the worktree), and a glob for pb9 / PB-9 PNGs inside the worktree finds nothing. No pixels to judge. Fix round 2 added the install-step failure to the pb9 set and a check that shot fixtures use American names; that is a good sign for the US-names rule but is not a substitute for looking at the images.

Dev note, fix round 4 (2026-12-04, replaces the round 3 note): the blocker is a harness action (one render plus read access), not a code defect. Dev cannot render (L33), so more Dev fix rounds cannot close it; route it to the orchestrator or Tech lead under the "stuck" rule.

- Found in this round: a glob of `private/team/shots/**/*.png` returns no PNG at all, while a control glob of `private/team/baselines/app-sheet/*.png` returns 113 files. So Glob can see that tree and the shots folder is empty (no pb9 set, and older gate shots are gone too, likely cleaned). The render is needed. Read access from an agent session already works through Glob and Read (only shell listing is denied), so the Design session should glob the folder below rather than `ls` it.
- Why the gate never draws it: the gate's `appshots` step runs plain `--render-sheet-shots` (`private/team/gate.py:256`), and `SheetShotsPB9.swift:11` starts the pb9 queue only when `LT_SHEETSHOTS_ONLY` is exactly `pb9`. The pb9 set is deliberately not in the default run (screenshot QA once, before the release).
- Render time: each scene waits at least 1.0 s + 0.7 s + 0.1 s (`SheetShots.swift:481-491`), up to about 7 s when background loads run late (`ShotDemoState.settle`, limit 5 s on top of its delay). 320 scenes take about 10 minutes at best and up to about 37 minutes. The default `appshots.render` timeout is 420 s, so a plain gate run with the variable set would stop with RC 124 and a partial set. Do not reuse `gate-PB-158-shots.py` as is for this reason.
- Do not export `LT_SHEETSHOTS_ONLY` around a normal gate run: `appshots.render` passes `os.environ` through, so the app-sheet step would draw only pb9 and the baseline compare would report every other shot missing.
- The exact one-off render for the orchestrator, from `private/team/`:

```python
import os, appshots
wt = os.path.expanduser('~/PacenoteTeam/wt/PB-9-onboarding-service-layouts')
rc, log, exe = appshots.bundle(wt)
if rc != 0:
    print(rc, log); raise SystemExit(rc)
out = os.path.expanduser('~/code/Bodco/Pacenote/private/team/shots/gate-PB-9-shots/pb9')
print(appshots.render(exe, '--render-sheet-shots', out, timeout=3600, env_extra={'LT_SHEETSHOTS_ONLY': 'pb9'}))
```

  The timeout of 3600 s is set from the estimate above (read from the code, not measured), with margin.

- Expected: 320 PNGs named `pb9-*` (20 scenes per style: 8 onboarding steps, 7 sign-in states, What's new, Components, Components failed, install step failed, onboarding failed; x 4 styles x Light and Dark x EN and UK). `render` prints the PNG count as its first line.
- Then repeat this review on `private/team/shots/gate-PB-9-shots/pb9/pb9-*.png` (Glob and Read). That is the folder to check, not `shots/PB-9/**` named in the Blocking section below. Do not render into this worktree: 320 PNGs in the branch would repeat L44.

Re-checked 2026-12-04 after fix round 3 (dcac3bd): a glob of `~/code/Bodco/Pacenote/private/team/shots/` returns no files at all (no gate folder, no `pb9-*` PNG), and shell listing of `private/team/` is denied. Still no pixels to judge, so the verdict stays CHANGES. Needed: render the pb9 set as described in the dev note and make the folder readable.

Re-checked 2026-12-04 after fix round 4 (d92327d): Glob of `~/code/Bodco/Pacenote/private/team/shots/**/*.png` still returns no files. The pb9 set has not been rendered, so there are no pixels to judge. The orchestrator render recipe above is still the only way to unblock; verdict stays CHANGES.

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
