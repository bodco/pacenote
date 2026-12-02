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

## Verdict
CHANGES. Blocking: the gate produced no appshots for PB-163, so the Missed row, the Past calls section and the prep-failure line were never visually verified in light/dark, EN/UK and a narrow window. Re-run the gate with these states, then re-review. No design flaw was found in the code itself.
