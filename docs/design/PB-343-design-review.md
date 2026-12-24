# PB-343 design review (slow speech model notice)

Reviewed: code against spec, i18n EN/UK and owner UI rules. The gate has no screenshots for this task (native screens render only in the pre-release pass, L37), so this is a code review.

## Findings
- Layout: `SlowSpeechNotice` is a card (surface, radius m) with icon, semibold title, caption body and two buttons. It matches the existing banner and Components styles. Shown in the start banner (`.ready` state) and above the Speech model section.
- Buttons: `.pnSecondary` for "Use light", `.pnTertiary` for "Keep". Both are existing design-system styles (square per owner rule). Neither is red. Neither action is destructive.
- No NSAlert: the notice is inline. The buttons are disabled during a call, with the existing "after the call" caption.
- Color: the icon uses `PN.C.onMe`, the same attention color the Components pane already uses for "during call" text. No red, no new color.
- Copy: plain wording says what happens (transcript falls behind, nothing is lost) and what the light model costs (may be less accurate). EN and UK say the same. Placeholders {default}, {rtf}, {max}, {light} match in both files. No em dash. No personal names.
- Windows first-run text (`firstrun.speed.lag`) follows the W3 rule (no automatic downgrade, the transcript says how far behind it is). EN and UK agree.
- States: three body variants (behind, over, using) cover the fallback case. Long text wraps. The notice disappears after an answer because the choice is saved.

## Minor (not blocking)
- The icon `tortoise.fill` is new to the app. Check that it reads well at this size in both themes.
- The UK body strings are long. Check that they wrap cleanly in a narrow Settings window.

## Release pass: look at
- Start banner in `.ready` state with the notice above the "degraded" line: light and dark, EN and UK.
- Settings > Components: the notice at the top of the Speech model section, all three body variants (behind, over, using).
- Both buttons disabled during a call, with the "after the call" caption.
- The notice gone after "Keep" and after "Use light", and the light model download starting when it is not installed.
- Narrow window: long UK text and button row (no clipping).

Verdict: PASS
