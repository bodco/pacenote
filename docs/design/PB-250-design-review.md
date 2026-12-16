# PB-250 design review (after code)

Scope: call modes by call type. UI surface: the tips window menu (Call type block), nothing else is drawn.
Gate screenshots: none for this task (no PB-250 folder in `private/team/shots/`). Native/WebView screens render only
in the pre-release pass (L37), so this review reads the code (`tips.js`, `tips.css`), the i18n texts and the docs
against the owner UI rules. A missing screenshot is not a blocker.

## Owner rules
- Square buttons: no new button style; the six types are plain `.menu button` rows. OK.
- No NSAlert / modal: the change is a menu pick plus a reset row. OK.
- No red for actions: no colour added; the hover reuses `--accent-fill`. OK.
- US example names only: none in the texts, docs or tests touched. OK.
- No em dash in the diff texts (EN, UK, docs, CHANGELOG). OK.

## Findings
1. Menu structure is sound: header row "Call type · <current mode>", six types each with the mode they give, a tick
   on the current type, "Reset to the type from the calendar" only when the pick is kept for the series, a separator.
   Nothing is shown until the engine reports the type (no empty or wrong block). Good empty state.
2. EN and UK strings are mirrored and the six kinds match the docs table.
3. Long text / narrow window: rows like "Дзвінок з клієнтом · лише коли питають вас" are about 40 characters in a
   `min-width:240px` menu with `justify-content:space-between` and an empty `<kbd>`. The menu grows to the widest row
   (position fixed, right 10px), so in a narrow window it may exceed the window or wrap. Not blocking, check at release.
4. Resolved: `.sep-label` now uses the existing `var(--text-3)` muted token (as `.status` and `.timer.paused` do), so the
   header row follows the theme.
5. Nit: the tick is a text glyph in front of the label, so ticked and unticked rows do not align. Acceptable; a
   fixed-width tick column would be cleaner.
6. UX risk (non-blocking): in listener and quiet modes the window shows fewer or no tips, and only the menu says why.
   A user may read silence as a fault. Follow-up task: a small mode chip or one-line hint in the status area. Not in the spec.
7. Mode names in the menu match the docs table and the CHANGELOG entry.

## Release pass: look at
- Menu open in a live call of each type: client call (full), client stand-up (listener), 1:1 (quiet): header text,
  tick on the right row, no Reset row until a pick is made, Reset row after a pick.
- Menu before the engine reports the type (first seconds of a call): no Call type block, no double separator.
- Same in UK, long labels, narrow window and large text: no clipping outside the window.
- Light and dark theme, both styles (Roadbook / Broadsheet): the header label is readable, hover colour on the rows.
- Quiet mode: speech card, agenda and HELP NOW still visible; check the silence is understandable.
- Keyboard: Tab and arrows reach the type rows, Enter picks, the menu closes after a pick.

## Verdict
No blocking findings. Fix round 2 (recorder cards held in listener and quiet modes, HELP NOW and the presentation handoff kept) draws no new UI. Items 3, 5, 6 are follow-ups or release-pass checks. No reference screenshot change to approve.

Verdict: PASS
