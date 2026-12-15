# PB-218 / PB-219 design review (Notion destinations)

Reviewer role: Design, after code. Method: code review (no screenshots in the gate; native screens render only in the
pre-release pass, owner rule L37). Checked: SwiftUI diff, i18n EN/UK, owner UI rules.

## Findings

- Square buttons: Refresh is `.pnTertiary`, Choose pages in Notion is `.pnSecondary`; no new rounded or system-styled
  buttons. OK.
- No NSAlert: results are shown as a line of text (`dest.note`: "Creating...", "Made a ... table", "already had") and
  errors as "Notion: ...". No modal. OK.
- No red for actions: no `danger` colour on the new controls. The page rows use the accent icon (`doc.badge.plus`),
  the notes use text2/text3. OK.
- Example names: no personal names in new texts or the CHANGELOG. OK.
- EN/UK parity: all 12 new `ntset.*` keys exist in both files with the same meaning; `ntauth.choice.note` changed in
  both. Texts use the plain "Pacenote writes into a Notion table (a database)" wording. OK.
- Picker states are covered in code: databases present, only pages (explanation line plus pages list), nothing shared
  (explanation), search with no match (old text), loading (spinner, also beside the field). Long page titles are
  `lineLimit(1)`; the explanation texts use `fixedSize` so they wrap. OK.
- Accessibility: the icon-only Refresh has an `accessibilityLabel` and a tooltip. OK.
- Picking a page writes into the user's Notion (creates a table). The section header "Pages: pick one to make a table
  in it" and the row tooltip say so before the click, and the result is stated after it. Acceptable.

### Re-check after the later commits (Tasks picker, choice text)

- Settings > Notion Tasks now uses the same page-aware pop-up as the meetings database (`.pnSecondary` square button,
  spinner beside it, result line below in text3). Consistent with the meetings picker. OK.
- `NotionSeesLine` gained the "not shared" note under the Check button; the Check button there has no explicit style
  (old code, not from this task). Non-blocking.
- Choice text no longer names an outside product; no em dash in the added lines. OK.

### Non-blocking notes (follow-ups, not blockers)

- `ntset.noDbMatch` (UK) still contains the English "Find again" (old text, not from this task).
- The result line sits in the Advanced > Databases section with `lineLimit(2)` and a muted colour; a long page name can
  be cut. Consider a stronger colour for success in a later polish task.
- The popover is now 320 wide with a 200 high list and a footer note; check it does not look cramped.

## Release pass: look at

1. Picker popover with databases and pages: pages block below, header text, accent icon, order.
2. Picker with only pages: the "Pacenote writes into a Notion table" line above the pages.
3. Picker with nothing shared: the "sees nothing" text, Refresh and Choose pages in Notion buttons.
4. The "not shared" note with the Choose pages button (OAuth) and the key variant text, light and dark, EN and UK.
5. After picking a page: spinner and "Creating a ... table", then the "Made a ... table" line; long page title.
6. Narrow Settings window: the Notion line with the check button plus the note wraps without clipping.
7. Connect choice screen: "{n} databases and pages" text.

Verdict: PASS
