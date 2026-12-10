# PB-193 design review (after code)

Task: Ask reasons over docs, T6 Swift card (`SettingsAskAbout.swift`, `AskAbout.swift`, i18n en/uk).

## Screenshots

The last gate has no screenshots for PB-193 (no `shots/PB-193*` folder). Native screens render only in the pre-release
pass (owner rule L37), so this review is of the SwiftUI diff against spec section 7, the i18n texts and the owner UI rules.
A missing screenshot is not a blocker.

## Findings against the spec (7.2)

| Spec item | Code | Result |
|---|---|---|
| Blocks: paragraph, numbered steps (fixed-width index column), bullet list, caption title, selectable | `blockView`, 24 pt trailing-aligned index column, `textSelection(.enabled)` | OK |
| Only `PN` tokens, no new colors | `PN.sys(13)`, `PN.Font.caption`, `PN.C.text2/text3` | OK |
| `partial`: caption "What I could not find" + items, then support button | `ask.missing` + `bulletRow`, `showsSupport` | OK |
| `notCovered`: existing "could not find" text + support | `noAnswerView`, `ask.none` / `ask.noneNoMail` | OK |
| `offtopic`: line only, no support button | answer view with `showsSupport` false | OK |
| `unavailable`: `ask.unavailable` + support button | `noAnswerView` first branch | OK |
| Docs links by answer language | `AskAbout.linkLang` | OK |
| `ask.step` accessibility label, bullet hidden from VoiceOver | present | OK |
| Strings EN and UK together, no long dash, no ellipsis issues | en/uk keys match, placeholders `{n}` equal | OK |

## Owner UI rules

- Square buttons: no new buttons; the support button and setting/docs links are the existing components. OK.
- No NSAlert: none added. OK.
- No red for actions: no color added; the unavailable text uses `text2`, not an error color. OK.
- American example names: none in the diff. OK.

## States

- Empty / working: unchanged ("Looking it up...").
- Error / unavailable: calm text plus support, timeout 150 s maps to it.
- Long text: `fixedSize(horizontal: false, vertical: true)` wraps; numbered rows align on wrap.
- Narrow window: rows are plain HStacks with a 24 pt gutter, text wraps; no fixed widths on content.
- Light/dark: tokens only, follows the theme.

## Non-blocking notes

- The step index column of 24 pt plus 6 pt spacing indents answers a little more than the former plain paragraphs; check it looks balanced in the release shot.
- `ask.unavailable` is shown the same whether or not support mail is configured; the support button handles that case already.

## Release pass: look at

1. A full answer with a numbered steps block (more than 9 steps if possible, to see "10." alignment) in EN and UK.
2. A partial answer: blocks, then the caption "What I could not find" with bullets, then the support button.
3. An off-topic answer: one line, no support button.
4. Not covered and unavailable: texts and the support button, in light and dark.
5. A card answer (no AI) still renders through the same block view with the "From the built-in help" caption.
6. A Ukrainian answer: the docs link opens the `docs/uk` page.
7. The Settings window at its narrowest width with a long answer: no clipping, no horizontal scroll.

Verdict: PASS
