# PB-178 design review: Ask about Pacenote (Settings > About and Help)

Reviewed: code at `eb305aa8` (`SettingsAskAbout.swift`, `SettingsView.swift`, i18n EN/UK, tips.css untouched by this UI).
Gate screenshots: none found for PB-178 in `private/team/shots/`. Native screens render only in the pre-release pass
(owner rule L37), so this is a code, text and rules review. A missing screenshot is not a blocker.

## Owner UI rules

| Rule | Result |
|---|---|
| Square buttons | OK. Every button uses `.pnSecondary` / `.pnTertiary` (the app's own styles). The only rounded shape is the answer container (`RoundedRectangle`, radius `PN.r(8)`), which is a card, not a button. |
| No NSAlert | OK. No alerts or sheets. Support is a `mailto:` opened with `NSWorkspace`. |
| No red for actions | OK. Send, Clear, Open setting and Write to support are neutral; no red anywhere. |
| US example names only | OK. The only example is a question ("follow-up emails"); no personal names. |
| No em dash | OK. None in the diff. |
| EN/UK parity | OK. 17 `ask.*` keys in both files, same meaning, same placeholders (`{setting}`, `{title}`). |

## Layout and states (from code)

- Empty: title, one-line field, Ask button (disabled while empty or busy), privacy caption. Clear appears only after the first turn. Good.
- Working: small spinner plus "Looking it up..." per turn; Ask is disabled while a turn runs. Good.
- Answer: what / how / where / limits parts, hidden when empty; setting buttons ("Open: X") jump with `model.jump`; docs are plain links. Text is selectable and wraps (`fixedSize(vertical)`).
- Built-in card: a caption says no AI was used, and the support button is shown when the card only came close. Honest and clear.
- No answer: a text plus "Write to support"; with no support address (variant without support mail) the text drops the support sentence and the button is hidden. Good.
- Long text and narrow window: answers wrap. The links and setting buttons sit in one `HStack`, which does not wrap, so several setting buttons plus links can overflow a narrow Settings window (non-blocking, see below).

## Non-blocking notes (follow-ups, not blockers)

1. The links/buttons row is an `HStack`; with 2 settings plus 2 docs links in a narrow window it can clip. A flow layout or a wrapping `VStack` fallback would be safer.
2. The placeholder text is long for a single-line field and truncates in a narrow window; the privacy line below it carries the main information anyway. Consider a shorter placeholder.
3. The section is placed in both About and Help with the same anchor id `help.ask` and one shared store. It works (same state in both places), but the settings search jump lands on whichever view is on screen; confirm in the release pass.
4. Label "How to turn it on or off" is shown for any answer that has a `how` part, including non-toggle features. "How to use it" would fit more answers (copy nit, EN and UK).
5. The privacy caption is long (3 sentences). It is accurate and the consent for the gap event is in Settings; keep it, but check it does not push the field out of view on the About page.

## Release pass: look at

- Settings > Help: the Ask block sits at the top, above "How it works"; spacing to the next buttons is even.
- Settings > About: the Ask block is the first section and visually separate from the brand block.
- Empty state, one working turn (spinner), a full AI answer with one setting button and one docs link, a built-in card answer (caption visible), a no-answer turn with the support button, and the same with no support address.
- Light and dark theme, EN and UK (UK labels are longer: "Як увімкнути або вимкнути", "Читати в документації").
- Narrow Settings window: the buttons/links row, the placeholder and the privacy caption do not clip.
- The "Open: X" button really jumps to the setting, and the Volya variant shows its own docs link and support mail.
- The mail draft opens prefilled with the question and the app version.

## Verdict

No blocking findings. The notes above are follow-up polish.

Verdict: PASS
