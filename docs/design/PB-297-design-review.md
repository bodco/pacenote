# PB-297 design review: Notion connect row states (Settings > Integrations)

Scope: `NotionConnectSection` in `app/Sources/LiveTips/NotionAuth.swift`, new i18n keys `ntauth.tryAgain` and
`ntauth.err.timeout` (EN and UK), docs EN/UK, CHANGELOG.

## Basis of the review

No PB-297 screenshots were found in `private/team/shots/` (the listing of that folder was not allowed from this
worktree; globs for `PB-297*` and `*297*` found nothing). Native screens render only in the pre-release pass (owner rule
L37), so this is a review of the SwiftUI code, the i18n texts and the owner UI rules. A missing screenshot is not a
blocker.

## States

| State | What the row shows | Verdict |
|---|---|---|
| Not connected, idle | Primary button "Connect with Notion" (disabled when not signed in to Pacenote) | OK, unchanged |
| Connecting, waiting for the browser | Spinner, tertiary Cancel, primary Connect (disabled), caption "Waiting for Notion in your browser…" under the buttons | OK, Cancel was already there for this state |
| Claiming / setting up | Spinner and Cancel in every busy phase (`can(.cancel)`) | OK: nothing is a dead end any more |
| Error (denied, exchange, server, timeout) | Error in the caption style, danger text colour, with a secondary "Try again" on the right of the same line | OK, see notes |
| Timeout after 2 minutes | Same error line with its own text, then Try again | OK |
| Connected, idle | Workspace name, status, three-dot menu (Reconnect, Create Pacenote's databases, Manage access in Notion, Disconnect) | OK |
| Connected, Reconnect running | Spinner, status, Cancel next to it, the menu stays usable | OK: the menu no longer locks while busy |
| Connected, needs reconnect | Reconnect-needed text without Try again (Reconnect has its own row) | OK, avoids two competing buttons |

## Owner UI rules

- Square buttons: `.pnTertiary` (Cancel) and `.pnSecondary` (Try again) are the shared Pacenote styles used by the other
  integration rows (`AccountLogin.swift`, `AccountSettingsPane.swift`). No custom shapes. OK.
- No NSAlert: no alert or confirmation sheet added. OK. Note that Disconnect now also removes a pasted integration key
  from the Keychain (`NotionConnectFlow.disconnectKeys`), still with no confirmation. That is a behaviour change from
  before (it removed only the OAuth pair). Non-blocking: it is the owner's intended fix (Disconnect must always end on
  Connect) and the docs and CHANGELOG say it, but see note 5.
- No red for actions: Try again is a neutral secondary button. The danger colour is on the error text only (a status,
  not an action), as in the existing error line. Disconnect keeps `role: .destructive` from before the change; a
  macOS menu does not paint it red. OK.
- US example names only: no names in the new texts. OK.
- No em dash in the new i18n, docs or CHANGELOG text. OK.

## Copy

- EN "Try again" and "Notion did not answer within 2 minutes. Try again, and finish the consent in the browser." Short,
  says what happened and what to do. OK.
- UK "Спробувати ще раз" and "Notion не відповів за 2 хвилини. Спробуйте ще раз і завершіть згоду в браузері." Same
  meaning, no calque, matches the tone of the neighbouring `ntauth.err.*` texts. OK.
- Cancel reuses `common.cancel`, so it is translated the same as elsewhere. OK.
- "Try again" is the label already used by other rows (`crm.deal.retry`, `account.2fa.retry`, `gate.retry`), so it is
  consistent; the app also has "Retry" in some rows, which is a pre-existing mix, not new here.
- "consent" / "згоду" is a new word in the `ntauth.*` set (the denied error says access was cancelled, `ntauth.hint`
  says choose workspace and pages). It names what the Notion browser page asks for, so it is understandable; fine.

## Non-blocking notes

1. `docs/uk/live-tips.md` names the controls **Cancel** and **Try again** in English, while the Ukrainian UI shows
   "Скасувати" and "Спробувати ще раз". The same file already keeps **Reconnect** and **Disconnect** in English, so this
   follows the page's existing habit, but a user reading the Ukrainian UI will not find the English word. Suggest a
   follow-up to align the whole Notion paragraph with the UI labels (task under the same feature, not part of PB-297).
2. The docs EN paragraph now has one line longer than the others (`and offers **Try again**. When Notion stops...`).
   Cosmetic only.
3. `app/pb297_before.log` is an empty stray file in the diff. Not a design matter; the Reviewer or Integrator should
   drop it before the merge.
4. In the connected row during a running Reconnect, `status` still shows the green "Connected" label next to the spinner
   and Cancel, with the caption "Waiting for Notion in your browser…" below. Readable (the old workspace is still
   connected until the new answer), but "Connected" and a spinner together is slightly mixed. Not a blocker.
5. Disconnect deletes a hand-pasted integration key with one click and no confirmation, while the menu item has
   `role: .destructive`. Given the no-NSAlert rule an undo is not available; a follow-up could keep the pasted key
   and only forget the OAuth pair, or say in the menu label what is removed. Owner decision, not a blocker.
6. The menu mixes hiding and dimming: Create Pacenote's databases is dimmed while busy, Reconnect and Disconnect are
   hidden only when no workspace is connected (and then the menu does not exist), so in practice the menu is stable
   when connected. Fine.
7. Error state without a workspace: the primary "Connect with Notion" is enabled again and the secondary "Try again"
   sits below it, and both start the same connect. Two buttons for one action; acceptable, a follow-up could drop one.
8. Needs-reconnect state (existing, not from this diff): the `ntauth.reconnect` sentence shows in its own row with the
   primary Reconnect, again in the `line` in the danger colour, and as the short status label. Follow-up.
9. The Try again button sits on the same line as the error text. With the long UK error and a narrow Settings window
   the text wraps (it has `fixedSize(horizontal: false, vertical: true)`) and the button must not be squeezed or
   clipped. Code allows it (button has intrinsic width), to be confirmed visually.

## Release pass: look at

Release screenshots (light and dark, EN and UK, Roadbook and Broadsheet if the Settings page has both) must show:

1. Not connected: "Connect with Notion" primary, enabled and disabled (signed out).
2. Waiting: spinner, Cancel, disabled Connect, the caption "Waiting for Notion in your browser…" right-aligned and
   not overlapping the label column.
3. Timeout error: the danger-coloured text and "Try again" on one line; in the narrow window and with the UK text
   (longest) the text wraps and the button stays whole and aligned to the first baseline.
4. Connected with the workspace name: three-dot menu closed and open (Reconnect, Create Pacenote's databases, Manage
   access in Notion, Disconnect below the divider), and the menu during a running Reconnect (Reconnect and Disconnect
   still enabled per `can(...)`, Create databases dimmed).
5. Connected plus Reconnect running: spinner, the green "Connected" label, Cancel and the menu on one line, the row
   height does not jump when the caption appears.
6. The open menu: confirm "Disconnect" is not painted red (no red for actions) and that it sits below the divider.
7. Error state with no workspace (Connect and Try again together) and the needs-reconnect row (message shown more than
   once): check they do not look cluttered.
8. Contrast of the Cancel (tertiary) button in dark mode and a visible keyboard focus on Cancel, Try again and the
   three-dot menu.

## Verdict

Checked against `NotionConnectFlow.actions(connected:signedIn:)`: Cancel in every busy phase, Try again in failed,
Reconnect, Disconnect and Manage whenever a workspace is connected, Create databases only when not busy, Connect only
when not connected, not busy and signed in. This matches the table above.

States are clear, copy is short and correct in EN and UK, the row matches the other integration rows, and the owner
rules are kept. Nothing blocks approval; notes 1 and 3 are follow-ups.

Verdict: PASS
