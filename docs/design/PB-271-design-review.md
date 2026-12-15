# PB-271 design review (after code)

Scope: Settings > Components > Speech model gets a one-line reason under the model in use; the list shows only verified models.

## Screenshots
The gate folder has no screenshots for PB-271. Native screens render only in the pre-release pass (L37), so this review reads the SwiftUI diff, the i18n texts (EN/UK) and the owner rules. A missing screenshot is not a blocker.

## Findings against the owner UI rules
- Square buttons: no new buttons. The only controls are the existing Picker and Download. Pass.
- No NSAlert: none added. Pass.
- No red for actions: the new text is a caption in `PN.C.text3`, no colour state, no red. Pass.
- US example names: none in the new texts. Pass.
- No em dash in the new EN/UK strings. Pass.
- EN and UK say the same thing for all four changed keys (`foot`, `why.keepsUp`, `why.faster`, `why.noOffer`). Pass.
- Long text / narrow window: the reason uses `fixedSize(horizontal: false, vertical: true)` and sits in the combined accessibility element, so it wraps and is read with the model line. `why.noOffer` is the longest string (about 200 characters); it wraps to 3-4 lines in the caption size. Acceptable.
- Empty state: `whyText` returns nil when nothing is measured, so only "Not measured yet" shows. Pass.
- Picker lists `SpeechModel.listed`, so unverified q8/q4 are never shown. A user whose saved choice is an unverified repo would have no matching tag. This is a code risk, not a design one (see non-blocking notes).
- The reason shows only when the choice is Automatic, so a manual choice shows no stale reason. Pass.

## Non-blocking notes
1. Copy: "real-time factor" is jargon for a PM-level user. Suggest "speed ratio" or "0.62 s of work per second of speech". Not a blocker; can be a follow-up to ux-copy.
2. `why.faster` says "as accurate ... within 1 point". "Point" is unexplained; the footer explains it ("1 point more errors"). Fine.
3. UK uses "Мак" and "транскрипт" consistently with existing strings.
4. If a saved manual choice is an unverified repo, check that the Picker falls back to Automatic and does not show an empty selection.

## Release pass: look at
- Settings > Components > Speech model, Automatic, a measured Mac, light and dark, EN and UK: the reason line under the model, grey caption, wraps without clipping.
- The three reasons (keeps up, faster, no faster model) at the narrowest Settings width: no truncation, the Download row not pushed off.
- A Mac that is not measured: no reason line, only "Not measured yet".
- Manual choice: the reason line is hidden.
- The Picker shows only Auto, Large v3 Turbo and Small.
- If a lagging transcript is shown anywhere in the tips window ("transcript is N s behind"), check it there; this diff adds no new UI for it.

Verdict: PASS
