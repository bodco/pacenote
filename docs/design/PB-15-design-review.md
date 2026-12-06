# PB-15 design review (after code): call analysis (A8 Analysis tab, A9 Analyse again, A10 bench)

Reviewer: Design. Scope: `CallAnalysisSectionView.swift` (Analysis tab, run switcher, Analyse again, local delete), the Settings switch "Analyze each call after it ends", en/uk keys. A10 (`spikes/m0/bench/call_analysis`) is a Python bench with no UI.

## Screenshots
No PB-15 gate folder or PNG exists under `~/code/Bodco/Pacenote/private/team/shots/` (Glob finds nothing), and the worktree has no analysis shots either, so there are no `diff/` images to judge. The review is code and copy only. Light/dark, narrow window, long names or long quotes in EN/UK are not visually verified. If the gate later produces diffs for the analysis shot fixture (`ShotMode.swift`), re-run this step.

Re-checked after fix round 1 (2f0e3228): it touches only the Python bench, its synthetic calls and docs EN/UK. No Swift or tips/ file changed, so no UI diff is expected. The shots folder is still empty.

Re-checked after fix round 2 (1c50cb65): it touches only `run.py`, the replay test and docs EN/UK (bench docs, no UI text). No Swift or tips/ file changed. The shots folder still has no PNG, so there is no `diff/` to judge.

Re-checked after A11 (b74fa8a2): it touches only CHANGELOG, docs EN/UK, `rules/whatsnew.yaml` and a docs pytest. No Swift or tips/ file changed, no shots folder exists, so there is no `diff/` to judge. The added text has no em dash.

## Checked in code and copy
- Square buttons: Copy and Delete analysis are `.buttonStyle(.link)`; the row toggles are `.plain`. No custom rounding, no capsules. OK.
- No NSAlert. Deleting an analysis uses the in-window `confirmationDialog`, the same pattern as the other local deletes in the app (call delete, custom block delete, project removal). Not an NSAlert. OK.
- No red for actions: the only `.destructive` role is on the confirm button of that dialog (system styling, same as every other delete confirm in the app). The Delete link, Analyse again and Copy are neutral. Status and hard flags are text only. OK, non-blocking.
- Plain wording: the job state line quotes only the AI's own words; "Only you see this analysis" is shown in release 1; percent only for a scored whole percent. Matches the spec.
- US example names: the analysis fixtures and prompt cases use no non-US names. OK.
- Long text and narrow window: rows are text in stored order, so they should wrap. Needs a screenshot to confirm the run switcher and the source line at narrow width.

## Verdict
Code and copy comply with the owner UI rules (square buttons, no NSAlert, no red for actions, US example names). No visual diffs exist, so no unexpected visual change can be raised. Approvable; the visual check stays a hand check for Bohdan.

Blocking: none.

Verdict: PASS
