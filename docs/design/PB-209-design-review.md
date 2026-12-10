# PB-209 design review (after code)

Scope: commit a0774ba0. Gate screenshots: none for this task (no `shots/` folder). Native screens render only in the
pre-release pass (L37), so this is a code, i18n and rules review. A missing screenshot is not a blocker.

## Blocking

None. The earlier round flagged `home.nocal.meta` as removed. That was wrong: the key appears only as diff context and is
still present once in `en.json` and `uk.json` (`cal.openInternetAccounts` and `cal.openPrivacy` also exist in both), so the
no-calendar meta line shows real text.

## Checked, fine

- Square buttons: new buttons use `.pnSecondary`, `heroPrimary` and `HomeLink`, all existing styles. No new rounded style.
- No NSAlert: the causes are inline text plus a button, no modal.
- No red: cause text is `text2`/`text3`, no error colour for actions.
- Example names: none added. No em dash in the new EN/UK texts.
- EN and UK have the same keys (5 causes x text and button, `cal.empty.reading`, `onb.claude.keyChoose`).
- The only rounded element, the key `SecureField` (`.roundedBorder`), was already there and is not a button.
- Onboarding: the API key field is always visible, with a one-line "choose one" hint. Matches the intent (testers did not
  find the folded field).
- `notAsked` keeps the generic hero text and "Connect calendar" on the no-calendar Home, a sensible first state.

## Non-blocking notes

- Empty Home `emptyWhy`: text plus a fixed-size button in one HStack. At a narrow window the long `cal.empty.denied` and
  `writeOnly` texts wrap, the button stays on the right. Acceptable, check at minimum width.
- `cal.empty.reading` lists account names with no limit; many accounts make a long line (wraps, fine).
- In the "reading" row three controls sit together (refresh, "Choose calendars", "Open Internet Accounts"); in UK the labels
  are long. Check wrapping.
- Onboarding: `onb.claude.haveKey` is now a semibold caption and `keyChoose` a text3 caption; text3 on the light theme may be
  low contrast. Check against the Roadbook and Broadsheet palettes.

## Release pass: look at

- Home, empty day, for each cause: notAsked, denied, writeOnly, noAccount, allOff, and the "reading N of M" state; light and
  dark, EN and UK, narrow and wide window.
- Home with no calendar (hero): generic text for notAsked, cause text and its button for the other causes; the meta line must
  show real text, not a key.
- Onboarding Claude step: key field visible without expanding, hint readable in both themes, EN and UK.
- Both themes (Roadbook, Broadsheet) for the secondary button and link in the cause row.
