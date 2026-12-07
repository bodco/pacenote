# PB-179 design review (after code): ask a thread from the small card

Reviewer: Design. Scope: commit f6e8833b, `app/Resources/tips/tips.css`, `tips.js` (card ask field, "Asked" state, "Open Questions" link, `th-wait` placeholder in the Questions tab), `WebTests/tips-window.test.js`.

## Screenshots
No PB-179 gate folder or PNG exists under `~/code/Bodco/Pacenote/private/team/shots/` (Glob finds nothing), so there are no `diff/` images. The review is code, CSS and copy only. A missing screenshot is not a blocker; the visual check moves to the release pass.

## Checked in code and copy
- Square buttons: "Ask" reuses `.tc-b` (same radius token `--pn-radius-button` as every other card button, Volya style included). The input uses the same token. "Open Questions" and "Ask another" are `.tc-link` text buttons, like the other card links. OK.
- No NSAlert, no modal: the whole flow is inline on the card. OK.
- No red for actions: Ask is neutral (ink on transparent), the asked state is `ink2` text, links use the link colour. No danger role used. OK.
- Type size: input 13 px, state text 13 px, button 12 px (Volya 13 px). Nothing below 12 px, which matches the card rule in the CSS comment. OK.
- Focus: input and buttons have a visible `:focus-visible` outline (input gets its own rule). The "asked" row is `role="status"`, so the confirmation is announced. Input has `aria-label`. OK.
- Redraw safety: a half-typed question keeps text, focus and caret across the 30 s and status redraws; covered by a test. Good for a live call.
- Copy EN/UK: "Asked, answer in the Questions tab" / "Запитано, відповідь у вкладці «Питання»" names the tab exactly as the tab label does ("Questions" / "Питання"). "Ask another" / "Ще одне" is a little short in UK but clear next to the status text. "Ask about the project" matches the existing wording of the Ask field elsewhere. OK.
- Example names: test strings use "Stripe", "Phase 2", "price sync"; no personal names. OK.
- States: empty line is ignored (tested); after asking, the field is replaced by the state; the state clears itself after 10 s and the field returns; no field after the call ended. Opening the link before the engine's first event shows a "Searching the project…" wait, not the wrong (first) thread. Good.

## Non-blocking notes
- The "Asked" row, including the "Open Questions" link, disappears after 10 s. On a quiet call that is fine; a user who looks away loses the shortcut, but the Questions tab count still shows the new thread. Acceptable.
- The extra row adds roughly 38 px to the card. The card height follows content, so it should grow under the camera edge correctly; confirm in the release pass.
- Code nit for the developer, not a design item: `if ( (!S.ui.threadSel || ...))` in `renderThreads` has redundant parentheses.

## Release pass: look at
1. Small card, EN and UK, light and dark, Roadbook and Broadsheet (and Volya): the ask field and the Ask button sit under the tip, aligned with the card padding, button square, same height (28 px) as the input.
2. Narrow card width: the input shrinks (min-width 0) and the Ask button is not clipped; UK "Спитати" fits.
3. Long tip text plus the ask row: the card grows, nothing is cut off, the card still sits under the camera edge.
4. After Ask: the "Asked, answer in the Questions tab" row wraps cleanly in UK at narrow width, link and "Ask another" readable.
5. Typing in the field on the real card panel: the non-activating panel must take keyboard focus (type, Enter submits, Esc/other shortcuts do not swallow keys). This only shows on a real run.
6. "Open Questions": the window expands, the Questions tab is selected on the new thread with the "Searching the project…" state, then the answer.
7. Tip slide-in and the hold-pointer behaviour (PB-120) still work with the extra row; no focus loss when a new tip arrives while typing.

## Verdict
The change follows the owner UI rules (square buttons, no NSAlert, no red for actions, US example names) and the card's type-size and state rules. No visual diffs exist, so no unexpected visual change can be raised. Approvable; the visual and keyboard-focus check stays in the release pass.

Blocking: none.
