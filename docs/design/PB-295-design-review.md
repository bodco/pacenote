# PB-295 design review: Windows main window

Reviewer role: Design. Scope: `win/app/src/{screens.tsx,App.tsx,app.css}`, `i18n/en.json`, `i18n/uk.json`.
Product code is not changed by this review.

## Evidence

- Gate screenshots: none. `private/team/shots/` has no folder for PB-295 and `~/work/Bodco/Pacenote/qa/win-1712/` does not exist.
  Native screens render only in the pre-release pass (L37), so this is a code, token and text review. A missing screenshot is not a blocker.
- Tokens: `app.css` uses only variables from `app/Resources/tips/tokens.css` (`--bg`, `--surface`, `--text`, `--text-2`,
  `--accent-fill`, `--accent-soft`, `--brand`, `--danger-*`, `--k-onme`, `--space-*`, `--radius-*`, `--shadow-card`).
  Every variable used exists in the file. The only hard-coded color is `#fff` on the primary button (4.6:1 on `#0A6CFF`, as the token comment says).
  Light and dark follow the system through the tokens' `prefers-color-scheme` block. It reads as Pacenote (Roadbook default).
  The window sets no `data-style`, so Broadsheet and Volya are not in play. If a style is ever set, `#fff` on `--accent-fill`
  fails in Broadsheet (`#FFD60A`).

## What is good

- Plain, short EN and UK texts with the same meaning, no jargon on the first-run path. Privacy line on the first step.
- The quality-over-speed rule (W3) is stated plainly: "slower than live speech, the transcript will lag, nothing will be lost". The lag is shown in the call ("The transcript is N s behind").
- States are covered: first-run steps with Back/Skip/Next, engine install with progress bar (`role=progressbar`, live text), disabled Start with reasons
  (engine missing, key missing), empty recent calls, empty or loading notes, "writing the notes", ending call.
- Keyboard and screen reader: every screen starts with a focused `h1`, `<main aria-labelledby>`, `:focus-visible` ring 2px `--brand`, nav has `aria-current`,
  inputs have `aria-label`, live regions for status. Reduced motion respected.
- No NSAlert analog: the engine removal confirmation is inline (`role=alertdialog`), not a modal. Buttons use `--radius-s` like the Mac tokens, no pills.
- Example names are American (Mike). No em dash in the changed texts.
- Start, Save, Install and End call are blue primary or neutral. "Remove" for the key is neutral.

## Blocking

1. **Red "Remove the speech engine" button** (`screens.tsx` EngineCard, `className="danger"` on both the opener and the confirm button).
   Owner rule: no red for actions. The key's Remove is neutral, so this is also inconsistent. Fix: neutral buttons (or primary on the confirm row);
   the inline confirmation text already carries the weight. Keep red for error text only.
2. **Error banner is developer-facing** (`App.tsx` `report = (e) => setErr(String(e))`, banner at line 232).
   It prints the raw Rust/Tauri string, in English even for a Ukrainian user, and the close button reads `x` with `aria-label` "Cancel" (wrong word: it dismisses).
   The same raw strings sit on the main path: `ov.coreError` (Home, first-run), `call.errors` (call screen), `c.notes.error` (after call), `err` in `NotesBody`.
   Fix: a localized plain lead line per situation ("Could not start the call", "Could not install the speech engine", "Could not open the notes"),
   raw text only under a "Details" disclosure or in the log; close button label "Close" (new `app.close` key, EN and UK).

## Non-blocking (follow-up tasks)

- Disabled "Start call" with an empty title gives no reason; add a short hint or focus the field when Home opens.
- `firstrun.engine.none` ("development run without a bundled engine") and `firstrun.engine.todo` with raw `{items}` are developer wording; show only in dev lines or map items to names.
- `.note` link button: `--brand` `#0A6CFF` on `--accent-soft` `#E5F0FF` is about 4:1, below 4.5:1 for 14 px text; darken it.
- Call screen: the state line has `aria-live="off"`, so "Recording" to "Finishing the transcript" is not announced; make it polite.
- Long call titles: add `overflow-wrap: anywhere` to `h1` (only `dd` has it).
- UK: "HELP NOW" stays in English on purpose (product term).
- `settings.about.server` shows the raw API URL: fine in About, keep it off the main path.

## Release pass: look at

Release screenshots (light and dark, EN and UK, 100% and 150% scale) must show:
1. First run: each of the 6 steps; engine installing with progress; speed test result for a slow machine (lag sentence); mic ok and fail; key step.
2. Home: empty recent list; list with a long title and a call without notes (disabled row); Start disabled with the "install the engine" link.
3. Settings: all cards; engine remove confirmation row (not red after fix 1); update states; key saved.
4. Call: recording with the lag line and the "can't hear the other side" warning (amber, readable on both themes); error state.
5. After call: summary line, writing notes, notes rendered, no-key message.
6. Narrow window (about 480 px): rows wrap, nothing clipped; focus ring visible on every control (Tab through the window).
7. The error banner after fix 2, in UK.

Verdict: CHANGES
