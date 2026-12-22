# Windows demo readiness (PB-296): runbook, live run not performed

**No step of the scripted demo has been run.** This file is the runbook for the live walk and the record of why the
agent step could not run it. Verdict: **not presentable: unverified.** Nothing below is a PASS.

- Task: PB-296 (W6-G, Windows demo readiness). On 22 December 2026 `git rev-parse --short main` gives b7f5fdd7 (the
  0.34.2 release merge), and this branch adds only this file on top of it. `git merge-base --is-ancestor <sha> main`
  passes for all six merges: b347fc48 (PB-290), e75593af (PB-291), 1b9e60fc (PB-292), b4ba4e41 (PB-293), 3580ac67
  (PB-294) and 519e6f7d (PB-295).
- Written by: agent dev steps (the first pass and every fix round so far, the last one on 22 December 2026), on the
  Windows PC, from the worktree `private/wt/PB-296-win-demo-readiness`.
- Evidence folder for the live walk: `~/work/Bodco/Pacenote/qa/win-1712/` (not in git). On 22 December 2026
  `test -d` says it does not exist, so nobody has put screenshots or logs there yet.
- Claude key used: none. No key was saved, read or removed.
- Notion blocker cards: none created (no Notion tool in this step). Ready texts are in "Cards to create" below.

## Why the live walk did not run

Every line below comes from a command run again, one command per call, in the agent step of 22 December 2026, except
the one marked "earlier step".

| What was tried | Result |
|---|---|
| `npm --version` | denied by the step's permissions ("This command requires approval") |
| `cargo --version` | denied by the step's permissions |
| `powershell -NoProfile -Command exit` | denied by the step's permissions |
| `ls` of `private/team/runs/` (earlier step, not run again) | denied: only the worktree is an allowed directory for listing |
| `test -e .../runs/win-live.lock` | allowed; no lock exists (nobody else holds the live PC). Creating it was not tried, because no live work could follow |
| `test -e ~/work/Secrets/secrets.env` | the file exists (not opened, no value read) |
| Session check (`printenv SESSIONNAME`) | denied, so it is not known whether this step runs in a desktop session with a microphone and speakers |
| Notion tool search | no Notion tool in this step |
| `python --version` | Python 3.12.10 is there, but using it to start `npm`, `cargo` or an installer would go around the denials above, so it was not done |

On top of that, the harness rule L33 ("Never launch apps") is in this step's instructions, and the demo needs both
installers to run and Pacenote and Pacenote Dev to start. Every agent step so far stopped for the same reasons and
changed nothing on the PC. Another dev round cannot change this: only the step's permissions or a person can.

What has to change before the walk can run (for the Tech lead, see the reply's NEEDS):

1. Either a step template for PB-296 that allows `npm`, `cargo`, PowerShell, the installers and starting the app in
   the owner's desktop session, with the live lock path confirmed writable (only its existence check was tried); or
2. A person (or the orchestrator in a real desktop session) walks the runbook below and puts the evidence into
   `qa/win-1712/`; an agent step then fills in this file and corrects the docs from that evidence.

## Runbook

Before anything: create `~/code/Bodco/Pacenote/private/team/runs/win-live.lock` exclusively (content: the
key PB-296 and the time; a lock older than 45 minutes is stale). Remove it at the end. Never uninstall Pacenote or
Pacenote Dev, never delete their data folders, Credential Manager entries you did not create or `Documents\Pacenote*`.

Write each step's start and end time (to the second) and its evidence in the table. Screenshots go to
`~/work/Bodco/Pacenote/qa/win-1712/` as `NN-<step>.png`.

### 0. Checks and builds (from `main` HEAD)

| # | Step | Status | Time | Evidence |
|---|---|---|---|---|
| 0.1 | `win/app`: `npm ci` | NOT RUN | | |
| 0.2 | `win/app`: `npm test` | NOT RUN | | test count from the output |
| 0.3 | `win/app`: `npx tsc --noEmit` | NOT RUN | | |
| 0.4 | `win/app`: `npm run line:dev`, then `cargo test` in `win/app/src-tauri` | NOT RUN | | |
| 0.5 | `win/audiocap`: `cargo test` | NOT RUN | | |
| 0.6 | `npm run build:prod` and `npm run build:dev` (NSIS) | NOT RUN | | installer names and sizes |
| 0.7 | Install both over the current ones, in place (no uninstall) | NOT RUN | | version in About |

### 1. First run on Prod

| # | Step | Status | Time | Evidence |
|---|---|---|---|---|
| 1.1 | Welcome and the PC checks (one line each) | NOT RUN | | screenshot |
| 1.2 | Speech engine install (progress, end) | NOT RUN | | screenshot, minutes taken, `logs\` line |
| 1.3 | Speed test (keeps up or not, in plain words) | NOT RUN | | screenshot |
| 1.4 | Microphone check (live state of the privacy setting) | NOT RUN | | screenshot |
| 1.5 | Claude key step (see "Claude key" below) | NOT RUN | | which key was used |
| 1.6 | "You are ready", then Home | NOT RUN | | screenshot |

If Prod already ran its first start on this PC, say so and record what Home shows instead.

### 2. A real call on Dev (at least 5 minutes)

| # | Step | Status | Time | Evidence |
|---|---|---|---|---|
| 2.1 | Home: title "Demo sync with Mike and Emily", language, Start call | NOT RUN | | screenshot |
| 2.2 | Tips window opens top right, the call strip shows | NOT RUN | | screenshot |
| 2.3 | Loopback: the Mike and Emily dialogue (below) plays through the speakers and shows as the other side | NOT RUN | | transcript lines, `logs\recorder.log` |
| 2.4 | Microphone: own voice read aloud into the microphone (say how: built-in microphone or headset, spoken by a person or played by a second device) | NOT RUN | | transcript lines on your side |
| 2.5 | A live tip after the other side's question | NOT RUN | | screenshot, seconds from the question to the tip |
| 2.6 | HELP NOW by a real keyboard event Ctrl+Alt+H (a key press, not a click) | NOT RUN | | screenshot, `logs\tips-engine.log` line |
| 2.7 | Pause and resume (Ctrl+Alt+P or the button) | NOT RUN | | screenshot |
| 2.8 | Mute and unmute (Ctrl+Alt+M or the button) | NOT RUN | | screenshot |
| 2.9 | End call, the summary line (length, lines, tips, HELP NOW count) | NOT RUN | | screenshot |
| 2.10 | The notes inside the app (within a minute) | NOT RUN | | screenshot, seconds to the notes |
| 2.11 | The call in recent calls on Home, its call page opens | NOT RUN | | screenshot |
| 2.12 | Cost of the call (Insights or Settings > Spending) | NOT RUN | | dollars |

### Claude key

If no key is saved for the line, save the key from the variable named `PACENOTE_TEAM_ANTHROPIC_API_KEY` (read from
`~/work/Secrets/secrets.env` at run time, never printed) through the app's key step, and remove it again through
Settings at the end. Say here which was used: the line's own key or the team key. Never write the value anywhere.

### The other side's dialogue (System.Speech)

Speak it with System.Speech through the default output so loopback hears it, two voices if the PC has two (one for
Mike, one for Emily), a pause of about 2 seconds between lines. The question in line 5 is the one the tip should answer.

1. Mike: Thanks for joining. We want to see how the export works before the pilot.
2. Emily: Our team has about forty people on calls every week, mostly in English.
3. Mike: Last time the notes came late, so the client asked us twice for the summary.
4. Emily: We also need the decisions in one place, not spread across emails.
5. Mike: So what does the pilot cost per person, and how fast can we start?
6. Emily: And where does the audio go? Our security team will ask that first.
7. Mike: Can you send a short plan after this call?
8. Emily: Friday works for us. Let's agree on the next step.

Repeat the dialogue until the call has run at least 5 minutes; speak your own replies into the microphone between the
lines.

## Problems found

None recorded: no step was run. The blockers below are about the step's environment, not the product.

| # | Problem | Severity |
|---|---|---|
| E1 | The agent step cannot run `npm`, `cargo` or PowerShell | blocks the walk |
| E2 | Unknown whether the agent step can create the live lock (listing its folder is denied, creation not tried) | unknown |
| E3 | L33 ("Never launch apps") in the step's rules conflicts with the task (installers, starting the app) | blocks the walk |
| E4 | Unknown whether the step runs in a desktop session with a microphone and speakers | unknown |

## What still blocks "presentable"

Unknown until the walk runs. The docs (`docs/en/windows.md`, `docs/uk/windows.md`, `docs/parity.md`) were not
changed: nothing was observed that would correct them, so their caveats stay as they are. Checked on 22 December 2026:
`docs/parity.md` line 50 says "Not checked live in a call on this PC"; `docs/en/windows.md` lines 63 to 65 say "the
exact screen on a Pacenote installer has not been checked yet", and `docs/uk/windows.md` line 65 says the same ("ще не
перевірено"), so this caveat is the same in EN and UK.

## Cards to create

Product blocker cards come only from the walk. Until then one team tooling card is needed (Release "Team tooling"):

- **Title:** Windows demo readiness › Live walk step for PB-296 (allowlist and L33 exception)
- **Fields:** Status To Do, Source Agent, Project Pacenote, Workspace Bodco, Release Team tooling.
- **Context:** every agent pass of PB-296 (the first pass and every fix round) changed nothing on the PC: `npm`, `cargo` and PowerShell are denied in
  the step and L33 forbids starting the app. The runbook is this file.
- **User story:** As the owner, I want the Windows demo walk to run on the real PC, so that I know whether Pacenote for
  Windows can be shown to colleagues.
- **Acceptance criteria:**
  - [ ] The PB-296 step may run `npm`, `cargo`, PowerShell and the two installers, and start Pacenote and Pacenote
    Dev, in the owner's desktop session (or a person walks the runbook instead).
  - [ ] The step can create and remove `private/team/runs/win-live.lock`.
  - [ ] The walk's evidence is in `~/work/Bodco/Pacenote/qa/win-1712/` and this file has a status for every step.
- **Out of scope:** product fixes found by the walk (each gets its own card).
- **Status:** To Do, Role now Tech lead.

## Як показати колегам за 10 хвилин

Чернетка: живий прогін не проводився, тому хвилин тут ще ніхто не міряв. Порядок нижче складено з документації, не
з того, що бачили на ПК.

1. (1 хв) Відкрити Pacenote Dev, Home: показати недавні дзвінки і Up next, якщо підключено календар.
2. (1 хв) Ввести назву дзвінка, натиснути Start call. Вікно підказок з'являється праворуч угорі, поруч смуга
   керування; обидва сховані від демонстрації екрана.
3. (3 хв) Увімкнути діалог Mike і Emily через динаміки (інша сторона), відповідати в мікрофон. Показати транскрипт
   і підказку після питання про ціну пілота.
4. (1 хв) Натиснути Ctrl+Alt+H (HELP NOW), потім Ctrl+Alt+P (пауза) і Ctrl+Alt+M (мікрофон).
5. (1 хв) End call: рядок з тривалістю, кількістю рядків, підказок і HELP NOW.
6. (2 хв) Нотатки дзвінка в тому ж вікні, Copy або Save as Markdown; відкрити дзвінок з Home, вкладки Summary і
   Transcript.
7. (1 хв) Сказати головне: аудіо лишається на комп'ютері, в AI іде лише текст.

Перед показом треба пройти runbook вище: поки немає жодного PASS, показ колегам не рекомендується.
