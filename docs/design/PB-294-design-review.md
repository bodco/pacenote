# PB-294 design review: Windows tips window (no dead controls)

Reviewer role: Design. Branch `team/PB-294-win-tips-window`, first reviewed at commit 6fea36d9, last re-reviewed at HEAD
3285dcc6 (see the "Re-review 2026-12-18" sections). The Findings below are current to that HEAD; the failed-engine
toast (EN and UK, with log file names) is described in the re-review for efc629f5 and is an error state, not main path.

## What was reviewed

- No screenshots exist for this task: `~/work/Bodco/Pacenote/qa/win-1712/` is missing and `private/team/shots/` holds no
  PNG for it. Native and tips-window screens render only in the pre-release pass (L37). A missing screenshot is not a
  blocker; see "Release pass: look at".
- Code: `app/Resources/tips/tips.js` (`platformLimits`), `win/app/src-tauri/src/tips.rs` (prefs, hide lists, no-key
  line, geometry), `CHANGELOG.md`, `docs/en/windows.md`, `docs/uk/windows.md`.
- Rules checked: tokens (`app/Resources/tips/tokens.css`), square buttons, no native alert, no red for actions, US
  example names, plain short EN and UK texts, no developer-facing text on the main path.

## Re-review after review r1 (commit ce6eece7)
The r1 fix changed only a stricter End call check in `tips-window.test.js` and the parity rows B4 and B5 (now honest
that the `tips.rs` tests and a live Windows call have not run). No UI, token, text or state changed, so the findings
below stand. The gate screenshot folder was not readable from this session either; the verdict rests on code, texts and
the owner rules, and the release pass list below covers what screenshots must show.

## Re-review 2026-12-18 (HEAD ad9a82ed)
- `git diff --stat ce6eece7..HEAD` shows only this review doc: no UI, token, text or state change since r1.
- Screenshots: `private/team/shots/` has no PNG and `qa/win-1712/` does not exist (also not under the Drive path).
  Not a blocker (L37); the release pass list below stands.
- Hide lists: the `UNSUPPORTED_HIDE` ids (`#homeBtn`, `#recCtl`, `#briefBar`, `#projBar`) exist in `index.html`. Every
  name in `UNSUPPORTED_ACTS` and `UNSUPPORTED_MENU` was checked by grep against `tips.js`: all are present, so no typo
  leaves a visible dead button. The `tips.rs` test that does the same has not run here (Rust not verified).
- Warning toast: `.toast.warn` uses `var(--k-onme)`, an orange-brown token: `#9A4600` in the light theme, `#FFB340` in
  the dark one. Not red; a toast is not an action anyway.
- `NEEDS-PB-294.md` is in the branch diff, although it says "scratch, do not commit". Non-blocking: drop it before
  merge and move the PB-295 `uiLang` dependency to the board as a tracked follow-up.

## Re-review 2026-12-18 (HEAD 94937377, after merging main)
- `git diff ad9a82ed..HEAD` for `app/Resources/tips/` and `win/app/src-tauri/src/tips.rs`: empty. The tips window UI,
  tokens, texts and states are unchanged; the rest of the diff is main merged in (PB-292, PB-295, PB-297, PB-284).
- PB-295 is now in the branch: `App.tsx` sends `uiLang: lang` to `pn_call_start`, so non-blocking note 1 below is
  resolved (the UK no-key line and UK page texts now follow the interface language).
- Screenshots: still none in `private/team/shots/` and no `qa/win-1712/`. Not a blocker (L37).

## Re-review 2026-12-18 (HEAD b2eeea74)
- `git diff 94937377..HEAD --stat` shows only this review doc. UI, tokens, texts and states are unchanged.
- Screenshots: `private/team/shots/` still holds no PNG and `qa/win-1712/` does not exist. Not a blocker (L37); the
  release pass list below stands. A listing of `private/team/shots/` without an extension filter is also empty.
- `win/app/src-tauri/src/lib.rs` (+88 lines) reviewed for the first time: the window title stays "Pacenote tips"; the
  window flags come from `tips::SPEC`; a failed build goes to stderr only, not to the user; the no-key line comes from
  `tips::no_key_line` (EN and UK texts verified in `tips.rs`) and is shown as a page toast, not a native dialog. The other
  new code (thread events, geometry save and restore) has no visible text. Nothing developer-facing on the main path.

- HELP NOW reaches the no-key line on both routes: the button posts `help`, which `tips.rs` maps to `Action::Ask("sos")`,
  and Ctrl+Alt+H calls `LiveTips.help()` in the page (`hotkeys.rs`), so it posts the same `help`. `Ask` and `Thread` are
  guarded by `no_engine_reply` (named `no_engine_line` before r5), so no dead control in the no-key state.
- Follow-up (non-blocking): `start_engine` returns `None` also when the key store errors or the engine fails to spawn,
  so a user who has a key could read "Tips need a Claude API key". Rare; distinguish the cases in a later chore. Resolved in r5: `no_engine_reply` tells no key from a failed engine.

## Re-review 2026-12-18 (HEAD 24bca36a)
- `git diff b2eeea74..HEAD` for `win/`, `app/Resources/tips/` and both `windows.md` docs is empty. The only
  task-related change is a page test in `tips-window.test.js` that pins the toast and the thread hooks the shell calls
  (checks the no-key text shows in the existing `#toast`); no UI, token, text or state change.
- Screenshots: no PNG under `private/team/shots/` for this task and no `qa/win-1712/`. Not a blocker (L37); the release
  pass list below stands.

## Re-review 2026-12-18 (HEAD efc629f5)
- Screenshots: still none in `private/team/shots/` for this task and no `qa/win-1712/`. Not a blocker (L37).
- New since 24bca36a (task-related): `tips.rs` now tells "no key" from "engine failed" (`no_engine_reply`), which also
  answers the earlier follow-up (a user with a key no longer reads "Tips need a Claude API key"). `windows.md` EN and UK
  match and say the same.
- New text, shown as the same warn toast (not red, not native, 20 s so the long line can be read):
  - EN: "Tips are not running for this call. The reason is in logs\window.log and logs\tips-engine.log."
  - UK: "Підказки для цього дзвінка не працюють. Причина в logs\window.log і logs\tips-engine.log."
  Plain and honest, and it is an error state, not the main path, so it does not block. Two non-blocking notes: (1) file
  paths in a user toast are developer-facing; a later chore could say "Restart the call; if it repeats, send the
  logs" and keep the paths in the doc; (2) the page test pins the no-key text only, not this line, so a typo in it
  would not be caught on the page side (the Rust test covers it).
- `NEEDS-PB-294.md` is still in the diff and still says "do not commit"; drop it before merge.
- Rest of the diff since 24bca36a is main merged in; no tips window UI, token or state change.

## Re-review 2026-12-18 (HEAD 3285dcc6)
- Screenshots: no folder named for this task in `private/team/shots/` and no `qa/win-1712/`. The one gate there,
  `gate-rel-0340-shots` (338 PNGs, no manifest to say which branch), was opened: `tips/diff/ready.png` shows the Mac
  tips page ("Transcribed on this Mac", Home and More buttons, Mac HELP shortcut), so it runs without the Windows prefs
  and this branch's hidden controls and toasts are not in it. Its diff (Ready vs Waiting copy, yellow Start listening,
  square buttons, no red action) is a different change, not judged here. Not a blocker (L37); the Windows tips window
  itself still needs the release pass list below.
- Waiting state: `no_engine_reply` returns `None` for `Waiting` and `Running`, so HELP NOW goes to the inbox. The panel
  opens and the engine state is stored in the same first-status step (`lib.rs`), so the window is not usable before the
  state is known; the reset at call start only stops the last call's line from answering. No dead control found.
- `git diff 108819b4..HEAD` for `app/` and `win/`: the page test now also pins the failed-engine toast (EN and UK) and
  the Rust test checks that the page test holds the same line; `lib.rs` resets the engine state to "waiting" at the
  start of a new call, so last call's "no key" or "failed" line cannot answer HELP NOW in the next call. No UI, token,
  text or state change; the visible texts are the ones reviewed at efc629f5 (same warn toast, not red, not native).
- Earlier note (2) is resolved: the page test now pins the failed-engine line. Note (1) stands: file paths
  (`logs\window.log`) in a user toast are developer-facing; non-blocking, error state only.
- `NEEDS-PB-294.md` is still in the diff; drop it before merge.

## Findings

### Reads as Pacenote - OK
- The change adds no new visual styling. The window stays the Mac page with the same `tokens.css`, so Blue
  `--accent-fill`, ink and surface tokens, and light/dark behavior are unchanged. The only new DOM is a `<style>` that
  sets `display:none` on unsupported controls. No new colors, radii or buttons.
- Hidden controls are hidden by CSS and also swallowed in the capture phase, so a script-reached click does nothing.
  The Mac path is untouched (`LT_PREFS.unsupported` absent means nothing runs).

### States
- **Empty / nothing to show:** the whole boxes that only hold unsupported controls (`#homeBtn`, `#recCtl`,
  `#briefBar`, `#projBar`) are hidden, so no empty strip or orphan divider is left. Verify on a real screenshot.
- **Error (no Claude key):** HELP NOW and a typed question show one line through the page's own toast
  (`toastMsg`, kind `warn`, so a warning style, not red and not a native alert):
  - EN: "Tips need a Claude API key. Add it in the main Pacenote window."
  - UK: "Для підказок потрібен ключ Claude API. Додайте його в головному вікні Pacenote."
  Short, plain, says what to do and where. The two texts say the same. Good.
- **Busy:** unchanged (the page's own states).
- **Language offer (PB-267) still works:** its buttons use `lang-*` actions, not hidden ones. `meetend-*`, `notice-*` and
  `ask-b` are hidden, but the Windows shell never sends a meeting-end, notice or ask state, so nothing the user must
  answer is hidden. Keep it that way: if a later task makes the shell send one of these, it must remove it from
  `UNSUPPORTED_ACTS` in the same change.

### Keyboard focus and contrast
- Hiding with `display:none` removes the controls from the tab order, so focus never lands on an invisible control. Good.
- No colors changed, so the token contrast (white on `#0A6CFF` 4.6:1) stands.
- The toast is announced: `index.html` has `<div class="toast" id="toast" role="status" aria-live="polite">` (checked
  in the re-review after r1). Still to confirm in the release pass: it stays long enough to read the longer UK line.

### Texts and copy
- EN and UK docs (`docs/en/windows.md`, `docs/uk/windows.md`) are changed together and match. The UK sentence is long but
  clear. UI labels the user sees (HELP NOW, End call) stay in the Mac wording, as before.
- The CHANGELOG entry mentions "tips engine" and PB id; fine for a changelog, nothing developer-facing is in the UI.
- Example names in tests and docs: Mike, Emily. OK. No em dash found in the diff texts reviewed.

### Developer-facing on the main path
- `Not on Windows yet: rec` style lines go to the log only (`Action::Log`), not to the window. OK.
- `data-platform` attribute is set on `<html>`; invisible to users.

### Non-blocking notes (follow-ups, not for this task)
1. (Resolved by PB-295 in the merged branch.) `App.tsx` now sends the chosen `uiLang`; confirm UK in the release pass.
2. The hidden-control list is long and hand-kept. A test that every name in the lists exists in `tips.js` would stop
   drift (a typo leaves a visible dead button). Suggest as a chore.

## Release pass: look at
Screenshots the release pass must show (Windows, light and dark, EN and UK, narrow window width):
1. Tips window during a call: top bar with no Home, no record controls, no brief or project strip, and no empty gap
   where they were.
2. The More menu: no Present, Sheet, Switch call, Settings or Home items; no stray divider at the top or bottom.
3. HELP NOW and a typed question without a Claude key: the warning line, readable, EN and UK (long UK text wraps, not cut).
4. Tab through the window: focus ring visible on every control, none on hidden ones.
5. Window moved and resized, call ended, next call: same size and place; and with the saved monitor unplugged: back at
   the top right, fully visible.
6. The language-offer card ("Sounds like Ukrainian.") still shows with its three buttons, square, no red.

## Owner rules check
Square buttons: no new buttons. No native alert: the no-key line is an in-page toast. No red for actions: warning style
only. US names only: yes.

Verdict: PASS
