# PB-267 design review: "Sounds like Ukrainian" language offer

Scope: `app/Resources/tips/tips.js` (strings, `renderLangOffer`, `langOfferCard`), `tips.css` (reused `.sys.ask`), docs EN/UK, CHANGELOG.
Gate screenshots: none for this task (no folder under `team/shots/`). Native/web screens render in the pre-release pass (L37), so this is a code, text and rules review. A missing screenshot is not a blocker.

## Checked against owner UI rules

| Rule | Result |
|---|---|
| Square buttons | The offer reuses `.sys.ask .sbtn` (existing ask style, radius 6px, same as the other inline questions) and `tc-link` in the compact card. No new button style. OK, consistent with the existing asks. |
| No NSAlert / modal | Inline strip under the header and an inline note card. No modal. OK. |
| No red for actions | Uses the neutral `.sys.ask` strip (surface2 background, ink text), not the red `.sys .strip`. No `danger` class on any of the three buttons. OK. |
| US example names only | Only language names (Ukrainian). OK. |
| No em dash | None in the diff (strings, docs, CHANGELOG). OK. |
| EN/UK mirrored | EN: "Sounds like Ukrainian." / Add Ukrainian / Switch to Ukrainian / Not now / info line. UK: "Схоже, звучить мова: ..." / Додати / Лише / Не зараз / info line. Same meaning. docs/uk updated together with docs/en. OK. |
| Dark/light | Colors come from existing tokens with fallbacks (`--pn-surface2`, `--pn-ink`, `--pn-rule`). OK. |
| States | Add hidden when the call already has 5 languages (`add: null`). Long text wraps (`.st` white-space normal, `.strip` flex-wrap). Narrow window: buttons wrap under the text. Hidden after the answer and when the call ends. Only valid language codes pass. OK. |

## Non-blocking notes

1. UK question capitalizes the language after the colon ("Схоже, звучить мова: Українська."). Mid-sentence UK names are lower case elsewhere (see `langNames`). Suggest not applying `capFirst` in the UK string (EN needs it at the sentence start only because `q` begins with "Sounds like" so it is not needed there either, the name is a proper noun in EN: "Ukrainian"). Cosmetic.
2. UK "Лише українська" for Switch is shorter and less explicit than EN "Switch to". Acceptable; it matches the language menu's "only" wording.
3. Both a strip (`renderLangOffer`) and a note card (`langOfferCard`) exist. Confirm in the release pass that they are never visible at the same time (the strip is the full-window layout, the note card the compact one).

## Release pass: look at

- Tips window, light and dark, EN and UK: the strip "Sounds like Ukrainian." with the info line and the three buttons; neutral color, no red.
- Narrow window (below 760 px) and long language names: buttons wrap, nothing is clipped.
- Compact/collapsed window: the note card shows the offer once, not together with the strip.
- Five-language call: only Switch and Not now.
- After Add or Switch: the strip disappears at once and the language strip/menu shows the new set; the redone lines carry no "translated" label.
- Not now: it does not come back for that language in this call.
- Priority with other alerts (End the call?, meeting ended, no audio): the offer does not hide them.

Verdict: PASS
