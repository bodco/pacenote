# PB-274 design review (battery mode, UI timers)

Reviewer role: Design, after code. Method: code review against the owner UI rules. The gate has no screenshots for
PB-274 (`team/shots/` holds no folder for this task), so nothing was judged visually. A missing screenshot is not a blocker.

## What the diff changes for the user

- No new screen, control, dialog, label or icon. No SwiftUI layout change.
- Behavior only: periodic refresh of Home, Settings, Meeting Sheet, Get ready and the upcoming call page pauses while
  hidden or covered, runs 5x slower on battery; the menu bar poll runs every 10 s on battery with the panel closed and no call.
- Text changes are limited to log lines (`app.log`, recorder log), docs EN/UK and the CHANGELOG entry.

## Owner UI rules

- Square buttons: no button touched.
- No NSAlert: none added (`PowerWatch`, `MenuBar` changes contain no alert or sheet).
- No red for actions: no color touched.
- US example names only: the new docs and fixtures use no personal names.
- No em dash in the diff texts (docs, CHANGELOG, comments checked by reading).

## Observations (not blocking)

1. Menu bar status can lag up to 10 s on battery when a call is started from outside the app. The docs say so
   explicitly. Opening the panel re-arms the 2 s poll at once (`statusItemClicked`), so the user-visible effect is small.
2. A window that was hidden "catches up once" when shown again. If a refresh is slow, the user may see the old content
   for a moment. Acceptable; no spinner or new state is requested.
3. The CHANGELOG entry is long for one bullet. Wording is plain and user-facing; consider trimming later, not now.

## Release pass: look at

- Menu bar icon and panel on battery with no call: the panel opens and shows a current status immediately.
- Home and the upcoming call page after being covered and shown again on battery: content is current within a moment,
  no flicker, no empty state.
- Start a call from the calendar banner while on battery: Start call shows "Starting..." at once (PB-ref in docs), the
  menu bar clock and recording state appear without a 10 s wait.
- Light and dark, EN and UK: nothing should differ from the previous release; any pixel diff is a bug.

Verdict: PASS
