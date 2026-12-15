# PB-218 / PB-219 QA report (independent)

Scope: Notion destination pickers. PB-218: a page that is not a database is offered and gets a table. PB-219: the list reloads on open, Refresh, "Choose pages in Notion".
Judged from the task text and `git diff main...HEAD` only. Tested at branch HEAD 566a0905.

## Finding (blocks)
1. **PB-218 AC1, Tasks.** `NotionTasksSettings.swift` `databasePicker` (Settings > Notion, under Advanced like `NotionDBRow`; shown when Tasks is on and Notion is connected) still lists `kind == "data_source"` only: no pages, no Refresh, no not-shared note. `NotionDBRow(kind: "tasks")` a few rows above is page-aware, so the person can reach the new behavior, but the Tasks section's own Database picker is the one next to the Tasks toggle and shows an empty list for a pages-only workspace. AC1 names Tasks, so this is a gap (severity moderate, the same pane has a working path). Test `test_tasks_section_database_picker_does_not_hide_pages` FAILS on the branch. Fix for Dev: use the page-aware picker (`NotionDBSearchPopover`, kind "tasks") there.

Checked and clean: grep of `data_source"` over all of `app/Sources/LiveTips` finds only the search itself, `NotionSetup.swift:248` (the Meetings view, which lists pages separately), `SettingsView.swift:2003` (a count line) and the Tasks picker above. `NotionWorkspaceSetup.run` applies only `toCreate` kinds and never replaces a chosen id, so Choose pages in Notion keeps destinations.

## Checks run

| Check | Result |
|---|---|
| `python -I -m pytest tools/tests/test_pb218_pb219_notion_qa.py` (13 tests) | 12 passed, 1 failed (the Tasks finding above) |
| Swift build + CoreChecks, `mac_build.py app . --steps swift,core` | RC 0: `core checks: 33162 passed, 0 failed` (includes the dev pb218/pb219 checks) |
| Same checks against `main` (old picker) | the guards the tests forbid exist on main (`dest.items.isEmpty && !dest.busy` in NotionTargets, `dest.items.isEmpty && model.notionConnected` in NotionTasksSettings), and `NotionNotSharedNote` / `ntset.choosePages` are absent, so the tests fail there. Checked by `git show main:...` grep, not by a full run on a main checkout. |
| Browser / GUI | not run (L33, L38) |

## Cause of the stale list (PB-219), confirmed from the diff
`NotionDestinationModel.shared` loaded once. Every automatic load was guarded by "never searched" or "items empty" (NotionDBRow button, NotionTasksSection.onAppear, SettingsView.onAppear, NotionSeesLine.onAppear), and a reconnect always searched. So a page shared later never showed until reconnect. The branch replaces the guards with `reloadIfStale()` (reload unless busy or loaded under 3 s ago).

## Edge-case matrix

| Case | How checked | Result |
|---|---|---|
| macOS 14.4+, binary built on newer macOS | code read: new UI uses only SwiftUI APIs already used in these files (`Button`, `popover`, `arrow.clockwise` SF Symbol, `doc.badge.plus` already used before). No new `#available`-needing API seen. | ok |
| Fresh install | code read: no stored destinations; picker shows pages/empty state; `claim()` offers choice when pages shared | ok |
| Update over old version | no migration: only runtime view logic and new i18n keys; stored ids untouched | ok |
| Start from DMG / Downloads / translocation | not affected (no path logic touched) | n/a |
| Permission not given | Notion side: unshared page cannot appear; `NotionNotSharedNote` says so (EN/UK key test) and offers Choose pages | ok |
| No network | code read: `find()` keeps the old list and shows `Notion: <error>`; `createTable` stops on a failed children read (`try`, test `test_create_table_does_not_duplicate_on_a_failed_read`), so no duplicate table | ok |
| No project / empty calendar | not affected | n/a |
| Volya build | the Notion views are shared; no variant branch touched; not run | not verified |
| Not OAuth (pasted key) | `NotionNotSharedNote` shows the manual hint (`ntset.notShared.key`) instead of a connect button | ok |
| Choose pages keeps destinations | test `test_choose_pages_keeps_stored_destinations`: `claim()` assigns no stored id; it only offers a choice or `setUp()` which fills missing ones | ok |
| Schema | test: the table is built by `NotionBlueprint.databaseBody` (same as Connect), no `createMeetings` second path in `createTable` | ok |
| Onboarding Connect your tools | after Connect, `choiceCount` now counts pages, so a pages-only workspace shows the choice (Create them for me / Pick in Settings) instead of silently setting up; the picker itself is in Settings | ok, see note 2 |
| i18n EN/UK, docs, CHANGELOG | tests: 11 new keys in both files with equal placeholders, all literal keys of the touched files resolve, docs EN and UK and CHANGELOG mention Choose pages, no em dash in added lines (checked by code point) | ok |

## Observations (not blocking)
0. `ntauth.choice.body` still says "use the databases you shared" while the count now includes pages. Copy lag, polish.
1. `HStack` in SettingsView shows `dest.note` with `lineLimit(2)` next to two buttons. The "Made a ... table inside the page" text (about 110 characters) may be truncated in a narrow window. The same note is not shown inside the row popover itself. Polish, follow-up.
2. Onboarding's "Connect your tools" has no picker of its own: the pick path opens Settings. Acceptance 1 is met through the choice offer and Settings. If the owner wants the picker inside onboarding, that is a follow-up.
3. Meetings still has two table schemas in the code: the older `NotionAPI.createMeetings` (the compact view "Create here") and the Blueprint schema (the new picker). Pre-existing; the new path uses the Connect schema as required.
4. The 3 s freshness window means a second open within 3 s does not reload; Refresh covers it.

## Not testable here
Real Notion API behavior (page creation rights, search results), popover layout, the OAuth round trip. Need the Mac gate and a manual run with a workspace that has only a page.

The matrix rows are green; the open item is Finding 1 (Tasks picker). Three tests (keeps destinations, literal keys, no em dash) are invariants that pass on main too. On main the guard and symbol tests fail by the grep evidence above (not a full run); the Tasks test fails on main and on the branch. Volya build: no variant conditionals in NotionTargets, NotionSetup, NotionAuth (grep), views not run. Also non-blocking for the fix round: `ntauth.choice.body` (EN and UK) still speaks of databases only, and it is the text a pages-only person sees in onboarding.

## Re-check at 758d415b (Finding 1 closed)
- The Tasks section `databasePicker` now uses `NotionDBSearchPopover(kind: "tasks")` (pages, Refresh, not-shared note, `reloadIfStale` on open). The Tasks test failed on the earlier head and the old picker, and passes now.
- `python -I -m pytest tools/tests/test_pb218_pb219_notion_qa.py`: 13 passed.
- `mac_build.py app . --steps swift,core`: RC 0, `core checks: 33162 passed, 0 failed`.
- `ntauth.choice.body` now mentions pages (the copy note above is closed).
- The earlier "Verdict: CHANGES" is superseded by this re-check.

Verdict: PASS
