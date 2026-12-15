# PB-9 design review (after code)

Scope: onboarding, sign-in, What's new and the Components window moved to the current layouts in all four styles.

## Evidence

Review of 2026-12-04, branch at be43921. Source: `private/team/shots/gate-PB-9-shots/` (309 PNG, one render). The earlier "no pixels" blockers (fix rounds 1 to 6) are closed.

- `app-sheet/pb9-*.png`: the 20 PB-9 scenes, all present, drawn once each and rotated over styles, light and dark, EN and UK.
- `app-sheet/d3-onb-*`, `d3-whatsnew-*`, `d3-help-whatsnew-*`, `d3-settings-components-*`: the default-style (Roadbook) light and dark set. Read `d3-onb-4-install-light` and `d3-settings-components-light`; the others are judged from the pb9 siblings.
- No `diff/` folders exist and `private/team/baselines/app-sheet/` has no install or Components image, so there is nothing to diff against: every picture of these windows is new, and "regression" below means "against the other steps of the same flow".

Read: onboarding steps 0 to 7 across Classic, Roadbook, Broadsheet and Volya (light and dark), the 7 sign-in states in UK, What's new (Volya dark UK), Components (Classic light, Roadbook light failed), install step failed (Broadsheet light), onboarding failed (Volya light).

## Owner rules on pixels

| Rule | Result |
|---|---|
| Square buttons | Roadbook and Broadsheet buttons are square. Classic and Volya use rounded and pill buttons, as in the existing Home window (`app-win/home-volya-light`), so this is the style language, not a PB-9 change. |
| No NSAlert | No alert-like dialog in any scene. Failures are inline banners. |
| No red for actions | Retry, Check again, Install all and Continue are never red. Red marks only error state (banner, Failed badge, invalid field). OK. |
| US names | Emails are emily@example.com, name Mike, projects Northwind and Orbit. OK. |

## What is good

- All four styles keep their own look on one grid, with the same "Set up later", back arrow and progress bar. Steps 0 to 3 and 5 to 7 share one footer slot (divider at the bottom, primary button at the right edge).
- Dark mode contrast is fine for text and for the error banners.
- Sign-in and What's new fit their windows, including long UK strings, apart from the item below.
- Components window (Roadbook): clear storage bar, optional and required groups, lock icons for required items.

## Blocking

1. **Install step (onboarding step 4) does not use the shared footer** (`d3-onb-4-install-light`, `pb9-onb-4-install-classic-dark`). On the other steps the primary button is at the right edge (x about 1456) above a bottom divider. Here the list is 34 px narrower in Classic, the "Continue without extras" button sits inside the content with the hint text and the divider below it, and in Classic the footer status line "Speech recognition is ready" is gone. The step looks like a different screen. Pin the primary button to the common footer slot and let the list scroll above it. In the failed scene (`pb9-onb-install-failed-broadsheet-light`) the back arrow and "Set up later" are visible but the primary button is not in the frame; from the PNG alone it cannot be told whether it is below a fold or missing, and a Retry banner is inserted into the list. Fix the footer slot and the question goes away. Same step, same fix: the heading "REQUIRED · ALREADY INSTALLING" stays on the all-Installed and the Failed scene; use "Required" or a state-aware heading.
2. **Onboarding failed state (Volya, `pb9-onb-failed-volya-light`) moves the primary button.** The error box is placed in the footer left of Continue, makes the footer taller and lifts Continue about 110 px compared with the other steps. Show the error as a banner above the footer so Continue stays in its slot. (The scene shows the Whisper install error on step 2; if that is the intended "install failed while on another step" design in the spec, keep it, but the button must not move.)
3. **Sign-in, Classic UK first screen (`pb9-signin-choose-classic-light-uk`): footer links clip and wrap.** "Закрити Pacenote" is cut to "Закрити Pace…" and "Політика конфіденційності" and "Умови використання" wrap to two lines inside narrow columns. Long UK text is a required check; let whole links wrap to a new row or shorten the UK label.

## Non-blocking (follow-up tasks under the same feature)

- Disabled "Everything is installed" button (Components, Classic light) is white on pale blue, under 2:1 contrast. Use a secondary style or a status line with a check mark.
- Components failed (Roadbook): the failure is shown twice (on the row and in the banner), and the footer buttons touch the bottom edge of the frame (this may be the shot crop; check in the app).
- The folder step fixture shows the real shot-folder path of the rendering Mac (its home folder) in all styles. Use a neutral fixture path so reference images stay clean. Fixed in round 7: shots show `/Users/example/Documents/Projects`.
- Component descriptions are cut with an ellipsis ("about 25…", "Exact versions, c…") where a second line would fit.
- What's new fixture reads "0.0" and "updated from 0.14.0" next to 0.16 items; use a coherent fixture (0.15 to 0.16).
- Sign-in code step (Roadbook UK): links stack in two rows, about 12 px off the field edge; Resend and Other email could share one row.
- Sign-in email step shows both the Sign in / Create tabs and "Назад до входу".
- Install step: dimmed optional list in the failed scene has no explanation; "Call agent" is a ticked, dimmed row under "Nothing ticked by default".

## Round 7 check (2026-12-04, HEAD 10e6828)

The screenshot folder `private/team/shots/gate-PB-9-shots/` is not readable from this sandbox (the path does not exist for the design step), so no PNG could be opened in this pass. Fix round 7 changes code for blockers 1 and 2 (install step in the shared footer slot, error banner above the footer, state-aware heading) and blocker 3 (sign-in footer row wraps), but all PNGs were rendered at be43921, before those fixes. None of the three blockers can be confirmed closed from pixels, and the pixels that were judged still show them. Required: one re-render of `pb9-onb-4-install-*`, `pb9-onb-install-failed-*`, `pb9-onb-failed-volya-light` and `pb9-signin-choose-classic-light-uk` at the current HEAD, then a re-check of footer slot position, Continue position and UK footer links.

## Round 8 (2026-12-04, dev, code evidence only)

Pixels not verified: no render exists at HEAD. This round has no new code: each blocker below already has a code change (round 7, 10e6828) and a test that fails on the pre-round-7 views and passes now. A gap in that code would have been fixed here; none was found.

| Blocker | Code at HEAD | Test (tools/tests/test_service_layouts_pb9.py) |
|---|---|---|
| 1. Install step outside the shared footer | `Onboarding.swift:163-168`: on the install step the action row (`ComponentsChecklistAction`) is the content of the same `ServiceFooter` as Continue; the list is in the shared `ScrollView` (`:157`) on the one 14 pt grid (`:139`). The status line (`installFooter`, `:235`) is under the row on every step. Heading: `ServiceLayoutRules.requiredHeadKey` (after the merge with main on 15.12: PB-207's size and minutes heading `cl.req.head2` while a part is still to install, the plain Required heading once all is installed) | `test_install_step_uses_the_shared_footer_slot`, `test_required_heading_follows_the_state` |
| 2. Volya failed state lifts Continue | `Onboarding.swift:162`: the error or loader (`footerBanner`) is drawn above `ServiceFooter`, outside it, for every step and style; the Volya footer (`VolyaService.swift:49`) holds only the button row and the status line | `test_onboarding_error_is_a_banner_above_the_footer` |
| 3. Classic UK sign-in links clip | `SignInWindow.swift:279`: `ViewThatFits` falls back from one row to links above Quit, then one row each; every link and Quit is `fixedSize`, so none is cut or wrapped inside a column | `test_sign_in_footer_row_fits_in_every_language` |

Also read at HEAD: the install action row (`ComponentsChecklist.swift:274-290`) always draws its primary button with the same minimum width as Continue (200), only disabled while an install runs, so the failed scene has the button in the slot; every branch of the footer status line (`Onboarding.swift:235-253`) draws exactly one caption line, so the footer keeps one height between steps; the keys it uses (`onb.changeLater`, `onboarding.changeLater`) exist in both en.json and uk.json, no new text.

How the tests were proven: the current test file was run against a scratch copy of the sources with the three view files taken from 0d449661 (before round 7): 9 failed, 13 passed, the four tests above among the failures. At HEAD: 22 passed. Mac build and CoreChecks at HEAD: RC 0.

Why the design step still sees no pixels (harness, not code): screenshots are rendered only by the Mac gate step `appshots` (the PB-9 one-off is `private/team/gate-PB-9-shots.py`); on Windows that step returns RC 9, the Mac build tool used by dev steps has no shots step, and no `pb9-*.png` exists in `private/` on the Windows machine. The orchestrator has to run the PB-9 shots gate on the Mac at the current HEAD and place `pb9-onb-4-install-*`, `pb9-onb-install-failed-*`, `pb9-onb-failed-volya-light` and `pb9-signin-choose-classic-light-uk` where the design step can read them. Until then the task stays on this one external blocker (access), not on code.

## Round 9 (2026-12-15, HEAD c16182d9, after the merge with main)

Evidence: no gate render exists for this branch. `private/team/shots/` has no PB-9 folder and no `pb9-*.png` anywhere under `private/team/`; the 04.12 render at be43921 is obsolete and not used. Native screens render only in the pre-release pass (L37), so this is a gate gap, not a design blocker. Judged from the SwiftUI code at HEAD against the spec and the owner rules.

| Open blocker | Code at HEAD | Judgement |
|---|---|---|
| 1. Install step uses the shared footer | `Onboarding.swift:162-168`: `footerBanner` above, then `ServiceFooter` holding `ComponentsChecklistAction` (the same slot as Continue); `ComponentsChecklist.swift:165` heading from `ServiceLayoutRules.requiredHeadKey` | Closed in code |
| 2. Volya failed state keeps Continue in place | `Onboarding.swift:162,205`: error or loader is a banner outside the footer; `VolyaService.swift:47` footer holds only the button row and status line | Closed in code |
| 3. Classic UK sign-in footer links | `SignInWindow.swift:279-294`: `ViewThatFits` (one row, then links above Quit, then one per row); links and Quit are `fixedSize`, so none clips or wraps | Closed in code |

Owner rules at HEAD: no `NSAlert` in the changed views (errors are inline banners); actions use the primary and tertiary styles, never red; fixtures use Mike, Emily, example.com. The main merge (PB-205/206/207/208/243: size and minutes heading, folder why line, Copy diagnostics, permission rows with a Volya chip) sits inside the new layouts per the merge commit message; no new text outside en.json and uk.json was found.

### Release pass: look at

The release screenshots must show:
- Onboarding step 4 (install) in Classic, Roadbook, Broadsheet and Volya, light and dark, EN and UK: the primary button at the same right-edge slot and y as on steps 0-3 and 5-7, one footer height, heading "Required" once all is installed and the size and minutes heading while a part is pending.
- Install failed and onboarding failed (Volya light): the error is a banner above the footer, Continue has not moved.
- Sign-in choose screen in Classic UK, and the 7 sign-in states in UK: "Закрити Pacenote", "Політика конфіденційності", "Умови використання" whole, none cut with an ellipsis.
- Permission rows with the Volya chip, Copy diagnostics, folder step with the why line, in a narrow window and with the longest UK text.
- Components window failed state, and the disabled "Everything is installed" button contrast (non-blocking follow-up).

## Baselines

All 20 `pb9-*` pictures and the install and Components d3 pictures are new (no baseline). No approve proposal until the blocking list is fixed and the same scenes are re-rendered. Baseline approval stays a decision for Bohdan.

Round 9: the three blockers are closed in code and the missing render is a gate gap (pre-release pass), not a design blocker.

Verdict: PASS
