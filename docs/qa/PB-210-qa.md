# PB-210 QA: Google Calendar (read only) in onboarding

Scope judged: task text and `git diff main...HEAD` only.

## Checks run in this step
- `python -m pytest tools/tests/test_pb210_google_calendar_offer.py`: 6 passed (new file: i18n parity and placeholders, every key the card uses exists in en and uk, offer scopes are identity plus the two `.readonly` calendar scopes, the card passes `GoogleCalendarOffer.scopes` while the default of `addAccount` stays the all-in-one set, card placed in the tools step, docs EN/UK and CHANGELOG mention the offer and the 7-day Testing limit).
- Mac gate (`mac_build.py app . --steps swift,core`): swift RC 0, core RC 0, "core checks: 32459 passed, 0 failed" (includes the developer's `googleCalendarOfferPB210`).
- No em dash on added lines (0 found).

## Acceptance criteria
1. Offer for Google sign-in, read-only scopes, Home shows meetings: scopes verified by test and code read. Home reads `GoogleService.events` through the existing `CalendarService.merge`; `hasSource` is true with a Google account, so macOS calendar access is not needed (code read). A live Google consent cannot be run here.
2. Unverified-app screen explained: `gcal.offer.unverified` and `gcal.offer.blocked` shown on the card, both languages, docs EN/UK (test + code read).
3. OAuth client status (Testing, 7-day refresh tokens, test users) and Google Cloud Console steps for the owner: not in the diff. The only trace is the docs sentence about 7 days and the existing `google.err.signInAgain` path (`GoogleService.accessToken`, 400 maps to "sign in again"). Whether the owner steps were delivered in the developer's note is not checkable by QA (no notes seen). Not checkable here: the Cloud Console is not reachable.
4. Owner decision recorded as read-only calendar scopes, unverified for now: matches the code.
5. Tests, i18n, docs EN/UK, CHANGELOG present. PRIVACY: the token goes straight to Google and stays in the Keychain, the server is not involved (code read: `tokenCall`), so no PRIVACY change is needed.

## Edge-case matrix
| Case | Result |
|---|---|
| macOS 14.4+, binary built on newer macOS | No new OS API added (SwiftUI, existing helpers); minos gate from PB-200 unchanged. Code read; Swift build passes. |
| Fresh install / update over old | New card reads existing `GoogleService.accounts` from the Keychain; an old account with all scopes shows `connected`, an identity-only account shows `noCalendarScope`. CoreChecks cover both. |
| Run from DMG / Downloads / translocated | Not affected: the loopback OAuth does not depend on the app path; the client JSON is read from the bundle or Application Support. Not run here. |
| Permission not given / denied in Google | `access_denied` gives `google.err.denied`; unticked Calendar box gives `noCalendarScope` and the card says so (CoreChecks). |
| No network | Token exchange fails, `signIn = .failed(...)` shown as a danger note; the Cancel button is shown while waiting. Code read. |
| No project | The offer does not use a project. Not affected. |
| Empty calendar | Connected state shown; an empty events list is the existing Home path. Not specifically run. |
| Volya build | No Pacenote sign-in, so `auth.google` is false and the card stays hidden (code read, not run). Without the client JSON the card shows `google.err.noClient` and the button is disabled. |
| Not signed in with Google / no email / other Google account | `hidden`, `hidden`, `offer` (CoreChecks). |
| Access expired (Testing, 7 days) | `connected` state shows `lastError` as a danger note (code read). |

## Can the card appear (code read)
- Server: `GET /v1/me` returns `auth.google` (server `main.py:420`, from `app.my_auth()`); the app parses it (`PacenoteServer.swift:319`, `EmailAuth.authInfo`).
- Step order: `Step` enum in `Onboarding.swift:14` puts `welcome` (sign-in) before `tools`, so `me` and `session.email` exist when the tools step draws. When `me` is not loaded yet the card is hidden and appears once it loads (published property).
- Not run live.

## Findings (non-blocking, follow-up)
- `GoogleCalendarOffer.state` returns `.connected` for any account holding the calendar scopes before it checks `signedInWithGoogle`. A password user (or Volya, if it shows this step) with a Google account already connected sees the card in its connected form. CoreChecks only test the password case with `accounts: []`.
- The card and the generic Google row both read `g.signIn`: starting the all-scopes sign-in shows the card's "Access blocked" note and spinner too, and a failure appears twice.
- After the calendar-only consent `g.connected` is true, so the generic Google row shows done although Docs, Drive and Meet were not asked for.
- Volya: that the variant has no Pacenote sign-in was not verified (not grepped); only the `.connected` case above could show the card there.

## Open for the dispatcher
- Criterion 3 (Cloud Console steps, Testing status check) is not in the diff. QA could not confirm it was delivered in the developer's note.

## Not verified
- A real consent screen, the "unverified app" page and the Testing token lifetime (needs the live Google client).
- Visual layout of the card (appshots only through the harness gate).

## Re-check after fix round 1 (commit 0ab5b4ae)
- Finding 1 above (card shown as "connected" for a password sign-in with a Google account) is fixed: `GoogleCalendarOffer.state` returns `.hidden` first when `signedInWithGoogle` is false (code read, plus a CoreChecks case with a full account and a password sign-in).
- "Sign in again" (Settings) and the Drive picker consent now pass `GoogleAccount.renewScopes`: the account's own scopes plus identity, plus drive.file only for the picker. A calendar-only account stays read only after renewal; no account or no recorded scopes falls back to the all-in-one set (CoreChecks cases read, code read). The remaining callers of `addAccount()` with the default (Settings "Connect/Add another", onboarding Google row) are explicit full connects (grep).
- `python -m pytest tools/tests/test_pb210_google_calendar_offer.py`: 7 passed (includes the renewal test). No em dash on added lines (0 found).
- Swift: not verified by QA in this step (no Mac run here); the developer's CoreChecks cases for the fix were read, not executed.
- Still open, non-blocking follow-ups: the card and the generic Google row share `g.signIn` (a failure can show twice); after a calendar-only consent the generic Google row shows done; criterion 3 (Cloud Console steps) is not in the diff and QA cannot check it.

Verdict: PASS
