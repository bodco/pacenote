# PB-125 design review (after code)

Task: in the tips window strip, the Transcript button moves from the left of On me to right next to the microphone, stays in every call state, and stays next to the mic below 760 px.

## Screenshots
Gate `gate-dispatch-2026-12-03-PB-125-r0-dev-1929` (sha a21c2fd): steps denylist, pytest, web only (feed 89 passed, tips window 21 passed); `visual_review: false`; no appshots or webshots step. `private/team/shots/` is empty or missing, and no PB-125 PNG exists anywhere under `private/team/`. The baselines `baselines/tips/*.png` predate the change and were not compared.

NOTHING WAS VISUALLY VERIFIED. This review is code-level only (diff of a21c2fd).

## Review of the diff
- `index.html`: `#trBtn` moved after `#onmeBtn`, directly before the `.tools` group (mic, pause, bulb). It sits outside the group, so the existing `micBtn.parentElement.hidden` in Ready and Ended does not hide it. Same element, same classes, so the `on` state (accent, or the `--pn-notready` underline in styled themes) is unchanged. OK.
- `tips.css` below 760 px: `margin-left:auto` moves from `.tools` to `.trbtn`, so Transcript and the mic group form one right-aligned cluster on row 2. In Ready and Ended, where the mic group is hidden, Transcript still goes to the right edge. OK by reading; the narrow layout is not rendered.
- Owner rules: no new buttons, no shape change (the icon button keeps its existing square style), no red, no NSAlert, no new colours. OK.
- Copy: no new strings. Labels "Transcript" and "Show transcript" (EN), "Транскрипт" and "Показати транскрипт" (UK) are asserted by the new test. Docs EN and UK and CHANGELOG are updated. OK.
- US example names: none added.
- Tests check DOM order, that nothing hides `trBtn`, the narrow rule and the labels. They do not measure the layout.

## Risks to check by eye (not verified)
1. Wide strip: the order On me, then 💬, then 🎙 ⏸ 💡 and the language chip. The old order had On me next to the mic; the gap and the hover targets of 💬 and the mic must not read as one control.
2. Container below 760 px and below 460 px (On me count only): Transcript and the mic group fit on row 2 with `recc`, no wrap or overflow, in EN and UK.
3. Ready and Ended: the strip with only On me and 💬; 💬 must be at the right edge when narrow.
4. Transcript open (`aria-expanded`, `on` state) in light and dark, default and Broadsheet/Volya styles.

## Pre-release check list (appshots or tips-window shots)
Tips window live, Ready, Ended; widths above 760, 600 and 420 px; light and dark; EN and UK; Transcript closed and open. Compare with `baselines/tips/live-wide`, `live-narrow`, `live-dark`. A diff that moves the button is expected and, if it matches the list above, is an approve-baseline proposal for Bohdan (Questions for client). Any other diff becomes a Bug task.

## Re-check 2026-12-03
`private/team/shots/` still has no folder or PNG for PB-125 (only other tasks' gates, e.g. gate-PB-158-shots, which predate this change and cannot show it). Findings above unchanged.

## Re-check (third pass, 2026-12-03)
Searched `private/team/` for any `*PB-125*` folder or PNG: none. The only gate folder in `shots/` is gate-PB-158-shots, which predates this change and does not show it. Findings unchanged; the visual check stays on the pre-release list.

## Verdict
PASS at code level (approvable for QA and merge). No owner-rule violation found: no new buttons, no red, no NSAlert, no new strings, labels in EN and UK. The visual result is deferred to the pre-release screenshot check list above (L37) and is not verified here.
