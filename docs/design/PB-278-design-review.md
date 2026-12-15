# PB-278 design review (after code)

Scope: the "Dev" label on Home (`VariantBadge.swift`, `HomeWindow.swift`, `Volya/VolyaHome.swift`) and the one-time
"Your settings were copied" notice (`CarryOverRunner.announceIfNeeded`, i18n `carry.*`, `home.badge.a11y`).

## Evidence

The gate folder has no PB-278 screenshots. Native screens render only in the pre-release pass (owner rule L37), so
this is a review of the SwiftUI code, the i18n texts and the owner UI rules. A missing screenshot is not a blocker.
The code already has an appshot mode for the pass (`LT_SHOTS_ONLY=pb278`).

## Findings against the owner rules

| Rule | Result |
|---|---|
| No NSAlert | OK. The notice uses `MovePrompt` (Pacenote's own small window, square buttons), one button "OK". |
| Square buttons | OK for the notice. The badge is a label, not a button, so a capsule does not break the rule. See nit 1. |
| No red for actions | OK. The badge uses accent tint plus a primary-color outline. The notice has one neutral primary button. |
| US example names | OK. No personal names in the new texts or fixtures. |
| EN and UK | OK. `home.badge.a11y` and `carry.title/body/ok` exist in both files with the same meaning and the same `{count}` / `{badge}` placeholders. |
| Prod unchanged | OK. An empty badge draws nothing, so Prod's Home is the same as before. |
| Light and dark | OK by code. `Color.primary` and `accentColor.opacity(0.18)` adapt to both. Confirm in the screenshots. |
| Both Home styles | OK. The badge is placed beside the mark in the default header and in the Volya nav. |
| Accessibility | OK. The badge has a label ("Dev build", "Збірка Dev"). The text is 11 pt semibold, which is small but acceptable for a status tag. |

## Nits (not blocking)

1. The capsule shape is the one round control-like shape on Home, where the style uses square corners. Consider a
   2-4 pt radius rounded rectangle to match the chips. Decide in the release pass by looking at it.
2. `carry.body` is long (about 70 words). It is one message with one OK, so it is acceptable, but the UK text should
   be read in the window for wrapping and for the order "Сюди скопійовано елементів ... : {count}", which reads a
   little stiff. Suggested UK: "Сюди скопійовано {count} елементів з вашої попередньої папки Pacenote ...".
3. The badge text "Dev" comes from the variant file and is not translated. That is right for a product label.

## Release pass: look at

The release screenshots (`pb278-home-prod-<theme>`, `pb278-home-dev-<theme>`, `pb278-home-dev-680-<theme>`,
`pb278-home-dev-broadsheet-<theme>`) must show:

- Prod Home: no badge, header the same as before.
- Dev Home in the Volya style: "Dev" next to the mark, vertically centered with it, not touching the nav chips.
- Dev at the 680 pt minimum width: the badge does not push the nav chips to wrap or clip.
- Dev in the Broadsheet style: the badge sits well beside the mark.
- Light and dark: the outline and tint are readable in both.
- The "Your settings were copied" window (EN and UK): square OK button, no truncation of the long body, the title
  fits on one line, and it shows only once.

## Re-check after fix round 1

Fix round 1 (Dev data folder, failed items) adds one UI text, `carry.partial` (EN and UK, same `{count}`), appended to
the same window body when some items failed. Still one window, one square OK button, no red, no NSAlert. The window
text grows by one sentence, so the release pass must also look at the long case (body plus the partial line). The
gate folder still has no PB-278 screenshots, which is not a blocker.

## Verdict

Nothing blocks. The nits go to the release pass.

Verdict: PASS
