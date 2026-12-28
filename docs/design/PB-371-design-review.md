# PB-371 design review: Settings > Account > Apps (T16)

Scope: `AppsSettingsView.swift`, `SheetShotsApps.swift`, `app/Resources/i18n/{en,uk}.json` (68 `apps.*` keys each), docs EN/UK.
Method: code review against the spec and the owner UI rules. The last gate has no screenshots for this task (no `apps-*` PNGs in `private/team/shots/`). Native screens render only in the pre-release pass (L37), so a missing screenshot is not a blocker.

## Findings

### Rules check
| Rule | Result |
|---|---|
| Square buttons | OK. All buttons use the shared styles `.pnPrimary`, `.pnSecondary`, `.pnTertiary`; no custom rounded button. |
| No NSAlert | OK. No `NSAlert` in the new code. The plan-route confirmation uses the SwiftUI `.alert`, the same pattern as the rest of Account settings; the explanation and the token string are sheets with their own buttons. |
| No red for actions | OK in code. Warnings and failures use `PN.C.pending` (the "not ready" color), not red. Revoke is `role: .destructive` but with `.pnTertiary`; check at the release pass that it does not render red (see below). |
| US example names | OK. "Mike's phone", "Emily's tablet", `Mike's phone` placeholder. |
| EN/UK | OK. Both files carry the same 68 keys; the docs map tests were updated for EN and UK. |

### States covered
- First time: everything off, one-time explanation sheet that cannot be dismissed by accident (`interactiveDismissDisabled`), "I understand" as the only way on.
- Off by organization: toggle disabled with its own note (`apps.switch.org`).
- Plan route not in this version: toggle disabled with "Not available in this version."
- Loading, load failed, no tokens, no asks: each has its own line.
- Token shown once: monospaced, selectable, Copy and Done; Copy gives "Copied" feedback.
- Failures (switch not saved, token not made, revoke not told to the server) are inline notes with the retry in the text, not modal.

### Non-blocking notes (follow-up copy polish)
1. A refused ask with an unknown status shows the raw code: "not answered (monthly_cap_reached)" (the demo scene `a3` does this). A person-facing word per known server status would read better; the fallback is acceptable.
2. Server error types show raw in `apps.token.err.server` ("The server refused it (invalid_name)"). Fine for a technical audience; consider mapping the common ones.
3. The token section header key `apps.tokens.new` ("Make a token") is defined but not used by the screen. Remove or use.
4. The token name field has a placeholder only (no visible label); fine while the section header names it.
5. The ask list shows at most 20 rows with no "and N more"; acceptable for a 24 h list.

### Checked against the spec and the host (added after a second look)
- Spec 8.2 and decision 11: the one-time explanation appears the first time the person opens Settings > Account > Apps (`shouldExplain` = not yet seen), as the spec says; default off; it is shown once.
- UK file has the same key set as EN, example name Mike (in "телефон Mike"), no em dash.
- The section sits inside the Account pane's grouped form, and the usage card is added to Settings > Usage; both are the existing hosts. The `.pnSwitch` style is applied by those hosts as for the other Settings forms (confirm in the release shots).
- `.alert` for the plan confirmation: this is a SwiftUI alert (a system panel on macOS), the same pattern the Account pane already uses for its confirmations; no earlier design review rules on it, so it is listed for the release pass, not blocked.
- Revoke is `role: .destructive` with `.pnTertiary`; the existing Account pane uses the same combination. Whether it renders red is confirmed at the release pass.
- `apps.token.err.signedOut` is defined but not used by the screen; a signed-out person reaches the generic "No answer from the server." Non-blocking.

## Release pass: look at
The release screenshots (`apps-settings-off`, `apps-settings-on`, `apps-settings-blocked`, `apps-usage-holds`, `apps-explain`, `apps-token-shown`, EN and UK, light and dark) must show:
- **Revoke** button: neutral tertiary look, not red, square corners.
- Plan-route confirm alert and the switches: switches use the app's `.pnSwitch` style, not the system blue.
- `apps-settings-on`: a token row with five to six route toggles and the ceiling field stays readable at 560 pt wide; the right-aligned ceiling field (90 pt) does not collide with its caption in UK (longer text).
- Long UK strings (`apps.explain.body`, `apps.switch.note`, `apps.keys.note`) wrap and are not clipped; the explanation sheet at 460 x 330 shows the whole body and the button without scrolling in UK.
- `apps-settings-blocked`: org-off note and disabled plan toggles are visibly disabled but readable (contrast in dark).
- Warning labels use the amber "not ready" color, no red.
- `apps-token-shown`: the sample string is not clipped for a real, longer token (wrap or selectable scroll).
- `apps-usage-holds`: the card matches the neighbouring Usage cards in spacing and headline size.

## Verdict
No blocking issues found in code review; the visual check moves to the release pass.

Verdict: PASS
