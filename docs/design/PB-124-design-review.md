# PB-124 design review (after code)

Task: Tip rating reasons as one-click chips.
Branch: `team/PB-124-tip-rating-chips`

## Evidence

- No PB-124 gate folder exists in `~/code/Bodco/Pacenote/private/team/shots/`. The only gate folder is `gate-PB-158-shots` (app-win), which has no rating-chip scene.
- This review is therefore based on the diff (`tips.js`, `prompter.html`, `Prompter.swift`), not on screenshots.
- No before/after pixels were compared.
- Follow-up: add a "tip rated, reasons open" scene to the shots set (EN/UK, light/dark, 380 px) so the next gate can show it.

## What changed in the UI

- Reason chips are now: Wrong fact, Too late, Too long, Not relevant, Not for this client (UK: Хибний факт, Запізно, Задовго, Не стосується, Не для цього клієнта). "Not now" is removed.
- One click on a chip sends the verdict (`sendRate`); Save is only for the optional comment.
- The reason code goes to telemetry only, never the free text.
- Help text in the recorder prompter (EN/UK) matches the new chip list.

## Owner UI rules

| Rule | Result |
|---|---|
| Square buttons | No shape change in the diff; chips reuse the existing style. OK |
| No NSAlert | No alerts added. OK |
| No red for actions | No colours changed. The ✕ icon and "Not useful" were already there. OK |
| US example names only | No names in the diff. OK |
| EN/UK parity | Both locales updated in `tips.js` and `prompter.html`. OK |

## Notes (non-blocking)

1. "Not for this client" is the longest label (UK: "Не для цього клієнта"). At 380 px the chip row should wrap onto two lines. This is unverified without a shot.
2. Chip order changed to put the most common reasons first. Fine.
3. A click on a selected chip toggles it off and re-sends the verdict. That matches the "last one wins" behaviour. No undo hint is needed.

## Verdict

No blocking design issue is visible in the diff, and the owner rules are met. The visual check at 380 px is still open and becomes a follow-up shot scene, not a blocker.

Verdict: PASS
