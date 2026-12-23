# Windows demo readiness (PB-296): evidence report

**Verdict:** the call flow can be shown on the Dev build of main 7e01dc0a (run 221706: 86 PASS, 0 FAIL, with WAV files
instead of real devices); the Prod first run, the real microphone and speakers, the cost of a call and every item the
run did not emulate are unverified.

## Source of the evidence

- Run: **221706**, the live QA session (`win/qa/live-call/live-call.ps1`, harness commit f410a759) on the installed Dev
  build of main 7e01dc0a (core 0.34.2-7e01dc0a). AI route: api. Run time 697 s.
- Evidence file: `~/work/Bodco/Pacenote/qa/windows/2026-12-22-live-call.md`, screenshots beside it in
  `2026-12-22-live-call/` (not in git). Every PASS below is a row of that file. This step ran no command on the PC:
  it only reads the file.
- The call: "Pilot rollout with Northwind QA 221706". The audio was **fed from WAV files** (`me.wav`, `them.wav`,
  335.06 s, the voice Microsoft Zira Desktop), **not played through speakers and not spoken into a microphone**. So
  real loopback capture, the real microphone and a person's own voice are **NOT RUN**.
- Statuses: PASS only for a row in the evidence; NOT RUN for what no row covers; FAIL: none in this run.

## Steps of the demo

### 1. Install and start (Dev)

| Step | Status | Evidence (run 221706) |
|---|---|---|
| Dev installer runs silent | PASS | exit 0 |
| Installed build is the one asked for | PASS | `core\VERSION` 0.34.2-7e01dc0a |
| App starts, main window | PASS | window "Pacenote Dev" |
| Home: Start a call form, AI available, speech engine ready, Brief before the call card | PASS | four rows |
| Install over an older build, Start menu shortcut, installer names and sizes | NOT RUN | no row |

### 2. First run on Prod

| Step | Status |
|---|---|
| Prod installer, welcome and PC checks, speech engine install, speed test, microphone check, Claude key step, "You are ready" | NOT RUN: moved to the separate live card (first run on Prod, the Prod installer, the real microphone and speakers) |
| Prod and Dev side by side, SmartScreen screen | NOT RUN: same card |

### 3. Prepare and the Meeting Sheet

| Step | Status | Evidence |
|---|---|---|
| Prepare: the brief is ready and joins this call | PASS | joins after 46 s |
| Meeting Sheet: Export PDF writes the file | PASS | `221706-sheet.pdf`, 60373 bytes |
| Meeting Sheet: Export Markdown writes the file | PASS | `221706-sheet.md`, 3167 bytes |

### 4. The call

| Step | Status | Evidence |
|---|---|---|
| Start call pressed, recorder reaches recording | PASS | after 41 s |
| Audio files feed the recorder | PASS | epoch file written; the audio was a WAV file, not a device |
| Tips window opens, is visible, hidden from capture | PASS | affinity 0x11 (WDA_EXCLUDEFROMCAPTURE) |
| Call strip opens, visible, hidden from capture, above every other window | PASS | tips, pause, HELP NOW, microphone and End call buttons present |
| Meeting app holding the microphone is listed (`mic-holders.json`) | PASS | |
| Tips shown during the call | PASS | 52 lines in the tips file |
| A tip on the price objection | PASS | |
| HELP NOW (Ctrl+Alt+H) reaches the engine inbox | PASS | |
| A tip or answer after HELP NOW | PASS | 8 after the press (30 lines before, 37 twenty seconds after) |
| Pause tips (button), over 60 s: no warning, no question, no stop | PASS | 62 samples, warnings none |
| Resume (call strip button) | PASS | transcript grew, 24 lines at Resume, 33 at the unmute |
| Mute the microphone (Ctrl+Alt+M), over 60 s while the other side talks: no warning, no question, no stop | PASS | 69 samples, warnings none |
| Unmute (call strip button) | PASS | |
| A person pressing Ctrl+Alt+H or Ctrl+Alt+M on the keyboard | NOT RUN | the rows name the shortcuts; how the harness sent the keys is not stated |
| Pressing End call | NOT RUN | the button is on the strip, but this run ended through the meeting-end rule |
| Ctrl+Alt+P as a shortcut | NOT RUN | the pause row names the tips window button, not the shortcut |
| No ask during the pauses of a call that still has sound | PASS | |
| Meeting end: the question 24 to 29 s after the sound ends | PASS | 27.7 s |
| Meeting end: the call stops by itself 30 to 35 s after the sound ends | PASS | 33.8 s |
| Real loopback of the other side, real microphone, own voice | NOT RUN | WAV files were fed |
| The meeting end after a real hang-up in Zoom, Teams or Meet | NOT RUN | |

### 5. After the call

| Step | Status | Evidence |
|---|---|---|
| Call ended screen, tips window stays (Mac parity) | PASS | after 1 s |
| Quality line | PASS | 5 min, 44 lines, 9 tips, HELP NOW 1 |
| Notes written and shown in the Call ended view | PASS | written after 123 s |
| Notes: Copy | PASS | 14234 characters |
| Notes: Save as Markdown, the window says it is saved | PASS | `221706-notes.md` |
| Transcript: other side and my side present; muted line and paused part absent | PASS | four rows |
| Notes: action item, security package, typed title as heading, each date once, "next Wednesday" as 2026-12-23 | PASS | |
| `quality.json` written, tips page log without errors, tips engine on route api | PASS | |
| Cost of the call (Insights or Settings > Spending) | NOT RUN | no row shows the dollars; only the Spending card with its monthly limit is a PASS |

### 6. The call page, follow-up, search, Settings

| Step | Status | Evidence |
|---|---|---|
| Back to Home, the call in Recent calls | PASS | |
| Call page opens, tips tab lists tips | PASS | switch 1780 ms |
| Follow-up: draft written, Copy | PASS | 677 characters |
| Follow-up: uses recurring corrections, Change the draft writes the learning log | PASS | 15 earlier calls |
| Search finds the call; This week | PASS | |
| Settings: call shortcuts with Change | PASS | |
| Settings > AI: card, jobs, Check now answers | PASS | answered through the Claude account (Claude Code) |
| Settings > Spending: a monthly limit per AI key | PASS | |
| Settings > Call agent: off, component not installed, Install offered | PASS | the agent in a call is not shown |
| Settings > Google Drive, HubSpot: the cards (Connect, account needed first) | PASS | the cards only, no connected account |
| Delete call: dialog, HubSpot and Notion rows, Recycle Bin, gone from Home | PASS | eight rows |

## Known gaps named by the evidence

- The update feed is not published: `https://pacenote-volya-api.bodco.pm/updates/win/latest.json` answers 404, the
  window says "Не вдалося перевірити оновлення".
- Not emulated: the D9 calendar offer (needs a signed-in Google Calendar, the shell has no fake event route) and the
  night quality pass (runs from 01:05 only).
- Real Google Drive, Google links, Google Doc export, HubSpot and Notion writes stay for the owner.
- The Notion local copy card shows only with Notion connected (not on the Dev line).
- The Claude key was removed from the Dev line's Credential Manager entry.

## What was not verified

Prod (installer, first run), real loopback and microphone, a person's key presses, the shortcut Ctrl+Alt+P, pressing
End call, the cost of a call, install over an old build, SmartScreen, the call agent inside a call, and everything
listed under "Known gaps". Docs: only `docs/parity.md` changed, rows B5 (tips window host), C3 (notes view) and H8
(the Dev installer ran silent; its pointer to PB-296 is left as it was, the rest of its caveat stays). The call agent
caveat (row at line 50, "Not checked live in a call") stays: the evidence shows the agent off and not installed, not
running in a call. `docs/en/windows.md` and `docs/uk/windows.md` keep their one caveat (SmartScreen screen): the run
does not settle it. No CHANGELOG line: no user-facing text changed.

## Як показати колегам за 10 хвилин

Порядок відповідає тому, що пройшов прогін 221706 на збірці Dev (звук із WAV-файлів, не з мікрофона і динаміків).
Розмова через справжній мікрофон і динаміки, Prod і вартість дзвінка не перевірені, тому їх не обіцяємо.

1. (1 хв) Відкрити Pacenote Dev, Home: форма Start a call, картка Brief before the call, недавні дзвінки.
2. (1 хв) Ввести назву дзвінка, натиснути Start call. Відкриваються вікно підказок і смуга керування; обидва
   сховані від демонстрації екрана.
3. (3 хв) Йде дзвінок: транскрипт обох сторін і підказки, зокрема на питання про ціну. Прогін подавав звук із WAV-файлів; живу
   розмову через мікрофон і динаміки ще не перевіряли.
4. (1 хв) Натиснути Ctrl+Alt+H (HELP NOW): підказки з'являються (у прогоні за 20 с після натискання їх стало 37 проти 30). Пауза підказок і вимкнення мікрофона
   Ctrl+Alt+M: у цей час дзвінок не зупиняється і не питає, чи завершити. Ctrl+Alt+P не перевіряли, пауза пройшла
   кнопкою.
5. (1 хв) Дзвінок завершується сам приблизно за 34 с після кінця звуку (спершу питання через ~28 с): екран Call
   ended з рядком про тривалість, рядки, підказки і HELP NOW. Кнопка End call є на смузі, але в прогоні її не
   натискали.
6. (2 хв) Нотатки дзвінка в тому ж вікні (приблизно за 2 хв після кінця): Copy або Save as Markdown. Відкрити
   дзвінок з Home, вкладка з підказками й транскриптом.
7. (1 хв) Follow-up: Write a follow-up email, Copy. Сказати головне: аудіо лишається на комп'ютері, в AI іде лише
   текст.

Не показувати без окремої перевірки: першу установку на Prod, вартість дзвінка, оновлення (feed ще віддає 404),
Google Drive, HubSpot і Notion.
