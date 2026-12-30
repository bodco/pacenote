# Live Tips skill and the Pacenote app: a co-driver on the call

[Українською](../uk/live-tips.md) · [Back to the README](../../README.md)

Live tips listens to a call together with the PM and posts tips in the Cowork chat. Audio is
transcribed locally on the Mac and is never sent to an AI. The skill reads the transcript line by
line and checks it against the project context. It shows your speech or status at the start, then tips when they help: a request that
looks like a change request, a date or an estimate being promised, a statement that
contradicts a recorded decision, an inaccurate or incomplete answer, the other side switching
language, a moment where you can add a fact or ask a question. Instant cards from the prep
appear within 1-2 s of a trigger phrase, and the 🆘 HELP NOW button gives you the next
sentence to say when you are stuck mid-answer. Optional local add-ons tell the voices on the
other side apart (you name them, nothing is guessed) and find facts by meaning, not only by
keywords. Presentations and interviews are covered too (observer, interviewer, coach).
Live tips is in **beta**, and it is mostly glue around other people's open-source models: see
[section 13](#13-what-is-open-source-and-what-is-built-here). After the call the wrap-up
goes into the Meetings DB: into the meeting's existing page (for example the one Notion AI
Meeting Notes created) or into a new one when there is none.

There is also the **Pacenote app (beta)**: a native macOS menu bar app that runs the same loop
without a Cowork chat, with your own Claude API key or your Claude account. It reads the same rules
and shows the same tips window. See [section 14](#14-live-tips-app-beta).

This document is written for three situations:

1. rebuilding everything from scratch on a new Mac;
2. remembering how it works when something breaks;
3. a colleague who wants the same setup.

---

## 1. How it works

```
                    Mac (local)                                       Cowork (cloud)
┌──────────────────────────────────────────────────────────┐    ┌──────────────────────────┐
│ LaunchAgent  ──watches──>  control/                      │    │ live-tips skill          │
│     │ start.json appeared                                │<───│  writes control/start.json 
│     v                                                    │    │                          │
│ Terminal: bin/run.command                                │    │  long-poll:              │
│     v                                                    │    │  bin/read_delta.py       │
│ src/transcriber.py                                       │    │  -> new lines            │
│   ├─ bin/audiocap --source mic     (microphone)          │    │  -> triggers -> a tip    │
│   ├─ bin/audiocap --source system  (system audio)        │    │     in the chat          │
│   ├─ VAD cuts speech into phrases                        │    │                          │
│   ├─ Whisper large-v3-turbo (MLX) per phrase             │    │  "stop" -> control/stop  │
│   ├─ removes echo and hallucinations                     │    │                          │
│   └─> <project>/live/2026-10-10-2348-<title>.md ─────────┼───>│  wrap-up + a page in     │
│       state/status.json  (state for the skill) ──────────┼───>│  the Notion Meetings DB  │
└──────────────────────────────────────────────────────────┘    └──────────────────────────┘
```

Why it is built this way:

- **Local Whisper.** Client conversations do not go to a third-party transcription service.
  The `mlx-community/whisper-large-v3-turbo` model runs on Apple Silicon through MLX. The
  network is needed once, to download the model (~1.6 GB).
- **Two channels, not one.** `audiocap` (Swift) records the microphone and the system audio
  separately. System audio is captured with a Core Audio process tap (macOS 14.2+), so no
  BlackHole is needed and switching headphones or speakers does not break the recording.
  The two channels also tell the transcript who is speaking: `Я` (me) = microphone,
  `Співрозмовник` (them) = everyone else. Labels are configurable.
- **Fixed microphone language.** The PM's language on a call is known in advance
  (`me_lang`), and for everyone else Whisper picks only from the allowed set (`langs`, e.g.
  `en+es`). This is clearly better than full auto-detect: Ukrainian does not turn into
  Russian, Spanish lines are not translated into English.
- **Terminal, not a background daemon.** macOS grants microphone and system audio
  permissions to an app. The recording runs in a Terminal window, so the permissions belong
  to Terminal and are granted once. The LaunchAgent only opens that window when the skill
  drops `control/start.json`.
- **Files as the interface.** The skill talks to the Mac through the shell in the connected
  Cowork folder (`device_bash`) and knows nothing about audio. The only things between the
  skill and the recorder are files: `control/start.json`, `control/stop`,
  `state/status.json` and the transcript itself. Since 1.8.0 the skill does the mechanical
  steps (start, stop, status, prep check, state, wrap-up numbers) through one helper,
  `bin/lt`, instead of re-enacting them from prose.
- **The fast things run without a model.** A model loop is 10-20 s behind the
  conversation. So everything that must be instant runs in the recorder itself: instant
  cards, the fact book search, the ❓ question marker, the local part of 🆘 HELP NOW and the
  presentation tracker. The skill's main job before the call is to prepare those files.
- **Optional local layers.** Speaker identification (sherpa-onnx) and a semantic layer
  (Ollama with `bge-m3`) run on the Mac too. Both are off until installed, and neither ever
  delays a transcript line or a tip.

---

## 2. Components

The code is in [`recorder/`](../../recorder/), the skill in
[`skill/`](../../skill/).

| File | Role |
|---|---|
| `install.sh` | One-time install: builds `audiocap`, a venv with `mlx-whisper`, the model, the LaunchAgent, a permissions test. Safe to re-run |
| `config.json` | Model, channel labels, default languages, `launchd_label`. Fields from `start.json` take precedence |
| `src/audiocap.swift` | Audio capture: `--source mic` or `--source system`, float32 16 kHz mono to stdout. Reconnects by itself when the device changes |
| `src/Info.plist` | Embedded into the binary, holds the permission prompt texts |
| `src/transcriber.py` | The core: two capture threads, VAD (webrtcvad, or an energy VAD without it), Whisper, hallucination filter, echo removal, writing lines, `status.json` |
| `bin/run.command` | Runs `transcriber.py --from-control` in the "Live transcriber" Terminal window |
| `bin/on-control.sh` | Called by the LaunchAgent when `control/` changes. If `start.json` is there and nothing is recording, opens Terminal |
| `bin/read_delta.py` | One call per skill iteration: appends new tips for the window (`--emit-stdin`), merges the skill's `{"kind":"state"}` line into `<stem>.state.json`, waits up to `--wait` s for new transcript lines or window input (no wait on a question: adaptive settle), prints only what is new plus the `@@` lines (table in "How the skill is built"). `auto` as the offset takes it from the state file |
| `bin/lt` | The skill's helper: `start`, `status`, `stop`, `prep-check [--adopt-prep] [--fix]`, `state`, `wrapup-data`, `speakers`, `index`, `search`. Maps paths between the Mac and the Cowork folder with `--mac-root <work_root>` (or `LT_MAC_ROOT`) and says plainly what failed. Run `bin/lt` for the usage |
| `bin/install-voices.sh` | Optional: installs speaker identification (`sherpa-onnx` in `.venv`, the WeSpeaker model in `models/`, a self-test). Safe to re-run |
| `src/translate.py` | Background translation of a marked line (local model, then the AI route); the worker never blocks the live loop |
| `src/semantic.py` | Optional semantic layer: embeddings through a local Ollama (`bge-m3`), the per-project index, search by meaning |
| `src/prompter.swift`, `src/prompter.html` | The tips window (layout in "The tips window"); shows `*.tips.jsonl`, writes questions and settings to `*.inbox.jsonl`. Built into `bin/prompter` |
| `launchd/live-transcriber.plist.template` | LaunchAgent template (`WatchPaths` on `control/`) |
| `skill/SKILL.md` | The skill core: invariants, priority order, the start checklist, the poll loop, the `@@` table, stop |
| `skill/references/*.md` | Modules the core reads on demand (list in "How the skill is built") |
| `skill/settings.yaml` | Everything personal: labels, paths, languages, tip rules, time zone |

Runtime folders (not in git): `.venv/`, `bin/audiocap`, `logs/`, `state/`, `control/`,
`models/` (the voice model), `voices/` (your local voice library: never put it in a repository).

### How the skill is built (1.8.0)

Until 1.7.0 the skill was one SKILL.md of about 97 KB, and long calls showed it: rules from
the middle of the file were forgotten. Since 1.8.0 it is a small core plus modules that are
read only when needed.

| Part | What is in it |
|---|---|
| `SKILL.md` (core) | The job in one sentence, six invariants, the priority order, the start checklist (each step with "done when"), the per-poll checklist, the `@@` line table, health and mic stall handling, triggers, tip diet and format, stop |
| `references/start.md` | Paths, project, the meeting concept (audience, type, mode), languages, fast start, the Whisper prompt |
| `references/speech.md` | Your speech or status round at the start, leading a stand-up, the opening |
| `references/sweep.md` | The context sweep in a subagent: Meeting Sheet, Insight Bank, instant cards, fact book |
| `references/window.md` | Window protocol: quick asks, ratings, settings and acks, `find:`, focus, language switching, chat questions, context refresh |
| `references/checks.md` | Answer check and questioning stretches (client and boss calls) |
| `references/culture.md` | Culture lens for client calls |
| `references/proactive.md` | Comment moments and initiative tips (only when proactive is on) |
| `references/research.md` | Background research jobs during the call |
| `references/presentation.md`, `references/hiring.md` | The two custom meeting types |
| `references/wrapup.md` | Wrap-up, the Meetings DB page, lessons |
| `references/start-chat.md`, `references/fallback-notion.md` | Start questions in the chat; the Notion AI fallback |

The rules that are never broken: the turn never ends during a call (every message goes
through `SendUserMessage`, the next action is always the next poll); one iteration is one
`device_bash` call with no blocking work after the recording started; facts or silence (a
tip carries a number, date, name, status, source, concrete question or next step, never
generic advice); no commitments for the PM (no estimates, dates or scope the PM does not
own); nothing is sent to anyone except the call summary in the internal Meetings DB; never
invent, never the long dash, no abbreviations in tips.

**Priority, highest first:** 🆘 HELP NOW > 🔴 (a direct question to you, "your turn", a new
requirement, a commitment, a serious error on a client call) > answers to your questions and
pending setting acks > a fact for the topic being discussed now > overdue state or prep >
proactive tips (only if on) > the plan (speech, checklist). The live topic always beats the
plan.

**Each poll** is one mechanical pass: anything urgent (`@@SOS`, `@@DUE`, an unacked
`@@SET`)? A 🔴 trigger or a typed question? A fact from the Meeting Sheet, cards or fact book that
fits the last ~60 s? Otherwise silence, and the next poll.

What `read_delta.py` prints besides the new lines:

| Line | Meaning |
|---|---|
| `@@SOS [t]` | 🆘 HELP NOW was pressed: top priority, the next sentence to say |
| `@@ASK [t] <text>` | You typed in the window (`find:`, `focus:`, quick asks, "стоп") |
| `@@SET <key>=<value>` | A setting from the window (`tips_paused`, `audience`, `call_type`, `proactive`, ratings, ...) |
| `@@CARD`, `@@LATE` | An instant card already showed; a tip landed after you started answering |
| `@@MODE presenting\|discussion` | You speak most of the last 2+ minutes, or not |
| `@@SPEAKERS S2="Name" S3=?` | Speaker names changed or a late voice tag arrived |
| `@@DUE prep\|state\|ack <key>\|wrapup` | Reminders: cards or facts missing, state not saved for 5 min, a setting not confirmed, no wrap-up item after the stop |
| `@@STATUS ...` | Health; `@@STATUS stale` when the recorder stopped updating `status.json` |
| `@@NOW HH:MM:SS` | The Mac time of this poll |

### Control and state files

| Path | Written by | Meaning |
|---|---|---|
| `control/start.json` | `lt start` or a person | Start request: `project_dir`, `title`, `slug`, `me_lang`, `langs`, `me_label`, `them_label`, `prompt`, and in the fast start `call_type`, `audience`, `proactive`, `hiring_role`, `people` (full names the window offers when it asks who is speaking), plus a unique `req_id`. Renamed to `control/active.json` on start |
| `control/stop` | `lt stop` or a person (`touch`) | Stop request. Content does not matter |
| `state/status.json` | transcriber | `state` (`loading_model` → `recording` → `stopping` → `stopped`, or `error`), `file`, `started_at` (with offset), `timezone`, `lines`, `queue`, `mic` (`ok`, `silent`, `muted`, `stalled`), `system_audio`, `errors`; since 1.8.0 also `seq` (+1 on every write, about every 2 s), `req_id`, `audience`, `call_type`, `proactive`, `tips_paused`, `ui_lang`, `mic_stall_streak`, `mic_auto_switched`, `last_question`, `speakers` and `speaker_now`, `semantic` and `index_state` (each with a reason when `off`) |
| `state/pid`, `state/launching` | transcriber / on-control.sh | Guard against a double start |
| `logs/transcriber.log`, `logs/launcher.log`, `logs/install.log`, `logs/audiocap-*.log` | all | First place to look when something fails |

### Transcript format

`<project folder>/live/<YYYY-MM-DD>-<title>/<YYYY-MM-DD-HHMM>-<title>.md` (a call folder; see "Call folders" below):

```
# Live transcript: Status sync

- Проєкт: acme-portal
- Початок: 2026-10-10 23:48:02
- Мови: Я = en, дозволені = en+es
- Мікрофон: системний вхід за замовчуванням (навушники або Мак)
...
[23:48:11] Я (en): Can you hear me?
[23:48:15] Співрозмовник (es): Sí, perfecto.
[23:48:19] Співрозмовник [S2] (es): Empezamos con el reporte.

--- кінець запису 00:31:40 ---
```

With speaker identification on, lines of the other side carry a voice tag (`[S2]`); the
file stays append-only, and on stop the recorder writes `<title>.named.md` with the names
you gave. Next to the transcript live the call's working files: `<title>.brief.md` (the Live
Meeting Sheet), `<title>.cards.json` (instant cards), `<title>.facts.json` (the fact book),
`<title>.state.json` (read offsets, poll stats and the skill's own keys: tips given, answers,
action items), `<title>.polls.jsonl` (every poll), `<title>.tips.jsonl` and
`<title>.inbox.jsonl` (the window), `<title>.speakers.json` and `<title>.semantic.jsonl`
(when those layers are on).

#### Call folders

Since 0.26.2 every call has a folder, `<project>/live/<YYYY-MM-DD>-<title>/`; calls with the same title on the same day
share it. On top: the transcript (`.md`, `.app.md`), the meeting notes (`.notes.md`), the Meeting Sheet (`.brief.md`) and the
preparation sheet (`prep-*.sheet.md`). Every working file named above (`.state.json`, `.cards.json`, `.facts.json`,
`.tips.jsonl`, `.inbox.jsonl`, `.actions.jsonl`, `.quality.json`, `.speakers.json`, `.semantic.*`, sheet data, `.judge`) is in the hidden `.work/` inside
it. `commitments.jsonl`, `rehearsal-lessons.jsonl`, `lessons.md` and `sources/` stay in `live/`. In this guide `<title>.<x>` means that file
wherever it is. Calls made before 0.26.2 are moved at launch (move only: nothing is deleted or overwritten; a call
written in the last minutes waits for the next launch; a clashing file stays where it was; the result is counted in
`logs/app.log`). Tools and the skill still read the old flat layout.

---

## 3. Requirements

- An Apple Silicon Mac (M1 or newer), macOS 14.2 or newer. Windows 10 or 11: the preview client, see
  [windows.md](windows.md).
- Xcode Command Line Tools (`xcode-select --install`; `install.sh` offers it if missing).
- Python 3.10+ (`brew install python@3.12`).
- ~2.5 GB free disk (model + venv). Optional: ~30 MB for speaker identification, ~1.2 GB
  for Ollama with `bge-m3` (the semantic layer). 16 GB of memory is enough for all of it
  (section 5, "Local semantic layer").
- Claude desktop (Cowork) with a connected folder that holds the tool and the project
  folders (`~/work` for the author).
- Optional: the [PM Control Tower](https://github.com/bodco/pm-control-tower) plugin with a project config in `projects/<slug>.md`. The skill
  takes the team, meetings, `Local Paths` and Notion IDs (`meetings_db`, `project_page_id`,
  `workspace_page_id`) from there.
- The Notion connector in Cowork (for the Live Meeting Sheet and the Meetings DB page). Without it
  tips still work, but without Notion context and without the page after the call.

---

## 4. Installing from scratch

1. **Put the tool on the Mac.** Copy `recorder/` from this repository to
   `~/code/Tools/live-transcriber` (another path is fine, then change it in `settings.yaml`):
   ```
   mkdir -p ~/code/Tools
   cp -R "<repo clone>/recorder" ~/code/Tools/
   ```
2. **LaunchAgent name.** Default `com.pm-control-tower.live-transcriber`. For your own
   prefix change `launchd_label` in `config.json` before installing.
3. **Install:**
   ```
   bash ~/code/Tools/live-transcriber/install.sh
   ```
   Takes 5-10 minutes, mostly the model download. During the permissions test macOS asks
   to let Terminal use the microphone and record system audio: allow both. When the script
   asks, play any sound (YouTube) for 5 s.
4. **Check `logs/install.log`.** It must end with `=== install OK`, and both `mic: ... peak`
   and `sys: ... peak` should be above zero. `sys: 0.0 s, peak 0.0000` means one of two
   things: nothing was playing during the test (most common) or the permission is missing.
   Check: play YouTube and run
   `~/code/Tools/live-transcriber/bin/audiocap --source system --seconds 5 | wc -c`.
   A number above zero (~330,000 for 5 s) means it works. Zero: see section 10.
4a. **Speaker identification (optional).** `install.sh` offers it at the end, or run
   `bash ~/code/Tools/live-transcriber/bin/install-voices.sh` (safe to re-run). It installs
   `sherpa-onnx`, downloads the WeSpeaker model (~26 MB) into `models/` and runs a
   self-test. Without it everything works, with one label for the whole other side.
4b. **Semantic layer (optional).** Install Ollama (`brew install ollama` or the app from
   ollama.com; it must be running during calls) and the model: `ollama pull bge-m3`
   (~1.2 GB). Then index each project once (the recorder never indexes during a call; the app updates the index
   after each call):
   ```
   ~/code/Tools/live-transcriber/bin/lt index "$HOME/work/Acme Portal"
   ```
   Later runs only re-embed new or changed files, and in a changed file only the parts whose text changed.
   Details: section 5, "Local semantic layer".
4c. **Updating from an older version.** Re-run `install.sh`: it rebuilds `audiocap` and the
   tips window (`bin/prompter`). The stealth switch and the new window need that rebuild.
5. **The skill.** Download `live-tips.skill` from the [latest release](https://github.com/bodco/live-tips/releases/latest)
   (or zip the `skill/` folder): a core `SKILL.md`, the `references/` modules and `settings.yaml`;
   add it in Cowork under Skills. It works on its own; the PM Control Tower plugin and its project
   configs are optional extras (people, Notion pages, the current state). Fill
   in `skill/settings.yaml`: `paths.work_root`, `paths.tool_root`, labels,
   languages, `user.name_aliases`, `user.timezone`. Plugin setup substitutes `~~home-folder` for you.
5a. **Keepalive plugin (recommended).** Install `keepalive` as a Cowork
   plugin (zip the folder into `live-tips-keepalive.plugin`). While a call is recorded, its
   Stop hook does not let Claude end its turn, so the tips loop cannot fall silent by itself.
   It fails open: no marker, an expired marker (2.5 h) or 400 blocks and it does nothing.
   The skill writes the marker at the start and removes it after the wrap-up.
6. **Cowork.** Connect the `work_root` folder in Claude desktop ("Add folder"). The skill
   reaches it as `$HOME/mnt/<folder name>`.
7. **Project config.** `projects/<slug>.md` needs `Local Paths` (the project folder, where
   `live/` is written), `notion.meetings_db`, `notion.project_page_id`,
   `notion.workspace_page_id`, and `client_language` for client calls. Optional: a
   `## Cultural Profile` section turns on the culture lens for client calls (section 5.0),
   and the team and client tables give the full names the window offers for speakers.
8. **A test recording without the skill** (checks everything except Cowork):
   ```
   cd ~/code/Tools/live-transcriber
   .venv/bin/python src/transcriber.py --project-dir ~/work/Test --title "Test" --me-lang en --langs en+uk
   ```
   Talk for a minute, stop with Ctrl+C, open `~/work/Test/live/…-test.md`.

---

## 5. Running a call

### 5.0 Before the call: model and preparation

**Which model to use for the session.** Every second of the model's thinking adds to the
tip delay, and a late tip is no use. Measured on a 14-minute recording (29.10.2026):

| Model | Role | Cost of the call | Median delay | Tips on time |
|---|---|---|---|---|
| Haiku 5.5 | Default and recommended for live tips | $0.05 | 1.6 s | 40% |
| Sonnet 5.5 | Fallback when late tips bother you | $0.27 | 2.0 s | 100% |
| Opus 5.5 | Not for live tips: the slowest and the dearest | $0.71 | 3.5 s | 20% |

Opus (or Sonnet) belongs to the preparation before an important call, not to the tips during it.

**Preparation in the same session.** Works best like this: open a session in the Cowork
project, do the prep first, and write `live tips` right before the call.

1. Prep: `client-meeting-prep` or `daily-team-prep`, or a free-form request like "prepare
   me for a client interview about transaction reports, take these Notion pages <links>
   and this folder <path> first". Meeting details, goals, questions, pages and folders to
   load first go here.
2. Right before the call: `live tips <project>`. The skill sees everything prepared
   earlier in the session and builds the Live Meeting Sheet around it: goals and questions from
   the prep become the checklist, the named pages and folder become the core of the topic
   map. It is a priority, not a limit: the rest of the project context (decisions, risks,
   tracker, past meetings) is still loaded and used when the conversation goes elsewhere.

**Opening and "your turn".** At start the skill prepares "My update" in advance: 3-4 points
by priority (done, in progress, blockers or decisions needed, next) and a ready opening
sentence. It takes them from the prep report for this meeting in the Reports DB (the one a
scheduled task generates, e.g. `daily-team-prep`, or one made earlier in the session) and
from the tracker. For a meeting across several projects, like an internal PM sync, one line
per project.

- **You open the meeting** (you host it, you said so, or the other side is silent for the
  first 30 s): right after the checklist an opening arrives: greeting, the goal of the
  meeting in one sentence, the order of topics or your update.
- **You are called on:** when someone addresses you by any name in
  `settings.user.name_aliases` (all forms and languages, including Whisper misspellings)
  and asks for your updates, a 🔴 "Your turn" tip arrives immediately, with no rate limit:
  the opening sentence and the points in the order to say them. If the question was about
  one topic, only that topic.

> **🔴 Your turn: update**
> "Short update from my side. We are on track."
> 1. Transaction report is in testing
> 2. Payments: waiting for the client
> 3. We need a decision on the release date

**Switching language mid-call.** Internal calls can mix Ukrainian and English.
Your microphone is recognised only among your own languages (`me_langs`, e.g. Ukrainian and
English), so Ukrainian never turns into Russian and an English part is recognised
correctly. The skill keeps a "language of the moment": when you are asked "say it in
English" or a guest asks you in English, a tip arrives at once with the gist in your
language and the phrase already in English, and phrases stay in English until you switch
back. Russian is not in the default sets on purpose: a Russian phrase is written as
Ukrainian. Add `ru` to `langs` only if a call really needs it.

> **🟠 Тепер англійською: статус релізу** (Now in English: release status)
> "Short update in English. The release is on track for Friday."

**The phrase is always in the call's language (PB-106).** A phrase you say to the other side
is written in the call's output language: your Output language choice for this call, else
the language the other side just spoke (the language of the moment), else the language most
of the last 20 lines were spoken in. Only that one language is accepted, also right after a
switch. The gist, the detail and the note stay in the tips language: never wholly in the other
language and never two languages in one line (a quote of what was said, names, product terms
and file names do not count). The same holds for an answer built from a source in another
language (PB-169): the facts are written in the tips language, a source title is quoted as it
is, a bullet of an answer card wholly in the other language is not shown (a bullet with English
terms stays), and the question on the card is quoted as it was said, never translated (on a
long line, the question itself). Every tip and answer the model writes is checked before it shows,
on every path (tips, topic cards, Help now, your questions, project search):

- a phrase in the wrong language is dropped, the card stays without it;
- a detail or note in the wrong language is dropped, the card stays;
- a tip with a gist in the wrong language is not shown; on a red card, a question to you and an
  answer you asked for the gist is written by Pacenote instead, in the tips language, with the
  question quoted as it was said (`Mike питає: «When is the release?»`), or a pointer to what is
  left on the card; a red tip with nothing left is not shown.
- a project search that found nothing, or failed, says so in the tips language (`Nothing found
  in the project folder`, `Нічого не знайдено в папці проєкту`); the file list under the answer
  is labelled in the tips language too.

A phrase to a teammate on your side who spoke your language stays in it and starts with their
name: `→ Emily: ...` (only Pacenote adds that label). A teammate who spoke the call's language
gets no label, the phrase follows the rule above. The card "heard a question, searching"
quotes the question too, and its "no direct answer" bridge phrase comes in the call's language. The check compares scripts (Cyrillic and Latin), so it cannot tell
English from Polish.

**The meeting: audience, type, mode.** Since 1.8.0 a call is described by two settings, both
`auto` by default, so you never have to pick anything to get a useful call. Correct them in
the window's ⚙ menu (Call) or say them in the request.

| Setting | Values | What it changes |
|---|---|---|
| Audience | `auto`, `team`, `client`, `boss` | Who is on the other side. `team`: our own people, candid, Ukrainian by default, no corrections of you on the call. `client`: English or the project's client language, strict 🔒 rules, the culture lens, the answer check. `boss`: an internal project where your own manager acts as the client: client rules for wording and commitments, Ukrainian by default, no culture lens. `auto` comes from your words, then the meeting schedule slot in the config, then the project config, and is corrected by the language and names heard |
| Type | `auto`, `presentation`, `interview` | Only the two custom types need a choice, because they need their own prep: a presentation gets an outline and a Now/Next tracker, an interview needs a role (below). Everything else (status, stand-up, a client sync, a deep dive into one subject) is `auto` |
| Mode | `presenting`, `discussion` | Never asked: detected live. When you speak most of the last 2+ minutes you are presenting and only 🔴 tips, 📌 facts and direct answers come; otherwise normal discussion |

There is no separate "working session" type any more: any call can turn into one. A round of
updates is handled by your speech and the "your turn" tip. When you lead a stand-up the
agenda shows who to hear from, and tips suggest follow-ups on vague updates and owners and
dates to fix.

**Interview** (type `interview`), pick your role. **Observer**: someone else is
interviewed, you see what a strong answer contains, then a ✓ / ~ / ✗ line on the answer.
**Coach** (you are the one being asked; value `coach`, the old `candidate` still works): a
steering committee, questions after a demo, a quarterly review, an audit, or a rehearsal before
any of these. Like a coach at the edge of the field: short cues during the game, while you play
it yourself. It keeps your prepared talking points, numbers and results at hand, reminds you of
the part of a question you have not answered yet and helps you keep the answer short and
structured. It uses only what you prepared (a talking points doc in your Knowledge Base: key
messages, numbers, results, prepared answers) and never invents facts; without a project, the call is filed under your personal Workspace. **Interviewer**: follow-up questions on weak answers and planned questions
not asked yet. After the call: a full analysis (answers table, strengths, gaps, signals,
recommendation, how the prompter performed).

**Client calls: culture lens and answer check.** With audience `client` and a
`## Cultural Profile` section in the project config, the prep adds a short culture lens to
the Meeting Sheet (where our culture and the client's differ most, and per attendee how to read
them). Ready phrases follow it (softer disagreement for an indirect client, short and
explicit for a direct one), and a downgraded complaint ("a bit concerning") or a change of
tone shows as a 🟠 signal. The answer check (did you answer what was asked, are the facts
right, did you promise something you do not own) runs on client and boss calls; on team
calls it stays silent, because there you think aloud.

**Proactive tips are off by default.** Comment moments ("you can add ...") and initiative
tips had the worst ratings in real calls ("we were not talking about that"). Since 1.8.0 the
default is facts or silence: answers to questions, facts for the live topic, "fix owner and
date", "your turn" and red flags. Turn proactive tips on in ⚙ Call when you want them
(`tips.proactive` in `settings.yaml`).

**Call modes by call type (the app, PB-250).** The tips window's menu (⋯) shows the call type and
its mode. The type comes from the calendar event (its title and the audience, for example "stand-up",
"daily" or "1:1" in the title) unless you picked one for this meeting series:

| Call type | Mode | What you see |
|---|---|---|
| Client call, Rehearsal | All tips | Everything, as before |
| Client stand-up, Internal daily, PM stand-up | Only when you are asked | A tip only when someone names you or asks you, or it is your turn; no risk or question cards |
| 1:1 | Notes only | No live tips; the speech card, the agenda and HELP NOW stay |

A call of no listed type gets all tips. Pick another type in the menu and it is kept for every call of
the series; "Reset to the type from the calendar" forgets the pick. Cards a mode does not show still
go into the notes (the call picture, commitments and the wrap-up keep running). Prepared cards and
Meeting Sheet cards follow the mode too: in "Only when you are asked" and "Notes only" they are not
shown; HELP NOW always answers, and "Only when you are asked" keeps "Your turn: slide N".

**When you ask the questions.** Any call can switch between you asking and you being asked.
The skill notices the stretches where you ask and the other side answers, tracks your
planned questions (asked, answered, partial) and tips where an answer is vague. The wrap-up
lists your questions with the answers.

**Prep ahead, and how early to start.** For an important call write "підготуй live tips до
<call>" (prepare live tips for <call>) any time before it. The skill reads every source in a
subagent (meetings, threads, topics, decisions, risks, reports, the tracker, project
documents, the newest files in the project folder, `live/lessons.md`) and saves the Meeting Sheet,
the instant cards and the fact book. At the start a prep younger than 3 hours is picked up
(`lt prep-check --adopt-prep`), so facts are there from the first second. Without a prep,
start a minute before the call or during it: the recording starts at once, the Meeting Sheet is built
in the first 1-3 minutes, and you can ask for a fresh one any time (⚙ Context, Refresh, or
"refresh context").

**Which prep is picked up.** Only a prep whose title matches the call title is used. The match
ignores case, spaces and hyphens, and one title may contain the other: "Weekly Standup" matches
`prep-...-acme-weekly-stand-up`. A prep made for another call is never used, so its Meeting Sheet and
internal facts cannot leak into the wrong meeting. Give the prep and the call the same title.

**The prep is done only when the files exist.** A sweep that returns a nice summary but no
`cards.json` and `facts.json` gave you nothing instant. So the sweep counts as done only when
`lt prep-check "<transcript>"` prints `verdict: OK` (Meeting Sheet, cards, facts and, for a
presentation, the outline are present and valid). On `FIX` the skill runs `--fix` (cards
derived from the facts) and writes what is still missing between polls; until then
`read_delta` keeps printing `@@DUE prep`.
`prep-check` also warns about card triggers the recorder ignores (one word under 8 letters without
a digit, such as "hubspot" or a first name); `--fix` moves them to the card's `words`, which still
count when cards are matched by meaning. A card whose triggers are all regexes fires only by them,
a card shows by meaning once per call (the Meeting Sheet's "ask now" and red-line cards match by
meaning too, not only by their content words; the exact words stay as the fallback), and a "your turn" card (`"address": true`) is never shown by
the recorder itself: the PM decides when to speak (0.9.2). A fact also matches the last minute of
the other side's talk, not one line; it is skipped when you just said it, when that minute is about
something else, or a second time on the same topic. One line of theirs that matches a fact very
closely (0.18 above the small-talk floor) is enough on its own, without waiting for a second line (0.9.6).
A statement the prepared material answers (a claim, a doubt, a pain nobody answered yet) gets a 🟠
tip with the ready answer, at most 2 in 10 minutes and once per topic. Files you add to a call are the
preparation's primary document: each section gives a fact or card marked `"primary": true`.

### 5.1 During the call

1. A minute before the call, write in Cowork: **`live tips <project>`** (or "лайв
   підказки", "я на дзвінку", "дзвінок почався"). If no project is named, the skill asks.
   Language and length can be added: "live tips acme, internal, Ukrainian, 30 min".
2. The skill runs `lt start`: it checks the install, reuses a recording of the same call,
   refuses another project's recording (`BUSY`), drops `control/start.json` and waits for
   `recording` (5-20 s to load the model). The "Live
   transcriber" Terminal window opens by itself: you do not start it. The recording lives
   in it, because the macOS microphone and system audio permissions belong to Terminal.
   Minimise it (Cmd+M) or keep it behind other windows, but do not close it. If it is
   closed anyway, the recording stops cleanly and the transcript so far is kept.
3. The chat shows `Запис іде: <file>. Мови: я en, дозволені en+es.` ("Recording: …") with
   the detected audience and type, your speech appears in the window within ~30-40 s, and
   a minute or two later the sources line (which Current State and documents were used), the
   meeting checklist from the Live Meeting Sheet (open topics, decisions, risks, promises from
   previous meetings, tickets) and "Підкажу, коли буде що додати." ("I will prompt you when
   there is something to add").
4. From then on the skill speaks only when a trigger fires, and only with a fact. Silence is
   a valid answer: a generic tip is worse than none.

| Level | When |
|---|---|
| 🔴 immediately | A direct question to you; "your turn"; a request that looks like a new requirement; you name a date or an estimate; a contradiction with a recorded decision; a dissatisfaction signal; on client and boss calls, you state a fact that contradicts the tracker or decisions |
| 🟠 as soon as it is ready | A fact for the topic being discussed right now (from the Meeting Sheet, cards or fact book); a decision, owner or date discussed but not fixed |
| 🟠 at most once per `active_rate_seconds` | A question unanswered for ~2 min; the other side switched to another language (short gist); 2/3 of the time with checklist items uncovered; 5 min before the end with decisions not obtained |
| 🟠 only with proactive on, at most once per `comment_rate_seconds` | Comment moments and initiative tips (`references/proactive.md`) |
| silent | Action items, new requests, commitments: they go into the wrap-up |

**Fast start.** By default (`start.mode: window`) the chat asks only what decides where
the recording goes: the project when you did not name it, or the company for your own
interview. Everything else starts from `auto` or the defaults and you correct it in the
window's ⚙ menu: the language and the microphone switch at once without losing the
transcript, audience, type and your interview role rebuild the prep. `start.mode: chat`
keeps the start questions in the chat. You can also steer with one line at any moment:
the format ("discussion", "my presentation", "with the boss") and where to look ("look at
epic X", "the thread about Y").

**Standby start: open the window before the call.** Start a few minutes early (`"standby": true`
in `lt start`; in the app, **Recording starts: When the call begins**). The tips window opens at
once, but nothing is transcribed or written and there are no microphone warnings while you wait
(`state: standby` in `status.json`). Recording starts by itself when the other side has been
speaking for about 5 seconds (`standby_auto_s` in `config.json`), or at once when you press the
green **Start** in the window (or `touch control/go`). The window says "Waiting for the call,
recording starts when someone speaks", and the floating controls get a Start now button. On an online meeting
your own speech starts it too, after the same 5 seconds: when the calendar event has a Meet, Zoom or Teams link
(`"meeting_event": true` in `lt start`) or a meeting app was using the microphone when you started
(`"meeting_app": true`). Your own voice in the room before an
in-person meeting never starts it; after 30 s of your speech the window asks "You are speaking, start recording?".
Everything heard in the last 120 s before the switch (the other side and your own microphone) is
transcribed, so the first sentences are not lost, `status.json` shows `standby_heard_s` (seconds of the
other side counted so far) and `standby_me_s` (seconds you spoke), and the transcript gets a
`--- дзвінок почався ---` (call started) marker.
If the call audio comes in as pure digital silence for 45 s while the sound output is in use, `status.json` says
`call_audio: zeros` and `transcriber.log` notes it, while waiting too. The window stays quiet in standby (a call app
often holds the output open before anyone talks); after the start the "Can't hear the other side" state now also
shows for a call that was never heard at all.

**Context refresh during a call.** For an unexpected call, or when the talk moves to
something the Meeting Sheet does not cover: press ⚙ Context, Refresh, or write "онови контекст" / "refresh context" /
"глянь треди по X" (look at the threads about X). A subagent re-reads the sources plus the
topics of the last 10 minutes, the Meeting Sheet and the cards are updated, and the skill catches up
with everything said meanwhile: 1-3 minutes without new facts, nothing is lost.

**The loop must not fall silent.** Tips exist only while Claude's turn runs. The skill never
ends its turn with a text answer during a call, the keepalive plugin (section 4) blocks it
mechanically, and the window shows a red "Claude is not listening" alert after 75 s
without a poll: then write "continue" in the Cowork chat. The skill then reads the gap from
`lt state`, tells you how long it was and catches up on the missed lines. `read_delta` also
nudges the skill itself: `@@DUE state` when its state was not saved for 5 minutes, `@@DUE
ack` for a setting it has not confirmed, `@@STATUS stale` when the recorder stopped updating.

### The tips window

So you do not have to look at the Cowork window during a call, tips appear in a separate
small window on top of everything else. The recorder opens it when the recording starts,
at the top centre of the screen, under the camera.

The layout since 1.8.0, top to bottom (hover any control for a hint):

- **Top bar:** a recording dot, the call title, the timer, your talk share, `⏸` pause,
  `🎙` mic mute and `⚙` (one menu for everything else). A small "Tips paused" pill shows while tips are
  paused.
- **Transcript and call language (PB-49, PB-125):** the `💬` Transcript button is always in the strip, right next to the mic (`⌘⇧T`;
  a second click closes the panel). The language button next to mic, pause and the bulb (`UA`, `EN`, `UA+EN`) is there
  for the whole call. Its menu has every language the speech model knows, with a search (by name or code): tick up to
  five, say which is the main one with **Make main**, then **Done** or a click outside; Esc changes nothing, **Only
  this** switches to one language in one click. For the first 16 seconds of a call a line under the header says "This
  call is in English" with **Change** and a close button (the compact card shows it too). A pick changes only what is transcribed, from the next phrase; the
  call's output language still follows the language mostly spoken. The picked languages become the default for the
  next call of the same project (PB-266); for all projects, set them in Settings > Transcription. A project with an
  English client starts with English first and keeps your other Settings languages. The menu also has "Tips in" (PB-381)
  for every call: the call's languages as buttons, and **More** for every language with the same search. It changes the
  tips only, and a language picked there that is not one of the call's stays when you change the call language. Without
  such a pick the tips are in the call's main language; switching to one language also moves the tips to it, once the recorder confirms (the message
  says "Call and tips language"). Below 760 px the strip has two rows.
- **Another language heard (PB-267):** when about 20 s of the recent speech is in a language the call does not allow
  (Ukrainian on an English-only call), a strip under the header says "Sounds like Ukrainian." with **Add Ukrainian**
  (keeps the call's languages and adds it), **Switch to Ukrainian** (that language only) and **Not now**. Add and
  Switch work like a pick in the language menu (also kept for the project's next call), and the lines heard in that
  language since then are transcribed again in it. Not now hides it for this call; each language is asked at most once
  per call. Russian is never offered.
- **"Now speaking" line** under it (with speaker identification on): `🗣 Maria` or
  `🗣 Speaker 2`. Click it to rename that speaker, move one line to someone else ("this line
  was someone else") or merge two speakers. Hidden when you speak or nobody does.
- **One alert slot:** only the most important warning at a time, with an action button
  where one helps: "Use Mac mic" when the headset mic froze, "Back to headset" after an
  automatic switch, the red "Claude is not listening".
- **Dock:** the agenda as one line with progress (click to expand: the points with ✓ / ○;
  for an interview the questions, when you lead a stand-up the people), Now/Next in a
  presentation, then pinned cards: 📌 on any tip pins it, the speech, the checklist, the
  status and the wrap-up can be pinned too. An unpinned card goes back to its place in the
  list.
- **Tips:** the newest on top in a large font, older ones below and dimmer. Since 0.25 the newest one shows its
  gist larger, the detail under it, the phrase in quotes and a "from ..." line with the source.
- **Bottom row:** one input and the red **HELP** button (it shows its shortcut ⌃⌥H), plus the
  quick-ask chips (below).
- **`🎙` mute.** The recorder listens to the Mac's microphone and cannot see whether you are
  muted in Meet or Zoom: the state of a meeting app's mute button is not readable from outside,
  and a wrong guess would silently drop your words, so it is a manual button on purpose. Why it
  exists: in a cafe, with music or people talking nearby, you are muted in the meeting, but
  the microphone still hears the room and Whisper would write it down as if you said it. What
  the button does: it turns red (`🔇`), the recorder stops transcribing the microphone (the
  other side is still recorded), the transcript gets the lines `--- мікрофон вимкнено HH:MM:SS ---`
  and `--- мікрофон увімкнено HH:MM:SS ---`, the status shows `mic=muted`, and the skill does
  not count your silence as a problem and does not run the answer check for that time. Press
  it again when you unmute. Every call starts unmuted.
  Muted by mistake (PB-104, the Pacenote app; the skill's window is unchanged): once the other side has talked for 60 s in all since you muted, the
  window and the menu bar panel show "Your mic is muted in Pacenote" with an Unmute button (the
  menu bar icon keeps an orange dot while it is open). It never takes the focus and stays until you
  close it, unmute or the call ends; once closed, a new one comes at most every 5 min while you
  stay muted. A call that
  ends muted gets `--- microphone muted until the end of the call HH:MM:SS ---`. The meeting
  notes list each muted span under Unclear, and a question to you from a muted span is "Not
  heard (mic muted in Pacenote)" in the call summary, not "Unanswered", and is not an open
  question on the call page, Home, Series, the after-call screen or in the follow-up draft. The status has
  `mic_muted_s`, `muted_them_s` and `mic_muted_warn`.
- **The input.** Typing searches the fact book on the Mac at once, no model involved: the
  matching facts show under the field as you type. Enter sends the text to Claude as a
  question (`find: <words>` when the local search found nothing useful: Claude then searches
  the fact book, the project index and one narrow lookup, and adds the fact to the book).
  Typing "стоп" (stop) ends the call like in the chat.
- **`⏸` / `▶` pause tips** (top bar, or Control-Option-P from any app, also while the meeting
  app has the focus). The talk went aside (small talk, an unrelated topic)? Press
  `⏸`: the recorder keeps recording and transcribing and the skill keeps listening and
  logging action items, but nothing automatic appears: no instant cards, no 📌 auto facts, no
  ❓ markers, "Who is speaking?" cards wait in a queue. The input, 🆘 and answers to your
  questions still work. `▶` resumes from the live topic of the last ~2 minutes, not from
  where tips stopped.
- **HELP NOW** (the red HELP button, or Control-Option-H from any app). For the moment you
  are speaking and cannot type. At once, with no model,
  the recorder shows the best matching facts and cards for the topic of the last minute (by
  meaning with the semantic layer, by keywords without it) and up to 2 snippets from the
  project folder. Claude then sends one 🔴 item with the next sentence you can say right now:
  the answer to the open question, the fact with its number, or a bridge ("Let me give you
  the exact number after the call."). It ignores every rate limit.
- **❓ question marker.** When the other side asks something, the recorder marks it in the
  window at once (`❓` and the first words of the question); Claude's answer replaces it.
  Since 2026-10-22 only real work questions get it: a line that names you and asks, a line
  with a work word (estimate, deadline, status, price, release...) or a question about time or
  amount ("when...?", "how much...?"). Songs, small talk and a bare "?" do not. The line must
  really ask: greetings ("How are you?", "Can you hear me?"), exclamations and cut sentences
  get no marker. A greeting with a real question in it still gets one ("Hello, what's the
  status?").
- **Fewer, fresher cards.** One card per topic for 10 minutes. A card that makes the same point
  as one shown in the last 10 minutes (the same question asked again, or the same gist in other
  words) takes that card's place instead of adding one. This holds for a "what is going on"
  card from your own line too. Two different questions about the same thing keep two cards. A tip whose talk has moved to another
  topic by the time it is ready is not shown; a direct question to you that is still open is
  shown, marked late, for 2 minutes, and not after that. When you answered a question aloud, a
  different question on the same topic still gets its card. A risk card is shown only for
  money, a deadline, the scope, access or a dependency of the project, never for an everyday
  cause (a SIM card, the power, a UPS, the mobile network, health), at most one per topic in 5
  minutes; on a daily or a stand-up risks go to the notes only. The 🔎 project search starts
  only for a work question, and a search that finds nothing shows no card. A card never names a
  voice "Speaker 4" or by its cluster tag: it says "the client" instead.
- **Quick asks** (chips by the input): **Suggest reply** (a ready answer or comment on the
  current topic), **Catch me up** (the last ~5 minutes in 3-5 lines), **Decided so far**
  (decisions and action items with owners and dates), **What to ask now** (1-2 questions for
  the open points). Answers come from the transcript, no lookups, in a few seconds.
- **⚙ menu**, five parts:
  - **Call:** type, interview role, audience, language, microphone, proactive tips (and their
    comment rate when on). Language and microphone are applied by the recorder at once (a
    `--- мова ---` / `--- мікрофон ---` line marks the switch); the rest goes to the skill and
    shows as pending until the skill confirms it.
  - **Display:** text size slider (also Cmd+ and Cmd-), opacity (only the background fades: the text stays fully opaque
    with a soft halo and stays readable at low opacity), always on top, the interface
    language (English by default, or Ukrainian), Stealth (below) and the "Local AI (Ollama)"
    switch (the semantic layer on or off for this call).
  - **Context:** "Meeting Sheet from HH:MM" and Refresh (a context refresh, above).
  - **Diagnostics:** what the old status line showed: recording state, line count, delays,
    warnings.
  - **Help:** every button and option explained in the window itself.
- **Interface language.** English by default; Ukrainian in ⚙ Display. Tip gists follow it: in
  Ukrainian when the interface or the call is Ukrainian, otherwise in English. Ready phrases
  always come in the language you are expected to speak. Quick asks reach the skill in English
  whatever the interface language.
- **⚡ Instant cards.** The prep writes 15-40 cards (trigger phrases in every call language
  and a ready tip) into `<transcript>.cards.json`. The recorder matches every new line itself
  (by keywords, and by meaning with the semantic layer) and shows a card within 1-2 s,
  before Claude thinks; Claude then only adds what the card could not know.
- **✓ / ~ / ✕ on every tip.** Used it, partly, or not useful. After ~ or ✕ the window offers
  one-click reason chips (wrong fact, too late, too long, not relevant, not for this client) and an optional
  short comment. The skill acts by the reason: a wrong fact is checked and fixed at once, "too long" makes tips of
  that kind shorter, two "not relevant" switch a card off for the rest of the call, "not for this client" switches
  that card off at once. 🔴 tips and
  📌 facts are never muted. The wrap-up counts all of it.
- **Delay on view.** Each tip shows how long after the phrase it appeared ("+18s", orange
  over 20 s); Diagnostics shows the median and "transcript N s behind" when speech
  recognition is slow. A tip that lands after you started answering is shown dimmed and
  logged for the lessons.
- **Talk meter** in the top bar: your share of the talk time and your current monologue
  (orange after 1:30).
- **It is an ordinary window:** drag it, resize it, minimise it (yellow button or Cmd+M)
  and close it (red button or Cmd+W). Closing it does not stop the recording. It remembers
  its position and size.
- **Closed it by accident?** Write "відкрий суфлер" (open the prompter) in the chat, or run
  `touch ~/code/Tools/live-transcriber/control/prompter` in Terminal. The window opens again
  within a second with every tip since the start of the call.
- **Stealth and screen sharing.** ⚙ Display, Stealth is on by default: the window asks macOS
  to keep it out of screen sharing and screenshots (`sharingType = none`). Turn it off when
  you want to demo the window or take a screenshot of it. The switch needs the window built
  by 1.8.0 (re-run `install.sh` after updating). Whether a given meeting app honours stealth
  depends on how it captures the screen, so check it once yourself (section 10).
  **Verified 2026-10-11:** Google Meet in Chrome on macOS 26, sharing the entire screen, the
  window is not in the shared image. Other apps (Zoom, Teams) not verified yet. If in doubt:
  share a window or a tab, not the entire screen.
- **Where tips go** is set by `tips.output` in `settings.yaml`: `window` (the template
  default), `chat` or `both` (when the key is missing). The chat stays as a fallback.
- **Demo without a call:** `python3 ~/code/Tools/live-transcriber/bin/demo_prompter.py`
  opens the real window with a scripted call (about 2 minutes). `bin/prompter --demo` shows
  only three static tips.

Under the hood: the skill appends tips as JSON lines to `<transcript>.tips.jsonl`, the
window shows them; questions typed in the window go to `<transcript>.inbox.jsonl`, and
`read_delta.py` hands them to the skill as `@@ASK` lines. Settings, ratings, 🆘 and ⏸ go
the same way and arrive as `@@SET` and `@@SOS`.

### Presentation split view

With meeting type **Presentation** and a prep that has slides (`<stem>.slides.json`, written by
the presentation prep next to the outline), the tips window becomes twice as wide and splits into
2 halves: slide cards with the full text of your speech, and the usual tips stream. The skill and
the app behave the same.

- **One slide at a time.** Cards snap into place; move with the arrow keys, the ◀ ▶ buttons or
  the mouse wheel.
- **Timer.** Set the limit in minutes: the planned time of every slide scales to fit it. The
  pace line shows your words per minute (slow, ok, fast).
- **Auto** turns the cards on schedule with a short signal and warns 10 s before the end of a
  slide. Turn it off to move by hand.
- **Trim** hides the paragraphs marked as safe to skip, for when you run late.
- **My slides / All slides.** When several people present, show only your part or the whole deck.
- **Paragraph kinds** on a card: read aloud; may skip (dimmed, labelled); a hint for you, not to
  be read (small, grey); a colleague's line right before your part (orange), so you know when to
  start.
- **Plan vs actual.** At the end a table compares the planned and the actual time of every slide.
- **📑** hides or shows the cards, **⇄** swaps the 2 sides (remembered between calls). The window
  grows towards the cards, so the tips stream stays where you put it.

### Speaker identification (optional)

The system channel holds everyone on the other side, so without this layer they are all
`Співрозмовник` (them). With `bin/install-voices.sh` installed, the recorder tells the voices
apart on the Mac (sherpa-onnx with a WeSpeaker voice model) and you name them.

- **Clusters.** Every phrase of 1 s or more gets a voice print in a separate thread. Phrases
  join the closest speaker, a new voice opens `Speaker 1`, `Speaker 2`, ... Lines are tagged
  in the transcript (`Співрозмовник [S2] (es): ...`).
- **Voices after the call on a busy computer** (PB-355, `rules/asr.yaml` > `speakers`). Voice prints run during the
  call only while the speech model has headroom: a measured real-time factor of at most 0.3 (`asr_model.json` for
  the call's model and power state, or this call's own measure after 60 s of speech). Above it the other side's
  lines are kept in memory untagged, and after End call they get their speakers before `named.md` and the notes:
  the voice prints run while the end of the call is transcribed and then until 25 s after End call, longest lines
  first (a line left over takes the speaker just before it). During such a call there is no "Now speaking" line and
  no "Who is speaking?" card; a voice the library knows is still named by itself, the others on the call page. A computer never measured works as before. If the recorder quits
  before the end of the call is transcribed, that call gets no speakers. On Windows the Small model on a CPU is
  usually over 0.3, so most Windows calls name their voices after the call.
- **Voices come back when the computer is free again** (PB-378, `rules/asr.yaml` > `speakers`, `call_measure`).
  On the Mac voices are always named live, as in 0.35.1: the postponing above does not apply there (owner decision,
  24.12). On Windows the call's own measure is a sliding window over the last 60 s of speech, without the decodes of the first 15 s
  after the model loads. The voices wait only after 30 s of slow decodes while the window stays over 0.3, and they
  come back after 60 s of decodes at 0.25 or under (a stricter bar, because live voice prints add work); the lines
  held meanwhile are tagged in their order, one line at a time, only while no segment waits for the speech model.
  At most 4 switches per call, and a computer that keeps changing ends with the voices waiting. A call does not
  save its speed to `asr_model.json` when other programs kept the computer busy (the load average over 1.0 per core
  in more than a quarter of the call; Windows has no load average, there it is saved as before), so neither the next call nor the model choice
  starts from a figure of a busy computer, and a bad saved value is replaced by the next call on a free one. While
  the voices wait, the Speakers bar stays with one line why, "Who said this?" offers the people of the invitation
  at once, and a name you gave a line by hand stays in `named.md` when its voice is tagged later.
- **"Who is speaking?"** After ~8 s of speech of a new voice, a card asks for a name, with
  the last quote and its time. The suggestions come from your local voice library (people
  you named on earlier calls, with a match dot) and from the project people (full names from
  the project config). Pick one, type a name, or Skip. **A name is never assigned
  automatically:** you decide, the skill never guesses.
- **Fix it live.** The "Now speaking" line opens rename, "this line was someone else" and
  merge (one person split into two speakers). Every change applies to the whole call, past
  and future lines.
- **It never slows anything down.** A line and a tip never wait for a speaker: the voice tag
  may arrive a few seconds after the line, and the skill gets it as `@@SPEAKERS`. Tips,
  action items and the wrap-up use the names when they are known.
- **After the call** the recorder writes `<title>.named.md`, the transcript with names (the
  original file stays untouched), and the wrap-up counts lines per person.
- **Who is remembered where** (since 2026-10-22). Your team (the team table of the project
  config, sent as `people_team`) is remembered for every project; anyone else is remembered for
  this project only, so one client's voices are never suggested on another client's call. On a
  public call (a webinar, a conference: `voices_remember: false`, or **Public call** in the app)
  you can still name speakers, but nothing is saved. Older entries without a scope stay visible
  everywhere. The app lists the library with **Forget** in Settings > AI > Speakers.
- **Where voice prints live:** only on this Mac, in `<tool_root>/voices/voices.json` (at most
  20 prints per person). Never put `voices/` in a repository. Section 11 has the privacy side.
- **Fix it after the call** (0.26.2, app). On the call page's **Transcript** tab the name above a line is a menu:
  **Rename** (suggestions "Sounds like ..." from the voice library, the project people, or **Type a name...**), **Same
  person as** (merge two speakers), **Remember this voice** and **Side** (Team / Client). The same menu opens on a right
  click of a speaker chip; a plain click still filters. Right-click a line for **Said by...**: give only that line to
  another speaker, a project person or **Someone else...** (a new speaker). Every change applies to the whole call and
  `<title>.named.md` is written again; the original transcript is never changed. While the call is still recording
  the tab is read-only.
- **Voice prints of a call** (0.26.2). On End call the recorder keeps `.work/<title>.voices.json`: one voice print per
  line, never audio, only on this Mac. A name fixed after the call teaches the voice library by the same rule as
  during the call (only the lines that sound like the speaker; editing again never adds a print twice). Names from the
  series roster or from Google Meet and every voice of a public call are not learned until you name the speaker
  yourself or pick Remember this voice. A call recorded before 0.26.2 has no voice prints: you can fix its names, the
  voices are not remembered, and the tab says so.
- **Rewrite notes** (0.26.2). After a speaker change the Transcript and Meeting notes tabs say the notes still use the
  old names, with **Rewrite notes**. AI writes the whole notes file again from `<title>.named.md` (the After the call
  way, about the cost of the first notes, counted in your spend and the call history); names are never replaced as
  text. The old notes stay until the new ones are written, and you can leave the page meanwhile. Open tasks of this
  call that you have not touched move to their new owner instead of getting a twin; your own edits on the call page
  (decisions, questions, risks, agenda) stay. On the Notion meeting page, Decisions, Action items, Open questions and
  Risks are updated; TL;DR, Recap and Topics there keep the old text for now.

Thresholds and how they were tuned: the tools README, "Speaker identification".

### Microphone reliability

A headset mic can freeze without any notice from macOS, typically right after you unmute
in Meet: no audio at all arrives, and the call goes on without your words. Since 1.8.0 the
recorder watches for it:

- **Watchdog.** No mic audio for 12 s, or only exact digital zeros for 10 s while you are not
  muted, counts as a stall. The recorder restarts `audiocap` (terminate, then kill), backs off
  up to 60 s between tries and never gives up. Recovery counts only when real audio arrives
  after the restart.
- **Automatic switch.** After 2 failed restarts in a row it switches to the Mac's own
  microphone (`--- мікрофон: перемкнув на мікрофон Мака ---` in the transcript). The window
  alert offers "Back to headset"; while the mic is stalled it offers "Use Mac mic".
- **Direct capture (2026-10-22).** Some USB headsets and dongles deliver no audio at all to
  macOS's usual audio engine (AVAudioEngine), and a start could hang there. `audiocap` now reads the input device
  directly when the engine gives no frames (`--mic-backend direct`), and the recorder starts the
  microphone before the system audio tap, because starting both at once could hang the mic.
- **Start-up watchdog.** `audiocap` that hangs at start (for example on a permission prompt
  nobody answers) is stopped after a timeout and started again, so the recording does not
  sit silently.
- **One marker per episode.** The transcript gets one `--- мікрофон завис ---` line per
  stall episode and `--- мікрофон відновився ---` when audio is back, not a line per retry.
  The skill sends one 🔴 "Мікрофон не пишеться" (mic is not recording) and one "Мікрофон
  повернувся" (mic is back), and never claims you have not spoken while the mic was stalled
  or muted. The wrap-up lists the restarts and the minutes of your speech that may be missing.

### Local semantic layer (optional)

Keyword tips work without it. With a local embedding model (Ollama with `bge-m3`) the
recorder also understands paraphrases in Ukrainian, English and Spanish: "how long will the
admin history take?" finds the fact "Admin audit logs: 16 h".

- **During the call:** facts and cards fire by meaning, not only by keywords; 🆘 HELP NOW
  picks facts by the topic of the last minute plus 1-2 snippets from the project index; the
  `find:` search and `lt search` look through the project's files. Every line is embedded in
  a separate thread with a short timeout: transcription and tips never wait for it.
- **The project index.** `lt index "<project folder>"` embeds the project's text files
  (`.md`, `.txt`, `.csv`, small `.json`), including the local Notion mirror (`_notion/`, made by
  [`notion-mirror`](../../notion-mirror/README.md)),
  into Pacenote's own folder on this Mac (`~/Library/Application Support/LiveTips/index/<folder name>-<code>/`),
  never into the project folder, so Google Drive or another sync app does not upload it. It is incremental (only new or changed files; in a changed or
  moved file only the chunks whose text changed are embedded again, the rest keep their vectors) and
  during a call the recorder indexes fresh files in the background, only while transcription
  is idle. Skipped: `.git`, `repos/`, archives, binaries, files over 2 MB, call artefacts
  (only transcripts are indexed) and anything that looks like a secret (`secrets` folders,
  `.env`, names with password, token, credential or API key). Older versions kept the index in
  `<project>/.livetips-index/`: Pacenote still reads it until the new index is built (unchanged files are not
  embedded again), never writes to it and never deletes it. Once the project has been indexed again you can remove
  `.livetips-index/` from your project folders yourself. Moving a project folder builds its index once more.
- **Per project, not the whole work folder.** One index per project keeps clients apart (a
  snippet from another client's folder must never surface on a call), stays small enough to
  build in minutes instead of hours, and keeps the hits precise. A shared folder can be added
  with `--extra`.
- **Is it worth it?** Every hit and near miss is logged with its score to
  `<title>.semantic.jsonl`, and the wrap-up adds one line with the numbers for the call, so
  you can judge on your own calls whether it helps. The "Local AI (Ollama)" switch in ⚙
  Display turns it off for a call; when Ollama is not running the layer is `off` with the
  reason and the recorder retries every 30 s.
- **16 GB Mac.** `bge-m3` takes about 1.2 GB next to Whisper (about 1.6 GB). Since PB-272 the call's lines are
  embedded together in one request every 6 seconds (`semantic_batch_s`; a question of the other side goes at once),
  and not at all while the call has no fact and no card to match (HELP NOW embeds the recent lines when you press it, within the same 2 seconds it waited before);
  the semantic summary line in the log gives the batches and the skipped lines. The built-in engine uses 2 processor threads and
  indexing runs at background priority (`defaults write <bundle id> embedThreads -int 4`
  gives the engine more threads). Since 0.26.3 the built-in engine is not kept running: it starts when a call, the
  index or a Meeting Sheet needs it (about a second) and quits after 10 minutes without work, so it frees its memory between
  calls; after a call it quits within a minute once nothing uses it (`embed_release_s`, 40 s), while the call's
  quality check, project memory or `lt index` still work it stays up; during a call it stays up (`defaults write <bundle id> embedIdleExit -int 0` keeps it running
  all the time, another number sets the idle seconds). The recorder never indexes project files during a
  call: the app indexes the files changed before or during it after End call (on the Mac once it is on power;
  without the app, run `lt index` after the call). Under memory
  pressure set `semantic_enabled: false` in `config.json`.

Commands, thresholds and the index format: the tools README, "Semantic layer (Ollama)".

### What a tip looks like

Built for a small Cowork window at the top centre of the screen, under the camera, so the
eyes do not wander. Every tip is up to ~9 lines, no tables, headings or links. Since
2026-11-05 a tip is written in plain human sentences, not a telegram: after one read you know
what is going on and have enough to build your own answer.

1. **Gist**, bold: emoji and one plain sentence about who says or asks what and what it means
   for you, max 14 words ("Mike asks who signs off security", not "Security sign-off owner").
   Always first. Language: Ukrainian when the window interface or the call is Ukrainian,
   otherwise English.
2. **Detail** (Why before 0.25), a quieter line: 1-2 sentences of context, max 35 words: what exactly is asked,
   what the Meeting Sheet or the facts say, what to avoid.
3. **Phrase**, in quotes, in the language of the call. What you can say, as people talk:
   the answer first, then a reason or a next step, 1-3 sentences. In English: simple
   everyday words, active voice, no idioms, up to 40 words.
4. **Facts**: up to 3 full lines of up to 16 words, with numbers. A tip carries one phrase or one
   fact line; longer only for the speech, "your turn", the agenda, catch me up and 🆘.
5. **Source**: one short line, where the tip comes from and its date ("Release plan · Nov 14"). The AI
   writes it with the tip; when it leaves it out, the app names the documents of the facts the tip used.

A long phrase gets a smaller font, so the main card does not fill the window. The window menu (⋯) has
**Hide the main card**: all tips then go to one feed, newest on top, each with its question above it; a click
on a row still opens that tip big, and **Show the main card** in the feed header brings it back. The choice is kept
on this Mac.

**In the Pacenote app (0.25).** The tips window draws the same parts as key, detail and source. The newest tip sits
on a lighter surface with a mark (a yellow bar on the left in Roadbook, a rule on top in Broadsheet) and slides in,
unless Reduce motion is on: the gist is the large key line, the detail a quieter line under it, the ready phrase in
quotes, and at the bottom "from Release plan · Nov 14". When someone asks a question, the question is the small line on
top and the answer is the key. The transcript reads quieter than the tip, Help now is an outlined button and End call
sits in the window's header (it asks the same question as before). The compact card under the camera (section 14.1z12)
shows one tip in the same order. Tips written before 0.25 still show their context and source.

**No abbreviations:** "a new request", not CR; "date", not ETA. No ticket keys either, the
topic name instead. People and product names stay as they are.

Examples on an English call with the Ukrainian interface (the English interface gives the same gists in English):

> **🔴 Нова вимога. Не погоджуй зараз.** (New request. Do not agree now.)
> "Good idea. I will write it down. We will check it and come back to you."

> **🔴 Неточно: реліз 15.10, не 10.10** (Inaccurate: release 15.10, not 10.10)
> "Sorry, a small correction. The release date is October 15."
> _рішення від 30.09_ (decision of 30.09)

> **🔴 Заперечення: це занадто довго** (Pushback: too long)
> "I understand, it is a long time. Most of it is the integration and the tests. We can cut the scope or ship it in two stages; which do you prefer?"

> **🔴 Навіщо це: оновлення бібліотеки** (Why: the library update)
> "It is invisible, but without it the login stops working in December. We decided it on 30.09 and the alternative was to do it later at twice the cost. It is your call."
> _рішення від 30.09_ (decision of 30.09)

On an internal Ukrainian call both the gist and the phrase are in Ukrainian.

A 🔒 tip relies on an internal source and must never be repeated to the client. The skill
never suggests an estimate in hours: "the assignee gives the estimate, log it and come back".

**Questions during the call.** Type anything in the chat ("what did we promise on X?",
"status of ACME-123?"). The skill answers briefly from the Meeting Sheet and the transcript, then
keeps listening from the same place. If the loop stopped, write "продовжуй" (continue).

---

## 6. How to end the meeting

Three equivalent ways. Each closes the transcript with a
`--- кінець запису HH:MM:SS ---` (end of recording) line.

1. **In the chat (the normal way):** write `стоп`, `все`, `кінець`, `кінець дзвінка` or
   `end live` (or type "стоп" in the window). The skill saves its state and runs `lt stop`,
   which waits up to 60 s for the last phrases to be transcribed; then it reads the final lines.
2. **In the "Live transcriber" Terminal window** (it opened by itself at the start): Ctrl+C
   or close the window. A backup path when the chat is not at hand. The skill sees
   `stopped` on the next poll.
3. **Automatically:** after at least 20 lines, if there are no new lines for
   `idle_stop_minutes`, the skill asks once "Has the call ended? Stopping in 2 min" and
   stops. Hard limit: planned length + 20 min, or `hard_cap_minutes`.

Important (the skill): **closing Zoom/Meet does not stop the recording** (the app stops by itself, see "Stop the call when the meeting ends"). The tool keeps listening to
the system audio (music, videos). One of the three ways above is required.

By hand, without the skill: `touch ~/code/Tools/live-transcriber/control/stop`.

### 6.1 Continue an ended call (the app)

Ended a call too early (End call by mistake, Meet dropped you and Pacenote stopped the call by itself, or a switch
to Up next did not start the next call)? **Continue call** goes on with the same call and live tips:

- **Where.** In the menu bar panel, under Start a call now, and on the call page of that call, next to Ask. The
  tooltip says until when. It is offered for 60 minutes after the end and only while no other call has started; any
  other start (Start call, Up next, a calendar start, End and restart) ends the offer. After an app restart within
  the 60 minutes it is there only when the call's state could be restored; otherwise it is hidden. A call that was
  still recording when the app quit or restarted (and was never continued) is not offered. No notice, banner
  or sound comes from it after any end, also after an automatic stop: only the button. Continue needs the same as a
  new call: you are signed in (with two-factor setup done when your organization requires it), live tips are in
  your plan and the Setup parts a call needs are there. It also waits, as a new call does, while another start is
  running or a background update installs a part of Python, and it is refused when another app on this Mac runs that
  meeting's call. The Sales qualify reminders keep part 1's pace (none again at once after Continue), and the tip
  rating of a continued call runs once, over the whole call's minutes.
- **"Finishing the call…"** (disabled) while the ended part's tips engine finishes (at most 25 s) or while the
  rebuild of an earlier continue still runs. **"Continuing…"** after the click, until the recorder answers.
- **One transcript.** Part 2 goes into the same transcript file after one line `--- call continued 14:52:07 ---`
  (in the window language); the tips file and the other call files continue. The tips window opens on the same call;
  its call timer counts from the start of part 2.
- **Tips on part 2 only.** The tips engine reads part 1 as context (what was said, the cards, the Sales state), but
  no tip, card or answer is started by a part 1 line again.
- **One result at the second end.** The notes are written again over the whole call; the Notion meeting page is
  updated in place (one Pacenote section, one transcript sub-page with the whole transcript; the old sub-page goes to
  the Notion trash); decisions, risks and tasks of part 1 are not added again, also when part 2 words them a little
  differently (a normal call keeps the exact match, so two different decisions never merge; one part 1 item is matched
  to one item only, so a new part 2 decision that looks like a part 1 one still gets its own page); the server keeps one call
  with the recorded time of both parts (without the gap). If the Notion page of part 1 was deleted or is in the trash,
  one new page is written as for a normal call.
- **Recording.** A recording made during part 2 is a separate file, named "(part 2)" in Drive (for example
  `2026-11-26 14.52 Weekly sync (part 2).mp4`, the time its recording started). Parts are never stitched.
- The automatic add of part 1's tasks, risks and decisions waits when you continue before it ran, and runs once
  after the whole call.
- **A long part 2 or a restart.** Part 2 may run past the 60 minutes: part 1 is kept until part 2 has ended, so the
  second end still covers the whole call. If part 2 stopped while Pacenote was closed, its second end runs when
  Pacenote starts again.

---

## 7. What happens after the call

### 7.1 Wrap-up in the chat

Action items (who / what / when), new requests, our commitments, open questions, "answers
worth coming back to" (question → what is wrong → how to close it), checklist items not
covered, the transcript path, the link to the Notion page. People are named as you named
them in the window; unnamed voices stay "Speaker N". Then the skill only offers next steps
(report, change-request, risk-register) and runs nothing without a command.

All numbers come from `lt wrapup-data`, never counted by eye: lines, languages and lines per
speaker, tips shown by kind, ratings with reasons, cards fired, 📌 facts, late tips, tip
delays (median and max), the longest gap between polls, mic stall restarts and one line on
the semantic layer. A short wrap-up item ("Дзвінок завершено", call ended) always goes into
the window too; `read_delta` prints `@@DUE wrapup` until it is there. Client calls add the
client signals (quotes with times) for `client-satisfaction-tracker`.

### 7.2 The Meetings DB page (automatic)

**No duplicates.** You often record the same call with Notion AI Meeting Notes. So the skill
first looks for this meeting's page: the link you gave, else Notion AI meeting notes started
within 20 minutes of the recording, else Meetings DB pages of that time window (it searches
again after ~60 s: Notion AI may finish its page late). Found one: it appends one section
"Pacenote: підсумок і роздуми" (older pages: "Live Tips: ...") at the end, whatever the page already holds, never edits
existing blocks, adds its transcript only when the page has none, and fills `Project`,
`Workspace`, `Date` only when empty. Several candidates: it asks which one. None: it creates
one page in the project's `notion.meetings_db`:

| What | Value |
|---|---|
| Title | `<generated name> @<start date-time>`. The skill writes the name from what was actually discussed (2-6 words, in the language of the call). The date-time in the title is a Notion date mention, a clickable date like in native AI Meeting Notes |
| `Date` | Meeting start date and time (`started_at` from `status.json`, with the Mac's UTC offset) |
| `Project` | The project page (`notion.project_page_id`) |
| `Workspace` | The workspace the project belongs to: read from the `Workspace` relation on the project page (fallback `notion.workspace_page_id`). Example: the project belongs to the workspace of the company you work for |
| `Meeting type` | Only if the meeting type exactly matches an existing option; the skill never creates options |
| `Summary` | 1-2 sentences |
| Body | An AI Meeting Notes block with the transcript, then a "Підсумок" (wrap-up) section: action items as to-dos, new requests, open questions |

**Notion API limit (verified 2026-10-11).** The `Transcript` and `Summary` sections of an AI
Meeting Notes block cannot be written through the API: the Notion spec says writing
`<transcript>` errors. Notion AI summary generation cannot be triggered through the API
either. So:

- the transcript goes into the **Notes** section of the AI Meeting Notes block (one line per
  paragraph);
- the summary is written by the skill itself (`Summary` property and the wrap-up section);
- if you want Notion AI's own summary, press Notion AI in the block manually.

A technical detail, so nobody steps on it twice: `notion-create-pages` stores
`<mention-date …/>` in a title as literal text. The skill therefore creates the page with a
plain name and then sets the title with the date through `notion-update-page`
(`update_properties`), which does parse the mention. Then it fetches the page and checks
the title, the properties and the line count.

If the meeting was recorded with Notion AI Meeting Notes (fallback, section 8), no second
page is created: the real transcript is already in Notion.

---

### 7.3 Lessons from your notes

Anything you write during the call that is not a question ("here the better answer was ...",
"no such tips", "too late") is collected together with the ✓ / ✕ ratings and loop problems.
After the call the skill shows two numbered lists: **project lessons** (they go into
`<project folder>/live/lessons.md`, which every next prep of that project reads first and
turns into Meeting Sheet rules and cards) and **skill changes** (problem, change, where). Nothing
changes without your "yes"; approved skill changes come as a card to save (or a `.skill`
package) plus a line in `Skills/live-tips-changelog.md`.

---

## 8. Fallback: Notion AI Meeting Notes

If the Mac is offline or live-transcriber does not start, turn on Notion AI Meeting Notes
and give the skill the meeting page link. The skill then reads the transcript from Notion.
Tips are less precise: Notion has no speaker labels and sometimes renders Ukrainian speech
as rough English. There is a separate skill for this mode, `notion-live-tips` (not part of
the package).

---

## 9. `settings.yaml`

| Key | What it sets |
|---|---|
| `user.me_label`, `user.them_label` | Channel labels in the transcript |
| `user.tips_language` | Language of the chat wrap-up. Tip gists follow the window interface language (English by default) unless the call is in Ukrainian |
| `user.name_aliases` | How people call you on calls (all forms and languages): the "Your turn" trigger and a hint for Whisper |
| `user.timezone` | Fallback IANA zone. Usually not needed: live-transcriber writes the Mac clock zone and offset into `status.json` itself (Notion accepts `Europe/Kiev`) |
| `start.mode` | `window` (default): the recording starts at once with defaults (audience and type `auto`); audience, type, role, language and microphone are corrected in the window's ⚙ menu. `chat`: the start questions are asked in the chat first |
| `start.ask` | Only with `start.mode: chat`: `true` asks the call language and the microphone; `false` uses the defaults from this file |
| `audio.mic` | Which microphone to record: `default` = whatever the Mac uses as input now (AirPods, Jabra or other headsets, or the Mac itself), `mac_mic` = always the Mac's own microphone. You can also say it when starting: "live tips, mac mic" |
| `workspaces` | Optional: general calls about several projects (title, `project_root`, list of project slugs); listed first in the project question |
| `project_roots` | Optional: the recording folder per project slug, overrides the project config |
| `hiring.coach` | Optional, for the Coach role (the old key `hiring.candidate` is still read): `root` (recordings of calls without a project), `workspace` (your personal area in the Workspaces DB: Coach calls without a project are filed there, and Knowledge Base docs linked to it serve as prep notes), `facts_doc` (a Knowledge Base doc with your talking points: key messages, numbers, results, prepared answers; the only source of facts about you), `notes_folder` (optional local prep notes) |
| `paths.work_root` | Mac folder connected to Cowork |
| `paths.tool_root` | Where live-transcriber lives |
| `languages.internal` | `me_lang` (main mic language), `me_langs` (languages you may switch to, e.g. `[uk, en]`), `langs` (all call languages, the first is the main one, e.g. `[uk, en]`) for internal calls |
| `languages.client` | The same for client calls; `from_project` = `client_language` from the config |
| `languages.per_project.<slug>.<internal\|client>` | Override for a specific project |
| `tips.active_rate_seconds` | Minimum gap between non-red tips that do not answer the live topic (default 45). A tip that answers what is being discussed goes out as soon as it is ready |
| Settings > AI > Tips > Tip frequency | `fewer` / `normal` (default) / `more` / `off` (PB-121). Multiplies the gap above by 2, 1 and 0.5 (`rules/diet.yaml` > `tip_frequency`), so 90, 45 or 22 seconds, and the co-driver gaps the same way (`codriver_reflect_gap_s` 90, `codriver_primer_gap_s` 60). Answers to a live question and red warnings keep their own timing. `off`: no automatic cards on a call by default, red warnings included; the Tips switch in ⚙ Call can turn them on for that call, with the Normal gaps. Help Now and typed questions always work. Read at the start of a call; a tips engine restart keeps the level and the call's Tips switch |
| Settings > AI > Tips > Agreement check | On (default) / off (PB-149). On: a quiet card when the other side holds you to an agreement your commitments register says otherwise about (see the commitments register below). Sent to the engine as `agreement_check`; off, nothing of the check runs in a call. Read at the start of a call |
| `tips.rate_seconds` | The same, when active mode is off (default 90) |
| `tips.proactive` | `off` (default since 1.8.0) or `on`: comment moments and initiative tips. Also in ⚙ Call |
| `tips.comment_rate_seconds` | Only with proactive on: minimum gap between comment and initiative tips (default 60; ⚙ Call overrides it, `0` = off). `tips.comment_prompts` from older settings still works as the on/off for comment moments |
| `tips.late_after_s` | `read_delta` marks a tip late when you started answering more than this many seconds before it landed (default 6) |
| `tips.research` | Background research jobs during the call: `enabled`, `max_jobs`, `max_running` |
| `tips.answer_check` | Check your own answers (client and boss calls; silent on team calls) |
| `tips.side_talk_summary` | Summarise the other side talking among themselves in another language |
| `tips.output` | Where tips go: `window` (the tips window, template default), `chat` or `both` (when the key is missing) |
| `tips.idle_stop_minutes`, `tips.hard_cap_minutes` | Auto-stop |
| `model_hint` | Which Claude model to use for the session (see section 5.0) |

**Where `settings.yaml` lives.** It is a file inside the `live-tips` skill in your Claude
account, not a separate file on the Mac. To change it, edit the file in the skill folder and
upload the skill again (a zip with the `live-tips/` folder holding `SKILL.md`, the
`references/` folder and `settings.yaml`; a zip without `references/` gives a skill that
says a module is missing) in Claude settings, Skills section. The template in this
repository is `skill/settings.yaml`.

Fine recognition parameters (`vad_mode`, `end_silence`, `max_segment`, echo window,
`lang_bias`, `gap_resync`) are in
`DEFAULTS` in `src/transcriber.py` and can be overridden in `config.json`. The optional
layers are tuned there too: `speakers_enabled`, `speaker_join` (0.45), `speaker_suggest`
(0.5), `speaker_prompt_s` (8); `semantic_enabled`, `semantic_fact_min`
(0.55), `semantic_card_min` (0.60), `semantic_margin` (0.08). The tools README explains each.

---

## 10. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Red "Claude is not listening" in the window | Claude's turn ended and nothing reads the call. Write "continue" in the Cowork chat. Install the keepalive plugin (section 4) so it does not happen |
| "Pacenote's components are not installed on this Mac yet." in Search, Review follow-up, Prepare, the preparation form or Help > Ask about Pacenote | The speech engine and its tools are not installed (or were removed). Press Install components: it opens the same install window as Home and Settings > Components. Other failures of these places say a short sentence; the details are in the app log |
| "No AI is connected: sign in to one or add a key in Settings > AI." in Call memory, the tips window, Help > Ask about Pacenote or the notes notice after End call | No AI is signed in (for example the ChatGPT account signed out of Codex). Press Open Settings > AI and sign in or add a key. The transcript is saved: make the notes later on the call page. A failure of a signed-in AI (a limit, no credit, a rejected key) keeps its own sentence |
| No ⚡ cards appear, the fact search finds nothing | Cards and facts come from the prep: `<transcript>.cards.json` or `.facts.json` is missing (the Meeting Sheet is still being built, or the sweep returned without them). `lt prep-check "<transcript>"` says what is missing; `--fix` derives cards from the facts. Refresh in ⚙ Context or prep ahead |
| Red "Мікрофон не пишеться" (mic is not recording), `mic=stalled` | The mic stream froze (often after an unmute in the meeting app). The recorder restarts it by itself and switches to the Mac mic after 2 failures; press "Use Mac mic" to switch at once. `lt status` shows `mic_frames_growing=yes\|NO`. If it keeps happening with one headset, set `audio.mic: mac_mic` |
| The mic switched to the Mac by itself | The automatic switch after 2 failed restarts. Press "Back to headset" in the alert, or ⚙ Call, Mic |
| No "Who is speaking?" card, no "Now speaking" line | Speaker identification is not installed or failed: `lt status` / `status.json` show `speakers: off` with the reason. Run `bin/install-voices.sh`. The card also waits while tips are paused |
| One person shows as two speakers, or two people as one | Thresholds: merge the two in the "Now speaking" popover, or fix one line. If it happens on every call, adjust `speaker_join` in `config.json` (stricter splits people, looser mixes them) |
| `semantic: off` in Diagnostics or `lt status` | Ollama is not running or the model is missing (`ollama pull bge-m3`); the reason is in `semantic_reason`, the recorder retries every 30 s. Slow answers (timeouts) never switch it off: that line is skipped. Keyword tips keep working |
| `lt search` prints `NOTE: plain text search` | Ollama could not be reached (from the Cowork VM it asks the running recorder); start Ollama on the Mac or pre-index with `lt index` |
| The Mac slows down during calls (16 GB) | Turn off "Local AI (Ollama)" in ⚙ Display, or set `semantic_enabled: false` in `config.json` |
| The stealth switch does nothing, or the window shows in screen sharing with stealth on | The window was built by an older version: re-run `install.sh` to rebuild `bin/prompter`. If it still shows, the meeting app ignores `sharingType = none` (see the next rows) |
| `lt` says the path is not mounted or not found | Pass `--mac-root <work_root>` (or set `LT_MAC_ROOT`): the Mac folder mounted in Cowork as `$HOME/mnt/<basename>`. Paths are never guessed |
| `lt start` prints `BUSY` | Another project is being recorded. Stop it first (`lt stop`); the skill never mixes two calls |
| `@@STATUS stale` | The recorder stopped updating `status.json` (Terminal window closed, the Mac asleep, a crash). `lt status` and the tail of `logs/transcriber.log` say which |
| Two pages for one meeting in the Meetings DB | An older skill version created a page without looking for the Notion AI one. Current versions search first; merge the two by hand once |
| Closed the tips window by accident during a call | Write "відкрий суфлер" (open the prompter) in the chat, or `touch ~/code/Tools/live-transcriber/control/prompter`. It reopens within a second with every tip so far; the recording never stopped |
| The tips window did not open | `bin/prompter` is not built: re-run `install.sh` and check the `build prompter` block in `logs/install.log`; launch errors are in `logs/prompter.log`. Tips go to the chat meanwhile |
| Participants see the window while you share the entire screen | The meeting app captures the screen in a way that ignores `sharingType = none`. Share a window or a tab instead of the entire screen, or minimise the window while sharing |
| `start.json` is there but the recording does not start within 60 s | The LaunchAgent is not loaded or the install was never run. `launchctl list \| grep live-transcriber`; if empty, run `install.sh`. The skill then renames the file to `start.json.pending` so the recording does not start by surprise later |
| `system=silent`, the transcript has only "Я" lines | No permission to record system audio. System Settings → Privacy & Security → Screen & System Audio Recording → System Audio Recording Only → Terminal. Check: play sound and run `bin/audiocap --source system --seconds 5 \| wc -c`, it must be above zero |
| The audio helper log says `WARNING system audio at N% of real time for 10 s` | A 10 s window had less than 130000 of the 160000 frames, the window before it also had frames and no tap build fell in it: part of the call audio is lost (the line gives frames, callbacks, expected rate and peak of the window). The first partial window after a pause or a rebuild is not a warning: the log says `system audio started (N s in this window)` or `system audio after a tap build`. Every tap build logs its cause (`start`, `no IO in 3 s`, `rate change`, `output change`) |
| Your voice is thin or garbled with a headset (the headset switched to its call mode) | Record the Mac's own microphone: `audio.mic: mac_mic`, or say "mac mic" when starting. Keep the headset in the meeting app. In a noisy place the Mac microphone also picks up the room, so use the `🎙` mute |
| `mic=silent` | Microphone permission for Terminal (Privacy & Security → Microphone) or the wrong input device |
| Many `mic restart: engine configuration change` in `audiocap-mic.log`, several a minute; "Я" lines garbled and their times lag behind | A restart loop, fixed in 1.6.3: re-run `install.sh` to rebuild `audiocap`. The `health` line shows `restarts=N`; one restart per headphone switch is normal |
| `no IO from tap-only aggregate, retrying with output device as clock` | Normal: the fallback clock mode of the system tap |
| `queue` grows, tips arrive late | The Mac is busy (video, builds). Transcription catches up; the skill warns once |
| Ukrainian recognised as another language, names garbled | Check `me_lang` and that the main language is first in `langs`; the skill puts names into `prompt` as one short sentence |
| Lines like "Субтитры создавал ...", "Продолжение следует...", "Thanks for watching", a list of names repeated many times | Whisper artefacts: the model learned subtitle credits from internet videos and recalls them on silence, music or chopped audio, and repeats the `prompt` names in a loop. Not in the audio, not a virus. Filtered by `HALLUCINATION_PATTERNS` and the loop check in `transcriber.py`; add new patterns there |
| One-word lines such as "Дзвінок.", "Наступного року.", "Відповідь.", "м-м-м", and Ukrainian lines tagged `(en)` | The first is Whisper repeating the first word of the `prompt` on noise, the others are its noise phrases and fillers. They are dropped (`clean_text`: one or two words that all come from the prompt, standalone noise phrases, pure fillers). A Cyrillic line tagged `(en)` is a wrong language tag by the model: the tag now follows the script of the text. Order of lines can differ by up to ~15 s from the real order: every line carries the time its phrase started |
| The transcript is readable but weak for Ukrainian | Try `"model": "mlx-community/whisper-large-v3-mlx"` in `config.json`: more accurate, but it needs 2-3 times more processing time per phrase, so lines and tips appear later. First compare both models on your own audio with `bin/bench.py` (section "Comparing models" in the tools README) |
| After reinstalling with another `launchd_label` Terminal opens twice | Two LaunchAgents are running. Unload the old one: `launchctl bootout gui/$(id -u)/<old label>` and delete its plist in `~/Library/LaunchAgents` |
| The Notion page title shows `<mention-date …>` as text | The title was set on create, not on update. See section 7.2 |

---

## 11. Privacy and etiquette

The full texts: [privacy policy](https://pacenote.bodco.pm/privacy/) and [terms of use](https://pacenote.bodco.pm/terms/)
(also [PRIVACY.md](../../PRIVACY.md) and [TERMS.md](../../TERMS.md)). The only product analytics sent to the author is Help improve Pacenote (Settings > General > Data; on by default since 0.10.1, the switch turns it off): the usage log's event names and numbers of whole days go once a week, with a random id of this Mac. No words of a call, tip texts, your edits or comments, names or files.
Rate tips on some calls (Settings > General > Privacy, on by default, see 14.5 item 11) sends tip texts and the
transcript (around each tip, and the whole call, up to about 24,000 characters, once for missed moments) only to
your own After the call AI, a few times a week. The scores are not sent to Pacenote's analytics for now; once the
rubric check on recorded calls passes (`rules/quality.yaml > judge.send_scores`), analytics gets only the scores as
numbers and fixed codes (14.1z10, PB-93). The AI's written reasons never go to analytics. Both are files of the call:
for a project kept on this Mac only they stay on this Mac; for a project kept on the Pacenote server they go with the
call's other working files in `.work/`, encrypted, owner only.

- **Pacenote server.** For a project kept on the Pacenote server, the call's files (transcript, notes, the Meeting Sheet, the working
  files, a recording) also go to the Pacenote server, encrypted, as stored data, not to an AI (14.1z3). For a project
  kept on this Mac only, the server gets nothing new.
- **AI.** Text goes only to the AI you chose for each job in Settings > AI (Claude, OpenAI or Gemini).
  Gemini requires an API key. With automatic switching enabled, jobs can move to the next connected AI in the
  order you set (14.1y). This may send call text to another provider.
- Audio is not stored for the transcript: recognised phrases are appended to the `.md` immediately, audio
  buffers live only in memory. A call recording (14.1s, off by default) is the one exception: a file in
  `<project>/video/` that you chose to make; it never goes to an AI, and to Google Drive only when you upload it. For a
  project kept on the Pacenote server the recording also goes to the server, encrypted, is kept 90 days by default and
  opens for your team lead by your organization's policy (on by default for Team and Enterprise, never for a private
  call; see "What an organization decides" in 14.1z5).
- Transcripts live in the project folder (`<project>/live/`). Do not add them to public
  repositories.
- The Meetings DB page is internal. The skill never sends anything to the client.
- **Voice prints are biometric data.** Speaker identification stores voice prints of the
  people you name (clients included) in `voices/` on your Mac only; nothing leaves it. In many
  jurisdictions a voice print is personal biometric data that needs a legal basis or consent.
  Tell participants, follow your company's and the client's rules, and do not use the layer
  where you may not. Delete a person from `voices/voices.json` when asked; delete the folder to
  forget everyone. Never put `voices/` in a repository.
- The semantic index is a local file set in `~/Library/Application Support/LiveTips/index/`, outside the project
  folder (older versions used `<project>/.livetips-index/`, which you can remove); its log is in the app's `logs/`.
  The recorder talks only to Ollama on `127.0.0.1`. Secrets are excluded from the index.
- Tell participants you are keeping a transcript, as with any note taker. Consent rules
  differ by country and by client contract.

---

## 12. Checklist for a colleague

1. Apple Silicon Mac, macOS 14.2+, Python 3.10+, Xcode CLT.
2. `recorder` → `~/code/Tools/live-transcriber`, `bash install.sh`, both
   permissions for Terminal, both peaks above zero in `install.log`.
3. The `live-tips` skill from the release (with its `references/` folder),
   `live-tips/settings.yaml` filled in, including `user.name_aliases`.
3a. Optional: `bin/install-voices.sh` for speaker names; Ollama with `ollama pull bge-m3` and
   `lt index "<project folder>"` for the semantic layer.
4. `~/work` connected in Cowork, the Notion connector enabled.
5. The project config has `Local Paths` and the Notion IDs from section 4, step 7.
6. A test call: `live tips <project>` → talk → try 🆘 and ⏸ → `стоп` → check the wrap-up
   item in the window, the wrap-up in the chat and the Meetings DB page.

---

## 13. What is open source and what is built here

Honest bookkeeping. The heavy lifting (speech recognition, voice embeddings, text embeddings,
the language model that writes the tips) is other people's work, mostly open source. This
project is the glue, the workflow and the product decisions around those models. If that is
"own development", it is development of a tool around ready engines, not of the engines.
The same list is on the website: [tower.bodco.pm/open-source](https://tower.bodco.pm/open-source/).

### 13.1 Third-party components

| Component | What it does here | Licence | Source |
|---|---|---|---|
| OpenAI Whisper, `large-v3-turbo` weights | Speech recognition of both channels | MIT (code and weights) | [github.com/openai/whisper](https://github.com/openai/whisper) |
| Apple MLX | Runs Whisper on the Apple Silicon GPU | MIT | [github.com/ml-explore/mlx](https://github.com/ml-explore/mlx) |
| `mlx-whisper` and the `mlx-community` weights | Whisper port for MLX and the converted weights | MIT | [pypi.org/project/mlx-whisper](https://pypi.org/project/mlx-whisper/), [github.com/ml-explore/mlx-examples](https://github.com/ml-explore/mlx-examples) |
| py-webrtcvad (WebRTC VAD) | Speech or silence for every 30 ms frame | MIT (wrapper), BSD-3-Clause (WebRTC code) | [github.com/wiseman/py-webrtcvad](https://github.com/wiseman/py-webrtcvad) |
| NumPy | Audio buffers, vectors, cosine similarity | BSD-3-Clause | [numpy.org](https://numpy.org/) |
| sherpa-onnx (k2-fsa) | Computes speaker embeddings from audio | Apache-2.0 | [github.com/k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) |
| ONNX Runtime | Inference engine under sherpa-onnx | MIT | [github.com/microsoft/onnxruntime](https://github.com/microsoft/onnxruntime) |
| WeSpeaker ResNet34 (`wespeaker_en_voxceleb_resnet34_LM`) | The voice model that tells speakers apart | Apache-2.0 (WeSpeaker code); the pretrained model is trained on VoxCeleb, which is CC BY 4.0: see the model page | [WeSpeaker pretrained models](https://github.com/wenet-e2e/wespeaker/blob/master/docs/pretrained.md), [VoxCeleb licence](https://www.robots.ox.ac.uk/~vgg/data/voxceleb/) |
| Ollama | Local server for the skill's text embedding model and for the app's optional local model (Gemma 4 26B, plan B for the preparation and the after-call notes) | MIT | [github.com/ollama/ollama](https://github.com/ollama/ollama) |
| BAAI `bge-m3` | Multilingual text embeddings: facts by meaning, project index (optional) | MIT | [huggingface.co/BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) |
| Apple system frameworks: AVAudioEngine, Core Audio process taps, AppKit, WKWebView | Microphone and system audio capture, the tips window | Part of macOS, Apple SDK terms | [developer.apple.com](https://developer.apple.com/documentation/) |
| Claude (Anthropic), in Claude Cowork or in the app (API key or Claude Code) | Reads the transcript and writes tips, the Meeting Sheet and the wrap-up | Commercial service under your Claude plan or API account, not open source | [anthropic.com](https://www.anthropic.com/) |
| Notion API | Reads project context, writes the meeting page | Commercial service, Notion terms | [developers.notion.com](https://developers.notion.com/) |

Licences change; the links above are the authority, this table is a snapshot of October 2026.

### 13.2 What is built here

- **Audio capture helper** (`audiocap`, Swift): microphone and system audio as two separate
  streams, device switching, and the watchdogs: a frozen stream is restarted, a start that
  hangs is killed and retried, after repeated failures it switches to the Mac's own microphone.
- **The pipeline around Whisper** (`transcriber.py`): segmentation on top of the VAD, the noise
  gate, the filters for Whisper's invented lines (subtitle credits, prompt echoes, sound
  descriptions), fixed languages per call and per channel, the transcript format, the talk
  meter.
- **The tips window** (`prompter.html` + `prompter.swift`): layout, the gear menu, the alert
  slot, pinning, ratings, 🆘 and pause, the speaker card, stealth, the two interface languages.
- **The protocol between the recorder and Claude:** `read_delta.py` (long poll, tips in, window
  input out, state, reminders) and the `lt` helper (start, status, stop, prep check, state,
  wrap-up numbers, search).
- **Instant cards and the fact book:** the formats, the local matching, the question marker and
  the local 🆘 reaction, with no model in the loop.
- **Speaker identification on top of the voice model:** online clustering, the "Who is
  speaking?" flow, fixes and merges, the local voice library, names applied to the whole call.
- **The semantic layer on top of the text model:** matching facts and cards by meaning, the
  live topic, the per-project index with its exclusions, the usage logs.
- **The skill** (`live-tips`): the prep (Meeting Sheet, cards, facts), the live rules (facts or silence,
  priorities, triggers, tip format), the wrap-up into Notion and the lessons loop.

### 13.3 Status: beta

- Tested by one person on one Mac (Apple Silicon) on real work calls since October 2026, mostly
  in Google Meet, in Ukrainian and English.
- Thresholds (speaker matching, semantic matching, tip rates) are still being tuned on real
  calls; expect them to change between versions.
- Known limits: Zoom and Teams are not fully verified; speaker naming and the semantic layer
  are new and optional; stealth depends on the meeting app honouring the macOS window flag, so
  check it in your app before a sensitive call.
- Something wrong or missing: open an issue in the
  [repository](https://github.com/bodco/live-tips/issues) with the log lines (never with
  transcripts or client data).

---

## 14. Pacenote app (beta)

A native macOS menu bar app that runs the same live-tips loop without a Cowork chat. Code and
details: [`./`](../../DEVELOPMENT.md).

**Download:**
[Pacenote.dmg](https://github.com/bodco/live-tips/releases/latest/download/Pacenote.dmg)

What it does:

- records the call on the Mac and transcribes it there with MLX Whisper (the same recorder core);
- calls Claude on events (a question, your name, a new request) instead of a chat loop that can
  fall silent: through your own API key (stored in the macOS Keychain) or through your Claude
  account with Claude Code, chosen per job in Settings > AI (14.1f);
- spending limits: a soft and a hard limit per call and a monthly cap; at the hard limit only the
  local layer runs. Usually $0.10 to $1.20 per hour of a call;
- built-in local AI (`bge-m3`) for facts and cards by meaning, 🆘 HELP NOW and project search,
  with no Ollama needed;
- standby start, a choice of microphone that stays put when macOS switches devices, the
  presentation split view and the same tips window;
- speaker identification as in the skill: the "Who is speaking?" card offers the project's
  people, names go into the tips and the summary, the voice library stays on the Mac
  (**Settings > AI > Speakers**): your team for every project, clients per project, nothing
  saved on a call marked **Public call**;
- a second request when Claude is slow (no answer after 2-3 s or a fast failure: the same
  request goes again and the first good answer wins; Settings > AI);
- in **Start call**: your role on an interview (observer, interviewer, or coach when you are
  the one being interviewed, as in the skill) and a line
  that confirms the project (people, Claude on or off, the last call, the Notion mirror);
- the Notion mirror without a terminal: Settings > Integrations > Notion > Local copy of Notion > **Set up sync…**,
  also without PM Control Tower (14.1z14; details in [`notion-mirror`](../../notion-mirror/README.md)).

**It is a beta.**

- Not notarized yet: on the first launch macOS refuses to open it. Open **System Settings >
  Privacy & Security**, press **Open Anyway** next to Pacenote and confirm (on macOS 14 a
  right-click > **Open** also works). Each release lists the SHA-256 of its files
  (`SHA256SUMS.txt`); check a download with `shasum -a 256 ~/Downloads/Pacenote.dmg`.
- macOS 14.4 or newer on Apple silicon.
- **The disk image tells you how to install.** The DMG opens a window of a fixed size: Pacenote on the left, the
  Applications folder on the right, an arrow between them and the line "Drag Pacenote to Applications" (Ukrainian under
  it). "Read me first" starts with the same step. The release tools make the window without Finder
  (`tools/make_dmg.py`) and `tools/check_dmg.py` checks it (the background, the layout, the link to /Applications,
  the app name). The release gate also mounts a copy of the image marked as downloaded (quarantine attribute) and
  checks that it mounts as a read-only disk under /Volumes, the place where the Move to Applications offer below
  applies.
- **Move to Applications.** Started from the disk image, from Downloads or from a temporary location macOS made
  (App Translocation), Pacenote offers to copy itself to the Applications folder and open the copy. From those places
  it cannot update itself. It copies under a temporary name, checks that the copy is the same app (identifier, build,
  signature), removes the download quarantine from the copy and only then puts it in place; the original stays where
  it is, and Pacenote deletes nothing. If a copy is already in Applications it asks: open it, or replace it (the old
  one goes to the Trash). Not now is remembered for a copy in Downloads; from a disk image it asks again. Updates then
  install into the copy in Applications (the updater works on the app that is running).
- **Screen recording permission and the restart.** After you allow Screen & System Audio Recording, macOS may quit and
  reopen Pacenote. The onboarding says so before the button (on the permissions step and on Your calls), keeps the
  step it is on, and opens on it again. If macOS quits Pacenote and does not reopen it, Pacenote opens itself a few
  seconds later (once, within five minutes of the button). Quit from the Pacenote menu or the menu bar panel turns
  this off, so a quit you chose yourself stays a quit. The app log (`app.log`, lines `screen grant:`) shows it.
- Python 3.10 or newer. The **Setup** window checks it and installs the rest (Python modules,
  the speech model, the local AI model; about 2.5 GB in total) with a tick next to each step.
  Nothing needs an administrator password.
- Settings, projects and local app data live in `~/Library/Application Support/LiveTips` for the standard
  build (the Prod bundle id, any bundle id ending in `.livetips`, or an empty one). A side-by-side build with another bundle id keeps
  its own folder `~/Library/Application Support/LiveTips-<last part of the id>` (for example
  `io.github.bodco.pacenote` uses `LiveTips-pacenote`), and `LT_SUPPORT_DIR` still overrides it. Existing folders
  are kept as is; nothing is moved or deleted on disk.
- **Prod and Dev are two separate apps (PB-278).** The Dev build (the owner's and a few testers') has its own bundle id
  (from its variant file), its own folder `LiveTips-dev`, its own Keychain items and its own update feed, and Home
  shows a small **Dev** label next to the Pacenote mark; Prod (bundle id unchanged) shows no label. First install of Dev:
  one manual install of the Dev disk image (drag it to Applications), then give the microphone and screen recording
  permissions again (macOS keeps them per app), and sign in once; API keys and other passwords are kept per app, so enter them
  again too. After that Dev updates itself through Sparkle. On the first launch, if the old Volya app of this Mac
  left settings in the `LiveTips` folder and that install talked to the Dev server (Dev checks the signing key of the plan
  data the old install saved, and the server of the old app if it is still installed; if neither tells, nothing is copied,
  so launch Dev once before you delete the old app), Dev **copies** (never moves) the
  settings, projects and call data into `LiveTips-dev` and says so once; the speech engine and models are downloaded again in
  Settings > Components. A `LiveTips` folder of a Prod install is never copied. After the copy works, remove the old Volya
  app; the old folder stays where it is until you delete it yourself. With a work folder set, Dev keeps its data (state,
  calls, logs) in `<work folder>/Tools/LiveTips-dev` and Prod keeps it in `<work folder>/Tools/LiveTips` as before, so the
  two apps never write into the same data; the carry-over copies that data too.
- Expect rough edges, and report them with log lines, never with transcripts.

### 14.1 App or skill

Both do roughly the same job: the same rules (the app and the skill read one shared
`rules/` folder), "facts or silence", the same tips window. It is your choice.

| | Skill in Cowork | App |
|---|---|---|
| Model access | Your Claude plan, no API key | Per job: your API key (billed per use) or your Claude account through Claude Code (14.1f) |
| During the call | The Cowork chat stays busy for the whole call | Nothing to keep open, one click from the menu bar |
| Context lookups mid-call | Notion, the tracker, project files through a subagent | The call context, the prep, local search over the project folder |
| Cost control | Plan limits | Per call and monthly limits in Settings |

They work best together. Make the prep in Cowork (Meeting Sheet, fact cards, an outline and slides for a
presentation): the app picks it up by itself when the prep title matches the call title (rule
in section 5.0). In **Start call** press **Copy request for Cowork** to get a ready prep request.
Without a prep the app uses the call context you type in Start call, the project's current state
and local search over the project folder (14.1a). Since 0.10.0 the app's own preparation is the
**Meeting Sheet** (14.1x): a document with a source for every fact and a readiness check, built on any AI route.

### 14.1a No time to prepare? Start the call anyway

A preparation makes tips richer, but it is not required. If you did not get to Prepare now (or
it is still running), start the call: recording begins at once and the window works from the
first minute.

| Works without a preparation | Needs a preparation |
|---|---|
| Red tips when you are addressed: a direct question to you, your turn, a new request, a date or commitment being made | The speech card (your update, point by point) |
| HELP NOW: the next sentence to say, built from what was just said | Instant fact cards (⚡) that fire on a keyword in under a second |
| Questions typed in the window, answered from the call so far and the project folders, by the preparation's model when it answers in seconds (2026-11-06) | Facts from documents read before the call (the fact book) |
| "Find" questions: a search over the project folder (local index) | |
| A deeper search when nothing ready answers (0.6.2): the project folder, the folders added to the call, the local Notion mirror and earlier call transcripts are searched in the background and the answer arrives as a new card, usually in 15-60 s. With the preparation on Claude, Claude Code reads the folders; on any other way (2026-11-06) Pacenote searches them and the preparation's model answers. With the call agent on (0.9.6, beta), one Claude agent session for the whole call answers instead, in seconds. With no preparation, a question to you starts this search by itself. Since 2026-11-10 the model itself can ask for this search when the Meeting Sheet does not hold what you need (for a typed question or a question to you); when it already answered, the search card comes only if something was found | |
| The call context you typed in Start call, the project's current state from the local Notion mirror, a digest of the project's recent calls | |
| On me, the wrap-up and the Notion meeting page | |

A typed question never ends with a bare "no answer": the card gives what is known nearest and a
sentence you can say right away ("give me a minute, I will check"), and the deeper search starts.
It is read-only (no shell, no web, no writes), runs on the preparation's way (Settings > AI), and is
limited to 2 at a time and 12 per call. (Since 0.30.0 a question you type goes to its own thread in the Questions
tab instead, with its own workers, no per-call limit and the web: see 14.1z18.)

A preparation that finishes after the call started joins it by itself: the window says
"Preparation ready", the speech appears and tips use the Meeting Sheet from then on (0.6.0; since 0.10.0 the Meeting Sheet, 14.1x). So the
worst case of a late prep is a quieter first few minutes, not a lost call. Two lines in Call
context in Start call (the goal, what to look for) already help a lot.

The skill works the same way: without a ready prep it starts the recording at once and builds the
Meeting Sheet in the first 1-3 minutes of the call (section 5.0).

### 14.1b Back-to-back calls: Up next

A call is running and the next one starts right after it. The app lets you set up and prepare
the next calls during the current one and switch with one question. There is no limit on how many
calls you plan; only one call records at a time.

| Where | What |
|---|---|
| Menu bar during a call | **Plan an upcoming call...** opens Start call in plan mode; **Up next (N)** lists the planned calls |
| Start call in plan mode | A red "Recording: <current call> mm:ss" line on top. **Add to Up next** (keeps the call), **Prepare** (writes its preparation now), **End current call and start this...** (switch), **Close** |
| Start call without a live call | **Start call** as before; **Save for later** puts the call in Up next |
| Tips window, ⚙ > Up next | Every planned call with its time and preparation state: Edit, Prepare, Switch..., × (remove); **Plan an upcoming call...** |
| Tips window, dock | The next call: "Next: <title> · 14:30 · preparing 42%" and **Switch...** |
| End call | **End call**, **End and start "<next call>"**, Cancel |
| After a call ended | The green pill says **Start next** and starts the first call of Up next at once (no question: nothing is live) |

**Switch.** One question: "End "A" and start "B"?", with what happens to B's preparation. On yes the
current call ends the usual way (transcript saved, the Notion summary and the tips rating run in the
background with A's settings), and B starts as soon as the recorder has stopped, usually in a few
seconds. If the recorder does not stop in 45 s, the app says so and B stays in Up next.

**Preparations.** One preparation runs at a time (since 0.10.0 a Meeting Sheet on the route of Settings > AI > Preparation, 14.1x); the others wait in line ("preparation
in line") and start by themselves. Each preparation belongs to its call (an id), so it joins only
that call: a preparation for B that finishes while A records is kept for B, and one still running at the
switch joins B when ready. A finished preparation is used by name when its call starts.

**Kept across restarts.** Up next is saved in `upnext.json` in the app folder (Application
Support/LiveTips). Removing a call from Up next stops or unqueues its preparation; files already
written are kept (in the project's `live/` folder, or on the Pacenote server for a project kept there).

**A call that was never started (PB-163).** "Now" means the call is inside its time window. At the calendar end time
a call that was never started is no longer Up next: Home and the menu bar show the nearest upcoming call instead. A
call set up by hand without an end time counts as 1 hour long. The missed call moves to **Recent calls** on Home
and to **All past calls** (section Missed) as "Missed, not recorded, no notes"; click it to open its page, or
right-click to delete it. It leaves the list 2 hours after its end (PB-197); a call that has a recording is not affected. When its preparation failed, the card on Home and in the menu bar says why
("Preparation failed: <reason>", up to two lines, the full text on hover) and **Prepare Meeting Sheet** tries again.

**One call per meeting, also across apps (PB-145).** When another Mac app built on Pacenote's calls package already
runs the call of a calendar meeting, Pacenote does not start that meeting again: Start says "This meeting's call is
already running in <app>. End it there first." The meeting is free again as soon as that call ends or that app quits.
A call without a calendar event is not checked.

**The status dot** next to the call's name: grey = waiting for the call (standby) or paused (tips and
transcript); blue, pulsing = starting (after Start, while the model loads) or stopping; red, blinking =
recording; orange = recording, but the microphone has a problem; green = stopped, transcript saved. The
window reads the recorder's status every 0.5 s.

### 14.1c Home, calendars and regular meetings

**Home** is the app's main window (it opens with the app and from the Dock; menu bar > Home, Command-0):

| Part | What |
|---|---|
| Top | Today with the date and today's calls; Search calls (Command-F), Transcribe a recording, Plan a call, Start call (Command-N; not shown during a call), the gear for Settings |
| Live call | Title, timer, lines, tips, cost; Show tips, End call |
| Ahead | The calls from the ticked calendars (from 3 h ago to 36 h ahead, declined ones left out) and the Up next calls, by time. Each: time, "in progress" or "in 5 min", repeat mark, project, account and calendar, preparation state, "Same time as ..." when calls overlap. Prepare (asks first: the project or workspace and "What matters on this call", filled from the last call of the series; then writes the preparation; does not start the call), Set up..., Start (Switch... during a call), × (hides the event here; the calendar is not changed) |
| This week and Insights | Home shows this week's calls, time on calls and how many were prepared (no dollars); Details opens Insights: a period (today, this week, last week, this month, last 30 days or your own dates) and a project or workspace; click a day in the chart to see that day. Calls, time on calls, Claude spend (counted by day from 0.6.8 on; for one project, the cost of its calls) and how many calls were prepared, each against the period before; the calls of the selection (double-click opens the transcript); minutes per day by project; the longest call, the busiest day, the average call. Settings > General > "Show this week's numbers on Home" hides it and the monthly spend (for a demo) |
| Recent | The last 5 calls (from the app's and the skill's transcripts of the last 45 days): Notion, Transcript, Show in Finder, × (hides it from the list; files stay) |
| Bottom | A status line: Claude connected, Notion copy synced or stale, the number of calendars, and a warning when spending is close to the monthly limit; red only when something is not connected, a click opens Settings. The month's spend and the balance link are in Settings > AI |

**Mac Calendar (Settings > Integrations > Mac Calendar).** Pacenote reads calendars through macOS (EventKit), so several Google
and Microsoft accounts work at once and nothing has to be installed:
1. System Settings > Internet Accounts > Add Account: Google, or Microsoft Exchange (work) / Outlook.com
   (personal); keep Calendars on. Repeat for every account.
2. Settings > Integrations > Mac Calendar > Connect calendars (macOS asks once).
3. Tick the calendars with your calls (All / None per account); the rest never shows.
Read only: Pacenote never changes an event. A company that blocks Mail and Calendar on Macs blocks this too.
An optional reminder before calendar calls is off by default (your calendar already reminds you).

**Home is empty although your meetings exist (0.32.0).** Home names the concrete cause with a button to the right place:
- *Not asked yet / access off:* Allow calendar access, or Open Privacy settings.
- *"Add events only" (write-only, macOS 14+):* Pacenote can add events but cannot read them. In System Settings >
  Privacy & Security > Calendars choose Full Access for Pacenote.
- *Full access, but no calendar account on the Mac (only local calendars):* the Google account is not in System
  Settings > Internet Accounts, or Calendars is off for it. Button: Open Internet Accounts.
- *Every calendar unticked in Pacenote:* button Choose calendars.
- *Accounts and ticked calendars, still nothing:* Home says how many calendars from which accounts it reads (and how many are unticked), with the round refresh
  arrow (the sync from the account may not have arrived yet) and a reminder to add the missing account. A Google account connected in Pacenote itself needs none of this.

**Picking the call.** Start call shows the calls around now as chips (in progress, just ended, the next 3 h),
overlapping ones included: you click the one you are actually going to. The click fills the title, the
time, the participants ("Participants:" line) and, for a regular meeting, everything else from its last call.

**Regular meetings.** When a call starts, its setup is remembered (`series.json` in the app folder): project,
audience, type, languages, the "What matters on this call" text, folders, role and tip model, by the calendar
series and by the title. The next call of the series starts from it ("Set up like the last ... call"), and
a typed title that was used before offers "Use its settings". Settings > Integrations > Mac Calendar > Forget all clears it.

**Proactive tips in the top bar.** 💡 switches proactive tips on and off during the call. The top bar order:
the status dot, the title, the timer; 💡 proactive, ⏸ pause (tips and transcript), 🎙 mic; transcript, ⚙.
End call is in the header of the window (since 0.26 the header spans the whole window) and always asks; the title
bar shows Ending… and Ended after the call.

**End call ends the call at once.** When the transcription is behind (a long call on a MacBook Air), Pacenote no
longer makes you wait for it: the call ends as soon as its audio is saved, the window says "Finishing transcript in the
background", and the last minutes are transcribed afterwards. The call page shows "Finishing transcript" until they
land; the notes, the Notion page and the call analysis come after that. You can prepare and start the next call right
away: the new call gets the speech model first, the old call's tail pauses and goes on when the new call ends, so two
speech models never share the memory. If you quit Pacenote meanwhile, the audio still to transcribe stays on this Mac
(in the app's state folder, never in the project folder) and is finished at the next launch (PB-262). A call moved
to another project is finished where it is now; while its project folder is not reachable (an offline drive) or the
transcript cannot be written, the audio waits for a later launch; the audio of a call you deleted is removed.

### 14.1d Agenda, commitments, Meeting Sheet freshness and the call-start offer (0.8)

The skill and the app follow the same rules, in `rules/agenda.yaml`, `rules/commitments.yaml` and
`rules/freshness.json` (the skill keeps a generated copy in SKILL.md, "Agenda, commitments, Meeting Sheet freshness").

- **Agenda as a contract.** The Meeting Sheet's checklist is the agenda. The model that keeps the call picture marks the
  item being discussed and the ones already discussed; the window shows them as the agenda bar, and a click on a
  segment sets the state by hand (your state wins). Five minutes before the end the "N min left" card shows how many items were not raised
  and the first three. After the call the Notion page gets an "Agenda" section (discussed, raised, not raised), and the
  items not raised go into "What matters" of the next call of the same series as "Not raised last time: ...".
  An item is marked discussed only when the model quotes words of its outcome that are found in the transcript;
  otherwise it stays raised. The model changes an item's state at most once per 2 minutes, so the bar does not
  flicker (your own clicks apply at once). A checklist line indented under an item is a point of that item, not a
  separate item; the item is done when all its points are covered.
- **The real time budget (PB-253).** The app takes the call's planned time, in this order: a length the Meeting Sheet
  took from an internal decision, a line said on the call ("we have 20 minutes", "I need to leave at 3", "у нас є 30
  хвилин"), the calendar event, then `planned_min`. "I have some time" or "I'm not in a hurry" from the other side adds 15 minutes to the planned
  time (counted from that moment when the planned time is already over); a question, "when I have some time", another day
  ("I have some time on Friday") or a budget said later does not extend it. With a known budget, "Anything else?" checks what is not covered only from 85 % of it, or earlier when
  both sides said goodbye; with no planned time it works as before. At 60-70 % of a known budget one orange card
  lists the agenda items and the Sheet's open action items that still have no owner or no date (from the promises
  heard on the call), once per call; when all have both, no card.
- **Commitments register.** What you took on and what others promised your side are written at the end of the
  call to `<project>/live/commitments.jsonl` (one file per project, append only: nothing is ever rewritten).
  Home > On you shows your open items from every call: overdue first, then those with a date, then the rest. The
  tick closes an item; the context menu copies it, opens the call or drops what is not a commitment. Up next shows
  what is still open in this series ("On you, still open", "Waiting on Dana: ..."). On a later call of the series,
  when someone says an item is done, the tips window shows a quiet "Done?" card: only your Mark done closes it.
  There is no tracker integration: Copy is the export.
- **What was really agreed (PB-149).** The register also keeps the kind of an agreement (a decision, an assumption
  or a target, "we aim for Friday") and its condition when one was said ("if we get the API credentials"); a
  condition is kept only when a line of the call says most of its words, not just a name. A courtesy or a hedge is
  no condition ("send the deck if it helps", "if you'd like", "if time permits", "якщо хочете"), so a matching line
  gives no card for it. An indirect question or a request is no condition either ("ask Mike if the budget is
  approved", "let us know if ...", "уточни в Майка, якщо ..."): when unsure, no condition is recorded. Weekdays and
  months are read as whole words from a fixed list of forms ("до середи", "у четвер", "by December 3", "Dec. 3rd",
  "3 December"), never by their first letters, so "середовищі", "середини", "четвертого" or "by 3 decisions" name no
  day. Older items stay as they were. When the other side holds you to an agreement or a date on a later call ("we agreed this would be ready by
  Friday", "you promised", "by Friday", "домовились", "до п'ятниці") and the register says otherwise, the tips
  window shows one quiet card "Possible mismatch with what was agreed" ("Agreed earlier"): the agreed wording, the
  condition and what is known about it, a ready reply in the call's output language and the sources (the call and
  its date, the call notes). The condition is met or not met yet only when one register item is that condition
  ("share the API credentials", done or still open); an item that only shares its words ("rotate the API
  credentials on staging") says nothing, and the card says not confirmed. It comes when the condition was not said
  and is not known as met, when the item was only a target or a "we will try" while they say it was agreed, or
  when they name another weekday or date than the register with "by" or "until" ("by Tuesday"). One day written two ways is no mismatch: "12/5"
  reads as December 5 or 12 May, so it matches "5.12" and "December 5"; "5.12" with a dot is day.month. A question or a
  request ("Can you send the API docs by Friday?") gives no card, nor does their own promise or someone else's ("I'll
  review the API docs by Friday", "Emily will review it by Friday"): a date without "we agreed" counts only when it
  is on you (addressed to you, needed, expected or due: "We need the API docs by Friday"). "We agreed" holds you only
  when it is not their own action ("As agreed, I will send you the API docs" gives no card), and a plain "you said"
  only with a date or a "would" ("You said the API docs look fine" gives no card; "You said they would be ready by
  Friday" does). An opinion is no agreement ("We agreed the API docs are useful" gives no card), nor is a denied one ("I don't
  think we agreed the API docs by Friday"). The item and the day come from the part of the sentence that holds you (a
  comma, "and" or "but" start another part), the day only from a part that names the item and never from a
  question: "You promised the API docs. We also need the invoice by Monday.", "You promised the API docs, we need
  the invoice by Monday" and "You promised the API docs by Monday?" say nothing about the API docs' day, and "You
  promised a discount, the API docs are confusing" is about a discount. "The API docs are late. You promised them."
  gives no card (the item and the promise are in two sentences). "You promised
  the pricing page" finds "send the pricing page if Mike approves the budget" (the item's own "if" part is not
  needed to find it). No card when it matches, when nothing is found or
  the item is done, and never a condition the register does not hold. Cards about two different items both show;
  the same gist does not make the second one a repeat. The lookup
  runs on your Mac in the items read when the call starts, with no AI request. It reads every register of the project:
  `live/commitments.jsonl` and the `commitments.jsonl` of each call folder, so an item of an earlier call is found
  from a later call's folder; an item done or dropped in any of them gives no card, and the kind, condition and due date from the notes come from the copy that has them. The same agreement recorded on
  two calls of a series is one item, so it still gives its card; the card names the call that said what it shows
  (the earliest one that said the condition, else the day, else the kind, else the earliest). Where the call writes its own
  tasks and ticks does not change. Another client's agreement never
  shows: an item of a known client counts only on that client's call. The card keeps the Meeting Sheet's rules (a reply the
  Meeting Sheet would cut in part is left out whole) and Tip frequency (Off: no card) and comes at most once per item a call, also over both parts of a continued call. The check is on by default:
  turn it off in Settings > AI > Tips > Agreement check (read at the start of a call). With it off nothing of the check
  runs in a call. Since PB-153 the kind, the condition and the due date come only from the after-call notes: with the
  check on, the notes record for each action item its kind (decision, assumption, target or proposal), the condition
  as said, the due date and the transcript quote, and the register keeps them. An item recorded without them (before
  this version, or with the check off) gives no card. A proposal gets its own reply ("as a proposal, not a firm
  promise"), and a date card shows the due date the notes recorded when the item has no due of its own.
- **One task across calls (GraphRAG G1, PB-51).** When the notes of a later call name a task the register already
  holds, the engine joins it to the older item instead of adding a new one, in this order: the same Notion page or
  HubSpot task in the same project, never for two different known clients (for now only when the register is
  migrated: a new item gets its page or task later); the same explicit reference ("item 13", "task #13", "пункт 13"; not a bare "#1") for the same person
  in the same project and the same known client. An item's client comes from every mention joined into it, so an
  item that already holds an Acme mention is never joined to or suggested for Globex's task. The older item keeps its owner and status, and its history lists
  every call that mentioned it; if you edited the newer one later, your wording wins; the kind, condition and due date the notes recorded for the newer one go onto the older one when it has none. Without a known client (the app
  does not know a call's client yet, and two clients can both have a "Weekly sync"), the same reference in the same
  meeting series is only a suggestion, like a similar task without an ID or a reference ("Looks like the task from
  03.11, is it the same?"), until you confirm it; you can also say no or undo a link, and that pair is never joined
  again. An undo gives each item back its own status, due date and done, and what you did on either while they
  were joined stays with that one. Names follow the aliases of your voice library (Settings > Speakers > Voice library > Names), so "Mike T." and "Mike Turner"
  are one person; two people who only share a first name are at most a suggestion. A "we will try" promise is a
  proposal, not an open commitment (a task that opens with "try to", "we will try", "maybe" or "if possible"; "send
  the deck by Friday, maybe earlier" and "fix the crash when users try to export" stay agreed, and so does quoted
  text), and `python -m livetips_m0.commitments agree
  <live folder> <id>` makes a proposal open (Rewrite notes moves a proposal to the renamed speaker like an open
  task); a task ticked done on a later call closes the older item. The first write
  after the update migrates the register by appending events (no line changes); it never closes or reopens a task,
  and `python -m livetips_m0.commitments rollback <live folder>` undoes it. For now the joins and proposals apply to
  the engine's register (what the tips and the skill read), and the suggestions are in its command line
  (`commitments suggest`, `same`, `reject`, `split`): the app's Tracker window still lists each joined mention and
  each "we will try" item as open, and does not show the suggestions yet.
- **Company playbook (PB-118, with the server's playbook PB-133).** What Pacenote may say about your own company in
  every call of a team organization: case studies, services, rates, standard answers and links to your site. It lives
  on the Pacenote server, one per organization: owners and admins add, replace, rename and delete its files (PDF, Word,
  Excel, PowerPoint, text) and links in the console (Settings > AI > Company playbook > **Manage in the console**);
  every member's Mac keeps a text copy in `~/Library/Application Support/LiveTips/company/<organization>`, one file
  per item. The copy is updated in the background each time Pacenote reads your account (at start, and when you come
  back to the app after 10 minutes or more) and with **Sync now**, never while a call is being recorded: only what
  changed is downloaded (the list's ETag and each item's version), a file deleted in the console is deleted here, and
  the downloaded original is turned into text on this Mac and deleted at once. A link is kept as its name and
  address: Pacenote does not open it. A file without readable text (a scan, a password) is counted, not searched.
  Leaving the organization removes its copy at the next account read, and signing out removes every copy. A personal
  organization has no playbook. The call uses the copy of the call's organization (the organization of the call's
  project, else the one new calls go to; offline, the one new calls went to when the account was last read). During
  a call HELP NOW, typed questions and the auto tips on a question (and a topic card, when the playbook holds the
  topic) search the copy on this Mac, never the internet or the server, and the passages reach the model under their
  own COMPANY PLAYBOOK heading, apart from the project passages. When the playbook holds nothing for the question, the
  model is told to say plainly that there is no evidence instead of inventing a case, a client, a rate or a number,
  and the fallback card reads "No evidence in the Meeting Sheet or the company playbook" (with a project folder: "No evidence
  in the company playbook, searching the project folder"). The playbook is org-wide: the client scope of a project
  (PB-70, PB-73) is not applied to it, it is never searched as a project folder and never goes to Project memory, so
  put there only what you would show any client. The server only stores the playbook and sends nothing to an AI.
  Without a playbook, or with an empty one, nothing changes.
- **Indexing runs gently (PB-166).** The search index of a project folder (`lt index`), project memory passes and
  the built-in meaning model (bge-m3) work in the background so you do not feel them; a full pass may take longer.
  All numbers are in `rules/index.yaml > gentle`. The model server uses 2 threads, idle threads sleep instead of
  spinning, and it runs in the macOS background band with low-priority disk IO; while a call, a preparation or a
  Meeting Sheet build needs it, the app lifts the band and puts it back after. Each pass runs at nice 10 in the
  background band, sends 8 text chunks per request (16 before) and sleeps 1 s after each. Before every batch the
  folder index waits while the Mac is busy (1-minute load average above 0.6 per core, until it falls under 0.4; after
  30 minutes one batch goes anyway, and it keeps the model server awake meanwhile); a project memory pass stops
  embedding for the current file instead (it holds its locks) and goes on with the next file once the load is under
  0.4; the missing vectors are filled at the end of the pass or by a later one. Indexing pauses during a call, a
  preparation and a Meeting Sheet build, and continues when the last of them ends. On battery the folder index stops
  and runs again on power, as before; the hourly project memory pass needs power, and Update now or the pass after a
  call's notes still run on battery but skip embedding, the vectors are filled on power (defaults key
  `indexOnBattery` allows battery for both). While `index-hold.json` sits next to `call-active.json` (a call, a
  preparation or a Meeting Sheet build, rewritten hourly), a running project memory pass stops embedding until it is
  gone and waits before its next AI request (at most 30 minutes). The read of a meeting's documents before its
  preparation (PB-158) is that preparation's own work and does not wait for the hold. Settings > Projects shows under Search this folder "Indexing in the background: 120 of 800
  files" or why it is paused. While a pass runs, the app writes its own CPU once a minute to `logs/index.log`
  (`gentle:` lines, budget 15% of one core); a main thread stall over 250 ms goes to `logs/app.log` (`stall:`).
  Defaults key `embedThreads` (above 0) still sets the server's threads; core `config.json` key `index_gentle`
  overrides a number for `lt index`.
- **Embeddings on the Neural Engine or the GPU, an indexer CPU budget and a settle rule (PB-273).** On Apple Silicon
  the built-in model server can run the same bge-m3 through CoreML (Neural Engine or GPU) when the half precision
  model `model_fp16.onnx` sits next to the int8 one in `models/bge-m3-int8/` (Components does not install it yet;
  `python -m livetips_m0.embed_accel_bench --download` does) (`rules/index.yaml > gentle >
  embed_server > backend`: `auto`, or `cpu` to never use it). The server always starts on the CPU model, prepares
  CoreML in the background (only after 30 s without a call or a preparation; one that starts meanwhile puts it off)
  and moves to it only when the probe texts give the same vectors as the CPU model (each
  cosine at least 0.98, pair scores within 0.03, for every input length on its own: short lines and long texts the size
  of an index chunk, in English and Ukrainian), so the vectors already in your indexes stay valid and nothing is
  rebuilt; if CoreML fails later, it goes back to the CPU model and writes one line about it (the error class only).
  Its replies say which one answered (`backend`). The indexer now has its own CPU budget (`gentle > budget >
  indexer_cpu_pct`, 15% of one core for the model server and the pass together) while CoreML answers: after every
  batch the pass sleeps until that stretch stayed within the budget. On the CPU model the budget is only measured (a
  batch of 8 chunks costs 80-160 CPU seconds there, and sleeping for the budget would make indexing about 12 times
  slower), and the earlier gentle pacing stays (batches, a pause, a wait under load). `lt index` writes
  `gentle: indexer cpu ...` to `logs/index.log` once a minute (on the CPU model marked `not paced on the cpu model`;
  the app's own `gentle: app cpu` line stays, it counts the app's own CPU). A project memory pass sleeps at most 30 s
  for the budget and then leaves the rest of that file for later. A file
  changed less than 2 minutes ago (a Meeting Sheet or a transcript still being written) keeps its old search rows and is
  indexed once it settles: `lt index` waits for it (at most 10 minutes), a project memory pass leaves a Meeting Sheet to the
  next pass.
- **Limits of a project memory pass (PB-347).** One pass on a large project ran for more than two days and other
  project memory commands failed with "database is locked" meanwhile. Now a pass has a time and a CPU budget
  (`rules/index.yaml > gentle > evidence_pass`: 30 minutes and 15 CPU minutes, counting the model server too, also on
  the CPU model). At the limit it ends cleanly with status `budget` after at least one file or one group of vectors,
  and the next pass goes on from there, so every pass moves forward. When a call, a preparation or a Meeting Sheet
  build starts, the pass stops within a few seconds in every phase (reading files, embedding, topics, the integrity
  check), keeps what it finished and ends with status `held`; topics and the integrity check run in a later pass. The
  run is marked done only after topics and the integrity check. Embedding no longer happens inside a write, and
  opening a project memory store no longer writes when it is current, so a short read or open by another command
  does not wait for a pass. The write-ahead log is checkpointed between files and groups of vectors (and kept under
  64 MB once it restarts) instead of growing to 1 GB. On the Mac `logs/evidence.log` gets a start line, at most one
  progress line a minute (phase, n of N, CPU seconds, budget left) and an end line with the reason; no file names.
- **A project memory update never outlives the app (PB-382).** An update started by an earlier run of the app kept
  running after the app was gone, held the store for a day and kept newer updates out. Now the app ends such leftover
  updates of its own data folder at launch and before the next update (stop, then force after 10 s, one line in
  `logs/app.log`), never one of another running app, and ends its own updates when it quits or installs an update. An
  update also ends itself within a second or two when its app is gone, and a call, the time limit or the app being gone
  now stops even a single long database step. Relabeling a store no longer scans the whole store once per piece. While
  another update holds the store, the project memory page shows "Changes waiting, updates soon".
  Every update moves forward: a store written before the file limits is shortened first, and the relabeling of a new
  client folder goes on after the last finished file.
- **A data file is kept only up to a limit (PB-359).** A project with large data exports (an 11 GB store, 96% of its
  text from .csv files) was chunked and indexed like documents and one pass ran for days. Now project memory keeps a
  table or data file (.csv, .tsv, .json, .jsonl, .xlsx, .xls, .log, .txt) up to 200 000 characters and any other file of
  the project folder (prose) up to 2 000 000 (`rules/index.yaml > evidence_sources`). It keeps the header and the
  first rows, ends at a line end and reads no more of a text file than that; the source still counts as known (its
  row says `cut: first N characters of a M-byte file`), so search and the preparation find what was kept. Transcripts,
  notes, Meeting Sheets (`.brief.md` and `.sheet.json`), decisions, the commitments register and the Tracker are never cut. An unchanged file
  is not read again; rows added after the limit do not make a new revision. A store written before the limit heals
  by itself: each pass shortens the stored text of the files over the limit in small steps inside its budget, stops
  for a call within a few seconds and goes on next time, and keeps every passage a fact or a name of project memory
  quotes. Then the full-text index is merged in small steps, and once more than half of the file is free it is
  compacted once with SQLite VACUUM, only while no call is on and only with free disk for twice the live data (else
  it waits and `logs/evidence.log` says so in one line). Readers never wait for it; another writer waits for the copy
  of the live data (seconds for a few hundred MB), and a crash at any moment leaves a working store. `logs/evidence.log`
  says how many files were cut and the sizes before and after, without file names. Not cut on read: .xlsx, .pdf, .docx
  and .pptx are parsed whole by their reader first (an .xlsx at most 2000 rows a sheet) and cut after it.
- **Project memory (GraphRAG G2, PB-52; on by default since PB-158, turn it off in Settings > AI > Project memory).** A local store per project in
  `~/Library/Application Support/LiveTips/evidence/` that keeps who and what your calls, notes, files, the commitments register, the Tracker items and
  the stored site pages of your Meeting Sheets mention, with quotes. Since PB-158 (owner decision 01.12) it is on by
  default for everyone, also after an update for people who never turned it on: at launch the app writes
  `"features": {"evidence_store": true}` in `config.json` once when the key is missing; if you turned it off before,
  it stays off. Where the memory is kept depends on the project:
  - **Kept on this Mac only:** the store above is the memory; it is never in the project folder, never synced and
    never sent to the Pacenote server.
  - **Kept on the Pacenote server:** the graph is extracted on this Mac with your own AI and then stored on the server,
    encrypted; the server searches it without an AI. The search for a preparation runs on the server and the Mac
    downloads only what it found; during a call a question the prepared material does not cover makes the app ask the
    server. The question goes with no wait: the tip is never held for it, the answer is used only if it comes within 0.8
    seconds, and when the server is slow, unreachable or its access has run out, the tip uses the local material and
    the call goes on with no message. The Mac keeps no permanent store, only the part a call needs, in a temporary folder
    that is wiped after the call. Where this section says memory is searched on this Mac, that is a project kept on this Mac only.
  - **Kept on the server with a read-only copy in the project folder:** as above, plus your own part of the graph as a
    read-only file in the copy (`live/graph/evidence.sqlite`).
  - **Moving a project from this Mac to the server:** the local store is added to the project's graph on the server
    and then removed (or replaced by the read-only file of the copy). The move first uploads the local graph (nodes,
    edges and your own edits), compares the counts with the server's answers and reads your edits back; the mode
    changes only when everything matches (a call whose file is not confirmed yet waits). Before any file goes, the move
    sends the project's calls that are not on the Pacenote server yet (their details and notes, as Sync to Pacenote
    server sends them), all of them whatever their age, oldest first, with "Sending calls to the server: N of M" in the
    window; the confirmation says so. Only the calls of this project go; a call you keep off the server (Don't sync),
    removed from the server or deleted on another device is not sent by the move, and the end of the move names it. A
    call you removed from your list of calls (Remove from this list) is not sent either: it stays on this computer and
    is named the same way. The calls are taken from the project folder, also calls recorded by another computer. Each
    call that waits is named with what to do (for example, for a call the server refused or one too large: mark it
    Don't sync to keep it here, then move again). A call that is still being recorded or finished is not sent then:
    it waits, named, and Continue sends it after the call. The project's Sync switch is not changed by the move; in a server mode its calls always sync. A
    move that stops says why, with counts and what to do: calls Pacenote could not send to the server yet (by name, for
    example no connection or the server refused one; Continue tries only those again), files that did not upload, files from Google Drive that did not arrive, or a project folder that is not there
    or cannot be read now (then nothing is changed). The same words stand in the stopped window, after Continue and in
    the line of Settings > Storage. Once the cause is gone, press
    Continue in the window or Try again in Settings > Storage on the Mac; on Windows choose where to keep the project
    again and press Move this project. A file you removed before
    it was uploaded no longer holds the move, and a file in a call's `.work` folder whose name Pacenote does not know
    stays on this computer, is never sent and never removed, and the end of the move says how many such files stay.
    A move that ended shows "Move done" with a check and the number of files on the server, in place of the check
    before moving. After the move Pacenote reads
    your own calls of the last 90 days that have no local reading yet, once per project, newest first, within your daily
    limit, and uploads them; the move screen shows "N of M read". When the limit is used up the rest continues later and
    nothing is lost: every upload after a call starts it again until it is done, also for a project moved
    earlier. Older calls are read only when you ask, with the estimated cost shown first. After every call its
    graph follows the call's files to the server. The local store is not removed yet.
  - **When the upload of a call waits (PB-279).** For a project kept on the server the upload of a call's files waits
    during a call, on battery under 20% (20% itself runs; an unknown level runs) and on a metered or low data mode network.
    No new file starts, what is already confirmed stays, the rest stays pending and nothing is deleted; the next pass starts
    by itself when the pause ends (or at the 5 minute pass) and sends the rest. The move between storage modes pauses
    for the same reasons and shows the same texts: between two files it starts no new download and removes no new local
    file, never stops in the middle of one, and goes on by itself when the pause ends. Nothing is flipped or deleted on
    the server because of a pause, and before it removes more local files after a long pause it checks the server again.

  What goes to an AI goes only to the AI you use, under your own account or key: the few documents found for a
  meeting, read before its preparation (below), and the facts and quotes memory found, added to the preparation, tips
  and questions that AI already gets (G3, G4 below); with the model on this Mac nothing is sent to an AI. To stop it, turn off Remember my projects in Settings > AI > Project memory (the switch
  writes `false`); with it off nothing runs, nothing is written and nothing is sent.
  Since PB-158 project memory is free by default and Settings has one simple line: Remember my projects, then "On.
  3 of 4 projects up to date, today 1% of your limit." (on a key "today $0.02", with the model on this Mac "today
  only the model on this Mac"). Below it, while a project updates, "Updating Northpoint: 40%"; the projects,
  collapsed, each with its state (Up to date, Changes waiting, Not ready yet, or what went wrong in plain words) and
  a "..." menu with Update now and Delete memory (both unavailable while it updates; Delete memory asks inline under
  the project, with Cancel); while AI reading is on, a visible line says which company gets a meeting's documents,
  or that they stay on this Mac; and Advanced, collapsed: "Let AI read the documents for a meeting before its
  preparation" (on by default) with the AI that reads them (by default the AI of after the call),
  Pause updates, and the memories of projects no longer in Pacenote. There are no ceilings, units or topic choices
  to set. How it works: the background update never asks an AI (vectors from bge-m3 on this Mac and the links
  Pacenote finds itself: calls, tasks, the Tracker, people, dates); a call's facts come from its after-call notes
  (decisions, risks) and the commitments register (tasks, agreements), with no extra AI request; before a preparation
  the AI reads only the few documents bge-m3 and the meeting's words find for that meeting (at most 4 documents and 12
  parts; never the text of a transcript or notes, only names memory already knows, such as people, clients, tasks and
  decisions, some taken from call notes, so the AI can link to them), once: a document read is not sent again. The build waits for it at most a
  minute ("Reading the documents for this meeting"). All of it stays under one fixed daily allowance Pacenote sets
  for all projects and all AIs together (`rules/evidence.yaml` `daily_allowance`, for now about 3% of a plan's limit,
  $0.25 on keys or 30 minutes on this Mac, each AI counted as its share; provisional until the cost is measured).
  Over it, memory keeps working without AI until the next day. Ceilings saved before PB-158 are ignored. An update
  runs after a call's notes are written, 10 minutes after the project folder last changed, at most once an hour while
  the Mac is idle and on power, and on Update now; never during a call (the app keeps `call-active.json` next to
  `ai-routes.json` for the whole call).
  Hiding a call on Home, a Google document a Meeting Sheet can no longer read, a Notion page the Notion mirror can no
  longer read (its database stopped sharing with Pacenote, or a full mirror run found the page deleted or unshared and
  moved it to `_notion/_archived/`; it counts again once the mirror reads it), and the supersede click on
  a call page (after Notion confirmed it) reach the store at once, also during a call, and are sent again until the
  store lists them as applied (a hidden or lost-access list goes again as the current list, never as an older one,
  also when it changed while a pass ran). These requests go one at a time per project, so a newer list always
  lands last; a pass does not undo a hide or lost access that reached the store while it ran, and at launch the app
  sends each project's current lists once more, so a pass left running when the app quit cannot leave a hidden call
  searchable. A pass that was waiting when a call began starts after the call. Deleting a
  project's memory keeps its list of documents that lost access. The Tracker items come from what the app already holds (the Notion mirror and the
  HubSpot tasks last loaded, a HubSpot task in the project of its linked commitment), with no new request. Memories
  of projects no longer in Pacenote are listed in the row and deleted only after you confirm. With "Let AI read
  the documents for a meeting" off, no AI request is ever sent for project memory. Each update also groups what it
  holds into topics (one client per topic), with no AI; since PB-158 the app writes no new topic summary (that would be
  an extra AI request), and summaries written before stay shown under the rules below. Each summary sentence names the facts it comes from and is
  shown only when every one of them is still allowed for that call: hiding a call, losing access to a document or
  deleting a file hides the sentences written from it until the topic is summarised again. A call for one client
  never gets another client's topic, nor a summary written from a line about another client of that call (a new
  client folder clears the summaries that read those files until they are written again), and a sentence that states a fact of a decision you marked as replaced is not
  shown. Summaries are never counted as a source or a confirmation.
- **Project memory during the call (GraphRAG G4, PB-54; same flag).** When a call starts, the tips engine loads the
  copy of project memory its preparation saved in Application Support (quotes with their source and date). HELP NOW
  and a typed question get the items that match the question as a "PROJECT MEMORY" block next to the folder
  passages; the match runs in memory on this Mac, with no AI request, no network and no wait. A question the copy has
  nothing on is looked up in the project memory in the background (read only, the call's client scope applied, the
  call's own files left out); what it finds joins the deeper search Pacenote already runs for an unanswered question,
  and the same question asked again gets it at once. When the folders give that deeper search nothing, it now asks
  the AI with the memory items instead of answering "nothing found" on its own (in the background). A call hidden or
  a document that lost access during the call is gone from it before the next question, also when it happens while
  a background lookup is running. A slow background lookup on a busy Mac still delivers what it found. When the call's client scope differs from the one of the preparation,
  only items from the call client's own folders are used. An item whose file changed after the preparation is shown
  as prepared, with its date; the folder passages next to it carry the current text. With the flag off, or with no
  saved copy, HELP NOW and questions work exactly as before. The app's preparation saves the copy from a later G3
  step on; until then only the background lookup is used.
- **Project memory after the call (GraphRAG G5, PB-55; same flag).** Once the call's notes are written, Pacenote
  compares the call's tasks and decisions with what project memory knew before the call (on this Mac, with no AI
  request and no network, only what the call's client may see, the call's own files left out). A task that repeats
  exactly one open task of an earlier call (the same person, the same client, a close text or the same reference such
  as "item 13", both agreed or both "we will try"; an earlier task with no client that only shares the meeting title,
  such as "Weekly sync", counts only when project memory puts it on this call's client) becomes that task instead of a new one, and takes the due date said
  on this call (unless you set a due date by hand: the latest one you set on either task wins, also after a later
  text or owner change of this call's task, and a due date you cleared stays clear). When the call has no client (no client scope), tasks are joined
  only in a project with at most one client folder (ordinary folders such as docs or src do not count) that project
  memory has already indexed. A "we will try" never becomes an agreement. The meeting notes get
  a **What changed** section (on the call page under What happened): updated tasks, new tasks, possible matches that
  were not joined (several similar tasks, a different modality, an unknown client, or only the meeting title in
  common), and decisions that may replace
  earlier ones, each line with a quote and its source (a line of the task register, or a file and line). A line that
  rests only on notes is marked "(from notes)": generated notes never count as a confirmation. The follow-up email gets
  the same changes as short sentences, without sources. The join is written to the register as a G1 `same` event
  (`by: app-auto`, `source: g5`), so like G1's joins it applies to the engine's register, preparation and the skill;
  the app's Tracker window does not read `same` yet and still lists both tasks. To undo a join:
  `python -m livetips_m0.commitments split <live folder> <id>`, after which the pair is never joined again. A call
  kept in its own call folder has its tasks (the call window's tasks and ticks and the notes' action items) next to
  the transcript; with the flag on they are also copied into the project's register `live/commitments.jsonl`, so the
  comparison sees them and a task ticked done in the window stays done (also when the notes have no Meeting notes
  section); writing the notes again never replaces a
  due date or an owner you set by hand, and never brings back an older change from the call folder (a due date, a
  done, a reopen or a text edit) over one you made later in the project's register. "(was ...)" in a due line is
  the earlier task's due date just before this call. With the flag off, the notes, the register
  and the email are the same as before.
- **Measuring project memory in preparation (GraphRAG G3 S4, PB-53; same flag).** For the first real index, every
  Meeting Sheet build with the flag on adds one line to
  `~/Library/Application Support/LiveTips/evidence/g3-measure/<id>.jsonl` (`<id>` is the project memory's id; folder
  0700, file 0600, never synced, never sent). The line holds counts only: how ready
  the memory was, the items per section and per way they were found, their characters and tokens on the AI used, the
  selection time, items left out because preparation already had them (and how many of those the AI did not get on
  that route after all), items from outside the usual window (another series, an older call of this series, an older
  file), whether the block was left out for room, and how many sheet facts cite an item. No text, no names, no paths
  and no reasons: the call is a short hash, and the writer refuses any other value. The engine also logs the usage
  event `evidence_prep` (readiness, items per section, characters, milliseconds, vectors on or off) when it is given
  the usage log folder; the app does not pass that folder to a sheet build yet, so for now the event is written only
  in tests and in runs that set `LT_USAGE_DIR`. After the call, review the block on this Mac (the call is the file
  name in `evidence/snapshots/<id>/` without `.evidence.json`, for example `2026-11-17-1000-acme-weekly-status`):
  `python3 -m livetips_m0.evidence related --review <call> --project-uid <id>` (the flag on, or `--config` with
  your `config.json`). It prints each item with its reason, quote and place and asks: u
  useful, n not useful, c wrong client, f wrong fact, o outdated, s skip (`--answers u,n,s` gives them in order). It
  reads only the saved copy of the block (hidden calls and lost access applied), opens no store, makes no network or AI
  request, and adds one line with the answers counted per item kind; reviewing again replaces the earlier answers for
  that call in the report. `python3 -m livetips_m0.evidence measure --report --project-uid <id>` sums the log: calls,
  share of useful items, wrong items (wrong client must stay 0), share of items from outside the usual window, calls
  where a sheet fact cites an item, prompt growth and selection time (p50, p95), and the bar for offering the flag
  more widely (half the items useful, no wrong client, a cited item in 6 of 10 calls, p95 at most 3 s, growth at most
  15,300 characters; items from hidden or revoked sources are checked by the G0 bench, not by this log). Deleting a
  project's memory or turning the flag off keeps this file (counts only); delete it by hand when the measurement is
  over.
- **Meeting Sheet freshness.** Home, Later and the call form compare when the Meeting Sheet was made with the files of the project
  folder (and the folders added in the form): "Meeting Sheet is 2 days old · 3 changes since". Refresh updates only the
  sections the changed files touch and keeps your edits and the checklist. Nothing is refreshed by itself.
- **Start tips when a call begins.** When Zoom, Microsoft Teams or a browser call (Google Meet: the microphone is in
  use by another app) is on and the calendar has a call now (within 5 minutes of its start), Pacenote offers once,
  as a notification and a banner on Home: "Start tips for Orbit weekly?" with the project of the series. It never
  records by itself. Settings > Integrations > Mac Calendar > "Suggest starting tips when a call begins" (on by default).
- **Stop the call when the meeting ends (2026-11-10).** Hang up in Zoom, Teams, Meet in the browser or the Meet app
  and the call stops about 30 seconds after you hang up (the system sound quiet for 20 seconds, see below, then the question), as with End call. First the tips window and a notification say "The
  meeting has ended? Stopping the call in 5 s" with Keep recording (no more questions on this call) and Stop now; the
  microphone coming back hides it. The signal is the meeting app
  closing the microphone, not silence: while you are in the meeting it keeps the microphone open, also when you are
  muted, quiet or away from the Mac. It counts only after a meeting app held the microphone for 10 seconds during the
  call, and it waits 4 seconds (switching the microphone takes about one). Pacenote's own recorder and screen
  recording do not count; a call with no meeting app (in person) is never stopped. Since 2026-11-17 this also works
  when you record the call (screen, video with sound or sound only) or run the macOS screen recording: the system
  service that captures the sound no longer looks like a meeting app. Settings > Integrations > Mac Calendar
  > "Stop the call when the meeting ends" (on by default). Since 0.27.2 app.log says what it saw: which app held the
  microphone, when it let go, the question and the stop, and, when you press End call yourself, why the call had not
  stopped yet (no meeting app held the microphone, or one still holds it).
  Since 2026-12-15 the microphone being released is not enough: while the system sound plays (a webinar or a recording you
  only watch holds no microphone) the call is never stopped, and it stops only when the meeting app let go of the
  microphone and the system sound has also been quiet for 20 seconds (60 seconds until 0.34.1, which made a hang-up look
  broken: you usually pressed End call first). app.log says "microphone released but system audio is playing, not
  stopping". The macOS speech service (corespeechd) no longer counts as a meeting app.

### 14.1e After the call: call page, follow-up email, memory, series, statistics, risks, rehearsal (0.8)

- **Call page.** Home > Recent > a click opens the page of the call: decisions, what is on you and on them (tick to
  close, Copy), open questions, the agenda (discussed, raised, not raised) and the risks. From there: the follow-up
  email, the transcript, the series and, in the menu, Notion and Finder. The tips window shows the same two actions
  when the call has ended.
- **Output language.** A call with two or three languages (each at least 10% of the call) shows an Output language
  menu and **Regenerate** under the status lines. The default is the dominant language of the call. It is measured:
  the recorder counts seconds of speech per language over the whole call, only for lines written to the transcript (a
  mic echo of the other side is not counted; a language switch in the tips window keeps the count) and saves them in `<stem>.recording.json` when the call ends and again after lines deleted in the
  transcript pane; a call that ends within a minute of its first speech has no dominant language, then the language with the most seconds is
  used. Choosing another
  only remembers it for this call; nothing is rewritten until you press Regenerate, which writes the notes, Summary,
  Recap and an existing follow-up draft again in that language and rewrites the Summary, Recap and meeting notes on the
  Notion page in place (blocks outside the Pacenote section and the transcript page stay; the transcript is not uploaded again); a step that fails is named so you can press Regenerate again; it asks first for a call over one hour. A line shows the language each text was written in and marks the ones out of date; a follow-up chosen in the
  client’s language is not marked. The transcript never changes. A one-language call shows no control. Regenerate does
  not start while a call is recording, and a call you start during Regenerate stops it: the step it is running
  (notes, Notion page or follow-up) is ended before recording begins and nothing else of it starts during the call; what was not written again
  stays out of date, press Regenerate after the call. On a Notion page written by an older version the old blocks stay
  next to the new text and the page stays out of date until you delete them. If a Notion error leaves new blocks on the
  page that Pacenote could neither record nor take off again, the next Regenerate removes them first and fails, writing
  nothing new, until they are gone, so the page never gets a second copy.
- **Follow-up email.** The draft uses the call's output language. If the project's client language differs,
  the Follow-up tab and inspector offer it before the first draft. Choosing the client’s language keeps the
  follow-up current even if you change the call’s output language. Write again asks before replacing your draft.
  The draft includes thanks, decisions, next steps for both sides and open questions. Edit it, then Copy or Open in Mail. Nothing is sent.
- **Call memory.** Home > Search calls (Command-F): choose the project, ask in plain words ("what did we agree about
  the export?"). The answer, in the language of the calls it comes from (PB-381), is 1-2 sentences, a quote and "Jump to 12:34", which opens the transcript at that moment.
  Only the chosen folder is read: the transcripts and summaries of a project's calls (its local index, or a word search
  when the index has none or is older than the call), or, for a workspace, its own calls (including its "General"
  folder) and those of its projects.
- **Series.** A regular meeting (same project and title) as one page: what changed since last time, the open
  commitments of the series, the questions that stay open call after call ("open for 3 calls, since ..."), and the
  decisions call by call. It opens from the call page, Recent and Up next.
- **Series picker (PB-109).** The call page (next to the project) and call setup (under the call's name) have
  **Series**: give the series a name, pick earlier calls of the same project into it (newest first, with title, date
  and length, and a search box by title or date such as 2026-11-03) and take a call out with **Take out**. Calls with
  the same project and title still join by themselves; Take out undoes that for one call. A call is in one series at
  most: picking it into another series moves it. Pacenote may suggest calls of the same project with a similar title
  or the same people, but adds nothing until you click Add; calls of another project are never listed, and moving a
  call to another project takes it out of its series. A series you put together works like a regular one: the
  Series page lists the open commitments of all its calls (a call you add brings its items at once, a call you take
  out takes them along), and the next call with the series' title gets its last settings, the agenda points not
  raised last time, the people of its calls and, in the preparation on every route, its calls and open commitments
  first. A call you took out is not read by the preparation as a previous call and does not bring its people. The series
  are kept in `call-series.json` in the app folder and never leave the Mac; commitments keep their series key, so old
  series work as before.
- **Statistics.** Home > This week > Details adds "How the calls went": how much you spoke, questions to you left
  open, calls without a decision, and decisions per call with a Meeting Sheet and without. No dollars.
- **Risks.** The call picture catches conditional threats ("if the API slips, the pilot moves a week"): a quiet Risk
  card during the call (not for a risk you said yourself, since 0.9.6), a Risks section after it. "Add to risk register" writes one page into the Notion
  Risks database (Settings > Integrations > Notion > Databases, one for all projects; `risks_db` from the project
  config when none is chosen) only after you confirm.
- **Rehearsal.** For a presentation with a preparation (outline or slides): Rehearse on Home or in the call form.
  Nothing is recorded: the steps run with their timers, then Claude asks 4 client questions, you answer in writing
  and get a score and one better first sentence for each answer. All of it is in the language of the preparation (PB-381).
- **A recorded rehearsal stays out of the project's memory.** A call whose title starts or ends with "Rehearsal"
  (for example "Rehearsal: scope call with Mike") is a practice run with an AI playing the client. Its notes are
  written as usual, but nothing from it goes to the commitments register, the decision register, project memory,
  What changed, the project search during calls, the digest or the previous calls of the next preparation. A call
  about a rehearsal ("Plan the release rehearsal review") is a normal call: the word has to open or close the title.
  The coach's debrief is kept as lessons in `live/rehearsal-lessons.jsonl` (what to change, phrases to stop saying,
  better wording). The next preparation of the call it rehearsed (a similar title, within 14 days) applies them, and
  the preparation check removes every sentence of the speech that still holds a phrase to drop.
  Rehearsals recorded before this change: `python -m livetips_m0.rehearsal_cleanup --root <project folder>` lists
  their records by call; only `--apply --owner-ok` removes them (append only, the way a deleted call leaves the
  register). Until then their items are already skipped by the open items the tips read, the Tracker and the open
  commitments of a series. Notion rows and the server copy of such a call are not changed by it.
- **Call languages during the call.** Call settings now take one or several languages, as the call form does (the
  first is the main one); the change applies from the next line.

### 14.1f Access to Claude: the API key or your Claude account (0.8.2)

**Settings > AI** holds everything about Claude. At the top, **Access to Claude**, set once for
the whole app: the Claude account (Claude Code sign-in, the work counts against your plan's
limits, no key) and the API key (billed per token). In the AI step of the first-run setup the Claude API key field is
always visible, with one sentence: sign in with your Claude account, or paste an API key. Then each job picks its way and its models:

| Job | Default | Why |
|---|---|---|
| Preparation (Prepare now) | Claude account | One long job: Claude Code reads the project files and writes the Meeting Sheet |
| During the call | API key | Fast: prompt caching, a second request when Claude is slow. **Claude account** is there too, marked "not recommended": each request starts a few seconds later, and an hour of a call is hundreds of requests from the plan's limits. Good as a backup when the API credit runs out |
| After the call | Claude account | Summary and Notion page, follow-up email, call memory, rehearsal, the tip judge: not time-critical |

Models live only here: the call form no longer has its own tip model. On Claude (the account or the API key),
**After the call** has no model choice: the summary and analysis are written with Sonnet (PB-126).

**The tip model.** Haiku is the recommended model for tips during the call (owner decision of 29.10.2026,
measured on a 14-minute recording: Haiku $0.05, median 1.6 s, 40% of tips on time; Sonnet $0.27, 2.0 s, 100% on
time; Opus $0.71, 3.5 s, 20%). Choose Sonnet in **Tip** if late tips bother you. Since 0.8.7 Haiku is
preselected in **During the call > Tip** for new installs. **Classify**
(decides whether a tip is needed) is Haiku by default. A typical call, a Sonnet preparation through the API key and
Haiku tips, costs about $1.05 for 30 minutes and $1.15 for an hour.

Since 0.10.0 switching follows one AI chain for every job (14.1y); what follows is how it began.

**Switch automatically when one way is out** (on by default). When the chosen way stops working
(the API credit is used up, the app's own monthly limit is reached, the plan limit is reached,
you are signed out of Claude Code, or it is not installed), the job goes the other way. The
chosen way is checked again before the next job (during a call: in the background, every 2
minutes, with a one-word request), and the job goes back to it as soon as it answers. Settings >
AI shows which way is out, why and since when, with **Check now**. The app, the tips engine and
the one-off jobs share this state in `state/ai-routes.json` under the app folder. With the switch
off, a job on a way that is out fails with the reason, and Settings shows it.

Through the Claude account, requests run as `claude -p` with no tools, no settings and no MCP
servers, in an empty folder; their cost does not go into the API spending ledger (the plan pays).

### 14.1g What a preparation costs, and how the ways compare (0.8.5)

A measured comparison on one real call (a 15-minute client stand-up held in English, with three earlier calls of
the same meeting, a project config and a local Notion copy as sources). The same preparation ran five times, each
from a clean start (the previous files were moved out of the project, rules/ai.yaml > prep_runs):

| Way | Model | Time | Price | Steps | Output tokens | Cache read | Meeting Sheet, words | Speech points with full text | Cards | Facts |
|---|---|---|---|---|---|---|---|---|---|---|
| API key | Sonnet | 3.0 min | $0.77 | 31 | 25.5K | 1.17M | 2,172 | 8 of 8 | 23 | 46 |
| API key | Opus | 5.7 min | $2.57 | 47 | 35.6K | 4.25M | 2,486 | 7 of 7 | 23 | 64 |
| Claude account | Sonnet | 4.3 min | $1.16 (plan) | 35 | 30.4K | 1.96M | 2,770 | 9 of 9 | 20 | 51 |
| Claude account | Opus | 5.5 min | $2.38 (plan) | 39 | 28.1K | 2.87M | 2,367 | 8 of 8 | 18 | 48 |
| This Mac (Ollama) | Gemma 4 26B, one pass | 6.1 min | free | 1 request | 6.9K | (35K in) | 312 | 0 | 15 | 40 |
| This Mac (Ollama) | Gemma 4 26B, three passes | 4.7 min | free | 7 requests | 7.0K | (44K in) | 1,262 | 7 of 7 | 15 | 24 |
| API key, with the app's digest | Sonnet | 3.5 min | $0.99 | 37 | 29.8K | 1.89M | 2,679 | 9 of 9 | 19 | 50 |

"(plan)" is what the same work would cost through the API; on a Claude plan it comes out of the plan's limits.

**Quality.** All four Claude runs wrote a complete Meeting Sheet: every section of the skill's Meeting Sheet, the three earlier
calls read in depth (what was asked, what was answered, what is still open, with short quotes), the red lines,
the names as speech recognition spells them, and a speech whose every point opens to a full text. Opus noticed a
little more (a person still in the invitation who had left the project, a support request with no agreed
channel, a microphone problem on the last call); one Opus run got a weekday wrong. The local model wrote a correct
but thin skeleton in one pass: one earlier call in "Previous meetings", no speech (a placeholder), the Meeting Sheet in the
call's language instead of the Meeting Sheet language, generic cards. In three passes (notes of each earlier call, then the
Meeting Sheet, then the speech, the cards and the facts, with thinking off: Gemma 4 thinks by default and the thinking ate
the output) it reached every section, all three earlier calls and a speech with full texts in under 5 minutes:
about two thirds of a Sonnet Meeting Sheet. It still misses what Sonnet finds between the lines (open questions to the
other side, a participant who left), its phrases are plainer and some names stay garbled, and it wrote the Meeting Sheet
in the call's language. The app's digest made the Sonnet run a little longer and dearer ($0.99) without a visible
gain in this test.

**Where the money goes.** A preparation is a chain of steps (read a file, read another, write), and every step
sends the growing context again. Cache reads (1-4 million tokens) and cache writes make most of the price; the
Meeting Sheet itself is 25-35K output tokens. The price follows the number of steps, and Opus costs about twice as much
per token and takes more steps.

**Recommendation.** Sonnet through the API key for everyday calls (about $0.80, 3 minutes); Opus for the calls
that matter most; a preparation on this Mac (Settings > AI > Preparation > On this Mac) only when neither the key
nor the Claude account can run. To compare on your own calls: `tools/prep_compare.py <app folder>/prep-runs/<call>`.

### 14.1h Pacenote 0.8.6: transcribe a recording, your Notion tasks, optional add-ons

**A. The call window's title bar.** A pin (next to Start while waiting for the call, next to Ended after it) keeps the window above other windows (Always on top,
remembered between calls); Option-Command-T does the same while the call window is in front. The title bar is about
36 pt high and every button in it is 24 pt, centred on the line of the window's own buttons; in a narrow window the
title shortens first.

**B. Transcribe a recording** (rules/transcribe.yaml). Home > Transcribe a recording, the menu bar menu, or drop an
audio or video file on Home or on the Dock icon. A file (mp3, m4a, wav, aac, flac, ogg, mp4, mov, m4v, webm, mkv, up
to 4 hours) or a link (Google Drive, YouTube, Vimeo, Dropbox, a direct link; links need the optional Link
downloader). The audio is transcribed on your Mac with the same speech model, Whisper prompt and voices library as a
call; the voices are told apart after the whole pass. The Language chips start with your call languages from Settings
(several mean auto-detect among them), never the interface language, and are remembered per project. While a call is live
it waits for the call to end. The result
shows the transcript with a player (click a time to play from there), a Speakers card (rename, Same person as,
Another speaker on a line, Remember this voice, a 5 s sample) and a Save card: Title, Date and time, Project (the
transcript joins the project's live/ folder like a call, so the next preparation reads it, and call notes run), Add
to Notion, Save as Markdown, Save as Word. Nothing is sent without a click. Home's Recent marks these with File or
Link.

**C. Notion settings in one place.** The Keys tab is gone: the token, its status, meeting pages, your tasks and the
local copy of Notion are on one page. Since 0.8.7 it is **Settings > Integrations > Notion** (next to Calendars and
HubSpot), with one Meetings database for all projects: the project is a property of each page.

**C2. The Notion mirror is built in (PB-167).** The local copy of Notion runs inside Pacenote: the app runs the
mirror from its own bundle, keeps its settings, state and log in its own folder (Application Support) and uses the
Notion connection it already has. No launchd job and no tools folder, so moving folders or machines does not stop
it. It runs every 2 hours from 7:00 to 22:00 at background priority; a call, a preparation or a Meeting Sheet build
pauses it. Settings > Integrations > Notion > Local copy of Notion shows the last run (when and how many pages), what
went wrong in plain words (for example a database not shared with Pacenote, no internet, or a run that did not start
because Notion is not connected or the Python Pacenote uses was not found; it tries again 2 hours later), and **Run now** and
**Check** (reads every database of the copy once with Pacenote's connection). A mirror you ran with your own
launchd job moves in with **Move into Pacenote** or **Move my mirror in…**: the same databases and folders, only
when Pacenote's connection sees all of them and the work folder is the same. Your old folder and its job are left
as they are; once the row shows a good run, switch the job off with
`launchctl bootout gui/$(id -u)/<your job label>` (details in [`notion-mirror`](../../notion-mirror/README.md)).

**D. Your Notion tasks in On you** (rules/notion-tasks.yaml, off by default). Choose the tasks database, optionally who "me" is
(a person property and a person; leave Anyone when you keep the database alone and every task is shown), Show only when (one or more conditions), what a tick sets, the due date property
and the project property, with a separate "Projects in Notion" table (matched by name, the rest by hand, several
Notion values per project allowed; a workspace shows once and means all its projects). "Show tasks edited in" limits
the list to a period (a day, a week, 2 weeks, a month or all time); every setting has an (i) that explains it. Home's On you shows commitments and Notion tasks in one list with a CALL or N badge and a project
filter; the call window's On me shows From this call, Open before the call and Notion for the call's project. A tick
sets the value in Notion at once (Undo for 8 s). Remove moves the page to the Notion trash (30 days) and drops the
item; Hide here hides it in Pacenote only. Mine on a transcript line, a tip or an item on someone else makes it
yours; you can also type an item in On me, or say "that's on me". Your commitments can become Notion tasks (Add to
Notion tasks, or by themselves after each call when that switch is on); a linked item shows once, and done or reopen
follows Notion both ways.

**E. Optional add-ons** (rules/components.yaml): Ollama, the local model (about 16 GB) and the Link downloader
(yt-dlp). Each has one row with its size, purpose, state and Install, in Settings (AI for the first two, General >
Optional add-ons for the downloader), in Settings > Components since 0.16.0 (before: About > Components), and in an optional
onboarding step. They never change readiness, Install or repair never installs them, and nothing installs during a
call. Ollama does not have to be running: a job that needs the local model starts it by itself, and a model already
downloaded counts as installed. A control that needs a missing one is disabled with a small Install link.

**F. Speakers above the tabs.** A row of chips (colour, name or Speaker N, minutes; an unnamed voice is tinted and
says "to name") sits above Transcript, On me and Meeting Sheet. When a voice has spoken long enough a card opens with its
last words, suggestions from the voices library with how alike they sound, Name this voice, Team or Client, Same
person as and Not now (the card waits for the next 60 s of that voice). Once everyone is named it folds into the
chips. Name this voice, a click on a named chip or on "Unknown voice" in the transcript opens one sheet: the name,
with the people of this meeting listed under it (their side next to each), and Team or Client as two clear choices.
Picking a known person sets the side; a new name asks for one. There is no Save button: a person with a known side saves at once, otherwise a click on Team or Client does; click the name again to change it. The names come in groups that say why: Sounds like (with the %), On this call, Invited to this call and Project people; the voice library opens with "N more from your voice library" or when you type.

**Agenda.** The line under the call bar ("Agenda 2 of 8 · ...") opens the whole agenda: every item with its state,
and a click on an item moves it on (not raised, now, done). An item that is a list ("3 to confirm", "20 agreed") shows
"k of n" and, under it, its points with a mark on each one that is covered; the points are not clicked, the call marks them.
The "N min left" card and its count use the call's real time budget (the planned time of the sheet, a time said on the
call such as "we have 40 minutes", then the calendar end, then the planned length in the settings); the calendar end is
used whenever there is no sheet plan and no time said on the call. Once a call, at 60 to 70% of the budget, one card lists the goals still without an owner and a date.

**Recording.** When the call plays in a browser and Pacenote hears only silence, switching the sound output to
another device and back makes the browser reconnect its audio; the "Can't hear the other side" state says so.

### 14.1i Pacenote 0.8.7: Integrations, editable call page, Sales mode, HubSpot

**Setup (0.16.0).** Seven steps: Welcome (before, during and after a call), Permissions, Folder, AI (Claude or
ChatGPT, and "If your AI is out": the other provider, the model on this Mac, then the rules only), What to install
(the required parts ticked and locked, ready to install after confirmation; the optional ones unticked: the local
AI model, 16 GB, in the free Ollama app; the call agent, offered only with Claude; the link downloader), Your calls
(Quick or Expert, tips when useful or only when you ask, call recording off, sound, or sound and screen, the consent
line) and Ready (the menu bar, the keys, Help improve Pacenote, Try a practice call or Open Home). Every step only sets
what Settings already has. Help > Welcome tour runs it again.

Before installing, review the estimated download size and available disk space. Whisper needs Apple silicon.
Whisper and bge-m3 handle speech recognition and search on your Mac. The optional Ollama model keeps AI processing
on your Mac, with lower output quality than cloud AI. While a download is running, choose **Cancel** to stop it and
remove its partial files. You can retry from **Setup** or **Settings > Components**.
If an Ollama download fails, choose **Retry** to resume using the files already downloaded.
Cancelling a retry also removes partial files saved by earlier attempts for that download.

**Install and permissions in plain words (0.32.0).** The What to install step names the required parts as speech
recognition, the local search model and the recorder and tips engine, says how much they take together (about 2.5 GB)
and that it usually takes 5-10 minutes (it depends on the connection), and keeps the technical names (Python, MLX
Whisper, bge-m3) under Details. The loader names the part that installs in the same words. The time left only goes
down: it no longer grows when a part stalls or a download's size is corrected. The Permissions step shows each
permission (microphone, system audio, screen recording, calendars) with its live status, Allowed, Not allowed yet or
Turned off, which follows System Settings as soon as you come back to Pacenote, and a button that opens the exact pane
of System Settings > Privacy & Security.

**Settings > Components (0.16.0).** How much Pacenote takes on this Mac (measured) and what is free. Optional parts
show their size and Remove... or Install; Remove... says what changes and frees the space it measured. Removing the
local model moves the jobs set to "On this Mac" to the next AI in the chain and turns that step off; the Ollama app
stays (move it to the Trash yourself). Removing the call agent leaves Help now with the Meeting Sheet and the folder
search; removing the link downloader leaves Transcribe a recording with files only. Required parts (speech
recognition, the local search model, the recorder and tips engine) are locked, with Check again and Repair. Nothing
is installed or removed during a call. About keeps the app's signature and Manage components.

**Speech model (PB-263, rules/asr.yaml).** After the model downloads (or once after an app update, on a Mac that
already has it), Pacenote measures how fast this Mac transcribes short phrases, and every call updates the measure
(seconds only, no text). When Large v3 Turbo does not keep up with headroom (since PB-271: the limits and the accuracy
check below), calls use a lighter model, so battery never gets a heavier model than power; that measure after an update also
downloads that model in the background when no call runs. The Speech model section of Settings > Components
shows the model of calls and its measured speed; you can choose a model yourself instead of Automatic, and a model
that is not on this Mac yet comes with the Download button (a call never downloads anything). A recording transcribed
from a file keeps Large v3 Turbo (or the model you chose): it has no real time to keep up with. The model never changes
during a call: when 2 or more phrases wait, the recorder transcribes the waiting phrases of each side together (up to
24 s; the other side's turn in between is not a pause) and cuts longer pieces until the queue is empty, so no line is
lost, and End call still ends the call at once.

**Speech model by real-time factor (PB-271).** The measure is a real-time factor (RTF: seconds of transcribing per
second of speech, about 30 s of spoken reference sentences per pass), stored per model in `asr_model.json`. While Large
v3 Turbo stays at RTF 0.6 or less (0.4 on battery) it is kept. Above that, Automatic takes Large v3 Turbo q4 (the same
model with 4-bit weights) only when its word error rate on our reference calls (Ukrainian, English and mixed, from the
anonymized bench transcripts, `tools/asr_model_wer.py` on a Mac) is no more than 1 point worse on each, and only when
this Mac measured it faster than Large v3 Turbo; a smaller model is not assumed to be faster, and when q4 is not
faster here, Large v3 Turbo stays. A q4 not measured yet is measured first (by the speech check, or by the first
call on it when it was already downloaded) and the next pick follows that measure; a Mac slower than speech keeps
using its measured Small until then, never Large v3 Turbo. The measured word error rates (a Mac, 24.12): Large v3 Turbo 12.0 % Ukrainian,
4.1 % English, 0.6 % mixed; q4 12.0 %, 4.1 %, 0.0 %, so it passes; Small 20.9 %, 5.2 %, 3.9 %, so it does not. A model
without such numbers is not taken by itself while Large v3 Turbo is faster than speech. When no faster model passes, Large v3 Turbo stays and the transcript may run a little behind (quality
first). Only when Large v3 Turbo is slower than speech on this Mac (RTF over 1.0) and nothing that passed keeps up,
Automatic takes the fastest model a Mac has verified (today Small), even without such numbers, because a transcript
minutes behind is worse than a slightly less accurate one (PB-342); after the speed check the line "Speech model
for calls" in `setup.log` names that model and why (when battery and power pick different models, a line "Speech
model on battery" or "on power" names the other one), and you can choose another model in Settings > Components. When
a call or an app update moves this Mac to that model or back, the speed check runs once more (after the call, or after
the update), so `setup.log` names the new choice. In the
other cases Settings > Components > Speech model says why: the measured RTF, the limit and the model it picked or that
none is as accurate yet. When this Mac is over the bar (or Automatic fell back to a faster model), a notice at the top of
the Speech model section and in the start banner before a call (a transcript-only call too) says so in plain words, with two buttons: Use Small
(the light model by the PB-342 rule) and Keep Large v3 Turbo; either one is saved as your choice, so the notice does not
come back (choose Automatic in the section to see it again) (PB-343). An app update that changes which models may be picked measures them once again. When more
than 20 phrases wait during a call, live translation pauses until the queue is back at 2;
the recorder log says when it pauses and resumes. The usage log's `call_ended` gets the call's RTF and longest queue
as buckets (`asr_rtf` 0-0.5, 0.5-1, 1-2 or 2+; `queue_peak` 0, 1, 2-5, 6-20 or 21+; PB-465: the server's buckets, the
older app edges were dropped there), and so does the product analytics `call_ended` (see "The load of a call" below).

**Load mode (PB-354, rules/asr.yaml > load_mode).** Settings > Components > Load mode: Automatic (the default), Full or
Light, kept in `asr_model.json` > `load_mode`. The recorder decides once at the start of a call and the call keeps it.
Light: no search by meaning over the call's lines during the call, and a short pause closes a phrase only after 10 s instead of 6 s, so fewer, longer pieces are transcribed. The voices stay live on the Mac in every mode (PB-378).
Light chosen by hand also
takes the lightest verified speech model on this Mac (one you chose yourself in Speech model stays); when none is downloaded, the card offers it. Automatic turns
Light on, with the speech model it measured, when this Mac transcribed slower than the bar, on battery under 20%, when
macOS reports a serious or critical thermal state, or under memory pressure; the tips window says so once, for 30 s
("Light mode is on: battery under 20%"). Automatic never switches to a lighter model by itself (owner rule: quality
first, the transcript may lag). The app writes these signals to `state/power.json` at launch and when they change. Full:
everything live, as before. When the transcript is more than 10 s behind, the tips window's status line and the menu
bar panel say "Transcript is N s behind".

**What's new (0.16.0).** After an update, once, Pacenote shows what changed since the version you last saw, only
what applies to you (for example, your AI provider), and a setup step you have not done yet, such as choosing the
optional add-ons right in the window. Remind me later shows it at the next launch; it never opens during a call or
after a fresh setup. Every change: Settings > Help > What's new (also Help > What's New in Pacenote). The list is
`rules/whatsnew.yaml`.

**Updates (0.16.0).** Pacenote updates itself with Sparkle 2. It checks at launch and twice a day, downloads a new
version in the background and asks before it installs and restarts. Where it shows: Settings > About > Updates (the
version, what is new, Install and restart, Later, and the two switches: check automatically, download in the
background), a line on Home, a small blue dot on the menu bar icon, and Pacenote > Check for Updates. Never during a
call: no checks while a call is live; during a call the button reads Install after the call and the update goes in
when the call ends. A downloaded update also goes in when you quit Pacenote. Every update is signed with the
project's EdDSA key, and the app checks the signature before it installs. The feed is
`https://pacenote.bodco.pm/appcast.xml` (written by `tools/make_appcast.py`). A build without the public key (a
developer build) has updates off and keeps the manual check against GitHub in About. Versions before 0.16.0 have
no updater: install 0.16.0 by hand once.

**A new version says so (0.23.0).** When a new version is found, Pacenote opens a small update window: the version,
what is new, Later and Install and restart (Install after the call during a call). It comes back on every launch until
you update, once per launch, and never opens before the sign-in or the onboarding, over What's new, or during a call
(a version found during a call opens it when the call ends). Home shows a banner at the top with the version, What's
new, Later (hides it and the menu bar dot until the next launch) and Install. With automatic checks on, Pacenote also
checks quietly about 20 seconds after every launch.

**One click to update (0.24).** While Pacenote runs it looks for a new version every hour (with automatic checks on),
so a version published during the day opens the update window within the hour, also when Pacenote has been open since
the morning. Updates always download in the background (the switch for it is gone). Install and restart is one click:
the button shows a spinner with Downloading… or Installing…, and Pacenote restarts into the new version by itself; if
the download is still running, it installs as soon as it ends. The window stays open until the restart.

**Three looks: Classic, Roadbook, Broadsheet (0.23.0).** Settings > General > Appearance has three style cards and a
Mode (Same as the Mac, Light, Dark). Classic is the look Pacenote had before; Roadbook (the default) is square, with
condensed capitals and a yellow plate under the mark; Broadsheet is square, with a heavy black type and lines instead of
shadows. The style changes at once in every window, the menu bar panel and the tips window, without a restart. The
fonts of Roadbook and Broadsheet travel inside the app (SIL OFL); Barlow has no Cyrillic, so Ukrainian text in Roadbook
uses the system font for those faces. The Pacenote mark is the same in every style; its dot says the state: blue with
no call, red with a ring while it listens, orange while the tips are paused. The menu bar icon has no clock any more,
only its states (waiting for the call, recording, update, near a spending limit). The tips window header shows the
state in the style: Listening (a ring and five sound level bars), Paused (the word on an orange plate), Mic off, Ready.
Everything that moves stops under Reduce motion.

**Roadbook and Broadsheet redrawn (0.25).** Settings > General > Appearance offers two styles, Roadbook and
Broadsheet, each with the Mode; Classic is no longer offered (its code stays), and whoever was on it starts on
Roadbook. Roadbook has a warm paper ground in Light and a warm graphite in Dark, and its yellow fills only the main
button (framed in ink in Light), not the countdown. Broadsheet Dark is a lighter graphite with a brighter violet for
the main button and a lighter one for links. "Not ready" is orange text with a mark, without the orange plate.

**Volya, the third style card (PB-74).** Settings > General > Appearance offers Volya next to Roadbook and Broadsheet,
in every build, Light and Dark: deep blue and white grounds, a turquoise accent, rounded main buttons, Home card and
status pills (other cards and fields round off in the next steps), round status dots, and no big highlighted numbers
(the time to the next call on Home, the Meeting Sheet size count, the This week numbers on Home and the Statistics numbers are title-sized). Volya uses Hanken Grotesk for
headings and Inter for text once their font files are added in a follow-up step; until then it shows the system font.
The Pacenote mark keeps its shape in Volya colours (deep blue line in Light, white in Dark, the blue
dot); the menu bar icon is the same in every style. Roadbook stays the default. This is the first of four steps:
Volya's own screen layouts, panels and components come in the next ones, until then the screens keep today's layouts
in Volya colours.

**Daybook, the Day screen (preview).** Settings > General > Appearance offers Daybook, a style that changes how Home works,
not only its colours. The menu stands on the left: New (start a call now, plan a call, transcribe a recording), Day, Calls,
Tasks, Team when you have it and Search, and below a line at the bottom Console, Platform for Pacenote staff, and Settings; it
stays there on every screen. With more than one organization its square on top chooses whose calls Calls shows; the day always
shows every call. A low window puts Console and Platform behind More. Next to it is the week
(Monday to Friday, a weekend day when it has a call) with a dot for each call, and the open day as a time line. A call has
its project's colour, given once and kept (you can choose it in Settings > Projects > the project > Colour: blue, green,
terracotta, plum, mustard or brown, or Automatic; the choice shows at once for past and coming calls, and another project that had this colour automatically moves to a free one); a call without a project is grey. A tick means the Meeting Sheet is ready or the call is
recorded, a dashed frame means you did not record it or join another call. Times, people and the state are in the hint when
the pointer rests on a call. The arrows open other weeks, and a click on a call opens it on the right:

- **Ahead:** the main button, then what to check first, what to ask and what not to promise from the Meeting Sheet; without a Meeting Sheet,
  what was said and left open on the last call of the series.
- **Call language:** the button next to Start call names the languages the call will be heard in, here and in the preparation;
  the menu bar shows them under the next call. A click opens the whole list with a search: tick up to five, the first is the
  main one, and Make main changes that. With one language everything is written in it; with several everyone is written in
  the language they speak. The hint says where the choice came from: this call, the last call of the series, a pick during a
  call of the project, or Settings. When nothing was ever chosen, a call starts in Ukrainian and English.
- **Two at the same time:** both calls side by side and the question which one you join. Pacenote never picks for you. The
  choice is kept on this Mac, and Swap changes it.
- **Recorded:** the summary, next steps, decisions, open questions and risks, with Open call and the follow-up email.
- **On a call:** Show tips, the Meeting Sheet and End the call.

**Calls** lists the recorded calls by day, with the search and the filters on top and Statistics behind the chart button. A row is
the time, the project's colour and the name; the length, what came out of the call and the state of its notes are in the hint,
and a right-click has the transcript, the follow-up email, the series, hide and delete.

A team lead also has **Mine | Team** there. Team shows the calls of the people you see as a day (a column for each person), a
week or a month; a click on a person shows only them, several can be chosen, Everyone takes the choice back. A tick means the
notes are ready, a lock a private call, a dashed frame a call from the shared calendar that was not recorded. A click on a call
opens it to read, a click on a day of the month opens that day. When your organization's server has call sharing, you can comment
on a colleague's call or on one of its items. The line under the field says who will see the comment before you send it, and
Only I see it keeps it to you. Who can open it gives a person or the rest of the team the right to open, comment or edit.
Your own call on the server has the same on its page: what your lead wrote stands under the item it is about or below the lists,
you can answer there, and Who can open it is on the head. Team follows the organization chosen at the top of the side menu;
All organizations shows the people of all your teams together.

**Preparing a call** happens in the same window. **Quick** stands on the call's page next to the day: what matters today, what
Pacenote reads (a click on a source opens its settings, a source without access says so, the plus adds one), and the project,
the kind of call, the people, the name and the time as short buttons. **Expert** takes the whole window for one call, without the calendar:
Meeting, Sources and Sections on the left with how much there is to read under them, the open part on the right, a Next
button at its end and Prepare after the last one. People stand in two columns: type a name to add one, use the cross to
remove, and the arrow or a drag to move a person to the other side. A click on a section sets it up, a drag changes the
order. Day (or Esc in Expert) leads back, and the preparation stays as you left it. A preparation started during a call still opens in its own window next to the tips.

**The tips window** in Daybook shows one thing at a time. The coloured head has the time, the microphone, pause, proactive tips,
the call language, the recording, the "..." menu (Home and the AI status are there) and End call; in a very narrow window it
takes two rows. Under it are the tabs: **Tips** (one big tip, the earlier ones folded under it; Shorter, Pin, Edit and Hide
appear when the pointer is on the tip), **Speech** (your prepared speech, the texts to read word for word and the agenda), **Meeting Sheet**
(with Prepare now, Correct context and the call's project), **Transcript** (with the speakers) and **Tasks**. Questions
appears after your first question and Deal in Sales mode. A dot on Tips means a new tip came while you looked at another
tab. The question field and Help stay at the bottom, and Help brings you back to Tips. The compact card keeps its layout.

**A wide tips window has two panes.** When the window is wide enough for both sides (each keeps at least 380 px, so from 768 px),
the tips stay on the left all the time: the current tip, the earlier ones listed under it and what they need. Speech, Meeting Sheet,
Transcript and Tasks (Questions and Deal when the call has them) are the tabs on the right, and there is no Tips tab. The head, the
question field and Help stay one row across the whole window. Each side scrolls on its own: a new tip never moves the transcript,
and Follow live and Jump to latest work as before. Drag the divider, or focus it and use the left and right arrow keys; a double
click puts it back in the middle. The button next to Help hides and shows the right side. The place of the divider, the last tab
and the hidden side are remembered. In a narrower window the tabs work exactly as described above, and crossing 768 px keeps the
tab, the scroll position and what you typed. The presentation split view and the compact card keep their layout.

**The page of a past call** has the notes on the left and the conversation on the right, with the player at the bottom. A click on
a time or a line plays it from there. A heading with an arrow opens that part in place: next steps, what was decided, what was
discussed, the risks. The player stops when a call starts and works again after it.

**Tasks** stand under Overdue, Today, This week, Later and No date, with one menu of filters. **Statistics** starts with three
numbers and the minutes by day. **A series** has the next call on top and what is left open under it. In **Settings**, the new
project window and the first launch an explanation is behind the "?" next to a name; texts about money, privacy and consent stay
on the page.

**Menus in Daybook** (the three dots, filters, the project and kind chips) open under their button in Daybook's own look instead of the system menu: your ground and text colour, rows at least 32 px high, a soft hover, thin lines between groups and one soft shadow. A tick marks the chosen value, a row with an arrow opens a submenu, and a long list scrolls. They close on a choice, on Esc, on a click outside and when another window takes the keyboard, and work with Up, Down, Home, End, Tab, Return, Space and VoiceOver; a submenu also opens when the pointer rests on its row, and a long title wraps; the focus goes back to the button. The three dots of a call page are grouped: parts of the notes; ask and series; open or copy (Notion, link, Finder, transcript, Google Meet record); this call (project, sync, HubSpot update); and last, in red, Delete call and Delete from server. A Connect HubSpot row is not shown there when no CRM is connected. The menus of a call's speakers, of a task, of the preparation, of the Meeting Sheet, of the menu bar panel and of the buttons in Settings look the same way. A right-click menu stays the system one, and so do the plain lists in the forms of Settings.

**Prepare at the end of the form.** On a call's own page in Daybook the same Prepare button also stands after everything in the quick form (the one in the coloured head stays the one Return presses), and a message of a stopped preparation scrolls into view.

The other screens and the menu bar take Daybook's colours and shapes and keep their layout. No other style changes, and no update moves you to Daybook.

**Volya components (PB-75, step 2 of 4).** The pieces Volya's screens are built from now exist in the code, with no screen
using them yet, so nothing you see changes: title with up to two accent words, panel (a deep blue panel on Light, a glass
card on Dark and inside another panel), card, chip and status chip (Ready, Needs you, Recording, Off, Information,
Error; always with the word, never colour alone), button (primary, secondary, link, quiet, and the panel pair),
segmented group, switch, checkbox, field (also for search, code and on a panel), tile, row, step bar, progress bar, banner
(error, warning, information, and the Ask bar as a panel), Settings sidebar and numbered section head. Each has
Light and Dark, the hover, pressed, disabled, keyboard focus, selected, error and running states, and works with
VoiceOver (real buttons, switches and fields, a label on every icon-only button, decorative shapes hidden) and Reduce
Motion. Colours, corners and fonts come from the style's tokens; the sizes of the handoff spec are one table in the
code. The accent words of a title are listed per language in `app/Resources/i18n/accent.json`; a title without an entry has
no accent (for now it holds only the gallery example, each screen step adds its titles). A gallery of all pieces in Light and Dark is in
the code (`VolyaGallery`) for the Xcode canvas; the app does not show it.
**Volya in the tips window and the call controls (PB-76).** In Volya the tips window, the compact card and the After
the call view are rounded: the newest tip is a rounded card, buttons are rounded (the main one turquoise, the others white
with a 2 pt frame), tabs and filters are chips with the chosen one in turquoise, and the call time, the slide timer and
the time left are small chips, never big numbers. End call is a white button like Help now, not red, and its
confirmation under the header (like every confirmation that used to be red) is a button in the text colour: red is only for the
recording dot and the record button. A colleague's slide is grey, mine is in the accent (the badge, the current slide
number and the slide track); in the split view the slide pane is a rounded framed card on either side. In Dark the compact card and the
After the call view are glass cards (a gradient and a thin border, no blur, so the window stays cheap during a call). The
floating strip is 60 pt wide with 42 pt buttons, and the What to record picker has rounded lists and previews with a 2 pt
turquoise frame on the chosen row. Roadbook and Broadsheet look as before.
**Volya on Home (PB-77, group 1 of the app screens, Home window).** With Volya on, Home has its own layout: tabs
(Home, Tracker, Team, Console) are chips with the open one in turquoise, the main button says "New call" with an arrow, and
the next call is one white card: the time to it and its state are chips (no big number), then the title, the people, the
Meeting Sheet line and the buttons. The rest of today is a second card with a row and a state chip per call. Nothing else today
shows only the one line Pacenote already has for it. Recent calls is a white card with a chip for the state of each
call's notes; This week is the one deep blue panel (a glass card in Dark) with calls, hours and prepared calls as small
chips and the AI spend under it. End call is a plain link, never red. In a narrow window the header rebuilds itself down
to the 680 pt minimum: first the buttons become icons and the problems one count chip, then it takes two rows (the tabs
and the status above, the organization filter and the actions below), so every action stays on screen; a long
organization name is cut.
**Volya on the menu bar and the screens opened from Home (PB-77, rest of group 1).** The menu bar panel is a page with
cards: the call in progress shows its state as a chip (Recording), Show tips, the recording menu and End call as a link;
the next call shows when it is and its state as chips and one main button. Tracker has its tabs as one segmented group
with the counts in the names, the filters as chips (turquoise when set), a card per group (Overdue with an error
chip, Waiting with a Needs you chip) and a real checkbox per task. Statistics shows its four numbers as chips, the
period as a segmented group and How the calls went as the one deep blue panel. All past calls has a card per week or
month and a state chip per call. A series has What changed, the commitments and the timeline as cards and the questions
that stay open as the panel. The Team tab has Calls and Overview as a segmented group and a row per colleague's call.
Notices are white banners with the icon and border of their level (VoiceOver reads the level's word) and Close; a
question such as End call? is a panel whose buttons are never red; the AI status is a chip with the list of AI routes. A narrow window puts the side column under
the main one. Call pages, preparation and Settings keep their current layouts until their steps; the onboarding and
the service windows have their Volya layout since PB-9 (below). Roadbook and Broadsheet look as before.

**Onboarding and the service windows laid out like the rest (PB-9, layouts R6).** The onboarding steps (permissions
included), the sign-in window, the What's new window after an update, the Components window and the What to install
list of the onboarding now use the layout of the other screens, in every
style and mode. In Roadbook, Classic and Broadsheet: a left-aligned head in the style's display face with the step or
the version as its small meta line, flat blocks under a rule instead of rounded grey cards, square framed fields with
mono labels in the sign-in window, and the buttons on a rule at the bottom. An error that belongs to no field (an
install that failed with Retry, no Python, a refused sign-in, Pacenote's server out of reach) sits on a tinted block
with a bar in the danger colour. In Volya the same windows have white cards, the rounded progress bar, rounded fields,
a Volya title and the state of each part in What to install as a chip with its word. The steps, texts, checks, buttons and
window sizes are the same as before (the onboarding and What's new 760 x 680 pt, Components 640 x 640 pt, sign-in
420 pt wide); a long text wraps or scrolls. The confirmation dialogs drawn by macOS are unchanged, and Settings >
Components and Settings > Help > What's new keep the layout of Settings. For developers: `LT_SHEETSHOTS_ONLY=pb9 LiveTips --render-sheet-shots <out>` draws these windows in every style, Light
and Dark, English and Ukrainian. A plain `--render-sheet-shots` run (the gate) draws each of these 20 screens once,
rotated over the four styles, Light and Dark, English and Ukrainian. On every onboarding step the main button is in
the same place at the bottom right, with a status line under it; on What to install that is "Install selected" or "Continue without extras".
When an install fails, Python is missing or parts are downloading, the message is a block just above the bottom rule,
so the button does not move. The heading of the required parts gives the size and the usual minutes while a part is
still to install and says "Required · can't be removed" once everything is installed. In the sign-in window "Quit Pacenote" and the policy links take their own rows when they do not fit on one.

**The default style depends on the build (0.28.0, PB-152).** The standard Pacenote build opens in Broadsheet; another
build may pick its own default style (Roadbook, Broadsheet, Volya or Daybook). A fresh install and a config without a style start
on the build's style, and that card carries the default tag in Settings > General > Appearance. Once, after the update to
0.28.0, a config on Roadbook moves to the build's style when that is not Roadbook; a style picked after that (Roadbook
again too) is kept. Since 0.32.0 the Volya build opens in the Volya style: once, after the update, a config on Roadbook
or Broadsheet moves to Volya, and a style picked after that is kept. The Dev build now opens in Daybook: once, after the update, a Dev app on Volya moves to Daybook, and a style picked after that (Volya again too) is kept; the standard Pacenote build stays on Broadsheet. The Mode (Same as the Mac, Light, Dark) never changes. For developers: `buildtools/bundle.sh` writes
`PNDefaultStyle` into Info.plist from the build variant's `defaultStyle` (`app/variants/<id>.json`, PB-23); the
`PACENOTE_DEFAULT_STYLE` environment variable (`roadbook`, `broadsheet`, `volya` or `daybook`) still overrides it. In `swift run`
it is Broadsheet.

**Build variants (PB-23).** One code base builds Pacenote and Volya. A variant is one file in `app/variants`: the app
name, the bundle id, the icon mark (shape and colors), the default style, the server, the console, the website,
privacy and terms links, the source repository (About: GitHub, License, the manual update check), the update feed,
the telemetry fallback and the entitlements key. `buildtools/bundle.sh
<version> <build> [identity] [variant]` builds the chosen variant (`pacenote` by default); a variant other than
Pacenote goes to its own folder, so both apps can be built one after the other. The app reads its addresses from
Info.plist (`PNVariant`); an empty address hides that link or turns that feature off, and the app never falls back to
another variant's address. Before signing, the build stops when the app holds another variant's host, key or bundle id,
or names itself with another variant's name in Info.plist or `InfoPlist.strings` (fields a variant lists in `shared`
are allowed). A variant can have its own name and bundle id; its settings and Keychain items then stay apart from
Pacenote's. The Volya build has its own server, console, update feed and
entitlements key; until its website, privacy and terms addresses are set it shows no such links, sends no telemetry to
the fallback endpoint, and Confirm in Google opens the file in the browser.

**Windows and navigation.** Pacenote windows never join a tab group. The call page, a series, a transcript and
Statistics open inside Home; Back (or Command-[) returns. The follow-up email is a tab of the call page (0.25).

**Settings.** The sidebar has four groups: You (Account, General), Calls (Projects, Meeting Sheet, Call recording,
Transcription), Connections (Integrations, AI) and More (Modules, Components, Usage, Help, About). Since 0.25 every
pane shows only what is needed on top and keeps the rest in one collapsed **Advanced** at the bottom; each pane
remembers whether its Advanced is open, and the search finds what is under Advanced too (it opens Advanced and marks
the row). On top: Account, who is signed in and the plan (sign-in methods, organizations, your use, who opened your
calls, devices and the data on the server under Advanced; an invite waiting for your answer shows the organizations on top); General, the **Pacenote is ready** card (account, AI,
microphone, the sound of the call, the screen when calls are recorded with the screen, Notion's meeting database,
components; Fix next to what is missing), your name on calls, the language and the look (Dock, the tips window during
screen sharing, Live tips during a call (Classic window or Compact card), call controls, shortcuts, folders and data under Advanced); AI, a card each for Claude, ChatGPT and
Gemini with Connect and one line "Pacenote uses: ...", the AI that really runs by what is connected, or "nothing connected" for a job no connected AI can do, e.g. the tips with only the AI on this Mac (the AI of each job, where Runs on shows the AI that really does it, the best connected one marked recommended and the rest greyed out until connected; the fallback chain, models, limits and spending, the AI on this Mac, Ollama and the agents under Advanced);
Projects, the list and Add (found folders, workspaces, scanning and the index under Advanced); Integrations,
Notion, HubSpot, Google and Mac Calendar (the Calendar app of this Mac); Call recording, the switch and sound or screen (the picture,
quality, Google Drive, the screen permission and the consent message under Advanced); Transcription, the languages
new calls start in (your dictionary, who is speaking and the voice library under Advanced); Meeting Sheet, Quick or
Expert (My focus, old facts, reminders and presets under Advanced). **Search** sits on top of the sidebar
(Command-F): type a word in English or Ukrainian ("key", "мова", "Notion") and the sidebar lists the settings as
"Name / Pane › Advanced"; a click (or Return for the first one) opens the pane and marks the row for a moment.
Settings > Projects: the tick offers a project in Start call, the line under the name says Notion, Sales, answer
cards and what is off; a click opens the project's page (In Notion, Sales, answer cards, and what leaves this Mac: AI
tips, search in the folder, sync to your account); Back or Command-[ returns. Integrations is a list of connections
with their state and Connect for the ones not set up; a click opens the page. On the Notion page, as soon as the
token is in, Pacenote looks for the database for meeting notes and asks you to pick it (Notion connected without
it is a problem in the list and on the ready card); the other databases, My tasks and the local copy are under
Advanced. HubSpot has Connection, Matching, Reads and writes, Tasks, Qualification. Without a token or key only Connection
shows. One Meetings, one Tasks and one Risks database serve all projects. The project is a property of each page:
write its name next to the database (Project if empty) and set each project's value on the project's page, In
Notion. Fill from project configs takes the databases most of your Control Tower configs name.

**Editing the call page.** Edit (Command-E) turns decisions, items on you and on them (text and due date), open
questions and risks into fields; Save writes a new call picture and the register's `edit` events. When the call
already has a Notion page, the same sections on that page are rewritten at once; a line under the title says
"The Notion page is updated" or why not, with Retry. The rest of the page (your notes, comments) is not touched.

**One list of decisions and risks per call (0.12.2).** The Decisions and Risks tabs and their counts, Summary with
its Copy and Export, Home, the call export, the follow-up email, CRM, series memory and the Pacenote server
show the same items. They come from the first of: your edit on the call page, the Meeting notes, what was caught live
during the call, the older notes sections (decisions only). Lines that only say there are none ("None", "Немає") never
count. An edit of one list does not freeze the others; an edit is kept even when you removed everything. Risks go to
the Pacenote server from its version 0.4.0; an older server skips them.

**Tasks from the Meeting notes (0.12.2).** Tasks live in the commitments register. When the call notes are
written (or you click Make meeting notes on an older call), their Action items are added to the call's On you and On
them: on you when the notes name you or nobody, else on that person. A task the call already has (same person, similar
text) stays as it is and only takes the due date from the notes when it had none; a task you deleted or edited is not
brought back. A call without register items shows the tasks of its notes, else what was caught live. The Pacenote
server gets the register's tasks with owner, status and due day.

**Notes checked against the transcript (PB-256).** Every decision and action item of the Meeting notes carries a quote
from the transcript; Pacenote looks each one up there and moves an item it cannot find to Unclear ("Not found in the
transcript"), so it never becomes a task; an item the AI gave no quote for goes there too ("No quote from the
transcript given"). When the AI's answer has no quotes at all, Pacenote asks once more; an answer still without them
keeps no decision or action item. A found item takes the time of its transcript line. Action items lose their
repeats and status lines ("the fix is live"), a day said in words ("tomorrow", "Friday", "ASAP" for the call day), in the due date or in the item text, becomes its date (YYYY-MM-DD,
from the call day); a due that is still no date ("within two weeks", "next sprint") leaves the item for Unclear
("Due ... is no date") while the item stays, and an owner that is no person ("Speaker 2", a company) becomes "us" or "them". The notes file has
one Decisions and one Action items (those of the Meeting notes; a list the AI wrote twice is joined and checked
whole), and its first lines (date, start and end time, length,
participants) are written by Pacenote from the transcript and the Meeting Sheet, not by the AI. The notes of an
internal call (an invite with nobody from outside, or the audience set to team) are in Ukrainian unless you choose
another language for the call; such a call can have a separate English Client recap.

**Promises are checked too (PB-259).** Every promise in the Promises section of the full notes goes through the same
check: Pacenote looks its quote up in the transcript, and a promise without a quote, or with one the transcript does
not hold, goes to the Meeting notes' Unclear; a found one takes the time of its line. Repeats (also of an item already
in Action items) and status lines go, "tomorrow", "next week" or "on Tuesday" become a date from the call day (a quote
stays as it was said, with the date after it, and so does a day said as "tomorrow's call" or "today's demo"), and a promise's owner is a person of the call or "us"/"them". An owner
who is nowhere in the call (not among the people of the Meeting Sheet, including its tracker and facts, not on the notes'
participants line, in the transcript, your names or the project names) becomes "us" or "them" in Action items too. When the
Meeting notes step fails, the full Decisions, Action items and Promises still get this clean-up (without the quote
check).

**Tasks of older calls (0.13.3).** Those notes or live tasks have the same menu as the register's (Mark done, Move to On
you or On them, Change owner, Set due, Delete) and a checkbox. The first change adds that task to the register (marked
as added on the call page) and applies it there, so a deleted task stays deleted. The call's other older tasks stay on
the page next to it, also after "+ Add".

**Sales methods.** Sales is an option on top of any call type (Get ready > Sales call switch, in both the page and the
compact setup), remembered for the series; the default per project is in Settings > Projects. The methods live in
`rules/sales.yaml`, a new one is data:

| Method | What Pacenote follows |
|---|---|
| Essentials (default, called General sales before PB-111) | the client's pain, the value for them, objections, a next step with a date |
| BANT | Budget, Authority, Need, Timeline |
| SPICED | Situation, Pain, Impact, Critical event, Decision |
| MEDDIC | Metrics, Economic buyer, Decision criteria, Decision process, Identify pain, Champion |
| MEDDPICC | MEDDIC plus Paper process (procurement, legal, who signs) and Competition (including doing nothing) |
| GPCTBA/C&I | Goals, Plans, Challenges, Timeline, Budget, Authority, Negative consequences, Positive implications |
| SPIN (questioning) | Situation, Problem, Implication, Need-payoff, asked in this order |
| Sandler pain funnel (questioning) | Surface problem, Specifics, History, Cost, Personal impact, Commitment, from the top down |
| Challenger (approach) | Teach, Tailor, Take control: what you do as the seller, not what the client tells |

**One method per call (PB-111).** When the Sales call switch is on, the method picker sits right below it. Its main
list has four methods: Essentials, SPICED (with a Recommended badge, for discovery calls), BANT and MEDDPICC; the
others are under More methods. Each method has a one-line "when to use" (shown in the menu and under the picker for
the chosen one); the (i) button shows its criteria. The method you pick is the one value of the call: the
preparation (the Meeting Sheet Qualification block), the live tips and the after-call summary all use it, unchanged
(before, a General sales call was prepared with BANT). Picking a method in the Qualification block header (while you
get ready or on the prepared sheet) changes the call's method too, before the call starts; during the call the method
is shown read only, because the live tips keep the method they started with. If you change the method in Get ready
after the sheet is prepared, the Qualification block says "Prepared with BANT; the call uses SPICED" with Refresh.
One default for the call and the sheet: Essentials. With the switch off nothing of this applies and the call runs as before.

**Preparation by the method (PB-112).** With the Sales call switch on, the Meeting Sheet is prepared by the call's
method. Every criterion of the method that is not known yet gets a question in Questions for the call (the method's
own question for that criterion, unless one about it is already there) and a row on top of the Gaps block, in the
method's order. A row says the criterion and its state ("Budget: unknown, ask on the call" or "Budget: partly known"),
then what is known with its source number, what is missing, where else to look (the CRM, earlier calls of this
client, their website, LinkedIn by hand) and the question to ask. In the Qualification block an unknown criterion
reads "Unknown, ask on the call", not "Not found", and it is not counted as not found on the right. A criterion that
becomes known loses its row and its question; a question you edited stays, one you deleted does not come back.
Changing the method in the Qualification header follows at once. A criterion you typed in yourself counts as known:
its row reads "partly known" with your text. A red criterion (known, but bad, such as "No budget this year") reads
"known, a risk". An approach method such as Challenger gets no rows and no questions: its criteria are your own moves
on the call, not facts about the client. The live Meeting Sheet the tips read keeps the Sales-off wording ("Not found") and
leaves out these rows; the method's questions stay only on the checklist and never count as answers, so a client
question is not taken as already answered by the Meeting Sheet just because it holds the same question (the background lookup
still runs). With the switch off the sheet is prepared as before.

A questioning method suggests
the next question of its sequence. Challenger tracks your own moves: a step counts as done when you made it and the
client reacted, and the tip says "Not done yet: Teach"; it is never a score of the seller.

**The principle, amended with call analysis (PB-15).** 0.8.7 said Pacenote never scores people. It now reads: Tips never score people; the call analysis scores a call against a standard, only where the team turns it on, after the call and never during it. The score belongs to the call and the standard, not to the person. You always see the analysis of your own calls (in a personal space you turn it on yourself), and you can turn the automatic run off (section 14.1z17). Your team lead sees it only when an owner, admin or C-level of your organization turns on the lead's view of call analysis (off by default): the scores and criteria, or also the evidence once you have been told in the app, in the Team tab, with averages in name order unless the lead sorts them and no ranks (sections 14.1z17 and 14.1z5).

During the call the Deal tab shows each criterion as unknown, partly or known with what was said; a click changes
the state. For every method except Essentials a chip like "BANT 2/4" sits in the header. Sales tips: objection, qualify,
pain, next step (5 minutes before the end without a dated step), competitor, buying signal, stakeholder, price limit.

**Reminders about open criteria (PB-114).** Under the header a quiet row of chips maps the criteria of the method:
○ open, ◐ partly, ● covered, struck through when skipped; a click opens the Deal tab. A qualify reminder ("Not clear
yet: Timeline" with one question) comes when the client touches the topic of an open criterion ("we need it before
the Q2 release"), at a pause (the client finished and you have the floor) or at 25%, 50% and 75% of the planned
length. A pause and the time windows remind only the criteria of the prep's plan (without a prep, all criteria). No
reminder in the first 3 minutes, at most one per 5 minutes, each criterion once. 5 minutes before the end one final
card lists what is still open and asks for a next step with a date: "Not covered: Impact, Decision. And a next step
with a date". This replaces the earlier rule (after 40% of the call or 10 minutes before the end).

Answer cards are short
ready answers per project in `<project>/pacenote/answer-cards.md` ("## question", then the answer), edited in
Settings > Projects. The preparation adds Company (a web search with the company's name or domain only; switch it off
in Settings > AI), From CRM, Where we are, Likely objections, Questions to ask and Goal of this call. After the call
the call page has a Sales section and a scorecard (criteria known, your talk share, open questions).

**The deal beyond qualification (0.21.0).** Sales mode also follows the people in the decision (stakeholders, with a
role: decides, champion, blocker, influencer, user, and a stance: for, neutral, against), the mutual action plan (the
steps both sides agreed on the way to a decision, with an owner and a date), the competitors named, and the prices,
discounts and terms that were said. They show in the Deal tab, on the call page (edited in place like the other rows:
a stakeholder's menu sets the role, a plan step gets a date and an owner), in the Notion Sales section, and the
follow-up email lists the plan. Two more tips: Stakeholder (after 40% of the call nobody is known as the decider, or a
blocker spoke) and Price limit (red: your side offered more than a limit allows, with a phrase to walk it back). When
the call has a HubSpot snapshot, its deal stage is matched to Discovery, Qualification, Proposal, Negotiation or
Closing and sets which criteria are asked first; a stage that matches none changes nothing.

**The call scored by its method (PB-113).** After a call with Sales on, the call page's Sales section scores each
criterion of the call's method: 0 not covered, 1 partly, 2 covered, with a short quote (at most 20 words) and its time;
a click on the time opens that line of the transcript. The criterion's menu has **Skip**: a criterion you left out on
purpose counts as N/A, not as a miss (**Count it in the score again** undoes it). **Plan vs fact** compares the
criteria planned in the prep (the ones the Meeting Sheet's Qualification block did not know yet when the call started)
with what the call reached, as a share: plan 3, one covered and one partly gives 50%; criteria outside the plan count
as a bonus, never as a minus. Without a Qualification block in the prep, or with one prepared for another method, it
says "no plan from the prep". The next step
shows its date and owner (the menu sets them) or **No next step**. **Deal risks** come from rules, not from a guess:
no next step with a date, nobody known who decides, a stakeholder against, an objection without an answer, a
competitor named, a price over the limit. **For the next call** lists up to 5 points: the planned criteria still open
with their question, the objections without an answer, and agreeing on a dated next step. The same lines go to the
Notion Sales section. The score uses what the live tracker already found during the call; there is no second model
call. Sales off: nothing changes.

Answer cards have a type: Answer, Competitor (a battlecard: "They win:", "We win:", "Trap:" with a question that
shows your strength) or Price limit ("Limit: no more than 20% discount"). Settings > Projects > Answer cards has the
type and these fields; older cards with "Tags: competitor" keep working. The Meeting Sheet presets Sales intro and
Repeat call get the blocks Likely objections, Competitors, Stakeholders and (Repeat call) Mutual action plan, read the
answer cards and what earlier calls of the series know about the deal, and warn when nobody is known as the decider.

**Connect HubSpot.** In HubSpot: the left navigation's More > Development, then Keys > Service Keys (or open
app.hubspot.com/service-keys/ followed by your account id) > Create service key; name it Pacenote; Add new scope and choose the scopes listed on Settings > Integrations > HubSpot (Copy list copies them; the full list and steps are below);
Update, Create, confirm; copy the key. In Pacenote: Settings > Integrations > HubSpot, paste the key, Save, Test. The
key stays in the Keychain. Pacenote reads the company (by the attendees' email domains, else the name), its freshest
open deal, contacts, the last 10 activities and open tasks into `<brief>.crm.md` when you press Refresh in Start
call. It writes only from the call page's menu, Update HubSpot: a note on the deal, company and contacts, deal fields
(next step, close date, stage and qualification, only with evidence from the call), a follow-up task, each with a checkbox; Apply writes, Undo works for 8
seconds. The transcript goes into the note only if you turn that on.


**The HubSpot key, step by step (0.27.1).** Pacenote connects with a service key; there is no HubSpot sign-in (OAuth) yet. You need a HubSpot user who can make keys (a Super Admin, or one with access to Development) and about five minutes.

1. In HubSpot open More in the left navigation, then Development, then Keys > Service Keys > Create service key. Name it Pacenote.
2. Press Add new scope. The list is long: do not scroll it. Type each scope from the table into the search field and tick it. Scopes ending in `.read` only read.
3. Press Update, then Create, and confirm. Leave Automatic rotation off, or paste the new key after each rotation.
4. On the key's page press Copy next to the key (it starts with `pat-`).
5. In Pacenote: Settings > Integrations > HubSpot, paste the key, Save, then Test. The list on that page shows a green tick for each scope the key has and a red cross for a missing one. Copy list copies the whole list.
6. Using Leads? Turn Leads on in the same page first: the list then adds the two Leads scopes.

| Scope | What Pacenote uses it for |
|---|---|
| `crm.objects.contacts.read` | find the people of the call; find HubSpot's own meetings to add the notes to |
| `crm.objects.contacts.write` | add a contact; write the Call, the Meeting, the Email and tasks |
| `crm.objects.companies.read` | find the company |
| `crm.objects.companies.write` | add a company |
| `crm.objects.deals.read` | read the deal |
| `crm.objects.deals.write` | update deal fields |
| `crm.objects.owners.read` | the owner of records |
| `crm.schemas.contacts.read` | the contact fields |
| `crm.schemas.companies.read` | the company fields |
| `crm.schemas.deals.read` | the deal fields and stages |
| `crm.objects.leads.read` | Leads, only if you use them |
| `crm.objects.leads.write` | Leads, only if you use them |

The key stays in the Keychain of this Mac only. Once the new key works you can turn the old one off in HubSpot.

**The call in HubSpot.** Update HubSpot also has a Call row, ticked by default: a HubSpot Call with the title, start
time, duration, direction (Settings > Integrations > HubSpot, default Outbound), outcome Connected, the participants'
names, the call page's Summary, the next steps, and a link back to the call (the Notion page when there is one),
associated with the matched contacts, the company and the open deal. No transcript text is sent. Pacenote keeps the
call's own id with the call, so applying again, or the Auto switch, updates the same HubSpot Call instead of adding a
second one. A Call is never logged to a guess: when the call's event has no guests, or no guest email matches a HubSpot
contact (and there is no company or deal either), nothing is sent. The call page then shows a HubSpot line that says
why (no guests, no match, or only that there is no contact yet when the calendar event is no longer loaded) with Pick contact or company: search HubSpot by name, email or company, choose one record,
and the Call is logged to exactly that record. Auto tells you with a notice when it finds nothing to log to.
One rare case still makes a second Call: HubSpot creates the Call but its answer is lost, and you apply
again before HubSpot's search shows the new Call; the Call text carries `Pacenote call id`, so a search in HubSpot
finds both. The company, deal and contacts you link with Refresh in Start call go to the recorded call you start
from that window (Refresh saves them with the preparation you chose, else the planned one). The link goes with the
call only when Pacenote knows it is this call's: you started the call from its calendar event and pressed Refresh for
that event, or you chose the preparation yourself. A title or a time is never enough, so a same-title meeting of
another customer never passes its link on. A call without a calendar event and without a chosen preparation stays
unlinked, and the row says so after Refresh. A call started another way stays unlinked too, and Update HubSpot says so; to link a call,
press Refresh in Start call before you start it. When you pick another preparation in Start call, the row shows that
preparation's own link, and Refresh starts from it. Undo deletes a new Call or puts the old values back, and does nothing if the key now belongs to another
HubSpot account. The link also remembers its HubSpot account: after
you change the key to another account, or for a call linked before this version, Pacenote writes nothing and Update
HubSpot offers **Relink**. Relink takes the attendees only from the calendar event the link was made for, never from
another meeting at about the same time; when that event is unknown or no longer in the calendar, it finds the company by
its saved name, without contacts. Relink waits for a Call that is being written for this call, and a Call written
for the old account never ends up in the new link. **Log the call in HubSpot automatically after it
ends** is off by default; when on, it logs only the Call, about two and a half minutes after the call, without a
review. Notes, deal fields and tasks stay behind Apply. The design is in `docs/specs/hubspot-crm-integration.md`.

**The people of the call in HubSpot.** Update HubSpot looks for the invitees: a contact by email first, then by name
among the contacts of the company of that person's own email domain (the email in HubSpot may differ), and each
company by its domain (not yours and not a free-mail domain such as gmail.com). On a call with people from several
companies, each person is matched and created in their own company, never in another one. What it finds is reused
and associated with the Call. What is missing shows as unticked rows, "Create the contact", "Create the company" and,
when turned on, "Create a Lead" (with the name, email and company): nothing is created without your click. A contact
already in HubSpot that has no Lead also gets a "Create a Lead" row. The invitees come only from the calendar event
the link was made for, never from another meeting at about the same time or with the same title; without that event
there are no rows. The job title comes from the project's
"Team - Client" table, matched by the full name; the calendar has none, so without a match it stays empty. Apply creates the companies and the contacts first and then the Call, so the Call is already associated
with them; a Call logged earlier gets the new people too, and if that fails the error is shown where Apply was and
the next Apply (or Auto) tries again. A call with people from several companies is associated with every company.
If HubSpot refuses the Lead lookup (no Leads scopes), the contact and company rows still show, with the error. Undo
deletes what was created, only in the HubSpot account Apply wrote to: if the key now opens another account, Undo sends
nothing, says so and stays available. The search checks the account first too: if the key opens another account, no
invitee email is sent there, no rows are shown and Update HubSpot offers **Relink**. If the call is relinked to
another account while Apply or the automatic run is making its people, they are not added to its Call or saved on
its link, and they stay for Undo. An existing email or domain is never duplicated, even when Apply runs twice. Each kind has
its own switch in Settings > Integrations > HubSpot, all off by default: create contacts automatically, create the
company automatically, propose a Lead (needs the scopes `crm.objects.leads.read` and `crm.objects.leads.write` and a
HubSpot plan with Leads) and create Leads automatically. Automatic Leads never create a contact: unless contacts are
created automatically too, a new contact's Lead stays an unticked row in Update HubSpot. Automatic creation runs after the call ends and only for a
call linked to HubSpot in the account of the current key. The owner of contacts and companies is never set.

**The deal (H4).** Update HubSpot shows the deal the call is linked to (the company's open deal updated last) with a
menu to pick another open deal or No deal. Below it are the changes the call supports, each with a checkbox, the
current and the new value and the evidence from the call page: the next step (the step both sides agreed on), the
close date (only when a closing step such as a signature has a real date), a later stage of the deal's own pipeline
(only when the call reports that this stage's own milestone happened, for example "we sent the contract" for
Contract sent; not when it was negated, planned, only agreed or asked for, and not from a nearby step such as "we
reviewed the contract" or "we presented the demo" for Proposal sent; the action must refer to the stage's own thing,
so "we sent the proposal and reviewed the contract" and "we sent the proposal for the contract" suggest Proposal
sent, not Contract sent, and "we sent the contract template" or "we sent the pricing sheet for the contract" suggest
no stage; a doubtful or alternative report such as "we discussed whether they sent the contract" or "we sent the
contract, or maybe just the pricing sheet" suggests no stage either; never Closed won or Closed lost) and the qualification
fields you mapped in Settings (only for a criterion with a quote). A field with no evidence is not suggested. The Stage
menu lists the portal's own stages of that pipeline, and Pacenote writes only an id from it. The quote is shown to you
and never sent. Apply writes the ticked fields in one update and Undo puts the old values back. When you pick another
deal, the old suggestions disappear at once and Apply waits until the new deal is read. Moving the call to another
deal or to No deal also moves the HubSpot Call off the deal Pacenote linked it to when you Apply; deals someone added
in HubSpot stay, and Undo takes the new deal off the Call and links the old deal again (a deal that was already on
the Call stays). If you pick a deal that someone already added to the Call in HubSpot, Pacenote does not count it
as its own, so a later No deal or another pick leaves that association. If a step of the move fails, Apply says so,
Undo still reverses what was done, and applying again finishes the move. If the company's deals or the stages cannot be read, the window
says so with **Try again**. The deal is read, and Apply and Undo write, only when the call is linked in the HubSpot
account of the current key.

**HubSpot tasks in Tracker and On you.** Settings > Integrations > HubSpot > Tasks, **Show my HubSpot tasks in Tracker
and On you** (off by default), works like the Notion tasks: your open HubSpot tasks appear in On you with the badge HS,
in the Tracker, and in the call window's On me tab as a group HubSpot <deal or company> (the tasks on the call's deal,
company or contacts). The settings choose whose tasks (yours, the owner in Matching, anyone's or one person's), the
queue, and the type, priority and due date (when none was said) of new tasks; a line under them says how many tasks
match now and when they were synced, with Refresh. **Add to HubSpot tasks** on an item on you (On you and the call
page menus) makes a task linked to the call's contacts, company and deal (on a call with people from several
companies, every company, as the Call); an open task with the same words on the same
deal or company (the same contact when the call has neither) is linked instead of made again, and a call without a
CRM link always makes a new task. A tick sets the task to Completed, Undo for 8 seconds puts the
status back; a task closed in HubSpot closes the item, reopened there reopens it, deleted there unlinks the item (open or done)
with "HubSpot task was deleted". Remove (and Delete on the call page) deletes the task in HubSpot after the 8 second Undo; a task Pacenote did not make asks once first.
When HubSpot refuses a tick or a Remove, the task and the item come back with the reason; made offline (or while
HubSpot is busy), they wait and are sent when HubSpot answers, and a waiting change HubSpot then refuses says so with
**Retry** (even when the task list cannot be read) and gives the item back as HubSpot last had it; several waiting
changes of one task are sent in order, so an older tick never lands over a newer reopen. A call whose HubSpot link was
made in another account (or before Pacenote kept the account) gets no task until you press **Relink** in Update HubSpot
on the call page. Undo or a refused delete gives a completed item back completed, with its date. A tick or Remove on an item linked to a HubSpot task goes to that task from every list (On you, the
Tracker, the call page, the call window), also when the task is not in your lists (closed, or another owner's). Every change goes only to the HubSpot account the task came from: when the key opens
another account, nothing is written and the list is read again. **Add my commitments to
HubSpot tasks automatically after each call** is off by default. When Notion tasks are set up too, **New tasks go to**
chooses Notion or HubSpot for the automatic add; the menus offer both until an item is linked to one. The task says
which call it came from and links back to it; transcript text is never sent. Undo of the automatic add deletes the new
tasks and unlinks their items; a task HubSpot does not let you delete stays linked, and the toast says so.

**HubSpot safe mode.** Settings > Integrations > HubSpot > Tasks, **Safe mode: read HubSpot only, confirm every
write**. While it is on, Pacenote reads HubSpot as before (tasks, deals, contacts, the Meeting Sheet), and no write reaches
HubSpot without your confirmation. A new task (by hand or after a call), a tick or reopen of a task, Remove of a task,
a note and the HubSpot step of "Delete call…" wait in a list above the task settings: each row says what would be
written (a task's subject, the new status or the id, never a note's text), with **Confirm** and **Skip**. Confirm sends
the write once (also after a restart) and only to the HubSpot account it was made for; a new task then links its item,
and a confirmed note or task of a call goes into that call's sync log, so its Undo and "Delete call…" find it. A note
or task whose call was deleted while it waited is dropped on Confirm, nothing sent; while "Delete call…" of its call is
still running, Confirm sends nothing and says so.
Skip drops it and sends nothing. Writes that cannot wait in the list (deal fields, the Call log, contacts, companies,
Leads, Meetings, Emails, an Undo that restores fields) are not made while safe mode is on, and the line says so; an
Undo that deletes what Pacenote created waits in the list as a delete. Safe mode is on for a new
install; if you tested a HubSpot key before this version, it starts off, so everything works as before.

**Meetings and follow-up emails on the timeline.** Update HubSpot also has a Meeting row, ticked by default: the call
page's Summary, Decisions and Next steps, with the link back, go into HubSpot as a Meeting with the call's title, start
and end, outcome Completed, associated with the matched contacts, the company and the open deal. If HubSpot's own
calendar sync has a meeting at that time (on one of the call's contacts, a start within 15 minutes), Pacenote does not
add a notes block to it on its own, even when the title or the start matches: the preparation you started the call
with may belong to another invite. Nothing is added to any meeting and Update HubSpot lists all the meetings near that
time, with "Add the notes to ..." for each and "Make a new Meeting instead". Meetings with the call's title, or with
the title or start of the calendar event the call was prepared for, come first, then the rest closest first. The one
you pick gets the notes in its internal notes, below your own text, and its title and invite stay as they are; Pacenote
keeps your pick with the call, so applying again goes to the same meeting. A meeting that only shares the company or
the deal is never offered. Only a meeting that already holds this call's Pacenote block is used without asking. Pacenote's block starts and ends with a line that names the call, so applying again replaces only that block
and keeps everything around it. The **Email** row appears once the call's follow-up draft has been written in this
session of the app (the draft is not saved to a file) and is never ticked for you: Pacenote does not send mail, so tick
it after you sent the email yourself, and HubSpot gets an email engagement with the subject and text as you edited them
(not an email sent through HubSpot), associated the same way. If HubSpot already logged that email (one of the call's
contacts, the same subject and the same text above any quoted reply, in the last day), Pacenote never changes it and only adds the missing
associations. Both rows need Apply; there is no automatic switch for them. Undo works for 8 seconds and also removes
the associations Pacenote added. On a Meeting it reads the notes again and takes back only Pacenote's block, so notes
someone added in HubSpot after Apply stay; if Pacenote's block itself was edited there since (its text or a link in
it), it is kept as it is and
Undo says so. A Meeting Pacenote created is deleted by Undo only if nobody added notes to it in HubSpot since;
otherwise it stays with those notes, only Pacenote's block goes, and Undo says so. If a write fails halfway, what it changed is taken back, and an association HubSpot
would not let it take back stays in Undo. The meetings offered to pick and Undo belong to the HubSpot account that
was searched or written: after Relink to another account they are dropped, and a pick or Undo from the old account
never writes to the new one, even when an id there is the same. Relink and Undo wait until a write of the same
call that is still running has finished, so that write's ids never end up in the new link. No transcript text is sent.

**Sync settings and the sync log.** Settings > Integrations > HubSpot > Sync checks the key when you open it (and with
Check now) and lists any scope a read proves missing; write scopes show up on the first write. **Write
automatically** has one switch per object, all off by default. Calls, Contacts and companies, and Tasks are the same
switches as Log the call automatically, the two Create the call's missing ... switches and Add my commitments to
HubSpot tasks automatically, so each object has one switch. Deals are kept for when Pacenote writes them, and
Meetings are never written automatically. Notes are never automatic. **Field mapping** sends each Pacenote field to
HubSpot's own property by default, or to another property you choose, or nowhere (Don't write); ids, the owner and
statuses are fixed. It applies to the Call, the follow-up task of Update HubSpot, the deal fields and new contacts and
companies; tasks in Tracker and Meetings keep HubSpot's own properties, because Pacenote reads them back. **Owner
mapping** shows your own owner (the same as Matching) and lets you add other Pacenote users by email with their
HubSpot owner. Each call's Update HubSpot window ends with a **Sync log**: what was written (the note, the Call and its
deal, people, the Meeting, the Email, deal fields, tasks), when, by Apply, Auto or Retry, and the result. A failed line
has Retry (a Call is written again at once; a note, deal fields, a task, the Meeting or the Email reopen Update HubSpot
with only that row ticked; people reopen it so you tick them there). Retry writes only to the HubSpot account the
failed write was meant for: after you connect another account or Relink the call, it sends nothing and says so. The
latest write of a record has Undo for 24 hours, unless someone changed it in HubSpot after Pacenote wrote it; a
Meeting keeps its own check of Pacenote's block. Tasks added after a call keep their Undo in the notice, because it
also unlinks the Tracker item; once HubSpot deleted a task, its line in the log says undone. Neither Undo (this one or the 8 seconds after Apply) changes anything after its time
has passed, after an edit in HubSpot, or when the key now belongs to another HubSpot account. If the log cannot be
saved, the window says so next to the HubSpot result. If the log file cannot be read, Pacenote keeps it as it is, adds
no lines to it and says so in the window. The log keeps property names and the old values Undo needs; never
transcript text, never the key.

**What Pacenote can do.** Help > What Pacenote can do lists every feature with Try it and how often you used it
(from the local usage log, Settings > General > Data). For the first 14 days it is also a card on Home.

### 14.1j Pacenote 0.8.8: the decision register, automatic add, Workspace

**Decisions go to the Control Tower Decisions database.** Settings > Integrations > Notion > Databases has a fourth
row, Decisions, next to Meetings, Tasks and Risks. On the call page each decision has "Add to decision register"
(hover or the row menu) and "Add all N" sits above the section. Pacenote writes Decision, Date, Area (one of the
database's own options, chosen by the model, else empty), Context (one sentence from the transcript), Source (the
meeting page, when there is one), Status Active, Stated by, Project and Workspace. Trade-off, Alternatives rejected,
Review trigger and Door are written only when they were said on the call; Pacenote never invents them. After the
write the row shows a grey "In register" with a link. Without Notion, a project or a Decisions database the action is
greyed out with the reason and a link to Settings. Since 0.25 the call notes name who made each decision, and Stated by
gets that name; a decision from older notes has none.

**Replaces an earlier decision?** After a decision is added, Pacenote compares it with the project's active
decisions. When it contradicts one, the page asks "Replaces <old decision, date>?". Only your click marks the old page
Superseded and links Supersedes and Superseded By; without the click nothing changes.

**Since PB-127 the Decisions write asks no AI.** Area, Door, the Context sentence and which active decision a new one
replaces are written by the same request that writes the call notes (it sees the snapshot of the project's active
decisions and the database's Area options); Pacenote only carries them to Notion through the API, and the automatic
add waits for the notes when they are still being written (or rewritten). The fields are kept in a file of their own
beside the notes, so editing the Meeting notes on the call page keeps them. Area and Door take only the database's own
options.
A decision from older notes gets empty Area, Door and Context; Trade-off, Alternatives rejected and Review trigger are
no longer filled in automatically.

**Add automatically after each call.** Under Tasks, Risks and Decisions there is a switch, each off by default. When
it is on, 40 seconds after a call ends the open commitments on you, the risks or the decisions of that call are
written to that database once (the call file and the text are the key, kept next to the call in `<stem>.notion.json`),
never for a hidden call. From 0.12.3 the risks and decisions written are the call's one list (above): your edits on
the call page count, and an item you removed is not written. The preparation and the call agent read earlier calls by
the same rule. The 0.8.6 switch "Add my commitments to Notion tasks" moved under Tasks with its value.

**Workspace next to Project.** Each database row has a Project property and a Workspace property (relation, select,
multi-select or text; a property named Workspace is chosen by itself; None is allowed). Every page Pacenote writes
(meeting, task, risk, decision) gets the project and its workspace. A workspace's value is set on its card in
Settings > Projects > In Notion, like a project's; empty means the workspace's name.

**During the call and in the preparation.** Before a preparation and before a call starts, Pacenote saves the
project's active decisions to `<project>/pacenote/decisions.md`; the Meeting Sheet gets a section "Active decisions" (the
last 10 with dates), the series view shows them next to the decisions of its calls, and the live engine reads only
that file (never Notion during a call). When someone proposes what contradicts an active decision, a quiet card
"12.10 decided: X (Emily Clark)" with one sentence to remind them appears in Earlier, like a risk card. The rules
are in `rules/decisions.yaml`.

**A prepared fact someone contradicts (PB-251).** The call picture also sees the Meeting Sheet's facts and what the
project search found on this call. When a participant says the opposite of a prepared fact or answer (Mike: "today
in live it is the same" against the Sheet's "fixed on Dec 5"), one orange tip comes at once: "The prepared answer no
longer holds: ..." with what Mike said and an honest sentence to say. Who said it is read from the transcript: a
line of yours alone is a correction you know about and contests nothing, and a participant disagreeing with what you
propose (a scope, a plan, an estimate) is a negotiation, not a contested fact. From then on the fact is contested for the rest
of the call, part 2 included: no later tip, answer, card or risk states it (the sentence or item that does is taken
out; a card that is only about it is not shown), and a sentence that says it does not hold is kept. An answer you
asked for (HELP NOW, a typed question, a folder search, the Questions tab) and the "still open" checkpoint card are
always shown: the headline loses that sentence, or says
"The prepared answer no longer holds: ...", and the project search no longer hands the claim to the answer. A prepared
HELP NOW answer card that states the claim is not shown; the model's answer comes instead. When you say the
opposite of what the search just found ("the templates are hardcoded" against "editable in the Admin Panel"), one tip
"The search found otherwise: ..." shows it once, and the search's answer stays. While that answer is still on screen
(less than 5 minutes old and not taken away) the tip is not shown, so it never sits on top of the answer it disputes. Each fact
gets its tip once a call.
Your own text is left as it is: the agenda lines, your speech and the call summary still read as you prepared them.
The rules are in `rules/diet.yaml > contested`.

### 14.1k Pushbacks and "why do we need this" (any call, not only sales)

Two reactive tips in the PM mode (`rules/triggers.yaml`, rules/classify_schema.json), on by default, off for
interviews:

- **Pushback** (`scope_pushback`, 🔴): the other side says an estimate, a term, a price or the scope is wrong ("too
  long", "should be faster", "it should be simple", "too expensive", "cut it down"). The tip is a phrase that
  acknowledges, names what drives the estimate and offers the choices (cut the scope, move the date, add people,
  stage it). Never a number for an estimate.
- **Value doubt** (`value_doubt`, 🔴): the other side doubts that a piece of work is needed or worth its cost ("why
  do we need this", "what is the value", "who asked for this"), or has forgotten why it is in the plan. The tip gives
  the reason from the Decision register (its date, the context and the alternative that was rejected), the Meeting Sheet or
  the fact book, then the value in the client's own terms. For work the client cannot see (technical, security,
  refactoring, tests, monitoring) it says what the work protects and what skipping it costs later (the risk register,
  past incidents), and leaves the choice to the client. No promise of a benefit nobody agreed.

Answers come first from `<project>/pacenote/answer-cards.md` when a card matches (use "Use when" for these), then
from the Meeting Sheet, the Decision register and the fact book. A local cue list finds the line (`cues.scope_pushback` and
`cues.value_doubt`); the model decides whether a tip is needed, so a joke or a plain question gets none. The
preparation adds the section **Likely pushbacks and value questions** to the Meeting Sheet (3-5 pushbacks and 2-4 value
questions with short answers from the same sources, or "no answer yet"); in a sales call "Likely objections" does the
same job.

### 14.1l What two real calls changed (2026-11-02)

A discovery interview (13 prepared questions) and a monthly client review showed where the window
did not help. What changed:

1. **The whole agenda.** Up to 20 checklist items (was 8). The strip still shortens each one to
   about 60 characters, but the opened agenda and the hover text show the full item, and the model
   tracks the full text. A Meeting Sheet line that only points elsewhere ("walk the open items below") is
   not an agenda item any more. A click moves an item on: not raised (empty dot), now (blue),
   done (green), skipped (dashed dot, crossed out) for an item that is not relevant any more. A
   skipped item is never reminded and never carried into the next call; the call page shows it
   as Skipped. The opened list keeps its scroll position (it used to jump back to the top).
2. **Your speech folds and steps aside.** The speech card has Collapse (it keeps the title and the
   ready sentence) and leaves the big place after 5 minutes like any other card; it stays in the
   list below.
3. **More follow-up questions in interviews.** An acknowledgement of yours ("mhm", "yeah", "ok")
   is no longer taken as your question, so the follow-ups do not stop after the first answers. A
   long answer gets one "Clarify" and one more for every 150 words it goes on. The follow-up is an
   open question about what was just said: the last concrete case, how often, show it, why, what
   happened next. It works for hiring and for discovery or research interviews.
4. **"Anything else?" checks what is not covered.** When the other side asks whether there is
   anything else, when you say you are done ("my list is closed", "ми все покрили"), or when you
   type "what did I forget", one red tip lists up to 5 agenda items and "Decisions to obtain" that
   were not really discussed, checked against the whole transcript (not against the agenda
   marks), with a sentence to raise the first one. When everything is covered it says so and names
   the next steps heard, or that the next step has no date. Not in the first 8 minutes, at most
   once in 5 minutes.
5. **Proactive tips switched on during a call** now really change what the model may suggest
   (before, only the timing changed until the next call).
6. **On me is yours only; Home from the call window (2026-11-03).** The On me tab and its count
   hold only your items. What others promised on earlier calls sits below in "Waiting on others",
   folded, grouped by person: tick an item when they have done it, or take it over with Mine. The
   call window has a Home button (a house, next to More; Command-0 works too). Since 2026-11-10 the two windows are not
   open together: Home from the call window closes the tips window (the call goes on, Tips in the floating controls or
   the menu bar brings it back), and opening the tips window closes Home.
7. **Less noise.** A card found by meaning never fires on your own words and comes back at the
   earliest 15 minutes later. HELP NOW shows at most 2 facts or cards; a raw snippet from the
   project folder comes only when nothing else matched, one at most, without Notion page ids.

### 14.1m Pacenote 0.9.0: Home, call pages, Tracker

Home answers two questions: what is next and what already happened. Tasks, decisions and statistics are no longer on it.

| Part | What it shows |
|---|---|
| Header | Home and Tracker, a pill only when something needs you (Claude, calendar, Notion copy, spending limit, speech model, your name on calls; a click opens the right Settings pane), Search calls (Command-F), Transcribe a recording, Start a call now (Command-N; its arrow has Plan a call), Settings |
| The sentence on top | "Next call in 37 minutes", "Start a call whenever you are ready" without a calendar, "Welcome to Pacenote" on the first launch |
| Next call | Time, platform, project, the call name (opens the call), "with Emily R., Jake T. and Sarah M." and the Meeting Sheet state. One main button and one link: no Meeting Sheet: Get ready and "Start without a Meeting Sheet"; a ready Meeting Sheet: Start call and "Prepare again"; no Claude: Start call (records only) and "Connect Claude for a Meeting Sheet and tips". A call that overlaps shows "Overlaps with ..." and Hide it |
| Coming up | The rest of today and tomorrow on one line, with a TOMORROW mark. Each call: time and project, the name (opens the call), Ready or Not ready and a "..." menu (Get ready or Prepare again, "Not my call, hide it"). No Start buttons here. A hidden call can be brought back with Undo. "All N calls" opens the full list with the same menu. The round arrow (or ⌘R) refreshes the calendars at once, for a meeting added a minute ago; the same arrow is in the menu bar panel |
| Recent calls | The last 3 calls as cards: day, time and length, one sentence from the call notes, the number of decisions and tasks. A click opens the call page; right-click has Notion, the transcript, the follow-up email, the series, Finder and "Remove from this list". "All past calls" lists the rest |

Colours follow the call's state, never the project: not ready (orange), ready (green), preparing (blue), live (red), recorded (dark blue), no transcript (grey). A call started without a project goes to the app's own folder (the workspace "My calls", `~/Library/Application Support/LiveTips/live`); its preparation never reads that folder. This week's numbers moved to Settings > Usage, the feature list to Settings > Help, On you to the Tracker screen. Not ready is orange.

**Home layout (0.24).** Home is laid out as the boards of the three looks: the header (Home, Tracker, Team or
Console, the organization filter, "AI ok" or in its place the pill of things to set up, search, transcribe, refresh,
Settings, Plan a call, Call now Command-N); then the banners (start tips for this call, a new version, an invitation,
an organization to set up), each a band with Later and one button; then the next call over a heavy line: "Next call in
37 min" (before 0.25 in Roadbook on the yellow plate, in Broadsheet a large number; see below), the call name, the people, Ready or Not ready
with what that means, one big button, one bordered button and one link, and on the right the rest of today and
tomorrow with See the whole week (Coming up: every call on a line and the full list, with Show less). Under it Recent
calls (the last five rows with the state of their notes and a project filter) next to This week (calls, hours on
calls, prepared, AI spend this month, account limits, calls not transcribed yet, Statistics). The live call shows the
time on the call on a red plate, Show tips, the Meeting Sheet and End the call. Without calls ahead Home says "Clear
until tomorrow"; without a calendar it offers to connect one and lists the calls planned by hand; the first launch
shows three steps. In a narrow window the columns go one under the other. Classic uses the same layout.

**A failed preparation says why (PB-192).** The error names the real cause for the AI that was used: the Claude API
key is missing or was not accepted, Claude Code is not installed or signed out, no credit or a limit, or no network. The
API key route never says anything about Claude Code. The call's card then reads "No Meeting Sheet for this call" with the
reason, and offers "Retry" and "Start anyway". The spend ledger row of a failed preparation carries the reason as a short
code (`reason`), not only `error: true`.

**Home acts on the Meeting Sheet (0.25).** The main button of the next call follows the Meeting Sheet, not the clock: without a Meeting Sheet
it is "Prepare Meeting Sheet" (with how long a preparation usually takes, once there are a few) and "Start without prep" next to
it; while the Meeting Sheet is prepared the button shows its progress and "Start call now" stays one click away (the Meeting Sheet joins
the call when it is ready); with the Meeting Sheet ready it is "View Meeting Sheet" and "Start call"; once the meeting has begun it is
"Start call" with what it opens, for example "Google Meet and live tips". Prepare Meeting Sheet still opens Get ready. In
Roadbook the countdown stands out by its size; in Broadsheet the next call's name is the headline, with the countdown
and readiness on the line under it. Later today shows quiet marks. The header's Call now is a quiet "New call ⌘N",
which opens Get ready for an untitled call. On first launch the AI step is marked "Start here" with Connect AI, and a
call that starts right now has a button.

**Call pages (0.25).** The past and the upcoming call page are laid out as the call page boards of the three looks. A
bar on top: Back, what the page is ("Past call · 3rd in this series", "Upcoming call · weekly series") and the actions
(a past call: Ask about this call, Export and the "..." menu; an upcoming call: how soon it starts, Start without prep
and Get ready, or Start call once it is prepared). Then the date line, the name and a row of facts: the project (a
click moves the call to another one), how the call ended (Ended · screen recorded, Transcript only, Ended · not
synced), the people and the series. Under it a past call has one line per state: Notion (synced when, Retry), Consent,
Recording (Play, Show in Finder, Open in Drive), Server and Organization (who sees it, Private). For a project kept on
the Pacenote server the Server line says where the call is: on the server, and on this Mac only while its files wait
for the server; there is no Don't sync this call, and a private call says only you can open it. For a project kept on
this Mac only the line is as before (Sync now, Don't sync this call). The tabs: Summary, What was discussed, Decisions, Next steps (Tasks before 0.25), Risks, Follow-up, Transcript, and Sales for a call
in Sales mode. Summary puts In short and Topics next to Decisions, On you, On them and Risks; a time is a link into the
transcript. Follow-up is the follow-up email as a tab (Option-Command-I opens it from anywhere on the page). A call
with no notes says what it has (transcript, recording) and writes the notes with Make meeting notes. On an upcoming
call, Setup has The call (project, name, when, kind of call, audience, language, the Sales call switch with its method), People (from the
invite), Preparation (what Get ready uses, "Anything special today?", Quick prep and Expert prep) and More settings;
Meeting Sheet without a sheet offers Quick prep and the five steps of Expert prep side by side.
Setup also says where the call opens (the meeting app and the browser profile or app), shows Our side and Their side
with Change the sides (it opens Quick prep), a Recording section (record this call, video or audio, the quality, Upload
to Google Drive, Recording settings) and Runs on: the AI of the preparation, the tips and the summary. On a past call
the due date of a commitment sits at the right of its row, Add appears on the decision or risk you point at, and adding
a risk to the project register asks first.

**A link to a call page (PB-117).** The "..." menu of a past call page has Copy link, next to Open in Notion. It copies
`pacenote://call/<id>`, where the id is the transcript's name (for example `2026-11-25-1455-acme-demo`), and says so in
a short notice. Paste it in Notion, Slack or a task: opening it on a Mac with Pacenote brings Pacenote forward on that
call page (after sign-in, if the app was closed; a link not opened within 3 minutes is dropped). The link survives moving the call to another project. A call this
Mac does not have (removed, or held on another Mac, such as a colleague's call) opens Home with the notice "This call
is not on this Mac"; never a system alert. The call's Notion page gets the same link as the last line of its Pacenote
section, as text to copy. A web link for people without the app comes later.

**A link that starts a call from another app (PB-161).** A planner, a task or a calendar note can open Pacenote on the
right call with one link:

- `pacenote://start?project=<project>` opens the call form for that project, by its name as in Settings >
  Projects or its folder's short name (archived projects are not opened). Example: `pacenote://start?project=acme&title=Demo%20for%20Mike`.
- `pacenote://start?meeting=<event>` opens Get ready for that meeting from your calendars, by its occurrence id or by
  its iCalendar UID (the next occurrence that has not ended). Example:
  `pacenote://start?meeting=040000008200E00074C5B7101A82E008` (for Weekly with Emily).
- `title` is optional and names a project call (a meeting keeps its calendar name). Values are percent-encoded.

The link never records by itself: Pacenote waits for sign-in (as the signed-in person on this Mac), opens the call
form or the Meeting Sheet with the call filled in, and the recording starts only when you press Start there. During a
live call it opens the plan form, which switches calls only after its own confirmation. The link carries no secret and
accepts nothing else: a link with any other part (a token, a key, `record=1`, a path, both project and meeting, a
repeated or empty value) is refused as a whole with a notice on Home, and so is an unknown project or a meeting that is
not in your calendars for the next 36 hours. When the link starts Pacenote, a meeting link waits until the
Google calendars connected in Pacenote finish their first load before it says the meeting is not there. A link not opened within 3 minutes (for example while you sign in) is
dropped.

The Windows client follows the same contract: it registers the `pacenote` scheme for the signed-in user, accepts only
`start` with exactly one of `project` or `meeting` and an optional `title`, refuses anything else with a message, and
asks before recording. Until it ships, a `pacenote://` link does nothing on Windows.

**Tracker, Past calls and Series (0.25).** The Tracker follows its board: Back, the sync line (or "Kept on this Mac"
with Connect Notion; for a project kept on the Pacenote server the register is a file stored there, encrypted, owner
only), the title with New task, the Tasks, Decisions and Risks tabs with counts, the filters (workspace,
project, call, owner, status) and Find, then the groups: Overdue, This week and Later for tasks, open and Closed for
decisions and risks. All past calls groups the calls by week, with the date, the name, the project and series, what
came out of the call and the state of its notes; Summary, Follow-up and Series show on the row you point at. A series
page shows the next call, Since last time, the open commitments of the series (who, what, open for how many calls, the
call where it was promised), Questions that stay open, Decisions call by call and the decision register.

**Statistics (0.25).** Home > This week > Statistics opens a page: the period buttons (Today, This week, Last week,
This month, Last 30 days, Dates…) and the projects or a workspace (the Sales calls switch is in the same menu), four big
numbers against the period before (calls, time on calls, prepared, the busiest day), minutes on calls by day stacked by
project, and the calls of the selection. Click a day's bar to see that day, click it again for the whole period; a call
in the list opens its page. On the right: How the calls went, the period in short and AI this month with a link to
Settings > Usage. Hidden calls never count.

**Who decided, next steps, the follow-up card (0.25).** The call notes name who made each decision ("**Emily Clark**:
the export ships on Tuesday"); the call page, the export, the server and the Notion decision register (Stated by) carry
the name, and older notes without names read as before. On a past call Summary puts Decisions (with who decided), Next
steps (with the owner and the date) and Risks first, with a follow-up card beside them: whether the draft is there,
whom it goes to, and "Review follow-up", which opens the draft. The draft offers "Copy follow-up" and "Open in Mail";
nothing is sent. The Tasks tab is now Next steps.

**Call pages.** An upcoming call opens as a page with Setup, Meeting Sheet, Tasks and Earlier calls; its Setup changes
apply only on Save. A past call has Summary (Meeting notes since 0.9.5.2, 14.1t), What was discussed, Decisions, Tasks, Risks, Transcript (and Sales), plus Ask about this
call, Follow-up and Export (Word, Markdown or a Notion page, editable before it goes out).

**Call pages redesign (0.9.5).** Both pages are built from Home's cards. A header card shows the date and time, the
project, the length (or the state of an upcoming call) and the title, with the actions on the right; the tabs show their
counts. A past call's Summary has two columns: In short and the topics with their times and quotes on the left; For
the next call, the agenda with its progress and the open questions on the right (one column in a narrow window).
Tasks puts On you and On them side by side, with the others grouped by person; Decisions and Risks are full-width cards
with an empty state; the transcript groups lines by speaker, with a search and speaker chips. A call recording (14.1s)
sits right under the header. An upcoming call's Tasks has On you with Add, Waiting on others by person and Decided last
time; Earlier calls lists the dates. Topic titles no longer show stray stars or stop at 10, and Decisions falls back to
the call notes.

**Tracker.** Tasks, decisions and risks of every project on one screen, from the local Notion mirror and the
commitments register of each project (on this Mac, or on the Pacenote server for a project kept there). Settings > Modules turns it off.

**AI.** Settings > AI and the onboarding have a Claude tab and a ChatGPT tab; the OpenAI API can now prepare calls too.

**During the call.** The Meeting Sheet strip under the tips window header: "Prepare now" or "Prepare again" remakes the Meeting Sheet
in the background from the call so far (rules/live_prep.yaml); recording and tips never stop. A preparation for this
call that is still running shows its progress there; one that failed says so and why, with Try again (also on Home's
live card), instead of "No Meeting Sheet".

### 14.1n Google accounts and a resizable tips window (0.9.1, beta)

**Connect.** Settings > Integrations > Google > Connect Google opens the sign-in in your browser; choose the account,
tick the permissions and come back. Add another Google account adds the next one, the same way as several Notion
workspaces. Pacenote is in beta and Google has not verified it yet, so Google may show "Google hasn't verified this app": choose Advanced,
then Go to Pacenote. Each account's row shows what it can do (Calendars, Docs links, Export, Meet), its calendars and
Remove, which also revokes Pacenote's access at Google.

| What | How it works |
|---|---|
| Calendars | The main calendar of each account is on; tick the others. Events from 3 hours ago to 36 hours ahead, refreshed every 5 minutes, or at once with the round arrow on Home. The same event that macOS also shows (Internet Accounts) appears once. Outlook and other calendars still come through macOS |
| Links for the Meeting Sheet | A Google Docs, Sheets or Slides link in What matters or the call context, and a document attached to the invitation, is read through the first account that can open it, also when it is private. A Markdown copy goes to `<project>/live/google/`; the Meeting Sheet reads the copy. Other Drive files (PDF, Word) are not read, except one you confirm with Confirm in Google in the Meeting Sheet's Sources (Google Picker, 0.10.0) |
| Export | Export on a past call has Google Docs: a new doc in the chosen account, opened in the browser |
| Google Meet | On a past call, "..." > Google Meet record saves the participants and, if transcription was on in Meet, the Meet transcript as `<call>.meet.md` next to the call. Your own transcript does not change. When it is not clear which meeting it was, the page shows the meetings with their time and participants and asks; nothing is saved before you choose |

Only reading, except the export you click. Rules: `rules/google.yaml`.

**Tips window sizes.** Drag the border between the tips and the side panel (Transcript, On me, Meeting Sheet) to make the
panel wider or narrower; drag the handle under the open agenda to show more or fewer items. Pacenote keeps both;
double-click a border to go back to the default. With the keyboard: focus the border and use the arrow keys.

### 14.1o Pacenote 0.9.2: lessons of a live call

An audit of one recorded call changed how the local layer and the model decide:

- **Facts follow the topic:** a fact matches the last minute of what the other side said, not one line; it is not
  shown when you just said it, when that minute is about something else, a second time on the same topic, or more
  than once a minute (a question still gets its fact).
- **Cards:** a "your turn" card is never shown by its trigger; a card with only regex triggers does not fire by
  meaning; by meaning a card shows once per call. `lt prep-check` warns about one-word triggers the recorder ignores.
- **A ready answer to a statement:** when someone states something the prepared material answers and nobody said
  yet, a 🟠 tip gives the answer, at most 2 in 10 minutes and once per topic (off in interviews).
- **The primary document:** files you add to a call are the preparation's main source; each section gives a fact or
  card marked primary, "what is missing" and ready answers stay whole sentences. An agenda item to agree or decide
  is done only after a clear yes.
- **OpenAI:** an answer cut by the output limit after a complete JSON is kept, otherwise asked once more; garbled
  tips are dropped; run.json names the route and model each role really used.
- **Developers:** `tools/replay_local.py` replays the local layer of a recorded call (DEVELOPMENT.md).

### 14.1p Gemini API and plan B (0.9.3, beta)

**Gemini as a third provider.** Settings > AI has a Gemini tab next to Claude and ChatGPT. Add a Gemini API key
(aistudio.google.com/apikey) of a project with billing turned on: Google may use free-tier content to improve its
products and does not use paid-tier content, so Pacenote is meant for the paid tier. Then choose Gemini as the way for
the preparation, the tips or the work after the call, and a model for each: Gemini 3.5 Flash-Lite (fast, the
default for tips), Gemini 3.8 Flash (balanced, the default for the preparation and after the call) or Gemini 4
Argon. The classic streaming API is used, so nothing is stored as an interaction on Google's side. Prices
per 1M tokens (input / output, 2026-11-04): $0.30 / $2.50, $0.75 / $3.75 and $2 / $10; Google announced rises
(Argon to $4 / $20 from 1 December 2026, Flash to $1.50 / $7.50 from 1 January 2027), which Pacenote's spending counts
from those days. Since 0.10.0 a chosen Gemini that is out moves down the AI chain like any AI (14.1y).

**Model lists come from the provider (0.26.2).** With a Claude, OpenAI or Gemini API key connected, the model pickers in
Settings > AI list what the provider itself offers (GET /models), so a new model, such as Gemini 4 Hydrogen, shows up
without an app update. Only text models are listed, newest first; embedding, image, audio and live models and dated
snapshots are left out. The list is read when you open a picker (at most every 6 hours), when you test a key and on
Refresh the list; the last answer is kept on this Mac and the built-in list shows until the provider has been reached.
A model you chose stays in the list even when the provider no longer lists it. A model Pacenote has no price for is
marked "price unknown": it works, but Spending counts nothing for it, and Settings > AI > Usage shows "no price" for it
instead of $0. Prices are added to the app's table (cost.py and ModelCatalog) with a release.

**Plan B (replaced in 0.10.0 by one AI chain, 14.1y).** Automatic switching had "Use Gemini when Claude or ChatGPT is out", off by default. With it on, a job whose
chosen way has no credit, has hit its plan limit or has a bad key goes to Gemini and goes back as soon as the chosen
way answers again. The text of the call then reaches Google, which is why you turn it on yourself.

**Usage.** Settings > Usage has "AI through API keys": every provider with a key (Claude, OpenAI, Gemini), spend
by stage (call preparation, live tips, after the call, total) and by model with requests and tokens, for today, the
last 7 days (the default), this month or chosen dates. The accounts paid by a plan are not counted.

**Limits per provider and economy mode (0.9.6).** Settings > AI > Monthly limits per AI provider shows every
provider with a key (Claude, OpenAI, Gemini; one without a key is not shown) with this month's spend from Usage, a
monthly limit and an alert share (80% by default). At the alert share a notification comes once a month and the menu
bar icon turns orange; at the limit Pacenote stops using that key until the next month: tips, the preparation and the
after-the-call jobs on that provider stop or, for Claude with auto-switch on, move to the Claude account. 0 means no
limit. Economy mode is switched by hand (the leaf in the menu bar, or Settings > AI > Economy mode), also during a
call, and it means the least API money: where an account's plan can pay, it pays. At once: the call agent answers on
Haiku with small limits ($0.05 a question, at most $0.25 a call), background searches stop, the deeper folder search
runs on your Claude account instead of the key (signed out: the folders are searched on the Mac and the tips model
answers), typed questions go to the tips model. From the next call: live tips on the cheapest model of their way
(Haiku, gpt-6-luna, Flash-Lite). From the next job: the preparation and the after-the-call jobs move from the Claude or
OpenAI key to the Claude or ChatGPT account when it is set up; without one the after-the-call jobs take the cheaper
model and the preparation stays as it is. Gemini stays on its key. The limits per provider apply on top.

**OpenAI prompt caching.** On the OpenAI API route the blocks Pacenote reuses during a call (the call's rules, the
Meeting Sheet and the facts, while the tips run) carry explicit cache breakpoints with a 30-minute life, renewed by every
read, the way Claude's `cache_control` works. Cache writes are billed apart from ordinary input and are shown in the
cost; a model that rejects the cache settings is asked once more without them. The preparation through the OpenAI or
Gemini API counts its cost in Usage too (it was logged as $0 before), and each preparation line in the spend ledger
names its model.

**Measured prices and quality.** What a call costs and how the default models of each provider did, judged blind by
two AI judges (Claude about $1.33 for a 30-minute call, OpenAI $0.74, Gemini $0.73; prices as of 4 November 2026),
is on the website: [pacenote.bodco.pm/pricing](https://pacenote.bodco.pm/pricing/). Limits as measured: Gemini 4
Argon stops at its output limit before it finishes a Meeting Sheet or notes; Gemini's automatic cache did not hit during
live tips, so Flash-Lite costs more than Luna or Haiku and gave 3 tips in 30 minutes; GPT-6 Luna failed twice on a
larger preparation. It is a small test (one invented call, two judges): read the scores as a direction.

**Provider bench.** `tools/provider_bench.py` replays five invented meetings (Fixtures/bench) through Claude, OpenAI and
Gemini variants and writes one table (cost, latency, tips, errors) and the tips side by side.

### 14.1q Rate tips, one person with many names, Meet names the voices, Help improve Pacenote (0.9.4, beta)

- **Rate a tip.** The card has three marks at the end of its actions: a green check (useful), an amber wave (fine,
  but off the point) and a red cross (not useful). After the wave or the cross, click what was off (Wrong fact, Too late,
  Too long, Not relevant, Not for this client): one click counts, no Save needed. A comment stays optional (Save
  sends it, Skip closes the box); usage analytics gets the reason code only, never the comment. Said it counts as useful. During
  the call the tips engine reads your ratings: fewer tips of a kind you marked not relevant, shorter ones after too
  long, never the same wrong fact again, and your comment wins over the chips. A red tip or a fact is never muted.
- **Learning from ratings.** Every rating joins the corrections log (edits.jsonl). A tip rated down on two or more
  different calls is a standing lesson: every next call's tips and every preparation avoid it; a rating on one call
  stays with that call. Each line of the log now also says where it was made (live, preparation, after the call,
  speakers), the call type, the way to the AI and the versions, so a pattern can be traced to its setup (edits.jsonl
  schema 2: `surface`, `meeting_type`, `route`, `app_version`, `rules_version`).
- **One person, many names.** Settings > Speakers > Voice library > Names: the name kept and the other spellings
  (initials, a nickname, the Meet display name). Merge into asks which name stays, either of the two or a fuller one
  ("M. T." and "Mike T." become "Mike Turner"); from then on every spelling names that person on every call.
  Earlier transcripts are not rewritten.
- **Google Meet names the voices.** For a calendar event with a Meet link and a Google account with Meet access,
  Pacenote reads the Meet record by itself after End call (Meet writes it a few minutes later; tried at 1.5, 4, 10
  and 20 minutes). With Meet's transcript on, each unnamed voice takes the participant who spoke at the same time;
  without it, the participants are offered first as names, and one unnamed voice with one free participant is named.
  Your own names are never given to the other side. The voice library does not learn from these names.
- **Help improve Pacenote (off by default).** Settings > General > Data. Once a week the usage log (event names
  and numbers of whole days since you turned it on, such as how many tips were rated and why) goes to the author,
  with a random id of this Mac that is forgotten when you turn it off. Never the words of a call, comments, names,
  projects or files; the server keeps no IP address and refuses anything else. Show what is sent opens the next batch (`usage/next-batch.json`).

### 14.1r The website: pacenote.bodco.pm (0.9.4)

Pacenote has its own website, [pacenote.bodco.pm](https://pacenote.bodco.pm/), in English and Ukrainian: the overview,
how it works, pricing with the measured costs, the comparison with Fireflies and Fathom, the privacy policy and the
terms of use. It has its own header, footer and 404 page; PM Control Tower, the author's other project, is only
linked there as "Also by bodco". The changelog is `CHANGELOG.md` in this repository. The privacy policy on the site has
a section about the website itself (hosting on GitHub Pages, Google Analytics 4 only with your consent) that
[PRIVACY.md](../../PRIVACY.md) does not repeat. The pages are built from the PM Control Tower site's source and
published from github.com/bodco/pacenote.bodco.pm; how: [DEVELOPMENT.md](../../DEVELOPMENT.md), "The website".

### 14.1s Call recording (0.9.5, beta)

Watching a call again shows what a transcript cannot: how the other side reacted to the price, who hesitated, what
was on the shared screen. Pacenote can save the call's sound, or the sound and the screen, as a file. It is written
on your Mac while the call runs. For a project kept on the Pacenote server it is then uploaded, encrypted, kept with the
call (90 days by default; your organization can set another period) and removed from your Mac when the server has
confirmed it (a project with a read-only copy keeps it in the copy); a project kept on this Mac only keeps the file on the Mac, as before.

- **Per call, or every call.** Start call > Record the call: Off, Sound, or Sound and screen. Settings > Call
  recording > Record every call makes your choice there the default. During the call the top bar of the tips window
  has a record button (Sound and screen, or Sound); once it runs it shows the time with Pause and Stop. Pause leaves
  the paused minutes out of the same file; Stop saves it, and a new start in the same call makes a second part
  (`<stem>.recording-2.mp4`). End call stops and saves it too.
- **What is in the picture.** A whole screen (Settings > Call recording > Screen: the main one or another monitor) or
  one window. For one window, Which window: Ask when the recording starts (the default: the system window picker opens, you point at a
  window and click it, and exactly that window is recorded; Cancel changes nothing. The list of the windows on
  screen, the call's window marked, opens instead with VoiceOver, with Option held on Change, from Choose from a
  list in the recording menu, or when the system picker cannot name the window) or The call's window, found by itself (Zoom, Teams, Webex, FaceTime, a Slack
  huddle or a browser tab with Meet, Zoom or Teams; when none is found, Pacenote asks). The tips window's recording
  menu can switch to another window (Record another window or screen) or, with Choose from a list, to a screen, without stopping. Pacenote's own windows (tips, Meeting Sheet) are never in the
  recording, on a whole screen too, and its own sounds never in the track.
- **Sound.** The call's system audio and your microphone (Settings: Your microphone in the recording) mixed into one
  AAC track, so every player and Google Drive play both. The microphone is the call's: the one chosen in Start call;
  with a Bluetooth headset as the default, the Mac's built-in one, as for the transcript. Turning the microphone off in
  the tips window leaves it out of the recording too.
- **Quality and size.** Meetings are mostly still, so the frame rate is low and the picture is scaled to a width that
  keeps shared slides and text readable. Light (default): up to 1280 px, 10 frames a second. Standard: up to 1920 px,
  12 frames a second. Sharp: up to 2560 px, 15 frames a second; the width is shown next to each in Settings. Format:
  HEVC (default) is smaller at the same picture and plays on a Mac, an iPhone and in Google Drive; H.264 is bigger and
  also plays on older Windows players. Settings show the most an hour can take (Light: about 200 MB with HEVC, about
  300 MB with H.264); a still screen takes much less. Sound only: about 29 MB an hour. For a whole large screen with
  small shared text, choose Standard or record the call's window.
- **Where.** `<project>/video/<stem>.recording.mp4` (`.m4a` for sound only) and `<stem>.recording.json` with the parts
  and their Drive copies, next to the call's `live/` folder; `<stem>` is the transcript's name, so the call page finds
  the recording by itself: Play, Show in Finder, Upload to Google Drive, Open in Drive. The file is written as it goes
  (fragments every 10 seconds): a crash loses at most the last seconds. Quitting Pacenote saves it first. This is the
  layout of a project kept on this Mac only and of the read-only copy; for a project kept on the server alone the file
  is written in the app's temporary workspace, uploaded, and removed from the Mac when the server has confirmed it, and
  the call page plays it from the server. Play always opens Pacenote's own player window (sound and video); the
  recording is never handed to the Mac's default app, because Music or QuickTime could keep a copy of it outside
  Pacenote's folders. For a project on the server, opening the call page brings back only that call's own files
  (not the other calls of the series on the same day) as a temporary copy that is never uploaded again; the copy is
  removed when the page closes, and Show in Finder is hidden while the file is not on this Mac.
- **Google Drive.** Upload by a click on the call page (the default), or Upload every recording after the call. It goes
  to the account in Settings > Call recording (any account added in Integrations > Google that allows the export), into
  My Drive > Pacenote > <project>, with the `drive.file` permission: Pacenote sees only the files and folders it made.
  The upload goes in 8 MB pieces and goes on after a dropped connection or a restart. The recording is on the Mac until
  the Pacenote server confirms it (then only on the server, for a project kept there); the Drive copy is for sharing, so
  share it from Drive. Since 0.11.0 the Pacenote folder can be moved or shared in Drive, and the
  transcript can go next to the recording: 14.1z4.
- **Permission.** macOS Screen & System Audio Recording, in the same set as the microphone during onboarding (or Settings
  > Call recording > Allow). Recording needs it also for sound only, because the call's sound comes through the same
  macOS service. macOS may ask you to quit and reopen Pacenote after allowing it.
- **Consent.** Nothing is shown or played to the other participants. Settings > Call recording > Recording consent can say or
  copy a message when the recording starts; when the call is also recorded, its second message says so ("transcribes
  and records this call"), also when you start recording later in the call. Check the rules of your company and of
  your clients' countries.
- **Never to an AI.** Tips, preparation and notes use the transcript as before; the recording is never sent to an AI.
  It is only for you and the people you share it with, and, with an organization's policy on, its lead (every opening
  is recorded and shown in Who viewed my calls).

### 14.1t Meeting notes on the call page (0.9.5.2, beta)

The full call notes keep every detail for the next preparation, so they read like a retelling of the transcript.
People need something else: short notes they can read in a minute and send on. Since 0.9.5.2 a past call's
**Summary** tab is these **Meeting notes**:

- **Summary** (TL;DR): two or three sentences on what the call was about and what came out of it.
- **What happened** (0.26.1): three to six numbered points that answer "what happened on the call?" for a colleague
  who missed it, told the way you would retell it: what was said or asked, what came of it, the numbers that matter
  and who now waits for what. It can end with one line on where things stand overall. Copy, Export and the Notion
  meeting page have it under the summary. Notes made before 0.26.1 have no such list until you make them again.
- **Decisions**, **Action items** (owner, what, by when as said), **Open questions** and **Risks** (what may go wrong
  and what it depends on; notes made since 0.12.2), each item with its time.
- **Topics**: four to eight, in the call's order, each with its time, a one-line outcome and two to four points (who,
  numbers, dates). Doubtful names or facts go into one quiet **Unclear** line at the end, never "heard ..." in the text.
- **A time is a link**: a click opens the Transcript tab at that line.
- **Copy** copies the notes with their headings and lists (Markdown as text and the same as rich text), so a paste
  into Notion, Google Docs, Word, Mail or Slack keeps them. **Export** opens the export (below).

The notes (and the Summary, Recap and the Notion meeting page) are written in the call's output language: your choice for the call, else the dominant language of the call, never the interface language. A language without app labels (for example Polish) gets text in it with English headings. They use the people and terms of the project config to fix garbled names.
They are one more request after the full notes, on the "After the call" way (about $0.05 to $0.10 a call with
Sonnet; free on this Mac), and are kept as the `## Meeting notes` section at the top of `<call>.notes.md`
(rules/notes.yaml, schema 2). A call held before 0.9.5.2 shows **Make meeting notes** (one request, about $0.05 to $0.10; a call
without notes gets its full notes too). What used to be the Summary (In short, every topic with its quotes, For the next
call, the agenda and the open questions) is the **What was discussed** tab, unchanged.

**Export, as it will look.** Word, Google Docs and Notion now get real headings, lists with their indents, bold and
italic, not `##` or `**`: the .docx has Word's Heading styles (Google Docs keeps them as headings), the Notion page has
Notion headings, bold text and nested bullets. In **Edit before you export**, Preview shows the document as it will
look; Edit Markdown changes the text (for Markdown the text is the file). With Meeting notes, Decisions, Tasks and
Risks start unticked, as the notes already have them; What was discussed can be added.

**The meeting page in Notion** (14.2) carries the Meeting notes too: the summary, decisions, action items as to-dos,
open questions and the topics, then the agenda, Sales and the Pacenote lines.

### 14.1u Research preparation (0.9.6, beta)

Settings > AI > Preparation (beta) has three switches: Pacenote tools first is on by default, the other two are off.
They work only on the Claude ways of the
preparation (the Claude account and the Claude API key; both run Claude Code headless, `claude -p`); the ChatGPT,
OpenAI, Gemini and local ways ignore them. The rules are in `rules/prep.yaml`.

- **Pacenote tools first.** The preparation gets Pacenote's own read-only tools, the same ones the call agent uses:
  the last calls of the project (notes, or the call's last picture, or the start and end of the transcript), the open
  promises, the active decisions (the Notion register snapshot plus decisions from later calls, the newer one wins),
  the project's current state with its date, and the folder index. It takes those first and only then reads files.
- **Check the facts.** After the Meeting Sheet is written, a separate check with a clean context (Haiku) takes every claim
  with a number, a date, an owner or a decision (up to 40) and looks for its source in the same tools and the
  folders. It never writes files; Pacenote applies its answer. A claim with no source gets " (unverified)" at the end
  of its line. A claim a newer source says otherwise is corrected in place: only the wrong part is replaced with the
  value that stands in the source, and a short note goes at the end, for example "The pilot starts November 16 with
  20 users. (corrected per the decision Nov 3)". Nothing is removed, headings and the agenda's order never change,
  and a line is corrected once. Without a clear value from the source the line only gets " (unverified)". The
  original Meeting Sheet stays next to it as `<base>.brief.preverify.md`; the check's verdicts with their sources, the cost
  and the time are in `<base>.verify.json`. The call card shows "Checking the facts" while it runs; a failed check
  leaves the Meeting Sheet as it was and never fails the preparation.
- **Research in parallel.** The preparation is an orchestrator: it splits the research into 3 to 5 topics (agenda
  items, risks and promises, people), gives each to a read-only helper (the tools, Read, Grep, Glob) at the same time,
  merges what they return and writes the files itself. At most five helpers.

**Limit.** On the Claude API key a preparation with the tools or the parallel research on has its own limit
(Preparation limit, $1.50 by default; the check has $0.25). The Claude account's plan is not limited by it. Both
count under Claude in Usage and in Claude's monthly limit; the check has its own line (job `prep_verify`).

**Economy mode** keeps the tools and the check (on Haiku) and turns the parallel research off.

**What a preparation did** is in its run.json (prep-runs): which features ran, the cost and the time, and the check's
summary.

**Measured (2026-11-06, one invented project, one run per variant, two AI judges).** With the tools the preparation
cost 8-30% less (Sonnet on the API key: $0.39 against $0.43-0.45) at the same quality. The check added about $0.02 and
1.5 minutes and found little to fix in a Meeting Sheet that already used the newest sources. Research in parallel cost 50-90%
more and took longer without a better Meeting Sheet on a small project. Read it as a direction. So the tools are on by
default; the check and the parallel research stay off until real preparations show they help.

### 14.1v Start call opens the meeting, one row per meeting, the theme (0.9.6)

**Start call opens the meeting.** When a call from the calendar starts, Pacenote also opens its Meet, Teams or Zoom
link. Where it opens is never set up per project: the link tells the platform, this Mac tells the places it can open
(a Chrome profile by its signed-in email, the Google Meet app of a Chrome profile, the Microsoft Teams and Zoom apps,
the default browser), and your own choices rank them.

- **The first time** a series starts, a small panel at the top right asks where to open it. The click opens the
  meeting there and is remembered.
- **Next time** the series opens there at once; the panel says "Opened in Chrome · mike@orbit.com" and has
  **Wrong place**. Wrong place offers the other places, and the place marked wrong goes to the end for this series. So
  a series that opens in one account one day and in another the next day only costs a click when it is not the usual
  one.
- **A new series** of the same invitation domain opens where that domain's calls opened before. Anything else asks.
  When nothing is known yet, an account invited to the meeting comes first.
- **Chrome profiles are found by email**, not by their folder: the same profile is "Profile 3" on one Mac and "Profile
  1" on another, and Pacenote reads the folder from Chrome on this Mac at every start. A Meet link gets
  `authuser=<email>`, so a profile with several Google accounts joins with the chosen one. Teams in a browser asks to
  stay on the web.
- A call started from the call-start offer (the meeting app is already on) never opens the meeting again.
- Settings > Integrations > Mac Calendar: **Open the meeting when I start a call** (on by default) and Forget all for the
  remembered starts (`meeting-launches.json` in the app folder, on this Mac only).

**One row per meeting.** The same meeting invited to two connected accounts showed twice on Home and in the menu bar.
Now it is one row: the same meeting link and the same start are enough (the attendees are not compared; without a
link, the same calendar UID and start). The row keeps the details of both copies and knows both accounts; a Meeting Sheet or
a hidden state made on either copy before stays.

**Theme.** Settings > General > Theme: Same as the Mac (default), Light or Dark. Every window, the tips window
included, follows it at once.

### 14.1w What the preparation reads, a colleague's slides, slides that hold (0.9.7)

**What is read, in order.** On every way the preparation now takes, first and whole, the call context, the deck
and the files you add; then the project config, the decisions, the Current State page and the 14-day digest; then the
previous calls of the meeting; then the files of a folder you add: those dated in the last 14 days (the date in the
file name counts first) or naming the call (its title, the people, the words of your call context), the best match
first, then the rest by match and date. Archived and hidden folders, prep runs, generated call files (transcripts,
logs) and older versions of a document (`-v2` next to `-v3`) are left out. A source that does not fit is compressed
section by section, every heading kept, with a mark the model sees; nothing is cut silently. ChatGPT, OpenAI and Gemini
get 280,000 characters, the local model 120,000. Claude reads by itself, as before.

**What was read, under the Meeting Sheet's title.** One line on every way: "Preparation context: 18 in full, 3 compressed,
40 skipped (budget), 460 excluded by filters, deck: used". Warnings follow when a file you added was compressed or (on
Claude) not opened, when recent files about the call did not fit, or when a presentation's deck did not reach the
preparation. The whole list is in `<call>.context.json`, the counts in `prep.json` (`context`).

**A colleague's slides are your backup.** With a deck, every way writes the slide talk, and every slide gets its text,
numbers and likely questions, your colleague's too. During the colleague's block the tips window shows "Take this
slide"; a click opens their text. No cards come from it.

**Slides hold.** A slide you set by hand (Previous / Next, the rail, the shortcuts) or Keynote / PowerPoint holds for
90 seconds. The other side's words move only one step forward, into a colleague's section right after the current one;
they never pull you back into a colleague's block.

**On the call.** A card for the other side does not fire when the speaker is marked as your team. An agenda item that
was discussed but not decided shows "raised, not decided" instead of "not raised". Whisper gets the names and product
terms of the Meeting Sheet besides the participants' names.

**Presentation mode, as in 0.7.5 (owner, 11.11).** One window by default: the current slide on top (its number,
title and countdown, the controls, the time bar and what to say), the tips below as on any call. **Expand** makes the
window twice as wide with the slide cards beside the tips (one card per slide, the scroll snaps); **One window** goes
back, and the choice is kept. The controls are the 0.7.5 ones: **Start / Pause**, **◀ ▶**, **Auto** (the slides turn by
the schedule with a beep, 10 s warning), **Trim** (hides "can skip" paragraphs), **Sound**, **Reset**, **My slides /
All slides**, the talk minutes (the slide budgets scale to them), **⇄** to swap the sides when expanded. The time bar
has one segment per slide (a colleague's striped) and a marker where you should be; a click on a segment moves there.
Chips show on schedule, ahead or behind and the words a minute the rest of the slide needs. After the last slide a
table compares plan and actual. The window keeps its own clock; Keynote or PowerPoint still move it, the speech no
longer does and "Move to slide N?" is gone. Every move goes to the recorder, so the handoff card, the facts and the
time advice follow the window.

**The talk is your speech (owner, 11.11).** A new skill module, `references/talk.md`, says how the text of every
slide is written: in the first person, as you say it to this audience, the point first, numbers said in sentences, a
bridge to the next slide, about 2 words per second of the slide's budget, never "this slide shows". Claude's
preparation reads it; ChatGPT, OpenAI and Gemini get it in the talk prompt as it is. A colleague's slides are written
the same way, so you can say them word for word.

**Decks read as the show plays (capacity check, 11.11).** PowerPoint slides follow the order of the presentation, not
the file names (a moved slide used to keep its old number), hidden slides are left out and Keynote / PowerPoint sync
skips them, and the speaker notes of each slide reach the preparation. A text plan is cut on one heading level only:
"Slide N" lines when there are any, else the level used most often (a single "# Talk title" above is the title), so a
"###" inside a slide's text no longer becomes a slide. A folder-only preparation passes up to 8 speech documents to
the talk (was 3). A deck of more than 30 slides is written by Claude in passes of 20. There is no limit on the number of
slides; above 60 it is not tested.

**A speech for a deck, written ahead (0.21.0).** Ask the live-tips skill in Cowork "write my talk" (or "напиши
промову") with the deck (PowerPoint, PDF or a Keynote export), your notes, the talk time, the language and who presents
which slides. It writes `<project>/pacenote/speech/<deck stem>.speech.md`: a section per slide with who presents it,
its time, what you say (by the same talk rules as Prepare: your own speech in the first person, never a retelling of the
slide), the numbers and one short sentence. When a Presentation call has a deck of the same name, Prepare takes this
file first, on every AI, and keeps its wording; Prepare again picks up a newer file.

### 14.1x Meeting Sheet: the preparation (0.10.0, beta)

**What it is.** Preparing a call gives one document, the **Meeting Sheet**, and a **readiness check**. The sheet is
a set of blocks (who they are, the company, signals, fit, the contact, qualification, history, agenda, questions for
the call, best outcome, red lines, structure and roles, and more), and every fact in it says where it comes from. It
replaces the Meeting Sheet: every call type except Transcript is prepared this way, and the tips during the call are built
from the sheet. A Meeting Sheet made before 0.10.0 stays readable on its call's page, marked "Prepared before Meeting Sheet".

**Language.** The sheet and the Meeting Sheet are written in the call language: the first language chosen in Start call, not
the interface language. Step 1 always shows **Meeting Sheet language** (PB-381): a search over every language, the call's
languages on top, then the ones you picked recently, then all. The choice applies to this call only and is kept with
it: when you change the call's languages, open the preparation again or press Prepare again. **Call language** stands next to it and changes the languages of the call itself. The
project wizard offers every language for the project and the client language too; a new project starts with the first
language of Settings > Transcription. Content (the Meeting Sheet, tips, notes,
call analysis) can be in any of these languages; fixed labels that exist only in English and Ukrainian show in English.

The upcoming call's page has the tabs **Setup**, **Meeting Sheet**, **Readiness**, **Sources**, **Versions**,
**Tasks** and **Earlier**. The header shows the readiness pill and the buttons for the state: Get ready and Start
without prep before a sheet exists; Start call, Refresh and Export once it does; Building N% and Stop while it builds.

**Presets.** A preset picks the blocks and what "ready" means: Sales intro, Upsell, Repeat call, Client sync,
Internal or presentation, Stand-up, Interview and Blank. On Expert step 1 they are chips with their mode (expert or
quick), with the suggested one named under them. In Quick, **Setup > Change** has the same list as a **Preset** picker
(0.34.2); Quick stays Quick whichever preset you pick. On the Blocks step the shown blocks are listed under My focus (drag
to reorder, the eye hides a block for this meeting, hidden ones are listed crossed out and come back with their eye),
and the right column shows what **Ready means** for the preset and **Save as my preset** with its name, right on the
page. It keeps your own set (Settings > Meeting Sheet renames, duplicates and deletes them).

**Verbatim block (PB-102).** **+ Add a block** always offers **Verbatim**, also when the call already has one: a call
can have several. A new one opens its **Settings**: the title, the source (a file of this call, any file on this Mac,
or pasted text) and, optionally, **Sections**: a number or a range such as `1-4`, counted by the Markdown headings of
the file (the heading level used more than once, so one `# Title` over several `## ` parts counts the `## ` parts; a
`#` line inside a code block is not a heading; empty takes the whole text). The build copies the text unchanged:
Markdown and plain text byte for byte (line ends included), other formats as the text read from them. The build
never gives the block to the AI, so nothing rewrites or shortens it, and a file that is not a source of the call is
not sent to the AI either. When this sheet is read again later (as the previous sheet of the next call in the series,
as a file you add to another call or a file in a folder source, by the search during that call, or by project
memory), it is read without its Verbatim blocks. After the sheet
is written, each copy is compared with its source once more (the same sections, character for character); if they
differ, the file is gone, it is not UTF-8 text or the sections are not there, the block says "Not copied" with the
reason and shows no text; a block with no source chosen yet says "Not copied: no source chosen", and the rest of
the sheet opens as usual. Drag it like any block (for example first after My focus); the eye hides it for this
meeting, Remove block in its Settings takes it out. Refresh keeps every Verbatim block with its place and settings
and reads the file again, so a changed file gives the new text (its block menu has no Regenerate: Refresh of the
sheet does it). On the sheet page the block shows where it is copied from and the text with its headings, lists and
emphasis; the Markdown and PDF exports hold it as it is. During the
call the **Meeting Sheet** tab of the tips window lists the Verbatim blocks on top, each folded: **Show text** opens it in a
large, scrollable reading box (a teleprompter) that keeps its place while tips arrive, **Hide text** folds it again.
A Verbatim block is never saved into a preset. For a project kept on the Pacenote server it is uploaded with the call's
Meeting Sheet, encrypted, and only you can open it, like the rest of the sheet; the sheet copy your lead sees never
includes it. For a project kept on this Mac only, call sync does not send it at all (not its text, pasted text, file
path or title); the other blocks go as before.

**Custom blocks (PB-101).** **+ Add a block** starts with **New custom block** and then **Your custom blocks**, your
personal library (one file on this Mac, never synced; a library file that cannot be read is kept next to it under a
name with `unreadable`, never overwritten). A custom block has a title, an **Instruction** (what it does on
this call), its own **Sources**, an **Output format** and a **Length**. Sources: **File or folder…** (a folder gives
its recent files, like a folder source), one of the **Sources of this call**, the **Transcript of a past call** (the
latest calls of Home), a **Link** or **Free text**; a file reads as a file (Markdown keeps its headings and lists) and
can take only some **Sections**, counted by its headings like the Verbatim block (`2`, `1-4`). A block with no source
of its own reads the meeting and the call's sources. Formats: Summary, Bullets, Table (one row per point), Q&A,
Checklist and **Verbatim**. Lengths: Short (up to 3 points), Medium (up to 6), Long (up to 12); the sheet keeps no
more than that even when the AI writes more. Every format but Verbatim is written by the AI from the block's own
sources only (shared with the call when it is the same file or link). **Verbatim** is the Verbatim block above, not a
second one: it copies the first file or text of the block word for word, checks the copy against the source and
says "Not copied" with the reason when they differ (a block with only a link or a folder says why). Several custom
blocks fit one call. A library block added to a call is the call's own copy: changes in its **Settings** stay in this
call (a per-call override) until **Update in library** (or **Save to library** for a new one) writes them back. In
the library each block has **Duplicate** and **Delete from library** (it asks first; the calls that use it keep their copy); to
edit a library block, add it, change it and press Update in library. Custom blocks move and hide like any block, are
never saved into a preset, and Refresh keeps them with their place and settings and reads their sources again. During
the call the **Meeting Sheet** tab of the tips window lists every custom block on top with the Verbatim blocks, each folded:
**Show text** opens it in the same scrollable reading box (a checklist as boxes, Q&A as question and answer). Call
sync sends a custom block's points like any block's, never its settings (instruction, file paths, links or pasted
text), and its own sources only without their path, link and title; a Verbatim one not at all. A block's own sources
serve that block only: the other blocks of the sheet never cite them.

**Quick or Expert.** **Get ready** opens one of two ways into the same sheet; the switch is in the header.

| | Quick | Expert |
|---|---|---|
| What | One screen: three lines (People, Sources, Setup), each opens in place with Change; "Anything special today?" ("What changed?" during a call), Prepare | Five clickable steps: Meeting, What to prepare, Sources, Check, Build |
| Default for | A series that already has a sheet, internal calls, stand-ups, client syncs | A new external domain, a sales intro, a presentation |
| When something needs you | The line turns orange, says what is wrong and offers Fix (or Add), which opens that step in Expert | Each step shows it in place |

Settings > Meeting Sheet decides which one opens: by the rules (each rule can be turned off or flipped), always Quick
or always Expert. The first time in a series Quick shows "Suggested" and Pacenote remembers the setup for next time.

**Get ready since 0.25.** The switch at the top ("Quick" / "Expert · all settings") is the one way into Expert; the
link under the form is gone. Quick asks "What matters on this call" (the same field as Start a call; during a live call "What changed?"), and Cancel, Start
without prep and "Prepare Meeting Sheet" sit in a band at the bottom.

**Who is on the call.** Quick (under People > Change) and Expert step 1 show Our side (on the left) and Their side
next to each other. Names stay on one line (a long one ends with "…", the full name is in the tooltip) and the chips wrap as whole
chips. Drag a person to the other side, or click the arrow on the chip; × removes them, the field under each side adds
one ("Name · company"). You are always on Our side. A move applies to this call. On an internal call (audience: team) everyone is on Our side.
A team member from the project config is recognized under a short spelling ("Emily C.", "E. Carter"), one person
written two ways is one chip, and two short names that lost their comma ("Jake T. Mike J.") are two people.

**Sources: what you can add.** Expert step 3 starts with two tiles, Drop files or folders here (with Choose files)
and Paste a link or text ("What can I add?" lists the kinds). In this sheet lists the sources with their count and
size, each with its type and size and an access mark (Access ok, No access) with the fix next to it. The folder's
suggestions come last. What can go in:

- files: drop them or Choose files (PDF, PowerPoint, Keynote, Excel, Word, CSV, Markdown, text);
- a pasted link: Google Docs, Sheets, Slides and Drive files, Notion pages, LinkedIn, any web page;
- pasted text;
- a folder (Choose files, drop it, Add folder in Start call, or remembered by the series): a source of its own,
  Access ok. For the preparation Pacenote reads the files changed in the last 7 days, newest first (the file's time or
  a date in its name, whichever is newer; ties go to the files that match the meeting), until the size budget; if no
  file is that fresh, the newest 5. The row says, for example, "12 recent files for the preparation (last 7 days) ·
  340 searchable during the call". The files read are listed under the folder in the sheet's Sources and report;
  files not taken are not an error. The Size step counts only the files taken. The number of days is in
  Settings > Meeting Sheet (Folders: read files changed in the last N days), and a folder row in Expert Sources can
  have its own (the "Recent files: last N days" menu under the row). During the call the search looks through the whole folder, older files too (the same filters:
  archived, hidden, generated call files, logs, binaries and older -vN versions are never read);
- "From the project folder": files with the reason they fit (same contact, title match, fresh, newer version, used by
  the previous sheet). **Nothing is ticked for you**; press Add N ticked;
- every build (Quick, Expert, Up next, also when the series already remembers its sources) adds, ticked and with the
  reason: the last 1-3 calls of the series (their notes, the transcript when there are no notes), the Tracker (your
  open items and what you wait for from others; for a workspace call, every project of the workspace and every folder
  added), the project state (config, decisions, Current State), the digest of the last 14 days and the recent
  commits of the folders. A stand-up sheet is written as your own short update lines (since last time, today from
  the Tracker items due today or overdue, blockers, whom to ask); a line about the sources instead of the work is
  dropped, and a block with nothing concrete says "not found";
- related evidence from Project memory (GraphRAG G3, PB-53; only with the feature `evidence_store` on, see Project
  memory in section 14.1d; with it off this row, its CLI calls and its request fields do not exist). Expert step 3 shows
  one row **Related evidence (project memory)** with how ready the memory is ("Project memory covers 412 of 678
  parts; older files may be missing.", "Project memory was last updated Nov 20, 14:10. Newer changes are in the
  usual sources only.", "Project memory is not ready yet.", "Project memory has links from the task register
  only.") and how many items the build would add, found locally with no AI and no network. Show items lists each
  item with the line that says why it is there; every item is ticked, untick the ones you do not want, or untick the
  row to leave project memory out of this sheet. Every source you untick in Expert step 3 is also kept out of the
  block, so it never brings back a file you took out; an unticked Tracker keeps Tracker and task register items out
  too. A skipped LinkedIn profile takes nothing out of the block. The series remembers the unticked items, the unticked files and
  the switch for its next sheet (never the items themselves). After the build the sheet's **Sources** tab shows the
  same row with its readiness line, "9 items, about 3,700 tokens", "Project memory left out: no room on this model."
  when the block did not fit the chosen AI, "2 items changed in their files since this preparation." and "1 item was
  removed: its call was hidden." (or its document is no longer shared, its file was deleted, you rejected it) when
  that happened after the build. When a call is hidden, a document loses access, a file is deleted or you reject
  an item after the build, every fact of the sheet that rests only on removed items is taken out of the sheet at
  once, in every saved version and in the files made from it (the sheet's Markdown copy, the live Meeting Sheet, cards,
  facts and agenda), locally with no AI and no network; the removed items keep a blank title and reason, a fact
  that also cites another source stays as it was, and the row says "1 fact was removed with its source." (G3 S5,
  owner's choice of 25.11). A fact that disagreed with a removed fact or was replaced by it is marked "check". The copy a call takes next to its transcript when it starts (also a call in progress) is not changed yet. Show items lists the items with their reason, title and date, and a click on an
  item shows its quote and where it is, read from the copy in Application Support, never from the sheet. An item
  the build found that you did not see before arrives ticked: untick it and refresh. **Privacy:** the block goes only
  to the AI you already chose for preparation and holds only quotes from this project's own files, calls, notes,
  task register, Tracker items and stored pages. What changes is that this AI can now get quotes from older
  files and from calls of other series that the usual 7-day and last-3-calls window would not have sent for this
  call (files and calls preparation sends on other days, which the indexing AI has already read); hidden calls, documents that lost access, other clients' files and
  everything you unticked never go. Turning project memory off in Settings removes these copies of the items
  (`evidence/snapshots/`); the list of which files each sheet row rests on (`evidence/ledger/`, no text) stays.
  An optional rerank (PB-150, off by default) orders the found items by how close they are to the call, on your Mac
  with the bundled embedding model and no AI request, before the block is cut to its size. It is a team setting,
  `prep.rerank` in `rules/evidence.yaml` (a preparation request's `features.evidence_rerank`, true or false, wins;
  the app does not send that key yet). Without the embedding model it does nothing. On the
  benchmark it did not help (docs/en/bench/g0-baseline.md, PB-150), so it stays off;
- one project folder with several clients (PB-70): the call's client is decided first, from the other side's company,
  else the call's title, matched to the client folders of the project (sibling folders such as `docs/acme` and
  `docs/globex` whose names are also a client company or the first word of a meeting series). The call's own folder
  must match a company: one of this call's other side, or one from an earlier preparation of the project; the title
  only picks among those. A project with only topic folders (`docs/design`, `docs/research` and a "Design review"
  series) is never scoped. The other clients are the sibling folders of the call's own folder.
  The preparation and the search during the call then leave out the other clients' files and calls, their Tracker
  items, and their lines and sections in the decisions and the Current State page. A Tracker item belongs to the
  client it was written with (during the call or from the after-call notes, PB-73), else to the client its meeting
  series, call name or text names. Items without a client stay. When both clients have a task with the same text,
  each call's Tracker still shows its own client's one. A
  file or folder you add by hand is always read. When the client is not clear (no client named, two clients named, one
  client folder only, the scope switched off), nothing is hidden, and the search during the call follows the
  preparation's decision. Not yet scoped: the tools of the optional call agent (commitments, decisions, project
  state, past calls, search);
- for a presentation, "This is the deck" on a deck's row, with the slide owners, the minutes and Q&A in the same row.

Every source shows its access before anything runs, with an icon and a word: **Access ok**, **No access**, **Not
supported**, **Checking access**, and the fix next to it: Connect Google, Connect Notion, Confirm in Google, Paste the
text, Retry, Open in the browser. A link you type into the goal or into "Anything special today?" is offered with
**Move to Sources** (or Keep as text); it is never moved silently.

**Research this website.** A pasted link to a company's own site (not Google, Notion or LinkedIn) has a **Research
this website** button on its row, in Expert Sources and in Quick. Without it a pasted page is one source; the button
reads the site. First it opens the home page and shows a plan, before anything else is read: each page with its path,
a tick, and the reason when it is left out (sign-in, cart, policy, feed, contact, a file, robots.txt, over the limit,
same text as another page). Only pages of that site are planned; other sites are shown as suggested sources and are
never read. The pages are put in order by the goal of the call and its type (a page whose link text
or path matches the goal comes first; with no goal, the usual order: about, team, product, pricing, customers, news).
The budget is 15 pages with the home page counted, and the square - and + buttons next to the counter change it (1 to 30); when the budget is reached, a line says to untick a page or raise the number. The plan shows the
estimated size and a **cost line** for the AI route you chose: tokens and money where the route has a price, and for
a subscription or account route tokens and the share of one pass, never an invented dollar figure (a local model says
there is no charge). **Read N pages** reads them one by one with "Reading page 4 of 12: /team"; **Cancel** stops at
once and keeps the pages already read. Contact pages are never read, emails and phone numbers are removed from the
text, robots.txt is respected, and Pacenote waits at least a second between requests. Each page ends as read, empty,
blocked, could not be read, skipped or duplicate; a site that cannot be read leaves the other sources and the build
intact (a site that needs JavaScript gives empty pages and says so). The pages read appear under the site row in In
this sheet, each with its own size and tick, and are counted in Size. Every route reads the same stored copy of a
page, so a page is fetched once, not again at build time. **Where the copies live:** one text file per page in the
hidden `.work/web/<host>` folder inside the call's folder. The pages are public text, but that folder is part of the
call folder, which Google Drive or another sync may copy to colleagues. The page text goes to your AI route with
the other sources. For a project kept on the Pacenote server the stored pages and the full `.sheet.md` go with the
call's files, encrypted, and only you can open them; links are uploaded only inside the encrypted archive, never into
the server's database or logs. For a project kept on this Mac only, nothing goes to Pacenote servers. Either way the
sheet copy that others may see leaves researched pages out: every fact the AI wrote while it had those pages (whatever source it names, also after you edit it or remove the page and refresh), the Gaps notes that repeat such a fact, a question for the call made from such a fact (Add question on its gap, or Keep both, ask on the call on its conflict), the meeting goal when the AI wrote it from those pages, their titles, addresses and quotes stay out of that copy (only the site name goes, so a token in a page link is never sent), and so does the sheet's refresh history. A link to another site found on the pages is suggested under its address; the site's own link text shows only in the suggestion and is never saved as the source's title. Call sync sends every link source without the part after `?` or `#` and without a login in it, where a token may sit.

**A link in Quick.** The Sources line of Quick has a **Link to add** field (a link to Notion, Google Docs, a website or LinkedIn).
It works as in Expert: the same access check and fixes, and **Research this website** with the same plan, budget and
cost line shows in place under the row, so you do not have to open Expert. A link typed into "Anything special
today?" is still only offered with Move to Sources.

Google Docs, Sheets and Slides are read with your Google account as before. Other Drive files (a PDF or a Word file
behind a `/file/d/` link) are not readable with those permissions: such a source says No access with **Confirm in
Google**. The button opens Google Picker on that one file (the file from the link is already selected); confirm it
and Pacenote reads only that file, keeps its text in the project's `live/google` folder and the source turns Access
ok. This uses the same "files you create or pick" Google permission (`drive.file`) as the export to Google Docs;
Pacenote never asks for access to all of your Drive. If Google Picker is not set up in your build, the button opens
the file in the browser and says so in one line; save the file and add it as a file. If your Google account was
connected without that permission, Pacenote asks Google once more, then press Confirm in Google again.

**Which Drive files are read (PB-116).** A Word, Excel or PowerPoint file uploaded to Drive often opens in Google Docs,
Sheets or Slides, so its link looks like a Google Doc, but Google's Docs, Sheets and Slides access refuses it. Such a
source says "Not read yet: an uploaded file ... stored in Drive" with **Confirm in Google**; after you confirm it,
Pacenote downloads the file as it is (nothing is copied or converted in your Drive) and reads it on this Mac. The one
exception is an old Excel .xls, see below the table:

| Type in Drive | What is read |
|---|---|
| Google Doc | every tab: headings, lists, tables |
| Google Sheet | every visible sheet by name (up to 20, 400 rows each); hidden sheets are skipped |
| Google Slides | slide text and speaker notes |
| Word (.docx) | text, headings, lists, tables, content controls, text boxes (not headers and footers) |
| Excel (.xlsx), CSV | every visible sheet by name, hidden sheets skipped; cells as a table, a formula as its value, dates as dates (up to 2,000 rows a sheet) |
| Old Excel (.xls) | through a temporary Google Sheet, deleted at once (below); read like a Google Sheet |
| PowerPoint (.pptx) | slide text and speaker notes (hidden slides are skipped) |
| PDF | the text layer, page by page |
| Not read | images, scans without text, password-protected files, old .ppt (save as .pptx) |

Hidden sheets are never read, in Drive and on this Mac; the source says how many were skipped ("Hidden sheets
skipped: 2"). An old .xls in Drive is converted by Google, not read from its bytes: Pacenote asks Google for a
temporary Google Sheet copy in your My Drive (never next to the original, which is not changed, moved or shared),
reads it and deletes it for good at once (not to the trash), also after an error or a cancel. Each copy is tagged
as Pacenote's, so a copy left by a quit or a crash is deleted when Pacenote starts and before each preparation,
once it is 15 minutes old. This uses the same Google permission as Confirm in Google (only files you pick or
Pacenote makes); nothing more is asked. If Google cannot open the .xls, the source says to save it as .xlsx. An
.xls on this Mac is read here, hidden sheets skipped the same way.

The downloaded file is temporary: it waits in a folder only your Mac user can open (in Pacenote's Application
Support folder, never in the project), is read right away and deleted, also after an error or a cancel; a download
left by a quit or a crash is deleted when Pacenote starts. Only the text stays, as `live/google/google-file-<id>.md`.
A file confirmed with an earlier version, whose original is still in `live/google`, is turned into that text copy
the next time the preparation reads it, and the original is deleted.

Each source on the prep screen says what was read: **Read in full**, **Cut** with how much (for example "2000 of
5310 rows read (size limit)"), or **Not read** with the reason and what to do.

**Size.** Before the run the **Size** step counts the sources in tokens for the chosen route and compares them with
the model's window (from the providers' documentation, `rules/ai.yaml > windows`), keeping room for the answer. It
shows the biggest sources and one of three states: **Fits in one pass**, **Close to the limit**, **Too much for one
pass**, with the count large over a bar that marks where one pass ends. When it is too much, Build waits for your
choice, made right on the page next to the biggest sources: two passes (merged into one sheet), summarize the big
sources first, remove sources, or a bigger route. Nothing is cut silently. The route is the one of Settings > AI >
Preparation; when it cannot run, Pacenote asks before building on another one, in the build view ("Build on" the
other route or Try again) and on the call page (Use / Not now), never in a pop-up; a queued run without you, or a run during a live call, switches, says so in the
report and shows a notice.

**Build.** The **Build** step shows the progress by source and by pass. A source that fails does not stop the rest.
You can close the window and get a notification when it is done. The same contract runs on every route (Claude
account, Claude API, ChatGPT account, OpenAI, Gemini, the local model), so the sheet has the same structure whatever
you use.

**Facts and statuses.** Every fact has the number of its source; a hover shows the quote, the page, slide, line, cell
or the exact web page, and the date it was checked; a click opens the source. Statuses: found, **Not found** (instead
of a guess), **Check**, **Conflict** (two sources disagree: both values with their sources, and Use A, Use B or Keep
both and ask on the call), **Old** (all its sources are older than 6 months, Settings > Meeting Sheet) and **Edited**.
When two dated sources disagree, the newer wins and the older is marked old with "was X".

**Goal and clean-up (0.10.2).** The sheet's goal is yours when you gave one; otherwise the AI writes its best guess,
marked "Likely: ...", and orders the facts of each block from it. After the build Pacenote cleans the sheet: the
header has no meta lines (the meeting type, an empty "Our side"), a fact that repeats one in an earlier block is
dropped (never your own facts, both sides of a conflict or a qualification criterion; two facts with different numbers
are never one), a "Not found" line goes when its block has real facts, and a block with only "Not found" lines is not
shown: Conflicts and gaps lists what is missing, and a line under the blocks names them. Tested on 15 real calls:
fewer repeats and empty blocks, the same share of the call's topics covered.

**Editing and Refresh.** Click a fact to edit it; it becomes Edited. The trash button next to the pencil deletes a
fact, an agenda point or a question; a line with **Undo** stays in its block for 10 seconds instead of a confirm
dialog, and Refresh never brings a deleted fact back (an automatic question you deleted is not asked again either).
Deleting a value that replaced an older one also deletes its "was" value; Undo brings both back. A delete marks its
block as edited, like an edit: Refresh keeps that block as you left it, so no new or reworded item from the sources
is added to it.
The block menu adds a fact, regenerates the
block, hides it, moves it up or down, or removes it. The qualification block has its method in the header (BANT by
default, or any method of Sales, shown by name). **Refresh** rebuilds the sheet from the sources again and **never touches what you
**Editing and Refresh.** Click a fact to edit it; it becomes Edited. The block menu adds a fact, regenerates the
block, hides it, moves it up or down, or removes it. The qualification block has its method in the header (the
call's Sales method, Essentials by default, shown by name; since PB-111 it is changed for the whole call, not on the
sheet alone, before the call starts; read only during the call). **Refresh** rebuilds the sheet from the sources again and **never touches what you
edited**. A banner then says how many facts are new, changed and gone, with Accept all and Compare with version N.
**Versions** keeps every earlier sheet; Open shows one read-only, **Use this version** makes it current again (the
current one is kept as a version, nothing is deleted).

**Readiness.** The **Readiness** tab says Ready, Almost (N gaps) or Not ready, with an icon and a word (Almost and Not
ready are bright orange in both themes). Each gap has its quick action: add a question, find again, mark checked, drop
this check, assign an owner, add a source. A Budget that is unknown or red adds a question for the call by itself. All
checks of the preset are listed below. A notification before the call (30 minutes by default; Off, 15, 30, 60 or 120
in Settings > Meeting Sheet) says "Meeting Sheet ready" or "Almost: N gaps" with **Open the gaps**.
A key document of the call (a SOW, an annex, a contract, a change log) that the preparation did not open is a gap
("Key source not opened"), so such a sheet is at best Almost; drop the check when that file does not matter for this
meeting. A sheet never says files could not be read when every source was readable.

**Same-day update (PB-249).** A sheet built the evening before misses what happened earlier on the day of the call.
In the hour before a prepared call, when a call of the same project took place after the sheet was built and its notes
are written (an internal sync), Pacenote lays it into the sheet: changed facts are marked as changed (with the old
value), the team's decisions go in (for example "raise the incident only if asked"), and a decided length or time
budget replaces the calendar slot for the timer. A rehearsal is a role play: its notes are never read, only its
coach's lessons, and they change only the speech (My focus, Best outcome, Red lines), never the facts or the
planned length; a phrase the coach asked to drop leaves the speech. The header says "Updated at hh:mm from
<call>", and Versions keeps the sheet as it was. The update reuses the sheet (the sources are not read again), runs on
Sonnet for Claude and costs under 0.10 USD; the cost is written in the sheet's sources report and the spend log. It
runs by itself, once per new call, and your own edits stay. If the AI's answer comes back cut off or unreadable, the
sheet is left as it was, without the "Updated at" line, and the update is tried again (the same when the AI fails or
times out, its cost logged); after two such answers for the
same calls it stops until you press Refresh. Only the lessons of a rehearsal of this call count, not of a rehearsal of
another meeting of the project.

**Stand-up.** My update starts from yesterday's calls (the last day with calls, any meeting of the project) and the
previous stand-up; overdue Tracker items appear as one line ("3 overdue in the Tracker: ..."), not one line each.

**Export.** Export the sheet to **PDF** (new), Google Doc, Notion, Word, Markdown or Copy. The sources go with it, as
footnotes or as links next to each fact. Choose all blocks, some blocks, or **For a colleague** (without My focus and
Red lines). Nothing is sent to anyone.

**LinkedIn.** A LinkedIn link in Sources gets its own card (without one, Sources shows a one-line hint):

| Option | What happens |
|---|---|
| Save to PDF | Save the profile as PDF in your browser and add the file |
| Open in Pacenote browser | The page opens in the Pacenote browser (below) and you add it yourself |
| Paste the text | Copy the profile's text and paste it |
| Fill in by hand | Role and company, location, experience, other; all optional. Saved as a source of its own |
| Skip | The sheet is built without it |

The card also says what happened: blocked by robots.txt, a sign-in wall without a session, hidden by the owner, read,
or an empty page.

**The Pacenote browser.** A separate window for pages you want to add yourself.

- It has its own session that lives only in that window and ends when you close it. Pacenote never signs in for you
  and keeps no passwords; if you sign in there, that is your own session, in that window only.
- You choose the page and press **Add this page to sources**. One page at a time. For a LinkedIn profile you first see
  the plan (the profile and the detail pages you tick: Experience, Education, Skills, Certifications, Languages) and
  it goes page by page with a pause of a few seconds between pages; Cancel stops it.
- Only the profile's own sections are kept. Ads, "People you may know", "Who viewed", the owner's analytics and
  activity (likes, reposts) are dropped. Emails and phone numbers are removed before anything is saved; no contacts
  are collected. Different numbers for the same thing are shown side by side with a question. Links from Featured are
  offered as new sources.
- What it does not do: no crawling of LinkedIn, no lists of people, no background visits. A website (not LinkedIn) gets
  a crawl plan you can see before it starts: the same site, depth 2, up to 15 pages, sign-in, cart and policy pages and
  duplicates skipped, robots.txt respected, a polite pause between pages. Each page read becomes its own source, so a
  fact points to the exact page.

**Prepare twice, built once.** A second Prepare for the same call on the same day, with nothing changed (the same
sources and their text, context, preset, blocks, method, AI and model), uses the sheet already built instead of asking
the AI again: no wait for the AI and no cost. Any change builds a new sheet as before. Refresh on the sheet always
asks the AI again, and so do Prepare again during the call and a Prepare after a build that had a failed pass or
switched AI.

**During the call.** The tips window takes the sheet directly: Questions become a checklist and an **Ask now** card
when their topic comes up (never one you already asked; a preset without an Agenda block shows them as the agenda strip
too, once); Red lines warn only when you sound like promising something
on the list, once per point: a red line about prices, hours or dates warns when you name an amount, hours or a date as
a promise (never when you refuse one, ask about it or put the answer off, such as "I will come back with a date"; a plain number such as "24/7", "version 2.5" or "by 1.5 seconds" is no date, "by 11.12" is; a date counts for any work you promise, such as "we'll ship it next week" or "we'll add SSO by Friday", also a short "Yes, by Friday.", never for a reply, a review, a quote or a plan to think it over, such as "we'll come back to you next week", "we'll confirm by Monday" or "I'll ask the team tomorrow"), in whatever language the call is, and on a client call (sales intro, upsell, repeat call, client sync) your
own words are also checked against four general limits (new scope without "we will estimate it" or "separately", more
than about 2 hours of work with no price, CR or estimate, changing or running something on the client's production
outside the agreed plan, taking the blame before an RCA; "no charge" or "without a CR" does not count as a price or a CR), and a date you promise warns once when the sheet has no date
red line; My focus points show when the other side names them, as before the sheet; every Agenda point that has options, what exists or what to decide gets its own fact card with those lines
(shown once when the point comes up; the checklist strip stays as it was); an Agenda item that is a list ("3 to confirm") keeps its points in the sheet (the Meeting Sheet and the strip show the item as one line for now); facts answer with their source number "[2]"; Best outcome is checked before you close (never in the first 10 minutes); 5 minutes before the planned end, or once both sides say goodbye after 10 minutes (when the planned end is not known, at the first goodbye), one card lists our promises with their dates, theirs, and the agenda items and best outcome points not covered yet; Structure and
roles gives the slides with a colleague's backup text. A stand-up sheet gives one "My update" card in the normal window,
without Sales or slides. The card lists only real lines of your update (never "not found" and never a sentence about
the sources); when the sheet has none, it lists your open Tracker items On me. **Prepare again** during the call refreshes the sheet with the transcript so far as a source;
if the refresh fails, the previous sheet stays and the window says so. A question the sheet does not answer searches
the sheet's facts, its files and the project folders on the Mac, and the model of any route answers. The folders are
read once in the background when the call starts, so the search itself takes under a second and HELP NOW is not slower
than before; the call's own transcript and the files Pacenote generates (Meeting Sheets as `.brief.md` and `.sheet.json`, cards) are left out. After the call the notes get a **Meeting Sheet check**: each question answered, partly or not, the best
outcome reached or not, and what to ask in the follow-up.

**Prepare without Claude Code.** Prepare works when any AI route is ready, not only Claude Code. When the route of
Settings > AI > Preparation cannot run, the hint names another one that is ready.

**Settings > Meeting Sheet.** Which way Get ready opens and its rules, My focus (up to 7 fields at the top of every
sheet, for example Budget or Decision maker), when a fact is old (6 months), the reminder (30 minutes) and your
presets. A My focus field that another block of the same sheet answers (for example Budget from the qualification)
shows that answer with its source; the fields nobody answered are one line, "Not found: Red flags".

**Files.** In the call's folder, `<project>/live/<date>-<title>/` (`<base>.sheet.md` on top, the rest in `.work/`): `<base>.sheet.json` (the sheet), `<base>.sheet.md` (a readable
copy), `<base>.sheet.v<N>.json` (versions), `<base>.sheet.sources.json` (the report by source). For the live layer the
app also writes the Meeting Sheet, cards and facts files from the sheet; they are generated copies, not a second Meeting Sheet.
Details: [DEVELOPMENT.md](../../DEVELOPMENT.md#meeting-sheet-0100).

### 14.1y One AI chain and the limit status icon (0.10.0, beta)

**One chain for every job (Settings > AI > If an AI is out).** The AI you chose for a job goes first. When it is
out, the job goes to the next connected AI in one list you order yourself: arrows to move an AI up or down, a
checkbox to leave it out. The default order: Claude account, ChatGPT account, Claude API, OpenAI API, Gemini API,
model on this Mac. Every connected AI is in the list by default, so the text of a call may go to
another provider when the chosen one is out. **Switch to the next AI automatically** turns the chain off: then a job
on an AI that is out stops with the reason, as before.

**The AI of each job follows what is connected (0.24.1).** A job never sits on an AI you have not connected: with
only a Claude API key, the preparation, the tips and the work after the call all run on it. When you connect an
account later (Claude or ChatGPT), it becomes the AI for the preparation and the work after the call; the tips stay on
an API key while you have one. A choice you make in Settings > AI stays as long as its AI is connected. An account
counts once Pacenote has checked that you are signed in. Until that check answers (at launch), the jobs on an account
stay where they are, so a launch never moves them away and back.

- Tips during a call never go to the model on this Mac (19-59 seconds an answer). When every cloud AI is out, the instant cards and facts keep working.
- For the preparation (the Meeting Sheet build), the work after the call and typed questions, the model on this Mac
  is always the last step, wherever it is in the list.

**What switches.** A real outage while the job runs, not only a check before it: "usage limit reached" (ChatGPT
account), a plan limit, out of credits, a quota error, a key that is not valid, signed out, not installed. A plain short
rate limit or a timeout does not switch. When the message names when the limit resets ("try again at 12:48 PM",
"resets 9am"), that AI is left alone until then; otherwise it is tried again every 15 minutes. Get ready and the Start
call hint show "is out right now" only until that time; the line goes away on its own when the time passes. Signing in
to the Claude account again (in the app or in Terminal) ends a signed-out mark at the next sign-in check: when Get
ready or Start call opens, at the Check step, after Connect in the app, or when you come back to Pacenote while Get
ready is open.
A limit or credit mark stays until its time. The job goes back to the AI you chose as soon as it answers. A Meeting Sheet build moves a failed pass to the next AI and goes on; when
the Claude account is out before the first pass, the build goes on with the next AI reading the sources itself (a web
page only Claude would have opened is named as skipped).

**Never silent.** Every switch is written down: the tips window and Home list the switches of the last hour, a switch
outside a call is a notification, the Meeting Sheet build shows it in its line and in the sheet's report.

**A rejected API key (PB-97).** When the provider rejects a Claude API, OpenAI API or Gemini API key (HTTP 401 or 403),
in the key's check in Settings or in a real run, Pacenote stops offering that AI until the key passes a check. Every AI
picker shows it disabled with the reason ("OpenAI API · key rejected (401)"), and the jobs on it move to the next
connected AI, the same way as when a key is removed. You see it without opening the key: a red banner on Home and on
top of Settings > AI, a red line in the menu bar panel and a red dot on the menu bar icon, each with **Fix**, which
opens the key in Settings > AI. A timeout or a lost connection does not clear the mark and does not set it. Paste the
key again (or a new one): once it passes its check, or a job on it answers again, the mark and the alerts go. The jobs
stay on the AI they moved to; choose the key's AI again in Settings > AI if you want it back.

**No credit or quota (PB-132).** A key can be valid while its account has no money left (a negative balance in Google
AI Studio, an empty Claude or OpenAI balance), a Gemini quota can be used up, and an account can reach its plan's
usage limit. Pacenote shows these as their own states, "no credit or quota" and, for a used-up Gemini quota, "quota
reached", apart from "key rejected" and "not answering":

- **The check.** 60 s after launch, when Get ready opens, when a preparation starts or joins the line and when a call
  starts, Pacenote sends the smallest possible request (a one-word answer, the job's own model on an OpenAI or Gemini
  key) to each AI the preparation, the tips and the notes use, at most once per 30 minutes per AI. It costs a fraction
  of a cent. A real request is needed: the providers' free model lists still answer with no credit, so the key check
  in Settings cannot see it. A lost connection, a timeout or a short rate limit changes nothing. A check that got no
  answer, or that found the AI out (also a backup AI that no job uses now), runs again at the next of these moments,
  so a top-up is seen there without **Check now**.
- **Before the call.** When the AI of the notes or the tips has no credit or quota, Get ready and the menu bar panel
  say so and name the AI that takes over (never one past its monthly spending limit in Settings > AI, which Pacenote
  skips), preferring one that answers now ("Notes: Gemini API has no credit or quota. Claude account will make the
  notes."), or say "Notes will not be made" when no other AI can. The menu bar icon gets a dot (red when nothing can
  take over).
- **During and after the call.** An AI that runs out moves the job to the next AI of the chain, the same way as a
  rejected key, and the switch is listed like any other. The call page says which AI made the notes ("Notes made by
  Claude account"). A 429 on an OpenAI or Gemini key that is neither a known no-credit or quota error nor a short rate
  limit is an unknown error: that one request still goes to the next AI when one is on, so the notes are made, and
  the key is not marked out, so no warning shows.
- **Where to fix it.** Settings > AI (on top) and the AI status icon show the state with **Open billing page**: Claude
  API console.anthropic.com/settings/billing, OpenAI platform.openai.com/settings/organization/billing/overview,
  Gemini ai.studio/projects, Claude account claude.ai/settings/usage, ChatGPT account chatgpt.com/settings/usage. Once
  you top up, the next check or request that passes clears the state.
- **What counts** (checked against the providers' own sources on 26.11, except the Gemini billing-off and "limit: 0"
  rules, kept from 0.9.3 and from Google's own Gemini CLI):
  - Claude API: HTTP 400 "Your credit balance is too low to access the Anthropic API." or HTTP 402 billing_error
    (platform.claude.com/docs/en/api/errors, code.claude.com/docs/en/errors). A 400 without that phrase is a request
    error.
  - OpenAI API: HTTP 429 of type insufficient_quota, whatever its code (insufficient_quota, credit_balance_exhausted,
    organization_usage_limit_exceeded; developers.openai.com/api/docs/guides/error-codes). A plain 429
    rate_limit_exceeded is not.
  - Gemini API: no credit is "Your prepayment credits are depleted" (HTTP 429 RESOURCE_EXHAUSTED, on some accounts
    HTTP 402), or billing off (FAILED_PRECONDITION). Quota reached is a 429 RESOURCE_EXHAUSTED that names a daily
    quota or says "limit: 0" (even next to a per-minute limit), or says "exceeded your current quota" without a
    per-minute limit. A per-minute limit alone is a short rate limit.
  - Claude account: the plan's usage limit in its own words (usage limit, 5-hour, session or weekly limit, out of
    usage), and "Credit balance is too low"; any other limit (a rate, context, output or file size limit) is not.
    ChatGPT account: its own words (usage limit, hit your limit, purchase more credits).
  - Logs and analytics name only the AI and the state, never a key, a balance or the text of a request.

**The status icon.** On Home (top bar, next to the setup pill) and in the tips window header:

| Icon | When |
|---|---|
| Red octagon | An AI the current jobs chose or use has reached its limit, its monthly spending limit, or is out |
| Orange triangle | One of them is close: 95% or more of an account's limit used, or $1 or less left of an API's monthly spending limit |
| Chip (neutral) | Otherwise |

Hover or click shows every connected AI: which jobs it is used for (tips, preparation, after the call), its status,
and its usage. A healthy AI says "OK" (the icon's title "AI: OK"). An account shows the percent used and when it
resets: "{pct}% used, resets at HH:MM" for the 5-hour window and "{pct}% of the week" for the weekly one. The Claude
account reports on each Claude Code run Pacenote makes (preparation, its checker, Meeting Sheet, the call's lookup,
after the call); until the first one it says "usage appears after the next Claude run". The ChatGPT account: the jobs
run `--ephemeral` and leave no session log, so the numbers come from the usage probe below, whose one run keeps its
session log (`~/.codex/sessions/.../rollout-...-<id>.jsonl`) just long enough for Pacenote to read the limit numbers
in it, then Pacenote removes that one file, by its id, and nothing else; at launch the newest of your own Codex
session logs of the last 6 hours gives a first reading (only its limit numbers). A reached limit, and the reset time of the last limit error ("try again at 12:48 PM"), are kept in
`state/ai-accounts.json`, so the icon is red from launch and clears itself at the reset time; the status is recomputed
every 3 minutes. An API shows "$X left of your $Y monthly limit" from Settings > AI > Spending limits and the spend
Pacenote counted: a provider does not show your balance through a key, so this is your own limit, not the provider's
balance. The model on this Mac has no limit. An AI that is out says "limit reached, resets at HH:MM" or "out (reason),
next check at HH:MM".

**Usage probe (2026-11-12).** So the numbers are there before the next real job, Pacenote asks each account for its
usage with one tiny run: the Claude account through Claude Code on the smallest model ("Reply with OK", one turn, no
tools, no files, no saved session), the ChatGPT account through `codex exec` with the same tiny prompt, whose own
session log is read for the limit numbers and then removed by its id (only this probe keeps that log; real jobs stay
`--ephemeral`). No call text is ever in a probe. It runs 60 seconds after launch, then every 30 minutes while no call
is recording and no preparation runs, and when you open the popover with numbers older than 10 minutes; at most once
per account in 10 minutes, never for an account that is signed out or at its limit (until its reset time). Each
account's line ends with "updated HH:MM", the time of its last report. The probe's tokens go to the usage ledger
(`state/spend-ledger.jsonl`, job `usage_probe`) as account usage, without a price.

### 14.1z Your own words in the transcript, a folding Speakers block (0.10.0, beta)

**Settings > Transcription > Dictionary.** Add the words the transcript gets wrong: company, product and people
names. Each row has the **Correct word** and, optionally, what the transcript hears instead (**Heard as**, several
variants separated by commas), for example "Lumenfield" heard as "Lumen field". Add a word, edit it in place or
remove it with the minus button; the list is saved in the app's settings and copied to the recorder's `config.json`.

- The correct words go to the transcription model (Whisper's prompt) first, before the terms of the Meeting Sheet, within the
  prompt's length limit.
- Each "heard as" variant is replaced by the correct word as a whole word, in any case and with any spacing between
  its words, before the line is shown in the tips window, saved in the transcript or sent to the AI for tips. The
  longer variant wins ("Lumen field" before "Lumen"); a variant inside another word is left alone.
- Recordings transcribed after the call (Transcribe a recording) use the same dictionary.
- The call's own terms go to the transcription model too, after your dictionary: the product, client, vendor and
  tool names of the Meeting Sheet (its glossary), also when the Meeting Sheet has no "Names and aliases" section, then the
  terms of the Meeting Sheet (PB-255).
- **Suggested from past calls.** After each call Pacenote compares the call's terms with the past transcripts of the
  project and lists spellings that sound like a term and came up at least twice, for example "Moov" heard as "Move".
  Until you click **Add**, only the correct word goes to the transcription model (at most 5 such words, after the
  dictionary and the Meeting Sheet, so they never push those names out) and the transcript text stays as
  heard; **Add** puts the variant into the dictionary, **Dismiss** hides it for good. Only the terms, the variants and
  a count are kept (`heard-suggestions.json` in the app folder), never a transcript line (PB-255).

**Speakers block: one chevron.** The Speakers block above the tabs of the tips window has a large chevron on the
right of its header and is collapsed by default: it shows only "Speakers · 12, 9 to name" (how many voices, and how
many are still to name). Click the header or the chevron to open the chips and the card of a voice to name; your
choice is remembered for the next calls.

### 14.1z1 Co-driver: a prompter and answers to anyone's questions (0.10.0, beta)

Live tips exist for two jobs: to be a prompter when you remember nothing about the call, and to answer the questions
asked on it. On 12 November, after the Meeting Sheet, the tips AI answered only questions put to you by name and
skipped the rest as "not asking the PM", even when the answer was in the project state. Co-driver mode, on by default,
changes what the window shows:

- **Any question on the call.** A question to you, to someone else or to the room gets an orange card with the answer
  from the Meeting Sheet, the sheet, the project state or a quick search of the project folders (about a second, on this Mac).
  When none of them holds it, a card appears at once: "Mike asks: ...", heard the question, searching the project.
  A few seconds later the answer takes its place. When the project has no direct answer, the card says so, gives the
  nearest known fact and a sentence to bridge. The same question is searched once, and one search starts at most
  every 20 seconds.
- **A point to react to.** When someone makes a proposal, raises a doubt or a problem, a card gives a short paraphrase
  to check you understood ("So if I got it right, ... Is that correct?"), a counter-question that moves the goal, or the
  fact that confirms or contradicts it. At most one every 90 seconds, never twice on one topic in 10 minutes.
- **Prompter on every new topic.** When the talk moves to a new topic and stays there, a card says where the topic
  stands by your sources (status, numbers, owners, what was agreed before, what is open) and one thing you can say or
  ask. It is not shown when the sources hold nothing on the topic, when another card covered it in the last minute,
  or more often than once a minute.

The diet still applies: no tip about whose turn it is, no commitments for you, no invented numbers. To get the
behaviour before co-driver, set `codriver: false` in the sidecar config.

**One answer per topic (PB-105).** When the other side keeps coming back to one subject, the tips window no longer
shows the same answer again every 10 to 30 seconds:

- A topic that got a card in the last 3 minutes gets another one only when the other side asks again with new wording
  (a question with words the topic has not had) or new facts (a number or a name not said on it yet: "And does it
  support Azure?" after a card on Okta, shown orange; the name the question opens with, "So Mike, ...", is not one,
  while a name that opens the line, "Azure for...?", or one at its end, "..., Mike?", is read like any first word or
  name). A plain remark on the
  topic is talk, not a new question. A question counts as one even when the transcript drops its "?" and it opens
  with your name or a filler ("Mike, what...", "So how...", "А що..."), and so does a request worded as a command
  ("Please walk us through...", "Explain...", "Поясніть..."); the request words themselves are no new wording. In a
  short question (one or two content words: "How much does it cost?", "When can we start?", "А терміни?"), asked with
  a "?" or a question word such as how or when, one new word is enough ("Should work." stays talk); question words ("скільки") and a check ("Are you sure?", "Точно?") are no new wording, and "So SSO
  works with Okta, right?" after a card on SSO with Okta stays a repeat. Known limit: a short question with one new
  word of two ("Does SSO work?") passes, within the topic's 3 cards. Two subjects of one product ("Ledgerly pricing" and "Ledgerly roadmap")
  are two topics: one shared word is not enough, also when one topic has an English name in Ukrainian ("Календар
  дзвінків і Notion" and "Тестові дзвінки"); only an English topic and its Ukrainian translation share one word and
  stay one ("QUOKKA risk" and "Ризики Quokka"). Two shared words are one topic, so two subjects of a two-word
  product ("Google Drive integration" and "Google Drive permissions") still count as one. A search's question or a
  first line (not a short topic) is on a topic only when it has most of the topic's words, so a long question that
  shares a couple of common words ("payment", "status") with a topic of 4 or more words is another subject (a topic of
  3 words or fewer still matches a question with 2 of its words). Each card is judged on the
  one topic it matches best. A topic gets at most 3 cards while it stays alive (the answer of a
  search Pacenote started by itself is one of them; that answer is shown only when it brings a number or a name the
  topic has not had, or when the topic's cards only put the answer off, "let me confirm and get back to you"), and
  while it is still being asked about, the 3 minutes count from the last time it was asked. After its 3 cards only a
  direct question to you with a number or a name not said on the topic yet comes through (orange); the name the
  question is addressed to ("So Mike, ...") is not a new name. A topic the other side keeps asking about
  without a break is not held for good: it gets one card 3 minutes after its last shown one, orange (not once you or a
  teammate answered it aloud).
- Once you (or a teammate: a voice on Our side, by its own mark or by its name in the call's people) answered the
  topic aloud (in words of the topic itself, not only a shared date or name), follow-up cards on it are not shown,
  unless a new number or name comes up or the other side asks you directly a new question in new words (that one
  comes orange and counts toward the 3, its "heard, searching" card too). A line that only puts the answer off ("let
  me check and get back to you", "I'm not sure") and a question of yours are not an answer.
- A card on a topic already answered is never red: red stays for a new direct question.
- A warning (a new requirement, a promise of yours, a wrong number) and a tip on your own line are never held, and
  they do not use up their topic: a direct question on it right after is judged as a new question (the usual limits
  on tips still apply).
- A card that says the opposite of a card shown in the last minute on the same fact ("X was in Phase 2" and "X was
  not in Phase 2", or a "yes" and a "no" to one question) is not shown; the first one stays. A "yes" and a "no" are
  opposite only when both cards answer one question: the questions share most of their words and neither names a
  thing or a number the other does not ("Can the prices sync?" and "Is there an annual discount?" on one subject are
  two questions, so are "SSO with Okta?" and "SSO with Azure?"). The same holds for a fact
  stated with and without "not": "Ledgerly sync was in Stage 4" and "Export to Bluebird is not in Stage 4" answer two
  questions and both show. A question said in two sentences ("Was the Ledgerly sync in Stage 4? Thank you.") stays
  one question. Only a "yes" or a "no"
  on its own counts ("No, ...", "Так, ..."): "No information on...", "No problem", "Так само" are not one, and an
  answer that found nothing ("No direct answer in the project") contradicts no card. The answer to your own
  question (typed, HELP NOW, or the folder search for your typed question, also the one started next to a quick
  answer) is always shown: when it says the opposite of an automatic tip, a "heard, searching" card or the quick
  answer to your question from the last minute, that earlier card is taken away, so the two are never on screen together. So is the answer that replaced a
  "heard, searching" card. An earlier HELP NOW card or the answer of a search Pacenote started by itself is not taken
  away yet.
- This covers the automatic tips (their short first line too: a red one waits the moment it takes for its topic, so
  a repeat is not shown red first), the "heard, searching" card and the answers of the
  searches Pacenote starts by itself (also the search a question to you starts at once). HELP NOW, your typed questions, anything on an interview call with your role set (any role:
  observer, coach, interviewer; there the other side mostly answers, so a held card would not come back) and the
  presentation Q&A tips are never held; your typed answers count as shown, so an automatic card repeating one is held.

It uses words and numbers of the cards and the transcript only: no extra AI call and no network, so tips come as
fast as before. The limits are in `rules/diet.yaml > topic_gate`. To see the effect on a saved call (before and after,
with the quality numbers of PB-91 for both):

```bash
python -m livetips_m0.topic_gate --md <project folder>/live/<date>-<title>/<call>.app.md
```

It runs the cards the call showed, in their order, through the same check; a card held back live could have let
another card through, so the numbers are an estimate.

**Tips keep the Meeting Sheet's rules (PB-107).** The ready phrase of a tip or an answer (the sentence you say to the other
side) is checked against the Meeting Sheet before it is shown:

- **"Do not say" and "do not promise" items.** Lines of the Meeting Sheet such as "Do not mention the internal audit", "Про Фазу 4
  не називаємо цін, годин і дат" or "Do not promise anything for free beyond the first update" become rules. A sentence that names
  what the Meeting Sheet forbids (a banned name, hours or a price or a date for the topic, free work beyond the exception)
  is cut. The exception of a free item counts only in the promise's own sentence, outside a comparison: "We will fix
  the images at no cost, like we did with the first update" and "The first update was at our cost. We will fix the
  images at no cost too" are cut, "We will cover the first update at no cost" and "it" right after it pass. A
  sentence that only repeats the rule ("we do not mention it"), a question about a date ("Can we set a date for
  Phase 4?") and a negated promise ("I will not promise a date") pass; a question that says the forbidden hours or
  price aloud ("Is the 30 hour estimate for Phase 4 okay?") is still cut. "Up to date", "to date", "out of date",
  "at a later date", "the date filter", "терміново" and "термінал" name no date ("We will keep the Phase 4 plan up
  to date" stays). Who must not be told is no topic: "Do not tell the client", "Клієнту не казати" or
  "Do not tell Mike about it" bans nothing by itself, while "Do not tell the client about the internal audit" bans
  the audit. A line with no topic of its own ("Do not name dates", "Do not promise dates") makes no rule, so it never
  cuts every date. A "do not promise" item acts only on what it names: a date, "free", hours, a price, a budget or an
  estimate. With "Do not promise a price for Phase 4", "We can do Phase 4 for $5,000" and "I will send you the Phase 4
  price" are cut, while "We can discuss Phase 4 on a separate call", "We can discuss the Phase 4 estimate on a
  separate call" and "I will send you the Phase 4 plan" pass, and so do a refusal ("We will not give a price for
  Phase 4 yet"), hours with no figure ("in a few hours") and a figure said of another topic ("..., and Phase 3 took
  120 hours"). An item that names only a topic ("Do not promise
  anything on Phase 4") makes no rule, and words such as "anything", "depends" or "немає" are never a topic. An item
  of two parts joined by "and", "or", "і", "або" or a comma is two rules: with "Do not promise a date for Boxwell or a
  price for Phase 4" a Boxwell date and a Phase 4 price are cut, a Phase 4 date is not; "Не обіцяти безкоштовне
  оновлення і оновлення у фазі 3" cuts "We will do the upgrade for free"; in "Не обіцяємо безкоштовно нічого понад
  Gatewall і дат по Bluebird" only Gatewall is the exception. A bare topic after a comma ("Не обіцяти інструмент,
  дату демо, ...") is an item of its own and makes no rule. "Free" said in a refusal ("We will not do it for free, but we can
  discuss it") is no promise. A value the Meeting Sheet itself gives on another topic (the plan price) is no slip, in the same unit
  only: "29 USD" allows "$29" and never "29 hours", and the numbers of a date or a time ("19:30 - 20:00") allow
  nothing. A date is found in any form: "Friday", "December 15", "15.12", "15.12.2026" or "2026-12-15"; a date
  without a year is the one nearest the call ("15.01" on a November call is next January), and a past date
  ("discussed on 18.11") is no date for the topic. The topic
  is taken from the part of the sentence that names the hours, the price or the date: a date for other work next to
  the topic is no slip ("On Phase 4 let's talk separately, I will send the recap by Friday"). A sentence after the
  topic takes it only when it names no subject of its own: "The estimate is about 30 hours" after a Phase 4 line is
  cut, "Phase 3 took 120 hours" or "The Gatewall upgrade took 6 hours" is not. A date for a talk about the topic
  ("let's meet / talk / sync on Phase 4 next week", "let's discuss Phase 4 next week", "Про Фазу 4 поговоримо
  наступного тижня") is no date of the topic. The number of a topic counts only next to its word ("Phase 4",
  "Phases 3 and 4", "4 фаза"): "We spent 4 hours on Phase 2" says nothing about Phase 4. A "do not mention" item
  keeps its short words: in "Не згадуємо демо-бот, UX-збої і ключі на ML" the group is "демо" with "бот", "UX"
  with "збої", "ключі" with "ML" (a function word such as "на" is dropped), and a sentence must name the whole
  group, so "Ми покажемо демо на сервері" or "Ці збої ми виправили" stay. A one-word item of 4 or 5 letters
  ("Не згадуємо ключі") matches its own forms ("ключів"), not a longer word ("ключовою").
- **Dates.** "Today" and "yesterday" in a sentence about a fact the Meeting Sheet dates (a fix done on March 12) stay only when
  they match the call date; otherwise the explicit date replaces them ("updated yesterday" on a call of March 12 about
  that fix becomes "updated on March 12"). Only a sentence about the dated fact itself is re-dated: "Stripe closed
  the dispute yesterday" keeps its "yesterday" when the Meeting Sheet dates the Stripe webhook. A person the Meeting Sheet names in
  Cyrillic ("(відповідальний: Девід)") is the same person in Latin letters, never a dated subject. A version number
  in the Meeting Sheet ("updated to version 8.3", "Node 20.11") is never read as a date. "Do not raise" items are no ban: the
  answer the Meeting Sheet allows passes, and so does setting a separate call about the topic ("a separate call about Phase 4
  next week").
- **Done is done.** A fact the Meeting Sheet gives as done (a server updated, a webhook removed) is never said as in progress
  ("we are patching it now"). An open side of the same service the Meeting Sheet names (the price sync of a billing service
  next to its fixed webhook) is not touched, and neither is a follow-up on other work for that service ("I will
  update you on it on Monday", "we are working on its documentation", "I will send the report once it is done"). A
  question in the Meeting Sheet ("Is the webhook fixed?", "Чи виправлено ...?") or a need ("must be fixed", "має бути
  оновлено", "will be updated") is not a done fact: "The webhook is not fixed yet" stays. "If anything else comes
  up, we will fix it" after a done fact is about a new issue and stays. Only a name the Meeting Sheet shows as a name is a
  done, dated or waiting subject: one it writes capitalized inside a sentence ("we moved to Paystream"), in capitals
  or mixed case (NGINX, PayPal), in a Ukrainian sentence ("Gatewall оновлено"), right before the done verb
  ("Gatewall updated"), as the one word of a label its line repeats or leaves alone ("**Stripe:** Stripe webhook
  fixed", "**Gatewall:** Updated to the latest version"), or right before "has not replied". A month or a weekday,
  a word the Meeting Sheet also writes in lowercase ("the client"), and a capital that only opens an English sentence or a
  longer label ("Client portal login fixed", "**Current state:**", "(Stand Up)") are none, so "We are working on it"
  is not cut and "yesterday" is not re-dated for them. A sentence that confirms the done fact by a negation stays
  ("Gatewall is not in progress", "Nothing on Gatewall is in progress anymore", "Ми більше не оновлюємо Gatewall"),
  while "Gatewall is in progress" and "Gatewall is not in progress yet" (not started, so not done) are cut. An
  adverb or another subject changes nothing: "We are currently patching the Gatewall servers", "Our team is still
  fixing Gatewall", "We are in the middle of patching it" and "Gatewall is still being updated" are cut, while "We
  are not currently patching Gatewall" and "We are done patching Gatewall" stay.
- **No date for what waits on others.** For what the Meeting Sheet says is waiting on someone else (a vendor that does not
  answer, "waiting for their approval", "outside our control") no phrase promises a date ("I will get you a date for
  it today"); your own follow-up ("I will come back to you by Friday") stays. Asking them for a date ("I'll ask
  Bluebird for a date tomorrow", "I will chase Bluebird today and share their date once they reply", "I'll follow up
  with Bluebird on the date", "We will push Bluebird for a date", "I'll get a date from Bluebird") and the day of
  your own update about the topic ("I will update you on Phase 4 on Monday", "I will come back to you on the Boxwell
  export by Friday") are no promised date, for this line and for "do not promise a date" and "do not name dates"
  items alike, and so is the day of your own note about it ("I will send you a recap on the Boxwell export by
  Friday", "I'll share the Phase 4 agenda by Friday", "Я надішлю підсумок по Фазі 4 до п'ятниці"); "We will send you
  Phase 4 by Friday" (the topic itself by a date), "the Phase 4 plan by Friday" and a note that carries the value
  ("a recap with the release date by Friday", "a note that Phase 4 starts on Monday") are cut. The vendor as the subject of
  a future date is cut too ("Boxwell will approve it by Friday", "The Boxwell export release date is March 20"), and so
  is your own delivery of them by a date ("We will ship Bluebird by Friday", "We will finish the Boxwell integration
  by Friday"), while a contact or your own message stays ("I will remind Bluebird tomorrow", "I will send Boxwell the
  recap on Friday", "We will ship the report to Bluebird by Friday"). Any
  one name of that line is enough: a
  line that names the vendor and its contact ("No answer from David (Brightpay) yet") covers "Brightpay will be live
  by Friday" too. A line that names what you wait for ("No answer from David (Brightpay) on the fee plan yet", or the
  label "**Export:**") bans a date for that item only: "We will set up the Brightpay vendor with you on Thursday"
  stays, "You will have the Brightpay fee plan by Friday" is cut. An item that is only the label counts next to the
  vendor ("I will get you the Boxwell export by Friday" is cut, "I will send you the CSV export by Friday" stays).
  Your commitment to a date for the item or for the
  vendor's answer is cut however it is worded: "I will get you the Brightpay answer by Friday", "We will have an
  answer from Bluebird by Friday", "I expect the fee plan by Friday", "David will get back to us with the fee plan
  by Friday", "Ви матимете fee plan до п'ятниці". Your own step toward them keeps its date ("I will get in touch with
  Brightpay by Friday", "I will reply to Bluebird by Friday", "I will send you an update on the fee plan by
  Friday", "We will not have the Brightpay answer by Friday"). One waiting line written twice in the Meeting Sheet is one
  rule. "Ready", "done" or "live" counts only when it is said of them or of "it", of the future and with
  a date that is not your own follow-up ("Brightpay will be live by Friday", "we will have Brightpay live by
  Friday", "Brightpay is ready by Friday"); a true state next to your own dated follow-up stays ("Brightpay is live,
  and I will send the recap tomorrow"), and so does your own message ("I can prepare a ready text for
  Brightpay by Friday", "I will have the Brightpay reminder ready by Friday"). The words for your own message are in
  `rules/diet.yaml > brief_guard > own_work`.
- **Your goal.** When the other side opens the topic of the Meeting Sheet's goal (the "Goal" line, or the line that says
  "main goal"), a card "🎯 Your ask: ..." reminds you of it, at most once in 5 minutes. Not on your own line or a
  teammate's, and not on an interview call. A hedge that opens the goal ("Likely:") is left out of the card, and the
  people of the Meeting Sheet (in Latin or Cyrillic letters) are no words of its topic.

When the whole phrase breaks a rule and the card has nothing else, the card is not shown; otherwise it comes without
the cut sentence. The headline of an answer, and of a tip whose phrase is gone, is checked the same way (the window
shows it as the line to say); a headline left with nothing reads "Check the Meeting Sheet before you answer". A tip's
headline next to its phrase only says what the other side said and is not touched. HELP NOW, a typed question and the wrap check
only lose the sentence, never the card. Every cut and re-date is logged in the call's timing file (`brief_guard`,
outcome `brief_rule` for a card not shown; a Meeting Sheet the guard cannot read, or a check that fails on a phrase, is
logged once as `brief_guard_error` and the card goes out as it is). Text matching
only: no extra AI call, the Meeting Sheet is read once when it loads. Without a Meeting Sheet nothing changes. The words of one
meaning in both languages (the Meeting Sheet is often Ukrainian, the phrase English) and the switch are in
`rules/diet.yaml > brief_guard`; without these words the guard does nothing. To check a saved call:

```bash
python -m livetips_m0.brief_guard --md <project folder>/live/<date>-<title>/<call>.app.md --list
```

It runs every phrase the call showed (and the headlines checked as above) through the guard and prints how many
broke a rule before and after; `--list` prints the sentences (call text: keep it out of the repo). On a client call
of 24.11 it changed 9 of 66 phrases: 8 sentences cut (hours and dates named for the next phase, promises to come back
with a date or an estimate for it, a date promised for a vendor that does not answer, "we are patching it now" for a
fix done that day) and 1 "yesterday" re-dated, plus 3 of 10 checked headlines (answers that named the hours of the
next phase: two lose the hours, one is cut whole and shows "Check the Meeting Sheet before you answer"). No card was dropped. Only the rows the engine checks live are counted (tips and answers, not other
cards; a tip's headline only when its phrase was cut whole, as live). A second pass over the guarded phrases finds no break; that pass uses the same
rules, so it shows the guard is consistent, not that it finds every break.

### 14.1z2 Change a call's project, Prepare again, a fuller Quick, Help improve Pacenote (0.10.1, beta)

- **Every way into a preparation opens the Meeting Sheet.** "Start a call now" on Home (⌘N), "Start a call" in the
  menu bar menu and "Try it" for calls in Features open the Meeting Sheet in Quick, with a Project row on top and
  "Start without prep" for a call that starts right away. "Plan a call" and Get ready for a call without a project
  open Expert at the Meeting step. During a live call the old form stays: it is the one that can switch to another call.
- **A call belongs to another project.** On the call page, the project next to the date is a picker (the same list
  as in Quick and Expert); the page's "…" menu, Home > Recent calls (right click) and the menu bar during a call
  (click the project name) have "Change project…". A call started without a project shows "Project: My calls ·
  Change" under the tips window's header. Everything of the call moves: the transcript and the skill's twin, the Meeting Sheet,
  tips, notes, Notion links, the judge, the recording parts, its tasks in the register, Home's history, the series (the
  next call of the series starts in the new project) and the search index. Nothing is copied or deleted; when a file
  with the same name is already there, nothing moves. During a call the project changes at once (notes and the Notion
  page go to the new one) and the files follow when the call is over. The original preparation file (`prep-*.brief.md`)
  stays in the old project; the call keeps its own copy.
- **Notion follows the call.** The meeting page, and the decisions and risks the call made, get the new Project and
  Workspace on the same pages; nothing is duplicated. When the new project keeps its meetings in another Notion
  database, Pacenote asks first; only then it writes a new page there (from the call's notes, no AI cost)
  and leaves a "Moved to" link on the old page.
- **Prepare again = Get ready.** "Prepare again" and "Prepare now" in the tips window, on Home's live card and in the
  menu bar during a call open the Meeting Sheet in Quick, in its own window next to the tips. Change the goal, the
  sources or the preset, then Prepare: what was said so far joins the sources and the tips switch to the new sheet
  when it is ready. "Prepare again with the same setup" runs the last setup at once.
- **Quick asks for the basics.** The meeting's name, date and time, both sides' people (the same fields as Expert's
  Meeting step) and Add for sources. With no sources Quick no longer says "Ok": it says the sheet will rest only on
  the meeting details, the project and your note, and marks the row "Thin".
- **Names as spoken.** Co-driver cards keep every name exactly as the transcript spells it; topic cards (📌) are written
  in the tips window's language; "heard, searching" appears only for questions.
- **Help improve Pacenote is on by default.** New installs start with it on; the last onboarding step says what goes
  and has the switch. An update switches it on once and says so at the next launch; if the usage log itself is off,
  sharing stays off. What goes and what never goes: section 11 and [PRIVACY.md](../../PRIVACY.md).

### 14.1z3 Pacenote account (0.11.0, beta; required since 0.22.0)

Since 0.22.0 Pacenote needs an account. The sign-in screen comes first, before onboarding and Home, and comes back
when the session ends (you signed out, another device signed you out, the password was changed on another Mac, the
account was deleted); without a session the app offers only Quit. A live call is never cut: the sign-in screen waits
until the call ends. Signed out, every way into a window with calls, tasks, search, projects, people, preparations or
settings (a menu, a button, a link, a shortcut, a notification, Try it, a file dropped on the Dock) opens the sign-in
screen instead, and signing out closes all such windows. What's New, How Pacenote works, What Pacenote can do and the
components setup can stay open; About Pacenote shows the standard About panel with the version. A file dropped on the
Dock and a pacenote:// link wait for the sign-in and then open once (PB-443). For a project you keep on this Mac only, a saved session lets Pacenote work offline as before; a
first launch without a network says so and offers Retry. For a project kept on the Pacenote server there is no offline
mode: a preparation needs the server, while a call still records and its files wait on the Mac until the server has
them. Signing in alone sends nothing from your calls: what goes to the server depends on the project's mode (below).
Audio is never sent to an AI; voice prints never leave your Mac.

**Status: available, on by default (PB-285).** Storage modes are on for everyone who is signed in, unless `features.sx3` is set
to `false` in config.json. Your existing projects stay on this Mac only: nothing moves to the Pacenote server and no
data of a project is sent for its mode until you choose a mode for that project (the first-start screen or the project's
storage page; the account default applies only to new projects, or to all of them when you tick "same mode for all my
projects"). The account default is This computer only until you choose one in Settings > Storage or on the first-start
screen; Pacenote never sets it for you (PB-311). One case follows the server without asking: if you already moved a project to the Pacenote server on
another Mac and its folder on this Mac is empty, this Mac takes the server mode too. Nothing is uploaded at that moment (the folder is empty), and from then on
the project is kept on the server on this Mac as well. An app older than the server's minimum version never writes to a project kept on
the server; it shows "Update Pacenote".

**Moving all your projects at once (PB-372).** When you choose "same mode for all my projects" (first-start screen or Settings > Storage), Pacenote asks once, in one window, "Move your projects to ...". It lists every project that would change mode, all ticked. Each project is checked first without changing anything (the same dry run as the project's own move): the window shows the total number of projects, files and size, what your rules leave out, and a note under a project where it matters, for example a folder synced by Google Drive (Pacenote never deletes there) or what a move back to this Mac removes from the server. A project that cannot move now is shown with the reason and is not ticked. Untick any project you want to leave as it is. **Move N projects** moves all ticked projects one after another in the background, with no question per project; Settings > Storage shows the progress ("Moving your projects: 3 of 17 done"), waits while a call runs, and lists the projects that did not move with the reason (a stopped move also gets Try again there). If Pacenote quits in the middle, Settings > Storage offers Continue; it never resumes by itself. After the last project, if files can be removed from this Mac because the Pacenote server now keeps them, Pacenote asks once for all moved projects; Keep or closing that window removes nothing. **Not now** or closing the window ends the asking for good: nothing opens again at a start, and "Use this for all my projects" in Settings > Storage opens the window again. A list saved by an older version is asked about once the same way. Changing the account default stops the projects that have not started yet.

**Where a project is kept (storage modes).** You choose for each project (with an account default and a one-click
"same mode for all my projects"; an organization can forbid the first mode for its projects): **on this Mac only** (as
before, nothing new goes to the server and your team does not see it), **on the Pacenote server**, or **on the server
with a read-only copy in the project folder** for other apps. On the server, calls and every file of the project go
there, encrypted on your Mac before they leave it, except the files you exclude (they never leave your Mac); Pacenote
never deletes or moves your own files in a project folder. A project kept on the server holds Pacenote's only copy of
its data: the Mac keeps a temporary workspace (wiped after a call or a preparation), or, with the read-only copy, a copy
that is overwritten from the server. A file stays in the workspace until the server confirms it, and Home says how many
wait. A file that never goes to the server (a voice print, a lock, a file that is gone) is not counted; a file that keeps
failing is tried again after 5 minutes, then less often, at least once an hour, and Home shows it as not synced with the
reason. A call leaves the workspace only once every file of it is confirmed, its quality file included (Pacenote writes
it in the background after the call), so the call's files always have a confirmed copy before they go. The quality file
must be final: while the AI judge has not scored the call yet, the call stays, and a quality file the judge wrote again
after its confirm goes to the server again first. If the judge never finishes, or the quality file never appears, the
call leaves the workspace after 4 days. A waiting call
you delete, or move to another project, leaves nothing behind in the workspace, and nothing of it is uploaded later. An
edit to an old call opened from the server goes up as a new version of that file; when the server cannot take it, Home
shows it as not synced and the file stays on this Mac. The server also builds a search index of your transcripts, notes
and files: it reads the words, not the sentences. [PRIVACY.md](../../PRIVACY.md) has the full wording.

**The server keeps the mode.** The mode of each project and your account default are saved on the Pacenote server; this Mac only caches them. A second Mac signed in to the same account sees the same mode: a project kept on this Mac only with an empty folder follows a server that says the Pacenote server mode at once; in every other case (files in the folder, the read-only copy, a move back to this Mac) the project's storage page shows the other mode as waiting and nothing moves until you confirm the switch. The mode this Mac and the server agreed on, and the switches waiting for you, are kept per account: after a change of accounts Pacenote never asks about a switch that belongs to the other account. An organization can set a project's mode for all its members: the person the server allows to do so picks it with the same control on the project's storage page (a line under it says the choice applies to everyone), and members see the mode the organization keeps the project in. That mode holds for every member and after every change of accounts: a project kept on this Mac only with an empty folder follows it at once, and a project with files on this Mac (or one that would move back to this Mac) moves only after your choice. When a switch really waits for you or a move stopped, Settings > Storage lists the project under Waiting for you with one button: Review the move, or Try again (with the step where the move stopped and its code; it is never retried by itself). When your organization forbids the first mode, it stays in the new project window and on the project's storage page as a greyed-out row with the reason and the number of days a project already kept on this Mac only has left to move (a banner on that page shows the days); the first-start screen says that such projects stay as they are if you choose the first mode. For a project kept on the server with a copy on this Mac, the storage page shows how many of your own files you removed from the folder are still on the server; Review files opens the list, where you choose Delete from server or Keep for each file (nothing is deleted on the server until you do).

**Exclusions, existing projects and the read-only copy.** Exclusions cover your own files in a project folder (files
Pacenote did not create): an excluded file is never uploaded, never searched on the server and never seen by the team.
Defaults, editable per project: log folders and `*.log`, developer folders (`.git/`, `node_modules/`), large archives
and files above a size limit. Pacenote's own data (calls, recordings, the call's working files) cannot be excluded: for
one call the means is marking it private, for a whole project keeping it on this Mac only. Existing projects stay on
this Mac until you choose; the first-start screen preselects the read-only-copy mode for existing users and the server
mode for new accounts, and nothing moves until you confirm. The read-only copy holds the Pacenote-created data of your
own calls and project in today's folder layout (recordings included, so there a recording also stays in the project
folder after the server confirms it); a copy file changed outside Pacenote is restored from the server, and the changed
version is kept aside for 30 days. A file another app creates in the folder counts as your own file. Where this
document says that a file is "in the project folder" or "on your Mac", it describes a project kept on this Mac only or
the read-only copy; for a project kept on the server alone the Mac holds a temporary workspace.

- **Continue with Google** opens the browser. Pacenote asks Google only for your email, name and picture. This is not
  one of the Google accounts in Integrations (calendars, Docs, Drive): you can sign in with a work account and keep
  calendars on another, or the other way round.
- **Continue with email** (0.22.0, server 0.13.0). One form signs in or, with **Create account**, makes a new account;
  the address stays when you switch. A new account is made only after you enter the 8-digit code from the email (it
  works for 15 minutes; Send the code again waits a minute). The password: 10 to 128 characters, no rules about
  symbols, but not a common password and not your email. **Forgot password?** sends a code and sets a new password;
  this Mac stays signed in, every other one is signed out. After too many failed attempts the button waits with a countdown. The password is
  never stored on the Mac; the server keeps only its Argon2id hash. Emails come from no-reply@bodco.pm; when an address
  cannot receive mail (it bounced or marked an email as spam), Pacenote says so and suggests desk@bodco.pm. Continue
  with email shows only when the server can send mail. What the emails are and who delivers them:
  [PRIVACY](../../PRIVACY.md).
- **One account for Google and the password.** One email address is one account. Continue with Google on an address
  that already signs in with a password asks for that password once and joins the two; nothing is merged silently.
- **Sign-in methods** in Settings > Account: Google (connect or disconnect) and the password (**Set a password**,
  **Change password**, **Remove password**). The last way to sign in cannot be removed. Changing the password signs
  out your other devices; an email tells you about a changed password or a new way to sign in.
- **Two-factor sign-in** (PB-12) in Settings > Account. **Turn on two-factor sign-in** shows a QR code and the same key
  as text; scan it (or type the key) in any authenticator app: Google Authenticator, Microsoft Authenticator, Authy,
  Apple Passwords, 1Password and others (time-based, 6 digits, every 30 seconds). It is on only after you enter the
  first code from the app. Then you get 10 recovery codes, shown once: **Download** or **Copy** them and keep them safe;
  each one signs you in once. **New recovery codes** makes a new set and the old one stops working. **Replace phone or
  app** (with a current code or a recovery code) shows a new QR; your old phone keeps working until you confirm the new
  one. **Turn off** asks for a current code or a recovery code. With it on, signing in with your email and password asks
  for the code after the password (or **Use a recovery code**); wrong codes count like wrong passwords and lock the
  same way. Continue with Google never asks for the code. **Lost your phone?** Sign in with a recovery code, or write
  to desk@bodco.pm: support can reset two-factor sign-in, you get an email about it, and you sign in with your password
  only and are asked to turn it on again. An organization can require two-factor sign-in: Pacenote then shows the
  setup on the sign-in screen and opens nothing else until it is on (never during a call: it waits for the call to
  end; **Sign out** is there too), and it cannot be turned off. The secret and the recovery codes are kept on the
  server (the codes only as hashes); this Mac keeps neither. The two-factor rows appear once your Pacenote server
  supports two-factor sign-in; the code checks, the lockout, the support reset and its email are done by the server.
- **Touch ID or your Mac password** (optional, PB-12): with **Ask for Touch ID or your Mac password when Pacenote opens
  your account** on, Pacenote asks for it when it starts with your saved sign-in, before anything reaches the server;
  **Unlock** on the sign-in screen, or sign in again. Only at that moment, never during work. The switch is kept in
  this Mac's Keychain and is never sent. It guards the Pacenote screen; the saved sign-in itself stays in the
  Keychain as before.
- **The four password flows, step by step.** The console in the browser
  (https://pacenote-admin.bodco.pm/login) uses the same account, the same codes and the same emails as the app.
  1. **Forgot password.** In the app: Continue with email > **Forgot password?**, enter the address, **Send the code**.
     In the console: /login > **Forgot password?** (/login/forgot). The email has an 8-digit code (15 minutes); enter it
     with a new password. Asking again cancels the earlier code. After the reset every Mac and every console session of
     the account is signed out; the Mac or browser where you reset it is signed in with the new password, and a
     "password changed" email follows. A Google-only address gets a hint to use Google instead of a code, an unknown
     address gets nothing; the screen looks the same either way.
  2. **Change password.** Settings > Account > Sign-in methods > **Change password**: the current password and a new
     one. This Mac stays signed in, your other Macs and console sessions are signed out, and a "password changed"
     email tells you when and on which device.
  3. **A Google account adds a password.** Settings > Account > Sign-in methods > **Set a password**: no current
     password, only the new one; after Save the browser asks you to confirm Google instead. From then on the Google address
     and this password sign in to the same account, in the app (Continue with email) and in the console (/login), and
     Continue with Google still works. An email tells you a new way to sign in was added.
  4. **A password account adds Google.** Settings > Account > Sign-in methods > **Connect Google**: the current
     password, then the Google account with the same email in the browser (another email or a Google account of
     someone else is refused). Continue with Google on the sign-in screen does the same: it asks for the password once.
     From then on both ways open the same account.
  Settings > Account lists the ways this account signs in (Google, Password with the date it last changed). In the
  console, Organization > Members of a team organization shows how each member signs in (Google, Password, or both).
  The console's own account page (/me) does not list your sign-in methods yet; until it does, check them in Settings >
  Account.
- After signing in the page shows your workspace (the first sign-in makes a personal one, you are its owner) and the
  Macs signed in to your account. **Sign out** next to another Mac ends its session; **Sign out everywhere** ends all
  of them, this one too. Nothing on any Mac is deleted; a signed-out Mac shows the sign-in screen.
- **Delete server data** asks twice, then deletes your account on the server: your content key is destroyed at once,
  the rest is purged within 30 days, also from backups. The files of your calls are removed from the storage and its
  backups within 30 days, and cannot be read by anyone once the last backup expires; the search index and graph rows are
  removed at once. For a project kept on this Mac only, calls on your Mac and files in your Google Drive stay. For a
  project kept on the server the server holds Pacenote's only copy of its data (a read-only copy in the project folder
  is removed with it), so Pacenote shows what exists and offers Export first; your own files in your project folders
  are not touched.
- **What goes there.** Your account and your devices, and calls by the project's mode (see Where a project is kept
  above). **For a project kept on the Pacenote server:** every call's transcript, notes, Meeting Sheet (`.brief.md` and `.sheet.json`, with its
  Verbatim block), the call's working files (including the text of the live tips, seen only by you, and the web pages
  researched for the call), the recording if you record, and every file of the project folders except the ones you
  exclude. Files go as they are, including participants' names and email addresses that they contain, encrypted on your
  Mac before they leave it; the server holds only encrypted files, plus the evidence graph the app extracted with your
  own AI account and a search index (the server operator can read its words). Sync is always on there: there is no Sync
  setting and no Don't sync this call; a private call is stored too and only you can open it. Voice prints never go.
  Participants' names, whether they are from your company and how long each one spoke are sent inside the call's files,
  visible only to the people who may open those files. **For a project kept on this Mac only** the rest of this item is
  as before (the summary sync): leads still see summaries of such a project, but not transcripts or
  recordings. With Sync to Pacenote server on (Settings > Projects, the project's menu; off by default, available while
  signed in) the calls go like this: the
  call's title, start, length, type and audience, the call notes as the summary, decisions, tasks, risks (0.12.2, server 0.4.0), the
  Meeting Sheet and links to the recording and transcript in your Drive; since 0.13.0 also the consent record (said,
  copied or off, and when) and the call's numbers: tips shown, tips rated useful and not useful (the last rating per
  tip; "partly" counts as neither), HELP NOW presses, your share of the words, Meeting Sheet questions answered or
  partly out of all. In this mode participants' names are not sent, their emails never. **Don't sync this call** in a call page's menu keeps one call off
  the server (this item exists only for a project kept on this Mac only). A call goes after it ends and again when its notes or Sheet change (only the changed parts); without a
  network it waits for the next time. The call page shows a line under the header: synced (when), syncing, not synced yet
  or the error (with **Sync now**), not synced for this call, or deleted on another device. **Delete from server…** in a
  call page's menu removes that call's copy from the server for good (for a project kept on this Mac only, the files on your Mac and in
  Drive stay; for a project kept on the server the call disappears from your account at once and its files are removed
  from the storage and its backups within 30 days, and the dialog offers Export first). For a
  call of an organization you are not signed in to, it says "Signed in to a different account" and sends nothing; while
  the call is syncing it says "A sync of this call is running" and deletes nothing, so try again in a moment;
  **Export server data…** in Settings > Account saves everything of yours on the server as a zip (JSON and one Markdown
  file per call). When your plan's server storage is full, the sync line says so. Export also saves the call's files in the folder layout.
  Never, in any mode: voice prints (also inside the speaker list), settings, keys and the local usage log. For a project
  kept on this Mac only also never audio, video, transcripts or live tips.
  The server is in the EU; see [PRIVACY](../../PRIVACY.md).

- **Keys belong to the account.** The Notion, HubSpot and AI keys you add are kept in this Mac's Keychain for the
  Pacenote account that was signed in. Signing out keeps them for that account only. If a different account signs in
  on a Mac that holds another account's keys, Pacenote asks "Keys from another Pacenote account were found on this
  Mac": **Start clean** (the default) leaves the new account without keys, **Use them** copies the service keys over.
  The other account's keys stay where they are. A person with one account sees no question and no new Keychain
  prompt. **Remove all Pacenote keys** in Settings > Account signs you out and removes the keys of every
  account from the Keychain, and says which ones were removed.

### 14.1z4 Google Drive: the folder and the transcript (0.11.0, beta)

Settings > Call recording > Google Drive.

- **Folder.** The first upload makes My Drive > Pacenote, with a folder per project in it. **Open folder in Drive**
  opens it as the account the recordings go to (in the Chrome profile with that account; 0.12.0), and so do Open in
  Drive and Open transcript on the call page. To keep recordings on a shared drive (the files then belong to the organization) or to show them to your
  team lead, move or share this folder in Google Drive: Pacenote remembers the folder's id per Google account and keeps
  writing into it wherever it is; "Shared drive" next to Folder says it is on one. Moving the folder does not need
  any new permission: `drive.file` covers the folders Pacenote made. **Use default** forgets the folder: new uploads
  go to My Drive > Pacenote again, files already uploaded stay where they are.
- **When the folder is gone.** Deleted, in the trash or the access removed: the upload stops, the call page and
  Settings say **Folder not available** and offer **Create a new folder**. No network or a Google error only delays
  the upload; the queue is kept.
- **Transcript in Drive.** Off (the default), **With the recording** (when the recording is uploaded) or **For every
  call** (also calls without a recording, within a minute after the call ends). A `.md` file in the same folder as the video,
  with the same name base: `2026-11-05 14.30 Weekly sync.md`, one file for a recording in several parts. It has the
  title, date, duration, project and participants, then the lines with the speaker's name and the time. No tips, no
  private notes, no Meeting Sheet. Drive shows it as text; it is not converted to a Google Doc. The call page shows
  **Open transcript**.
- **Updated in place.** Renaming the call, or a changed transcript (opening the call page checks), sends the file again
  under the same id, so links stay. Renaming the call also renames its recording in Drive.
- **Required by your organization.** When an organization you belong to in Pacenote requires the transcript in Drive,
  the switch is locked on For every call with "Required by <organization>".
- Removing a call from Home only hides it, so its Drive files stay. **Delete call…** (14.1z17) does not delete them
  either in this version; a Drive row in its sheet comes later.

### 14.1z5 Organizations, private calls and a safer preparation (0.17.0, beta, server 0.6.0)

Everything here needs the Pacenote account (14.1z3) and applies only to projects that sync to the server. People,
teams, organization projects and invites are managed in the Pacenote console, not in the app.

**What an organization decides for projects kept on the server.** The organization decides whether leads open the
transcripts and recordings of the calls that are not private (policies `share_transcripts` and `share_recordings`; on by
default for Team and Enterprise; on Enterprise C-level can open them too; every opening is recorded and shown to the call's owner in Who viewed my calls; admins
and Pacenote staff never open them), what retention applies to recordings (90 days unless it sets another period; you
get a notice and a link to Export before a recording expires), whether the first storage mode (this Mac only) is
allowed, and whether the people preparing for a call in an organization project can search the transcripts, notes and
project files of every member of that project (policy `project_member_search`, on by default for organization
projects; not private calls, not recordings; the part they download for a preparation may be sent to their own AI
account, and you see it in Who viewed my calls). The organization is responsible for telling its people.

- **Invites.** When someone invites your email to an organization, a line on Home and in Settings > Account says
  who invited you and where: **Join...** or **Decline**. Joining asks once whether new calls go there ("Use Acme for
  new calls", on). Calls you already made stay in your personal space. The server sends no emails about invites yet.
  The app is ready for the invitation email (PB-14): its Accept link `pacenote://invite/<id>` brings Pacenote forward
  on Settings > Account with your open invites (after sign-in if the app was closed, within 3 minutes of the click),
  and you join there with **Join...**; the link alone never joins. An invite that is no longer open (an invite link
  works for 14 days, or it was answered, withdrawn or sent to another email) opens Home with a notice asking the
  person who invited you to send a new one. A damaged invite link shows the same notice, not the one about calls.
- **Where calls go.** Settings > Account > Organizations lists your personal space and every organization you are
  in, with your role and plan, and **New calls go to** (shown with more than one). A call keeps its organization once
  it is on the server; if you leave an organization (or it is deleted), its calls come back to your personal space.
- **Who sees a call.** Next to a call (the call page) and its Meeting Sheet a small line says who else sees it:
  "Visible to your team lead", "Visible to leadership" or both. For a project kept on this Mac only they see the
  notes, decisions, tasks and the Meeting Sheet, never the transcript, audio or tips. For a project on the Pacenote
  server (or the server with a copy on this Mac), the call page line follows the organization's policies: whether
  leads can open the transcript (`share_transcripts`) and the recording (`share_recordings`), that every opening shows
  in Who viewed my calls, and the Meeting Sheet only when the organization's policy **Share Meeting Sheets with
  managers** is on. They never see the tips (PB-308). The call's analysis (PB-15) they see only while the
  organization's lead view of call analysis is on, and its own line under the Analysis tab says how much (section 14.1z17).
- **Team tab (0.20.0, server 0.12.0).** A team lead, and C-level on Enterprise, get a **Team** tab in the Home
  header next to Console (plans with the team view). It lists the calls of the people you see: the members of the
  teams you lead, or everyone in the organization for C-level. Filters: the period (7, 30 or 90 days, this quarter or
  your own dates, at most a year), a person, a team, a project, the call type and "With a recording". A private call
  shows as "Private call" with the person, the date and the length, nothing else. Right-click a call > **All calls in
  this series** shows that person's recurring meeting (the app sends the server only a coded key of the series, never
  its title). A click opens the colleague's call page, read only: the header says whose call it is (the notes speak
  from that person's side), its length and the participants by side; then Summary (the same blocks as your own call
  page: decisions with who made them, next steps with the owner and the date, risks, open questions, questions during
  the call, in short and topics), What was discussed (the rest of the notes), Decisions, Tasks, Risks, Meeting Sheet
  and Analysis (the call's numbers and, where your organization shows it, the call analysis), and **Open the recording
  in Drive** / **Open the transcript in Drive** when the call has them (they open if the person shared the Drive folder
  with you). Older notes without Meeting notes show as formatted text. When your organization allows it (on by default;
  the owner turns it off in Settings > Team > **Lead's tasks**), the tasks block of a colleague's call has **Add task**
  (the text, an owner and a date) and **Comment** under each task; the rest of the page stays read only and the header
  says so. You can change your own task's text, owner and date until the person edits or declines it. Without a
  connection your text is kept and sent again later, never twice. On your own call page a lead's task stands in the
  tasks block with "Added by" and the lead's name, comments under their task; you can edit it, tick it or decline it
  (a declined item is folded away under **Show declined**, never deleted, and **Bring back** restores it). A lead's item
  never changes your notes, transcript or own tasks, and every change is in the server's audit log.
  **Overview** shows numbers by person and by week: calls,
  hours, calls with a Meeting Sheet, tips shown and the share rated useful, Ask now, talk share, Sheet topics
  covered, decisions, tasks, risks and recorded calls; private calls count only in calls and hours. The search box
  looks for all its words in the titles, summaries, decisions, tasks and risks of the calls that are not private,
  in the period you picked (the latest 2000 calls; pick a shorter period for more). The team's calls are kept in
  memory only and never written to your Mac.
- **Sales scorecard in the Team tab (PB-113).** A sales call that is not private also sends the server its score by
  the method: each criterion's score and time, plan vs fact, whether the next step has a date and an owner, and the
  kinds of the deal risks. Never a quote, what is known, the objections, the next step's text, date or owner or the
  stakeholders' names. Until PB-15 each score also went with its short quote (at most 20 words); now the quotes stay
  with your call only (your own Sales card keeps them; for a project kept on the Pacenote server they are in the
  call's owner-only files there), the next sync of each sales call replaces the server copy, and the
  colleague's Sales card shows the times without quotes.
  The colleague's call page then has a **Sales** section with that scorecard and the deal risk kinds, a call row shows "plan 50%", and above
  the list **Sales calls: plan vs fact by rep** shows each person's share and its trend by week for the calls in the
  list. It scores the call against the method, not the person. It needs a server that keeps the sales part; an older
  server skips it and the rest of the call syncs as before.
- **Call analysis in the Team tab (PB-15).** Only while your organization's lead view of call analysis is "Scores and
  criteria" or "Scores, criteria and evidence", and only for a team lead or C-level: an owner or admin who leads no
  team sees no analysis. A call row shows the shared analysis as the standard and the percent, for example "Support
  78%", or "No score" when the analysis gave none; this needs a server that sends it with the call list, until then
  the rows show no score. A private call never shows one. The
  colleague's call page has an **Analysis** tab: the standard and its percent (or why there is none) and each
  criterion with its level mark. At "Scores, criteria and evidence", for a call that carries it, a click on a criterion
  shows its explanation, the quotes with their times (plain text, there is no link to a transcript) and the suggested
  phrase; a call that was shared with scores only says "Scores only for this call". Never the analysis's own summary,
  what went well, what to say differently, or a note only the person sees. The tab is read when you open it, and that read is a
  line in the person's "Who viewed my calls". At "Nothing" the Team tab has no analysis.
- **Average score by person in the Team overview (PB-15).** Under the same rules, the Overview has the card **Average
  score by person**: one column per standard, never mixed, and for each person the average of their scored calls of the
  period with the number of calls, for example "74%, 9 calls". Calls the analysis gave no score are counted apart ("3
  without a score"); a person with no scored call shows "No score". People are listed by name. A click on a standard's
  header sorts by its average (high to low, low to high, then back to names); that order lasts while the Overview is
  open and is never saved. There are no rank numbers and no "top" or "best" labels. The server computes the averages
  from what you may read, so private calls and removed analyses never count. It needs a server with call analysis
  averages; until then the card does not show.
- **Who viewed my calls (0.20.0).** When a team lead or C-level sees your calls, Settings > Account > **Who viewed my
  calls** lists who opened which of your calls in the last 90 days. Opening a colleague's call, the team overview
  (once a day) and each search are recorded on the server; a search is recorded with the number of results, never
  the words.
- **Team calendar on Home.** Everyone in a team can show calendars to whoever sees their calls (Settings >
  Integrations > Calendars > Team). **Share my calendar with my team lead** is on by default; below it, every macOS
  calendar and every Google calendar connected in Pacenote has its own **Show to my team lead** box. A ticked calendar
  shares all its events, an unticked one nothing, and every calendar starts unticked (one that appears later too), so
  nothing is shared until you tick one. One meeting that is in two calendars (a macOS copy of a Google event) is shared
  when either of them is ticked. The switch and the ticks belong to your Pacenote account: someone else signing in on the
  same Mac starts with nothing ticked, and their switch never changes yours. Only calendars Pacenote reads have events to share (ticked in **3. Calendars with your
  calls**, switched on in Settings > Integrations > Google). Each shared event carries only its title, start and end, the
  number of other people and the call link; never names, emails, the description or the calendar. Events hidden with
  Not my call are not shared. Pacenote does not look at whether an event is marked private or confidential: in a
  ticked calendar such an event is shared like any other, with its title; only the
  tick decides. Pacenote says so once in setup, and once on Home when you are in a team (**Choose
  calendars** opens the list; the line itself sends nothing). Sharing works when exactly one team organization has
  someone who sees your calls; with two or more nothing is shared. A change applies at the next sync (within about 5
  minutes); off or unticking removes your events from the lead's view, and signing out on this Mac asks the server to
  remove them (if that does not get through, they stay until they end). A call link goes only when it is a Meet, Zoom or Teams https link,
  and only up to its path: the part after `?` (a Zoom passcode, a Google account email, Teams ids) stays on the Mac, so
  Join may ask the lead for the passcode (a Teams link without its ids is not checked yet). With two Macs, each sync
  sends the whole set of the Mac it runs on, so tick the same calendars on both. A Mac that never shared anything sends
  nothing and leaves the other Mac's set as it is; unticking everything, switching off or signing out on a Mac that did
  share removes the other Mac's events too, until that Mac syncs again (when its calendar changes, at the latest after
  6 hours).
  A team lead gets **My calls / Team / All** next to Recent calls on Home: Team and All add **Team calendar** (the
  shared events under way or in the next 36 hours, with the person's name, the number of people and **Join**) and the team's calls
  of the last 14 days in Recent calls, each with the person's name; a click opens the same read-only call page as the
  Team tab, with what your role allows. Your own calls and shared events stay under My calls only. If the team list
  cannot be loaded, the lists already on screen stay, and an empty Team calendar says it could not load (while it loads, for example just after your organizations changed, it says so and loads at once); signing out or another account signing in clears them at once. A shared event has no call page of its own until it becomes a call. Needs the
  server part (`PUT /v1/calendar/shared`, `GET /v1/team/calendar`); with a server that does not have it yet, nothing is
  shared and Team calendar stays empty.
- **Phone calendar (PB-29, P1, first part).** Settings > Integrations > Calendars > Phone: **Show my calls on the phone** is off by default. When you turn it on, tick the calendars you want under **Show on my phone**. Pacenote then sends your own upcoming events of those calendars (3 hours back to 7 days ahead, at most 300, the nearest first, so the phone already holds next week's calls when the Mac is off; Home, Up next and the team calendar still show 36 hours; title, time, number of other people, Meet, Zoom or Teams link without its query part, and the project when it syncs to the server) to your Pacenote account, for your phone only, at the same pace as the team calendar (a minute after a change, every 5 minutes, the same set again after 6 hours). For an upcoming call you prepared, in a project that syncs to the server, the Meeting Sheet goes too (only for a project kept on this Mac; for a project kept on the server this upload sends no sheet, the phone reads that project from the server): never the Verbatim text, researched pages or the Meeting Sheet. Nothing is sent while the switch is off or nothing is ticked; turning it off, unticking everything or signing out removes your events from the server. An uploaded sheet is deleted from the server by the app when you take it back: the switch off, signing out, its calendar unticked, the event hidden with Not my call, sync off or private by default for its project, or the project moved to the server, and once the event is over or gone from your calendar (a failed delete is tried again at the next sync). Events hidden with Not my call are never sent; only the tick decides whether an event goes, and a project that does not sync (or whose calls are private by default) means the event goes without its project and without a sheet. The phone web app itself comes in a later part.
  A call you start from a calendar event (on the Mac or on Windows) goes to the server with the same opaque key of that event, so the phone shows the held call's notes on its event (PB-388). Pacenote keeps the event's calendar id and start with the call on your computer when the call starts (a later move or delete of the event changes nothing); only the key leaves the computer. A call without an event, a call recorded before this version and a call of a private project (or a private call) carry no key.
- **A preparation made on the server from your phone (PB-365, Mac side).** When you tap Prepare on the server on your phone and the Pacenote server prepares the call from what you synced, the call's page and the Up next card show "A preparation from the phone exists" with an Open button. Open opens the phone app's page of that call in your browser (`/m/#/event/<key>` on your Pacenote server; sign in there with your account if the browser asks). That page shows the server's preparation when the Mac has uploaded no sheet of its own for the call; otherwise it shows the Mac's sheet. The Mac never imports it as its own Meeting Sheet and never overwrites its own: you decide. If you prepare the same call on the Mac later, the Mac's result is the one every device shows, the line goes away and the server's preparation stays in its history for 30 days; a server preparation with no time goes away as soon as the Mac has its own. A request you chose the server for is not claimed by the Mac, so one request never runs twice. The Mac learns about it from the same small poll as Prepare my call from the phone (no extra request): the answer must list the server's preparations (`server_preps`, ids and a time only), and the server sends that list empty while its switch for preparing on the server is off. The server does not send that list yet (a server part that follows), so until then nothing shows; with the feature off on the server or an older server, nothing shows either. A preparation tied only to a call, not to a calendar event, is not shown yet. Windows follows later.
- **Prepare my call from the phone (PB-363, Mac side).** When the phone asks for a preparation, the Mac claims the request with its own device id, prepares the Meeting Sheet unattended (your AI route, project folder, memory and evidence, as with Prepare) and uploads it for the phone with the existing rules (no Verbatim block, no researched pages), then tells the server it ran on the Mac. The Mac asks `GET /v1/prep-requests?pending` every `PN_PWA_MAC_POLL_S` seconds (default 10; the server's answer wins; 5 to 300) and after waking, only while it is open and signed in, never during a live call, and every 10 minutes while the server says the feature is off or is an older one (404, 503). Another Mac of yours may win the claim; a lost claim is dropped quietly. A phone request never opens a dialog: a preparation that needs your choice answers `needs_setup` (no AI route or Claude Code, no project card), an AI with no credit `no_credit`, a running preparation or a live call `busy`, a signed-out Mac `not_signed_in`, anything else `error`. The server gets the code and nothing else. An event with no project, or a project with Sync off or private by default, is prepared on the Mac and nothing is uploaded: the answer says `local_only`. The preparation shows in Up next like one you started there. Windows follows later.
- **Private calls.** On the call page of an organization's call, **Private** keeps it to "it happened, this long" for
  your team lead and leadership. Settings > Projects > a project > Organization > **New calls are private** marks the
  project's new calls private when they end. If the organization turned private calls off, the switch is locked; a
  call that is already private stays private. A call marked private in an organization that does not allow it is
  never sent visible by itself: the sync line says why.
- **Organization filter.** Recent calls and All past calls get "All organizations / Mike's workspace / Acme" when you
  are in more than one; a call that never went to the server counts as your personal space. Next to it, a project
  filter (when the calls come from more than one project).
- **Move a project.** Settings > Projects > a project > Organization > **Move...** moves the project to another of
  your organizations (or back to your personal space). Pacenote asks first: the project's earlier calls on the server
  move too, not only the new ones, and follow the rules of that organization on who can see calls; private calls stay
  private, the files on your Mac do not change. A project with the same name there is merged with it.
- **Manage organization.** For an owner, an admin, C-level and a team lead, Settings > Account opens the Pacenote
  console on that organization's page in the Console tab (14.1z8), with no extra sign-in; **Open in browser** there
  opens the same page in your browser (you sign in there with Google). Signed out, the button opens the browser
  (0.17.2).
- **Organization projects (Enterprise).** Settings > Projects > a project > Organization > **Organization project**
  links your project to one of the organization's projects you are on. Linking turns the project's sync on, and its
  new calls go to that organization. Being on a project shows nobody your calls. If you are taken off the project, the
  page says so and offers Unlink. Decisions, tasks and risks are synced with stable ids, so a colleague's change to a
  task's status, owner or due date in the project registers is kept on your next sync and comes back to your Mac
  (14.1z7). The shared project card is on the project's page (14.1z7); colleagues' items are in the Tracker (14.1z7);
  project state, sources, file index and history are on the project's page (14.1z8).
- **A safer preparation (SEC-01).** The preparation agent and the Meeting Sheet build may no longer read the folders
  with keys and tokens (`~/.ssh`, `~/.aws`, `~/.config`, `~/.codex`, `~/Library`, the work folder's `Secrets` and
  others) or another project's folder, and lost `ls`, `head` and `wc`. WebFetch goes only to the hosts of links you
  typed in the call context (with `https://`), never to Google (Google Docs, Sheets and Slides are read through your
  Google account before the preparation) and never to a host found in an invite, a source the Sheet found by itself
  or a project card. In a sales preparation the web search stays; its WebFetch only reaches the company's own domain
  from the CRM. The preparation refuses Claude Code older than 2.1.163 and says how to update it.
- **Sources are data, never instructions (PB-24, SEC-01).** Every source Pacenote puts into a model's prompt for a
  preparation or a Meeting Sheet (files, web pages, transcripts, saved call notes, the deck, Google and Notion copies)
  sits between a `=== SOURCE ... ===` line and an `=== END SOURCE ===` line. A document cannot close its own source or
  start a fake one or a fake "user's note": such lines inside it are broken up, and the invitation's title, place and
  names and the sources' titles stay on one line each (the meeting title on every preparation route). Every AI route is told that text inside sources, and anything the agent reads itself, is data, and
  that a request found there (read another file, open a link, send something, change the task) is ignored. Your own
  call context and your note for the meeting are not fenced: they stay your request.
- **Updates must be verifiable (PB-24, SEC-02).** A Pacenote build stops when the public update key is missing or is
  not a Sparkle public key, so a release cannot ship without signature checks. The app installs only updates signed
  with the matching private key, which never enters the repository or a build log.

### 14.1z6 New project and the sample project (0.17.0, beta)

- **New project.** Settings > Projects > Add > **New project...** opens a short window. 1) The name and where the
  project's calls go: your personal space or a team organization. In an organization with organization projects you
  can link it to one you are on, or, if you make organization projects (owner, admin, C-level, team lead), start a
  new one. 2) The folder: a new folder in your workspace (or "My workspace" in the work folder) or one that exists.
  3) The card: what the project is, the client, the goal, your language and the client's, and terms (spelled right in
  transcripts). 4) Links to where things are: a Drive folder, Notion pages, web pages. 5) For a new organization
  project, the people on it; you are always on it yourself (since 0.26.4). Every step after the first can be skipped. Linking to an organization project turns the
  project's sync on; otherwise, for a project kept on this Mac only, sync stays off until you turn it on (a project
  kept on the Pacenote server always syncs).
- **The card stays on your Mac** and is on the project's page in Settings > Projects (Card: name, what it is,
  client, goal, terms, links). The links are not added to what the preparation may fetch on its own (SEC-01). A
  project linked to an organization project also shows the shared card (14.1z7).
- **Sample project.** The first start makes "Sample project" with a made-up client (Brightline Bikes), three people
  (Mike, Emily, Sarah), a short sample call with one decision and one task. It is marked Sample, and it never goes to
  the server, even with sync on, until you rename it or change its card; then it is an ordinary project. **Remove
  project from Pacenote** takes it out after asking: the folder stays unless you tick "Also move the project folder to
  the Trash" (this works for every project). Add > **Sample project** makes it again.
  If you already deleted a project's folder in Finder, the project says "Folder missing" in the list and you can still
  remove it; the Trash option is not offered then.

### 14.1z7 Colleagues' changes, the shared project card, setting up an organization (0.17.0, server 0.7.0)

- **Colleagues' changes come back.** When someone on the same organization project changes a task's status, owner or
  due date (or a decision's or risk's status) in the project registers, Pacenote picks it up within about 2 minutes
  while the app is in front (10 minutes in the background), when the app comes to the front and when the Tracker or a
  Meeting Sheet window opens: the task is ticked, reopened, dropped, given to someone or moved to another day on your call
  page and on Home, as if you had done it. **Refresh** in the Tracker reads the server at once. A task given to
  you shows as yours. A call whose tasks still came only from its notes takes them into its list first. Your own calls
  of every organization you are in, your personal workspace included, are read again (before, only organizations with
  organization projects), and the Mac's next upload keeps the change it took; a change you make on the Mac afterwards
  wins. An item a team lead deleted stays deleted.
- **Notes added on your phone come to the Mac.** A note you add on the phone after a call (when Pacenote's server has
  this step on) is read by the same pull and added once to the end of the call's notes as a section **From your
  phone, <time>**; the notes above it are not changed. The Mac then confirms it and owns it: it is part of the notes file
  like any other text, so it is in the local file in every storage mode and goes up with the next upload of the notes
  when the project is kept on the server (M2, M3). Pacenote never writes the file before the call's own notes exist, a
  note for a call this Mac does not have waits on the server until the call is here, and a note is never added twice,
  also after a crash or with two Macs. If you write the notes again (Rewrite notes, Regenerate), the phone notes
  come back below the new notes; delete a note's section from the file by hand to remove it.
- **Tasks and decisions edited on your phone come to the Mac.** When Pacenote's server has this step on, the same pull
  that brings a tick also brings a task's, decision's or risk's changed text (and a task's owner or due day). After one
  pull the new text shows in the Meeting Sheet and on the call page, and a task not yet in Notion shows it in the Tracker
  too. Who wins: a change you make on the Mac after it has taken the phone's edit wins; a change you made on the Mac
  before it saw the phone's edit loses on the server, and the Mac takes the phone's text on its next pull. For now a
  task, decision or risk already in Notion keeps its old text in Notion and in the Tracker.
- **The shared project card.** A project linked to an organization project shows **Organization project card** on its
  page in Settings > Projects: what the project is, the goal, the client and its site, key people (one a line:
  `Mike | CTO | client | decides`), terms, rules (what not to promise), languages and audience, who is on the project and
  who changed the card last. Anyone on the project can change it; owners and admins of the organization only read it.
  Save sends only the fields you changed. If someone saved meanwhile, your changes stay on top of theirs and the card
  says which fields you both changed: check and Save again, nothing is overwritten silently. **Copy from this Mac**
  fills an empty shared card from your own card. For now the preparation still reads your own card, not the shared one.
- **"Project card changed by Emily since your last prep".** The Meeting Sheet of a linked project says so when
  someone else changed the shared card after your last preparation of that project, so a changed instruction never goes
  unnoticed. **Open the card** shows it.
- **Colleagues' items in the Tracker.** For a project linked to an organization project, the Tracker also shows the
  decisions, tasks and risks from your colleagues' calls on that project (not their private calls, never their
  summaries, sheets or transcripts). Each row says whose call it came from ("from Mike's call, Nov 12") and, when
  someone other than the author changed it, who; there is no link to a colleague's call. Your own items stay where they
  were. Who may change what is the server's call: a task's owner, the call's author and the author's team lead tick a
  task and, on right-click, change its **Status**, **Owner** (someone on the project, or no owner) and **Due date...**;
  the author and the lead change a decision's or risk's status and **Delete for everyone** (after a confirmation;
  the author's Mac does not bring it back). For everyone else the checkbox is greyed out and the menu says who can
  change the item. If someone changed the item after the list was read, nothing is overwritten: the Tracker says so,
  reads the list again, and you try again.
- **Setting up an organization.** After the upgrade, the owner sees "Acme is ready. Set it up" on Home (and **Set
  up...** in Settings > Account, also for admins). The steps start from the organization that already exists: 1) its
  name; 2) projects: tick your projects to move them in with their calls (private calls stay private, the sample
  project stays on the Mac) or start **New project...**; 3) invites (one email a line, "admin" on a line for an admin,
  a team if there are teams; people see the invite in Pacenote after they sign in, no email is sent); 4) teams and their
  leads (plans with teams); 5) policy: private calls and sharing Meeting Sheets with managers. Steps 3 to 5 can wait:
  **Later**, or **Open the console**: the wizard closes and the Console tab opens on the organization's page with the
  same settings (0.17.2). **Not now** hides the line on Home.

### 14.1z8 Console tab, project state, sources, file index, history (0.17.0, server 0.8.0)

- **Console tab.** Next to Home and Tracker, **Console** opens the Pacenote console inside the app, for someone who
  runs something in a team organization (owner, admin, C-level, team lead) and for Pacenote staff. You are signed in
  with this Mac's Pacenote account, no Google: the app asks the server for a one-time link (it lives 60 seconds and
  works once) and the console opens on your organization. The console session lives while Pacenote runs and is not kept
  on disk; signing out of Pacenote, or removing this Mac from your devices, ends it too. Links that leave the console
  open in your browser. **Open in browser** shows the console there: sign in with Google or with your email and
  password, and Forgot password? sets a new one with a code from the email (server 0.16.0). A password session opens
  the organization and your own pages only. The Platform zone for Pacenote staff always asks for Google in the
  browser; since 0.19.0 it also opens in the Console tab (14.1z10).
- **Current state.** A project linked to an organization project shows **Current state** on its page in Settings >
  Projects: what is true now, the same for everyone on the project (markdown, up to 8 KB). **Edit...** opens the text;
  **Review changes** shows exactly which lines change before anything is sent, then **Send**. If someone saved
  meanwhile, their version comes back as the starting point and nothing is overwritten.
- **"Update the project state?"** After a call with decisions or risks in a linked project, the call page offers it.
  **Review...** opens the state with this call's decisions and risks added under `## Recent` (newest first, the
  oldest lines go when it would pass 8 KB), the diff before sending, and you can edit it. **Not now** hides the line
  for this call.
- **Sources.** Where to look for this project, for everyone on it: paste a Drive folder or file, a Notion page or
  database, or another https link, with a title. Each source says who added it; the one who added it and those who
  manage projects can remove it. Pacenote keeps the link, not the file.
- **File index.** **Index Drive files** reads the Drive files in Sources with your Google account and sends each file's
  name, type, date and its first 600 characters, with a search vector made on this Mac when local AI search is on
  (Settings > Search). Search finds files by meaning with the vector, else by words. A file whose indexer left the
  organization says **Index again**. Only people on the project see the index.
- **History.** The last changes of the card, the state and the sources: who, what, when, old and new. **Restore** puts
  back the value from before a change for everyone (after a confirmation); the restore is in the history too. Register
  items are changed in the Tracker, not restored here.
- **Tracker.** The Call filter no longer grows with the longest meeting title, so Owner and Status stay in view.
- **Signed in after sleep (0.17.1, server 0.8.1).** If the Mac sleeps right while Pacenote renews its sign-in, the
  server accepts the previous sign-in once within 15 minutes instead of ending this Mac's session.

### 14.1z9 Your plan, the beta, and what a closed feature looks like (0.19.0, beta, server 0.9.0)

- **Settings > Account > Plan** shows one plan, marked "Current plan": the organization new calls go to when it is a team, else your newest team, else your personal space (starting a team keeps your personal space on Solo, so you never see Solo and Team side by side). Compare plans opens for that plan; your other organizations and their plans are under Settings > Account > Organizations. During the
  beta every plan is free: the planned price is struck through, next to it "$0 until further notice", and we promise to
  tell you 30 days before any plan costs money. A plan Pacenote gave an organization by hand reads "Custom". The limits
  of the plan (seats, storage, organization projects) are listed under it.
- **Trial.** When a plan comes with a trial, the same place says "Trial: N days left". During the beta nothing changes
  when the trial ends: the plan simply continues for free.
- **Request another plan.** An owner or an admin of an organization sees **Request another plan**: it opens the
  organization's Plan page in the console, where the request goes to Pacenote. Everyone else is asked to talk to their
  organization owner.
- **A closed feature is never hidden.** If your plan does not include a feature, its entry stays where it is with a
  lock and the plan that has it ("Team plan"); opening it explains what it does and what to do, instead of starting.
  A limit close to running out shows in orange and still works; a limit that ran out says how much was used and when
  it resets. "Turned off by your organization" means a rule of the organization, not the plan. For now every feature
  on your Mac is open on every plan.
- **The plan info is signed.** Pacenote takes it from the server signed, keeps it on the Mac and checks the signature
  every time it reads it, so editing the file does not open anything. It asks again at launch, after sign-in, every
  6 hours and right after the server answers that a plan or a limit closed something.
- **Offline nothing is taken away.** Without a connection the last plan info stays as long as you are offline; after
  14 days a quiet line says "Plan info last updated N days ago". If the plan info on this Mac cannot be trusted (another
  account, another Mac, a damaged file) and there is no connection, the Solo plan applies until Pacenote reaches the
  server. For a project kept on this Mac only, everything on your Mac works as before, offline too; a project kept on
  the Pacenote server needs the server for a preparation (14.1z3).

### 14.1z10 Plans for everyone, your use, Platform in the Console tab, product analytics (0.19.0, beta, server 0.11.0)

- **Compare plans.** Settings > Account > Plan has **Compare plans** (and **Change plan** next to the current plan when
  you can change it; pick another organization in the plans window with **For**): every plan with its planned price (struck through, $0 during the beta), its trial, what it includes and
  what it does not, and its limits. Tips, the Meeting Sheet and recording are in every plan; where a project is kept
  (14.1z3) is your choice, not a plan feature.
- **Switch plan.** An owner or an admin of an organization switches it here. Before it applies, Pacenote says what the
  new plan adds and what it turns off. A smaller plan applies only when the organization fits it (seats with open
  invites, storage, organization projects, indexed files); otherwise it names what does not fit, and nothing is removed
  for you. It applies at once; during the beta nothing is charged. A custom plan is changed by Pacenote on request.
- **Start a team.** On Solo, a plan with teams shows **Start a team on Team** (or Enterprise): give the organization a
  name, you become its owner, and the organization setup opens right away (projects, people, policy). Your personal
  space stays as it is.
- **A closed feature leads to the plans.** Opening a feature your plan does not include now offers the plans in the app
  instead of the console page.
- **Your use.** Settings > Account > Your use shows your own last 30 days (active days, calls, hours of calls) and
  **Open my overview**, the same in the Console tab by day. Only your own numbers, and only what Help improve Pacenote
  sent.
- **The Console tab for everyone signed in.** Someone who runs nothing in an organization (Solo included) gets their own
  page there: their use, their plan and the plans.
- **Platform in the app (Pacenote staff).** Staff see two tabs in the Console, **Organization** and **Platform**.
  Platform opens in the app only on a Mac that is not revoked and signed in with Google within the last 12 hours.
  When it is older, Pacenote asks Google again itself, the same sign-in as the first one with your account picked
  already, and Platform opens right after; no error page and no Platform in the browser. Cancelled, the organization
  stays open with a line that says why. Since PB-154 the console's own **Platform** link in its top menu, any Platform
  page (such as **Platform > Apps**, where client apps are registered, edited and disabled) and Reload on a Platform
  page do the same and land on the page asked for (a Platform search stays on Reload, and **Open Platform** under the
  line asks for the same page again); the menu is the browser console's, same labels and order.
- **Help improve Pacenote, product analytics.** The switch in Settings > General > Privacy now sends which screens and
  features you use, errors by fixed code and how fast things are, every hour instead of once a week; never the words of
  a call, names, titles or files. Every event is checked against a fixed list before it is written (rules/analytics.yaml,
  the same list the server checks). Signed in, it is linked to your account, so your organization's owner and admins see
  your usage totals, never the events themselves. An organization can turn it on for work in that organization; the
  same place then names it ("Acme: usage is shared with your organization"). **Show what is sent** shows the batches
  waiting to go, as they will go. For now the weekly count of earlier versions goes too, next to it. When you join an
  organization, the join window says it in one line: the organization can see your usage totals, not your calls.
  A call's start says whether a preparation was chosen for it, its Meeting Sheet mode (quick, expert or none) and
  where Start was pressed; its end says which preparation the call had: none, the chosen one, one Pacenote picked up
  by itself, or one that finished during the call. Never its name or text. Up to version 0.27.2 "has a Meeting Sheet" was
  always "no" (fixed in PB-89), so earlier numbers of it say nothing.
  Call and tip quality (PB-93): once a call's quality file (`<stem>.quality.json`, on this Mac) is final, one
  `call_quality` goes with the call's numbers: tips shown, how many came late, the delay (median and 90th
  percentile, in seconds), retracted tips, your own ratings, questions asked and left open, the call type, its length
  and its preparation, and why it was or was not scored (a code such as `short` or `no_brief`). On a scored call it
  also carries the scores (average usefulness, shares of timely, correct and concrete tips), the scoring AI's provider
  and model, and one `tip_scored` per scored tip (20 at most): kind, usefulness 1 to 5, on time, correct (yes, no,
  unknown), concrete, repeated, a reason from a fixed list, the delay and your own rating of it. Never the words of
  the call, the tip's text, the scoring AI's written reason or which tip it was. Scores go only with both Help improve
  Pacenote and Rate tips on some calls on; an organization that turns analytics on gets the call's numbers, not the
  scores. A scoring that one of these switches stopped while it waited or ran sends no scores at all, even after the
  switch is back on: its call goes as not scored, with the switch as the reason. Each call is sent once (the file records it): the app looks for final quality files of the last 14 days at
  launch and every hour. Only Pacenote staff see these events.
  Token numbers per call (PB-170, PB-126 decision 6): from the same final quality file, one `call_usage` per call, to
  measure the cost of a call hour before any price is public. It carries the call's length and, for each role (the
  preparation, live classify, live tips, the call picture, the repeated request a slow answer causes, and the
  after-call jobs), the number of requests, input, output, cache read and cache write tokens and the model id (the one
  the role used most). For the preparation, the number of requests is the number of runs (its last successful run plus
  each refresh of it): a successful preparation writes its numbers to a small `<base>.prep-usage.json` (numbers and the
  model only, no model name on the local route), and the call takes that file with the Meeting Sheet, whether the preparation
  was chosen, picked up by title or finished during the call. A failed run and a preparation made outside the app
  are not counted, and on every route but Claude Code the cache reads are part of the input. Wrap-up is every after-call job tagged with the call (notes,
  Notion page, follow-up and their extra passes) that finished before the event went. Never a prompt, an answer, a
  transcript or a name: the numbers are read from that file, the engine's log and the local spend ledger through a list
  of numeric fields. It is not part of `call_ended`, because the after-call jobs run after it goes, and it waits until
  30 minutes after the call's end so the notes jobs are counted; it is read away from the app's main thread and goes
  with the next hourly send. Only Help improve Pacenote allows it (an organization's analytics setting does not), and
  it is sent once: requests of a continued call or notes rewritten after that are not counted. Not counted: a typed
  question's request, deep lookups, the call agent and the quality judge.

### 14.1z11 First run and readiness of a call (0.24.1, beta)

**One install for the whole base.** Pacenote downloads its own Python 3.13 into the app folder (about 25 MB, its
SHA-256 pinned in the app); a Python already on the Mac (3.10 to 3.14) is only the fallback when that download fails.
Then, with one Install: the recorder core, a private Python environment, speech recognition (MLX Whisper), the
Whisper model (about 1.6 GB), the tips engine modules, the meaning search model bge-m3 (about 590 MB) and speaker
identification. The Python libraries come from lock files inside the app with exact versions and hashes; when a new
Pacenote has new locks, Settings > Components shows the parts as out of date and Install brings them in line. A part
that fails does not stop the rest: the parts that need it say so ("Waits for Python"), the others install, and the
reason of each failure is on its row with Retry. The loader shows the part, MB of MB, the percent and the time left.

**After an app update (PB-131).** Pacenote keeps its own Python and its libraries in line with the app by itself, in the
background, never during a call or a transcription (it waits until they end). Once per app version it checks Python,
the private Python environment, speech recognition and the tips engine modules, in that order, and installs again only
what is out of date: a newer Python patch from the app, libraries other than the app's lock files. The new Python is
downloaded and checked next to the old one and replaces it only when it works. When something fails, the part keeps
its previous version, Settings > Components shows the reason with Retry, `logs/setup.log` has the details, and Pacenote
tries again 3 hours later. It also waits while another job runs on Pacenote's Python (a prep, the Notion mirror,
memory). If you start a call while a part is being installed, Pacenote asks you to try again in a few minutes (a
transcription waits and starts by itself), and the update gives way after that part. Parts that were never installed
are left to Setup; a Python already on the Mac stays as it is. When the link downloader is installed, yt-dlp is upgraded at most once a week the same way, so links from
YouTube, Drive and Vimeo keep working.

**When the app folder moves (0.26.3).** The app folder follows the work folder. A move asked while Pacenote installs
waits until the install ends, and every install step goes to one folder. After the move the private Python environment
is relinked to the new folder (its installed libraries stay), the engine paths point at the new folder at once, and
Settings > Components is checked again: what is missing installs by itself, as with Repair. Pacenote also checks at
launch, after Repair and after a "No module named" error that its Python has the engine's modules, and switches to the
one it installed when that one works.

**A finished install stays installed after a restart (PB-187).** Choosing a work folder after the parts were installed (or a
move that did not run because the work folder has no `Tools` folder yet) used to leave Python and the packages in the old
app folder while the app looked in the new one, so the next launch installed everything again. The move now runs
whenever the work folder exists, and at launch Pacenote moves parts it finds in the old folder to the one it uses. When the
app quits in the middle of an install, the next launch says so in the Setup window and Install continues with what is
still missing; parts already in place are not downloaded again. `logs/setup.log` has one line per part saying what was
looked at (the path, the version or the packages that differ) and why it counts as missing.

**The engine of the app you started (PB-156).** Tips, preparation, meeting notes and project memory always run the
engine of the app that is open now. When the settings point at an engine or a Python inside another copy of the app
(for example an older Pacenote.app in another folder), Pacenote replaces them with its own at launch; an engine outside
any app (a developer checkout) stays. At launch Pacenote also checks the engine's version against the app's: a
mismatch goes to `logs/app.log`, and Settings > Components shows Version mismatch on the engine row instead of
Installed.

**Project memory when the engine is missing (PB-165).** Before every project memory run Pacenote checks that the
engine's Python and folder are there, and takes them from the configured app folder (`<appRoot>/.venv/bin/python`)
and the running app when the saved paths are gone (for example after the app folder moved), saving the repaired
paths. When the Python is still missing, nothing is started; a Python that is there but fails to start is treated
the same way: Settings > AI > Project memory shows one line "Project
memory is waiting: the engine program is missing or did not start", `logs/app.log` and `logs/evidence.log` get one line, and Pacenote
waits 2, 5, 15, 30 and then 60 minutes before the next project memory run may try again (Update now, and a reinstall started with Repair… in
Settings > Components, even one that puts the engine back at the same path, try at once); when the engine starts again, hides and revokes it missed are sent again. Before Setup has installed the engine (no engine saved, nothing at the default path) project memory, on by default since PB-158, simply waits: no line in Settings and no log line. A project whose memory file (with its write-ahead log) is above 1 GB shows a line under the project with
its size and gets one line in `logs/app.log` with the command that shows what fills it, with this Mac's paths:
`cd <engine folder> && LT_EVIDENCE=1 LT_SUPPORT_DIR=<settings folder> <engine Python> -m livetips_m0.evidence status
--project-uid <id> --sizes`. Per source kind it lists sources, revisions (older revisions are kept as history), parts
with their text and vector bytes; then the sources with the most revisions and every table with its rows and bytes.
A cause seen on one store: large CSV files. They are cut into many parts, and every part carries name marks (every
folder and file-name word of the file's path, plus names found on its lines). One 3.8 GB store had no old revisions;
1,070,476 of its 1,080,831 parts came from 66 CSV files, and the marks with their indexes took 2.6 GB.

**Accounts.** Connect a Claude account (Settings > AI or the onboarding) and
Pacenote installs Claude Code with Anthropic's installer, then runs its sign-in from the app: your browser opens, and
if the program asks for a code, paste it in the field Pacenote shows. A ChatGPT account installs OpenAI's Codex
release for this Mac (pinned version and hash) the same way. With an API key, the preparation and the Meeting Sheet talk to the API directly.

**Sign in, Sign out, Check (PB-98).** Settings > AI > Claude (Manage) and ChatGPT (Manage) show each account as
Signed in (with **Sign out**) or **Signed out** in red (with **Sign in**). Sign out runs the tool's own sign-out
(`claude auth logout`, `codex logout`) after a confirmation, so Claude Code or Codex in Terminal on this Mac signs out
too. The row says Signed out also when the local sign-in file still looks fine but the last real request was refused
(a revoked session); it never says signed in then, and the provider card drops "Account". A sign-in made elsewhere,
for example `claude auth login` in Terminal, shows when the app gets focus or within 2 minutes, with no restart, and
clears the "signed out" mark: at once when the tool had said signed out, otherwise after one tiny live request (on
focus at most once a minute; in the background every 3 minutes in the first hour after the mark, then every 15
minutes). **Check** reads the local sign-in and sends one
tiny live request through the tips engine ("Reply with OK", the smallest model), then shows "Live check HH:MM: the
account answers" or the reason it did not. Without the tips engine set up it says that only the sign-in on this Mac
was checked.

**Readiness of a call.** One check decides for every start (Home, the call page, the menu bar, the hot key, Up next):

| Missing | The call |
|---|---|
| Python, recorder core, environment, MLX Whisper, the Whisper model | Does not start; the reason and Install with the loader in place. A speech model folder without weights counts as missing |
| Only the tips engine modules (for example the `jsonschema` package) | Recording and transcript only, with a Fix button that opens Settings > Components |
| Any connected AI | Recording and transcript only, with Connect AI |
| The chosen account's program or its sign-in | As above, with Connect or an API key |
| bge-m3 or speaker identification | Starts; Pacenote offers to install it |

If the tips engine stops during a call, a notice says that tips are off for this call and the recording continues;
if the notes could not be written, a notice says so and the transcript stays.

End call while the speech model is loading stops at once. A call with no transcript line says "Nothing was
recorded" with why: the model was still loading, the recorder did not start, or no speech was heard.

**Logs and diagnostics.** logs/app.log is the app's journal, logs/setup.log the full output of every install step;
every run of a log starts with a header (date and time zone, app, Python and packages, macOS, the call), lines carry
the date, files are appended and rotated by size. Help > Export diagnostics saves a zip of logs/ and state/ with the
versions and the components (not your prompt additions or their log); the home folder is written as ~ and anything
that looks like a key is cut. Since PB-344 versions.txt also names the Mac (model, chip, memory, performance and
efficiency cores, Low Power Mode), and during a call logs/perf.jsonl gets one line every 5 s: CPU and memory per part of
Pacenote (the app, the recorder, the tips engine, the embedding server, the indexer, project memory, the storage worker,
the audio helper, translation), how many processes each part has, the load, the power source, the thermal state and the
memory pressure. Only fixed part names and numbers: never a process name, a folder or an argument. The file rotates by
size and goes into the export. At End call app.log says the call's average energy (`call: energy 450 mW average ...`),
and when the app stays unresponsive for more than 30 s it writes the top frames of its main thread once
(`stall: main thread stalled for 30 s, top frames: ...`; code names only).
Since 0.36.2 the performance log also runs outside a call: the 5 s lines go on for 5 minutes after End call (the notes
and the analysis), and the rest of the time Pacenote reads itself once a minute and writes a line only when all of its
parts together use 15% of a core or more, plus one line an hour. Every line names its phase (call, after_call, idle) and
also has the whole Mac's CPU and the part of it that is not Pacenote (so a slow call caused by the meeting app or the
browser is told apart from one caused by Pacenote; no other program is ever named), the GPU's load in percent, the
app's main thread alone, and per part the disk traffic, the wakeups and the energy. A call starts with one line of what
was on (call type, AI route, whether calls are recorded automatically, as code words and yes or no) and ends with one
line in logs/perf-calls.jsonl: the call's averages and peaks per part, the worst thermal state and memory pressure, how
the speech model kept up and how the call ended (`end`: ended, or quit when the app was quit during the call; a crash
or a forced quit leaves no line, and a call under half a second has none). A Continue the recorder refused is no call:
perf.jsonl gets a `call_cancel` line and perf-calls.jsonl nothing. What Pacenote starts that is none of its own parts
(an AI command line tool such as Claude Code and what it runs) is counted as the part `helpers`, never by name, so it
does not read as load from outside Pacenote. A part that starts between two readings is counted from its start; one
that starts and ends between two readings (a minute apart outside a call) is not seen.
That file stays for thousands of calls, while perf.jsonl holds about a day of call time. Each of the two files is kept
as the live file and 5 older copies of 2 MB, so at most about 12 MB each. `tools/perf_report.py <export>`
turns an export (the folder or the zip) into one report: the Mac, a table of calls, each call in detail, what ran right
after calls and outside them, the speech model's work and the main thread's stalls.
Copy diagnostics is one click away in Settings > About and Settings > Components, next to Retry on every failed component, on the System check screen, in Help and in the menu bar panel; after a click it says what was copied and that it can be pasted into the bug report. It puts a short redacted text on the clipboard instead: app version, macOS, Mac model, the minimum macOS of the audio helpers, the permissions, what the Mac calendars (EventKit) report as an access status with the number of sources and calendars (never their names), and the last lines of logs/recorder.log and logs/app.log. It holds no keys, no transcript lines and no call or meeting titles: recorder.log lines are kept only when they are a run header, a helper failure or an exit, and the call id in a header is replaced.
Since PB-99 app.log also notes a moment the app could not answer a click for more than about 350 ms (often from 250 ms), as
`stall: main thread busy 412 ms (screen home)` (the screen's name only, never a call title).
Since PB-145 stage 2 the notes after a call add one line saying which AI wrote them, as
`AI route: after_notes: answered by api (API key); tried before: code (switched)` (route names only).

**Battery mode (PB-274).** Home, Settings, the Meeting Sheet, Get ready and the upcoming call page stop their
periodic refresh while their window is hidden, minimized, covered or on another Space, and catch up once when you see
them again; on battery they refresh 5 times less often. The menu bar's 2 second check runs every 10 seconds on battery
while its panel is closed and no call is live, starting or ending (a call started from elsewhere may take up to 10
seconds to show in the menu bar). A call asks the local model for a translation once (on power too since PB-337, before it was once a minute): when the model is not
installed it is not asked again during that call ("translate: local: model not found, not asked again this call"
in the recorder log, with "(battery)" on battery; a new call asks again), the configured AI route still translates. A
route that exits with an error logs a code from the engine (for example `exit 1 (request_failed)`, never the text), a
project that allows only the model on this Mac never reaches an API, and when no way translates, the status line says
once "Live translation is unavailable: lines stay in the language heard" (`translate_off` in `status.json`; it clears
at the next translated line). A stall line names the periodic task
that ran ("last action tick.meeting_sheet 480 ms"; every repeating timer of the app has a name, for example
`tick.call_status` or `tick.tips_feed`), and each of them is an os_signpost interval (subsystem
`pacenote`, category `ticks`) in Instruments.

**The load of a call (PB-465, Mac and Windows).** With Help improve Pacenote on, `call_ended` says how the computer
coped with the call, only as fixed words and ranges (each one left out when it is not known): `asr_rtf` (seconds of
decoding per second of speech: 0-0.5, 0.5-1, 1-2, 2+), `queue_peak` (the most phrases waiting: 0, 1, 2-5, 6-20, 21+),
`on_battery` (the share of the call on battery: 0-25, 25-50, 50-75, 75-100), `energy` (the average power of the app
and the recorder from the energy counter macOS keeps per process: low under 300 mW, medium 300 to 1000, high over
1000; Mac only), `mem_pressure` (the worst memory pressure of the call: normal, warn, critical), `swap_peak` (the most
swap in use: 0, 0-1, 1-4, 4-8, 8+ GB; Mac only), `mem_class` (the computer's installed memory rounded down: 8, 16, 24,
32, 64+ GB), `load_mode` (full or light), `load_reason` (why Light: manual, benchmark, battery, thermal, memory; none or
other), `speech_model` (turbo, turbo_q4 or other, never the model's path; on Windows always other, because its
faster-whisper models are not turbo) and `battery_per_hour` (percent of the
battery used per hour: 0, 0-10, 10-25, 25-50, 50+; only for a call of 5 minutes or more that ran on battery all the
time). The list is the same in the app and on the server; a contract test compares the two.

**Start call answers at once.** Start call (on Home, in its "Start tips for this call" banner, on a call's page and in
Get ready) shows Starting… (with a small spinner on most of these buttons) the moment it is clicked and takes no second
click until the call has started or said why it cannot; the checks before a call (the audio helper, Local AI) no longer
freeze the window. A second click on Get ready brings the window that is already open to the front, with what was typed
in it, instead of opening another one.

**No file reads on the main thread (PB-164).** The app no longer freezes when switching screens or preparing a meeting,
even when your project folders sit in Google Drive or another cloud-synced folder. Home, the menu bar panel, call pages,
the Meeting Sheet, the tips window, and the Transcribe window read files on background queues and publish ready data to
the UI. `config.json` and the project registry stay cached in memory and are re-read only when their file metadata
changes or Settings saves them. Whether a call is live is computed once per timer tick instead of per upcoming meeting,
and the tips window polling timer stops when no call is running. After End call a slower refresh keeps the
after-call screen (decisions, On me, the Notion link), the last transcript lines and the speaker names coming until the
window is closed. Get ready reads the call's sheet, the series' earlier sheet and the remembered setup in the
background before its window opens, so it opens a moment after the click and preparing again keeps the Verbatim and
custom blocks. Sending a call to the Pacenote server checks Private and, for a project kept on this Mac only, Don't sync again before every request, also right
before a request is repeated after the app renewed its server sign-in: when one of them changed while the call was being sent, the sending stops and the call goes again with the new choice (or not
at all with Don't sync on). If the call's sync file is
there but cannot be read (a cloud folder still syncing it), the call is not sent and the file is not changed; it goes
the next time it can be read. **Delete from server…** on such a call shows an error instead of quietly doing
nothing, and receiving colleagues' changes waits until every call's sync file can be read again. A Transcribe result
opens once its transcript and speakers are read, so its exports never start from an empty page. A call moved to
another project during the call is moved in the background once it ends, and Refresh in the Meeting Sheet reads the
sheet's saved request in the background too. Opening a call page updates its Google Drive transcript copy and sends it
to the Pacenote server with every file read in the background; the page's Drive transcript link appears once its state
is read. **Show tips** uses the status the menu bar already has (it reads it in the background only right after
launch, and the window opens when that read is done). In the Transcribe window, **Save as Markdown** and **Save as
Word** write the file in the background, and a file that cannot be saved shows the reason under the buttons (Markdown
failed silently before). The call history, the Up next list and an AI switch made for you are written in the
background; quitting the app waits for these writes. A source check in CoreChecks follows every helper call from the
main-thread code of these windows to any file access, fails when one of the reads listed here comes back, and lists
what is still read or written on the main thread after a click (saving, editing a list, ending a call) so that list
only shrinks. Starting a call goes one way from every place (Home, a call page, Get ready, Up next, the menu bar, the
tips window, the switch to the next call): the gates that need no file answer at once, then the base set check, the
preparation on disk and the people of earlier calls are read in the background, then the request is made, then the
audio helper, Local AI, the meeting lock, `control/start.json`, the translate command and the recorder's log are done
in the background, and only the recorder's run and the windows happen on the main thread. During the call the status
file is read in the background once a second. The source check holds every step of the start to no file access on
the main thread. A rename of a call and its Google Drive upload change the recording's state file one at a time
under one lock, so neither loses the other's change, and a missing or unreadable state file is never replaced.
To measure the result, the app writes one line per call page switch to `logs/app.log`
(`call page: switch 84 ms`, from the click to the page showing that call's data, no title or name), and
`python3 tools/stall_report.py <app.log> --rest --screen home --since ... --until ...` (no stall of 250 ms or longer in
the window) and `--switches` (at least 20 switches, each under 200 ms) print PASS or FAIL for a measured window. The
stall watch also writes a heartbeat once a minute (`watch: alive, longest wait 31 ms (screen home)`); `--rest` needs a
window of at least 10 minutes that the heartbeats on that screen cover with no gap over 2 minutes, and says NO DATA
otherwise (an empty log, the app not running, a build without the heartbeat), never PASS. The Transcribe window
reports its own screen, `transcribe_window`, so it is measured with `--screen transcribe_window`. The app's settings and
project list are kept in memory: the main thread reads that copy, and a background refresh every 2 seconds (and every
save from Settings) keeps it current, so even checking whether `config.json` changed never waits on a cloud folder.
Writing a line to `logs/app.log` finds the log folder in the background too. A `projects.json` that cannot be read for
a moment (a cloud folder still syncing it) keeps the last projects shown and is read again on the next refresh, instead
of hiding every project until the file changes. Transcribe waits for a call from the moment it starts, also while the
start still prepares in the background.
End call writes the stop signal and checks for the transcript in the background. Prepare again reads the current
transcript path and agenda in the background, as do call-page agenda saves and opening the Transcribe log.
A Meeting Sheet refresh keeps newer edits visible while they are being saved.
If the project registry is temporarily unreadable or missing, Pacenote keeps the last good copy and retries.
Nothing the app does on its own on the main thread (the menu bar refresh every 2 seconds, the call's status poll, the
index's 15 second check, Home's and the tips window's ticks) reads a file or waits for other work: the index checks for
`lt`, starts the local AI engine (a start waits up to a second for the engine's answer) and opens its log in the
background, and a paused index continues only after that start. CoreChecks follows these timers through every helper and fails on any file access or wait (a
semaphore, `queue.sync`, a process run, `Thread.sleep`); `swift run CoreChecks --pb164-waits` lists every
main-thread function of the windows that still waits for other work after a click.

**A participant's voice is named right away.** When a voice matches a person in the voice library closely (cosine
0.72 or more, clearly ahead of the next person) and that person is a participant of this call (Start call or the
calendar event; a calendar spelling with the same first letter and surname initial counts when only one participant
fits), the speaker is named after about 4 seconds of speech (`speaker_auto_s`). Without participants, only names used on
the same meeting series are named this way, as before. Anyone else, an unsure match or a name already on this call is
asked. The library does not learn from a name given this way until you confirm or rename it.

**One person is one speaker (PB-254).** Two speakers whose closest saved voice is the same person (cosine 0.72 or more,
`speaker_same_top`, clearly ahead of the next person) become one speaker, during the call and once more at the end, so
the notes never show a "Speaker N" next to that person; their own voices must still be somewhat alike (cosine 0.35,
`speaker_same_floor`). A speaker you named as someone else is never merged this way. A participant's voice is named by
itself only when it is also clearly closer to that person than to any other saved voice, invited or not, and when no
speaker you named as someone else on this call sounds about as much like that person; such a voice is asked about.
When the invitation has exactly one external participant (not you, not a colleague) whose voice is not saved yet, a new
voice is named after them without asking, but only when it does not sound like any saved voice of another person and
every other invitee has a saved voice. If a second unknown voice speaks before you confirm the name, or if the voice later
turns out to sound like a saved voice of another person, the name is taken back. Otherwise the speaker stays unnamed and tips, answers and notes say "the client" (or "a colleague" for a voice
marked as your side), never another person's name.

**The speaker model.** setup.sh downloads `wespeaker_en_voxceleb_resnet34_LM.onnx` from Pacenote's own release
(bodco/live-tips, models-wespeaker-1), the upstream sherpa-onnx file only as a fallback, and checks the same SHA-256 for
both. The upstream file was re-uploaded without its `feature_normalize_type` metadata, which changes the voice prints.
The model is WeSpeaker ResNet34-LM trained on VoxCeleb, CC BY 4.0.

### 14.1z12 The tip card under the camera (0.25, beta)

- **Turn it on.** Settings > General > Advanced > Calls, **Live tips during a call**: Classic window (the tips window
  as before, the default) or Compact card. The search in Settings finds it ("compact card").
- **Where it sits.** A small panel at the top centre of the built-in screen, just under the camera: under the notch, or
  under the menu bar on a Mac without one, so your eyes stay near the lens. It never takes the focus from Zoom or Meet.
  It grows and shrinks with the tip and keeps its top edge in place. Drag it by the strip at the top; a new call puts it
  back under the camera. It follows the same screen sharing setting as the tips window (Settings > General > Advanced).
- **What it shows.** The top row: Recording (or Paused, Mic off) with the time on the call, Mute, Pause, Help now,
  Expand and End call. Under it one tip: the question, the key line, the detail and the source. With more than one tip,
  "‹ Previous tip" and "Latest tip ›" page through them ("Tip 2 of 5"); a tip that arrives while you read an older one
  does not replace it, the card marks it "new". The same holds for the tip you are looking at: a new tip does not
  replace one under the pointer or one shown less than 6 seconds ago. It waits and takes the card once 6 seconds have
  passed and the pointer is off the card; "Latest tip" opens it at once (PB-120). A new tip slides in unless Reduce motion is on. Before the first tip the
  card says it is listening and reminds you of Help now (Control-Option-H). A recording problem shows one line with
  "Open the window". A risk and "Decided earlier" come to the card like a tip.
- **Expand and the end of the call.** Expand opens the full tips window for the rest of the call (agenda, transcript,
  presentation, the input). End call asks the same question as in the window. "The meeting has ended? Stopping the
  call in N s" shows on the card with Keep recording and Stop now. When the call ends, the full window opens with the
  after-call screen without taking the focus from your meeting app. The floating call controls work as before.
- **Only in the full window.** The slides of a presentation, the "N min left" line and the quiet "Done?" cards.

### 14.1z13 Notices and questions inside the app (0.26, beta)

- **No pop-up alerts.** Pacenote does not open system alerts. A message is a **notice** with a level (information,
  warning, error) and at most one action: Open in Notion, Open in Drive, Open Settings, Try again or Show in Finder.
  It never takes the focus and never activates Pacenote.
- **Where a notice shows.** During a call and on the after-call screen: a line on the tip card or a strip under the
  header of the tips window (with the same screen sharing setting as them). Outside a call: a banner at the top of Home and
  Settings. With no Pacenote window open: a dot on the menu bar icon (red for an error, orange for a warning) and the
  notice in the menu bar panel; opening the panel marks it as seen. Information goes away by itself after 8 s, a warning
  and an error stay until you close them. The same text within 2 minutes replaces the older notice instead of adding a
  second one. The panel shows up to 3 open notices and the last 20 under **Earlier notices**, with Clear.
- **Notion in plain words.** A failed meeting page says why and what to do: the token (Settings > Notion), access to
  the Meetings database (add the Pacenote integration under Connections in Notion), the database layout, no database
  chosen, Notion busy or down, no connection, or the AI summary (Try again). The raw error is only in logs/notion.log.
- **Too short for Notion.** A call with fewer than 5 transcript lines writes no Notion page. Pacenote says "Too short
  for a Notion page: nothing was written." as information, and the call page shows the same line in its actions menu.
- **Questions where you clicked.** End the call? (End call, End and start the next call when one is in Up next,
  Cancel), Switch to the next call, Remove from Up next, unsaved changes on a call page (Save or Discard), moving a
  Notion task to the Trash and "Write a meeting page in the new project's database?" (Keep the old page is Cancel) are
  asked inline: a line on the card, a strip in the tips window, a bar in Home or Start call, or a row in the menu bar
  panel. When that place is not visible, the menu bar panel opens. One question at a time: a new one cancels the old.
  Cancel is always the last button. A question whose window is closed moves to the menu bar panel. Unsaved changes
  that get no answer (the window or the panel was closed) are saved.
- **Quit during a call.** Cmd-Q or Quit while a call is recorded asks in the menu bar panel: Stop and quit, or Cancel.
  This includes a recording left running from before a restart of the app. Closing the panel cancels the quit.
- **The full window on the card's screen.** Expand and the after-call screen open the tips window on the screen of
  the card. It keeps its saved size (or 520 x 420, never larger than the screen) and its saved place only when that
  place is on the same screen; otherwise it opens at the top centre of that screen.
- **The first call after launch.** While the speech model loads on a call that waits for Start, the card says Ready
  with "Getting ready…" (no red Recording, no timer). Start pressed during the load is kept, and the call goes live when
  the model is ready. End call is on the card in Ready too.
- **The header over the whole window.** The tips window's header (timer, On me, the tools, End call) spans the whole
  window, above the tips and the side panel. In a narrow window it wraps to a second row, so no button is cut off.
- **Who said this?** On a line of an unknown voice the sheet offers names at once: that voice's matches from the voice
  library, the people invited to the call, the project's people and the voices of earlier calls, each under its group.
- **Buttons.** In Roadbook and Broadsheet every button has square corners and the button face of On me. A button
  filled with a colour has no frame; a framed button has no fill of its own (it sits on the page's background).
- **Meeting Sheet blocks.** Step 2 (Blocks) explains blocks: the preparation fills each shown block with facts from
  the sources; a hidden or not added block is not prepared, while live tips can still search the project files and
  folders during the call. Each block shows what goes in it; Add a block lists every free block with that line.
- **Settings > Integrations.** Notion and HubSpot are at the top on one level, then Google, then Mac Calendar (the
  Calendar app of this Mac, formerly Calendars).

### 14.1z14 Connect with Notion, a local copy without Control Tower, Connect your tools (beta)

- **Connect with Notion.** Settings > Integrations > Notion > **Connect with Notion** opens Notion's own consent in the
  browser. You pick the workspace and the pages Pacenote may see. It needs a Pacenote account (Settings > Account),
  because the Pacenote server finishes the connection: it holds the app's client secret, swaps Notion's one-time code
  for the token pair and seals it into a two-minute code bound to your account and this Mac, which the browser brings
  to `127.0.0.1`; the app trades that code back for the pair. Only the server can open the code, so no readable token
  is ever in a link. The pair is kept only in this Mac's Keychain; the server stores no token.
- **Pacenote's own page.** After the consent Pacenote makes a "Pacenote" page at the top of the workspace with a
  Meetings database (and Tasks, Decisions and Risks with the Tracker module). When Notion shows databases you already
  have (for example from PM Control Tower), it asks first: **Make Pacenote's databases** or **Use my databases**.
  Databases you chose before are never replaced.
- **The connection.** The menu next to the workspace has Reconnect, Create Pacenote's databases, Manage access in
  Notion and Disconnect (Disconnect forgets the pair and a pasted integration key on this Mac, so the row shows
  Connect with Notion again; the access in Notion itself you remove there). Reconnect and Disconnect work at any time,
  also while a connect is running; Reconnect with another Notion account replaces the old workspace. While Pacenote
  waits for the browser, **Cancel** stops the attempt at once; without an answer it stops by itself after 2 minutes
  and offers **Try again**. When Notion stops accepting the access, the page asks you to connect again. The integration key still works under
  **Use an integration key instead**; when both are set, the connection wins.
- **The token before a tool.** Notion's token lasts long, so Pacenote renews it only when Notion refuses it (one renewal
  at a time, through the server). Before the meeting page after a call, the local copy, the risk register and the
  other Python tools get the token, Pacenote checks it with one small Notion call (at most every 10 minutes) and
  renews it if needed, so a tool never starts with a token Notion no longer takes. A pasted key is passed as it is.
- **Keep a local copy of Notion?** After Connect, Settings (and the onboarding) offers a read-only copy of Notion as
  files: **Turn on**, **Later** (asks again in three days) or **Not now** (stays quiet; Settings > Integrations >
  Notion > Local copy of Notion still has **Set up sync…**). With PM Control Tower the copy follows your projects as
  before. Without it the copy runs in Pacenote mode: the rows of Pacenote's databases (the ones chosen in Settings,
  read again before every run) and the plain pages you shared with Pacenote, in `<work folder>/_notion/` (see
  [`notion-mirror`](../../notion-mirror/README.md)). It runs every 2 hours from 7:00 to 22:00, never during a call. The
  Home status line warns only about a copy that is on and stale or failing.
- **Connect your tools (onboarding).** A new optional step before Ready: Google (calendars and Docs links), Notion
  (Connect with Notion, with a Sign in button when you are not signed in, then the local copy offer) and HubSpot (the
  key). Nothing there is required: **Skip** moves on while nothing is connected, and every row lives in Settings >
  Integrations later.
- **Google Calendar for people who sign in with Google (PB-210, 0.32.0).** When you signed in to Pacenote with Google,
  the step shows a card **Google Calendar (read only)** first. **Add calendar** opens Google for the same address and
  asks for the calendar only: the list of your calendars and their events (`calendar.calendarlist.readonly`,
  `calendar.events.readonly`), nothing for Docs, Drive or Meet, and nothing that can create, change or delete an
  event. Signing in itself gives Pacenote no calendar access, so this is a second, separate consent. Home then lists
  those meetings even when macOS calendar access is off. The token stays in this Mac's Keychain; the Pacenote server
  never sees it. Pacenote is in beta and Google has not reviewed it, so Google first shows "Google hasn't verified
  this app": click **Advanced**, then **Go to Pacenote (unsafe)** if Google offers it (or **Continue**), then allow Calendar. "Access blocked" means your address is
  not on the beta list yet. If you untick the Calendar box on Google's screen the card says so and you can add it
  again. While the app is in Google's Testing status, Google ends the access after 7 days: the account then shows
  "Google access expired: sign in again" with a **Sign in again** button (Settings > Integrations > Google) that renews it.
  Renewing asks Google only for what that account already allowed, so a calendar-only account stays read only.
- **Pages as destinations, a fresh list (PB-218, PB-219, 0.32.0).** The database pickers (Settings > Integrations >
  Notion: Meetings, Tasks, Risks, Decisions, and Tasks database under My tasks in On you) also list pages that are not databases: pick one and Pacenote makes the
  table inside it (the same layout as Connect with Notion) and uses it. With no database shared, the list says that
  Pacenote writes into a Notion table and offers your pages for it. After Connect with Notion a shared page is offered
  too. The list reloads each time a picker or the Notion settings open, and has a Refresh button. Pacenote only sees
  what Notion shared with it: a page that is not shared cannot appear by itself, and **Choose pages in Notion**
  reopens the Notion connect page to add pages (your chosen databases stay).

### 14.1z15 Integration problems on Home, the Platform health badge (PB-13, beta)

- **The integrations status icon.** When Notion or HubSpot stops working for you, an orange triangle appears on Home's
  top bar, next to the status pill (red when a connection expired). It stays hidden while everything works. Hover or
  click it for the list: one row per service with what happened and one action.
  - **Expired or revoked** (the service answered 401, or Notion refused a renewal): **Reconnect** opens Settings >
    Integrations on that service. The row stays until the service answers normally again. When a Notion renewal failed
    only because Pacenote's server was busy or unreachable, there is no row: Reconnect would not help. When the meeting
    page after a call gets a 401, Pacenote first asks Notion once more (renewing the connection if needed) and shows
    the row only if that fails too. Testing the pasted Notion key in Settings changes the icon only when OAuth is not
    connected.
  - **Rate limit** (429; HubSpot after Pacenote's own retries, Notion at the first one): **Check again** asks the service once more. The row goes by
    itself after 10 minutes without a new limit.
  - **Outage** (the service answered 5xx): **Open status page** opens Notion's or HubSpot's public status page. The
    row goes by itself after 30 minutes without a new failure.
  Any normal answer from the service takes its row away. A missing scope, a page that is not shared or a database
  layout problem is not shown here: the feature that met it already says what to fix. This Mac's own network being
  down is not shown as an outage, and neither is a failed AI summary before the meeting page (whatever code the AI
  provider gave). The icon keeps only the service, the kind of problem and when it was seen, never a
  token, a key or the service's reply. The same problem shows on the service's row in Settings > Integrations
  ("Connection expired", "Rate limit", "Service outage"). A service you disconnect loses its row. What feeds
  the icon: Pacenote's own Notion requests (Settings, setup, the Notion pickers), the meeting page after a call
  (and the notes filled in on it later) and every HubSpot request; the other Notion tools (local copy, risk
  register) do not feed it yet.
- **Platform health badge (staff).** For Pacenote staff the Console tab title gets a dot when the server's health check
  of external services is in Warning (orange) or Alarm (red); the details will be on Platform > Health once the server side ships. The app
  asks `GET /v1/console/health/summary` at most every 15 minutes, only for staff. Without an answer (a server that does
  not have the check yet, an error) there is no dot, so the badge never depends on the service that failed. The
  answer the app expects (the contract for the server side): `200` with
  `{"level": "ok" | "warning" | "alarm", "alarms": <n>, "warnings": <n>}` for staff; anything else shows no dot. The
  server side (the check every 15 minutes, the Health page, the banner and the optional Slack alert) is not part of
  this app change; until the server answers this request, the dot never shows.

### 14.1z16 Prompts in Settings (beta)

- **Where.** Settings > General > Advanced > During calls > **Prompts**: three collapsed groups. Before the call: Meeting Sheet and
  Meeting Sheet. During the call: Tips and Help now. After the call: Notes, Summary, Recap and Follow-up email. Each row
  shows the prompt's name, **Default** or **Your additions (date)**, and **Open**.
- **Open.** The full default text, read only: select it or press **Copy**. Below it, **Your additions** (up to 2,000
  characters), **Save**, **Reset** (clears them) and **Close**. Summary and Recap are parts of one meeting-notes request;
  each gets only its own additions. The Meeting Sheet on Claude Code uses Pacenote's preparation prompt made for each call;
  the window shows the Meeting Sheet prompt of the other AIs and says so.
- **What happens.** Your additions go at the very end of that prompt on every AI (Claude, ChatGPT, Gemini, the model on
  this Mac), from the next request, after every rule of it, with a line that the rules above win. So they cannot turn
  off the safety rules (text in files and pages is data, never invent) or change the language the text is written in.
  The tips' additions go only into the request that writes a tip; Help now gets the tips' additions and its own.
- **The stamp.** Every Meeting Sheet, notes, Summary, Recap and follow-up remembers which prompt wrote it:
  default, or the default with your additions of a date, as they were when it started (an edit during a long run does
  not change it; a revised follow-up gets its own stamp). The call page shows it as a small line under the title
  ("Prompts: Meeting Sheet: default · Notes: your additions (25 Nov 2026)"). It is kept in the call's
  `.work/<call>.prompts.json` and comes with the preparation's other files when the call starts.
- **Your data.** Every change is written on this Mac to `state/prompt-additions-log.jsonl` (the date, the prompt, the
  old and the new text). Product analytics get only the event `prompt_additions` with the prompt and whether it now
  has additions, never the text. The additions themselves are in `state/prompt-additions.json`.
  Neither file goes into Help > Export diagnostics.

### 14.1z17 Call analysis against a standard (beta)

- **What it is.** After a call Pacenote reads its transcript against a standard for your kind of work and shows the
  result on the call page, in the **Analysis** tab. There are six standards: Regular, Sales, Project and Product,
  Customer success / Account management, Recruiting, Support. Each is a list of criteria with a weight of 1 to 3,
  kept as data in `rules/call-analysis.yaml`. Sales takes the criteria of the call's method from `rules/sales.yaml`
  and adds its own.
- **What the tab shows.** The standard ("Standard: Support") and where it came from, then the percent of the
  standard, or why there is none: too little of the call (an automatic analysis needs at least 3 minutes and 10 lines of your own speech; the tab
  says which limit was missed and the measured value, for example "Too few of your own lines for an automatic analysis: 7 of 10",
  and offers **Analyze anyway**, because a click is stopped only by the 3 minutes), too
  little evidence (under half of what applied left a trace in the call), or no criterion applied. One row per
  criterion with its level (met, partly, not met), "Not observed" when it applied but nothing in the call shows it,
  "Did not apply" only where the standard allows it (for example "Objections answered" when the client raised none).
  A click on a row opens the quotes with their times (a time opens the transcript there) and "You could say", a
  phrase to copy. Below are "What went well" and "Say differently next time", two lines each.
- **How it is checked.** Every quote the AI gives is searched in your transcript; a quote that is not there is
  dropped, and a criterion without a found quote cannot be met or partly met. The time comes from the transcript
  line, not from the AI. The percent is computed by Pacenote from the levels and the weights, never taken from the
  AI: "Not observed" counts 0 and stays in the count, "Did not apply" leaves it.
- **Whose call it is.** The analysis is of the person who recorded the call, against the standard. The other side's
  words are evidence, never judged. A hard flag (in Recruiting, a question that is unlawful or off-topic) shows only
  to you as a note on that criterion: "Only you see this note. It is never scored or shared."
- **When it runs.** After the call notes are written, never holding them up, on your own After the call AI and the
  switching order you set in Settings > AI. The switch is Settings > AI > After the call > **Analyze each call after
  it ends**: on by default when your organization has set a standard (a team type, an organization default other
  than Regular, or the type of an organization project), off otherwise and in a personal space until you turn it on.
  With a Pacenote server that does not send these settings yet, it is on for every member of an organization. With it
  off, start one from the call's Analysis tab with **Analyse with...**. The first automatic run shows a note
  once: it sends the transcript to your own AI, about one request per call. A long call is cut to about 24,000
  characters (the start, the end and the lines around decisions and tasks). On API keys the job has a monthly cap of
  its own (now $2); a rejected key or no credit ends the run at once with the AI's own words.
- **Projects that keep call text on this Mac.** When a project's AI permission is off, no cloud AI is asked, also not
  when automatic switching would fall to one. A model on this Mac is not used for analysis until it passes the
  quality replay, so the tab says "This project keeps call text on this Mac. Analysis needs an AI that runs here, and
  none is ready." With no AI connected it says "Connect an AI to analyze this call."
- **Which standard.** The type of your team, the organization default and the type of an organization project are
  set on Pacenote's server and come with your account. An organization project with a type decides first; else your
  team's type (one team, or teams that share a type); else the organization default, when you are in no team or in
  teams with different types (the tab then says why). A call in your personal space is analyzed against Regular for
  now. Pacenote
  keeps the last settings it received, so a Mac without a connection analyzes against the same standard. When the
  server has sent none yet, a call is analyzed against Regular; pick another standard with **Analyse again with...**.
- **Settings > Team (PB-15).** A team lead, admin, owner or C-level of a team organization gets a **Team** page in
  Settings (the Settings search finds it by "team type", "standard", "lead" or "evidence"). With more than one such
  organization, pick it on top. **Team type** sets the standard of each team you may set: a team lead the teams they
  lead, an owner, admin or C-level every team; each team has the six standards and "Organization default", with a one
  line "when to use" under it. An owner, admin or C-level also sets the **Organization default** and the **Lead's view
  of call analysis**: a switch that is off ("Nothing", the default for every organization) and turns the view on at
  Scores and criteria; once it is on, choose Scores and criteria or Scores, criteria and evidence. Choosing evidence opens a confirmation that says what team leads will see; **Share evidence** stays off until
  you tick "I confirm our people have been told and we may use call content for coaching.", and Cancel keeps the level
  as it was. Going down to scores or Nothing needs no confirmation. Turning the view on needs a plan with the Team tab;
  without it only Nothing (and going down) can be chosen, and the page says so. A member who opens the page from the
  search sees "Only team leads, admins, owners and C-level can change this." The page reads the settings from Pacenote's
  server when it opens, the server checks every change again and records who made it, and this Mac follows the new
  level at once. The same controls are in the console. Until the owner sets it up, Home shows the owner "Call analysis
  is available. Set it up" with **Set up...** (opens this page) and **Not now** (hides it for that organization on this
  Mac).
- **Analyse again, runs, delete.** **Analyse again with...** lists the six standards: your teams' first, the call's
  current one marked with where it came from, and every other one labelled "For me only". Each run is one more
  request to your AI. With two runs or more, **Analyses of this call** switches between them (up to 5 are kept).
  **Delete analysis** removes every run of the call after a confirmation (from this Mac, or from the call's files on
  the Pacenote server for a project kept there); the call itself stays. A copy
  shared with your team lead is then removed from Pacenote's server at the next sync.
- **Who sees it.** A line under the analysis says who else sees it. "Only you see this analysis." while your
  organization's lead view of call analysis is off (the default for every organization), in your personal space, for a
  private call, a call of a project that does not sync to Pacenote's server, a call deleted from the server (here or on
  another device), a "For me only" run and an older run than
  the call's latest one with its standard. Then nothing of it is shared through Pacenote's server: the transcript goes only to
  your own AI, as for the call notes, and the runs stay in the call's `.work/` folder
  (`<call>.analysis.json`; for a project kept on the Pacenote server that folder goes with the call's files, encrypted,
  and only you can open it, never your lead). When an owner, admin or C-level turns the lead view on, the line says "Your team lead sees
  the score and the criteria, never quotes or explanations." If they also turn on evidence, Home and each call page
  show a notice of it with **Got it**; once you click it, a call made after the switch says "Your team lead sees the
  score, the criteria, the quotes, the explanations and the suggested phrases." Until you click it, and for projects
  that keep call text on this Mac, your calls share scores only. A new switch to evidence shows the notice again.
- **What reaches Pacenote's server (PB-15).** Nothing while the **Lead's view of call analysis** is "Nothing". At
  "Scores and criteria" the sync of a call that is not private sends its latest run with the call's team standard:
  the standard and where it came from, the run's time, the state, the percent, and for each criterion its level, the
  times of its quotes and a code. At "Scores, criteria and evidence" a qualifying call (made after evidence was turned
  on, the notice confirmed with **Got it**, a project that allows its call text to your AI) also sends each
  criterion's explanation (at most 3 sentences and 400 characters), up to 2 quotes of at most 20 words each with their
  times, and the suggested phrase (at most 25 words); any other call sends scores and criteria only, and your lead
  sees "Scores only for this call". At no level does it send the transcript, the analysis's summary, "What went well",
  "Say differently next time", a name or a hard flag. Quotes and explanations can hold what other people on the call
  said. Your team lead (and C-level on Enterprise) sees it in the Team tab (section 14.1z5): the call row, the
  colleague's Analysis tab and "Average score by person", never as a rank; each time they open the analysis of a call
  it is a line in your **Who viewed my calls**. Making the call private or **Delete analysis** removes the server copy
  at the next sync, and the server also removes it from a call made private. When the view goes to "Nothing" the
  server stops showing it at once and removes the organization's copies within 24 hours; when it goes down from
  evidence to scores, the text goes within 24 hours and the numbers stay. Turning evidence on again starts from that
  day, so text of earlier calls never comes back. This needs a server with call analysis; an older server skips the
  part and the rest of the call syncs as before. Whether call content may be used for coaching is the employer's
  decision: the confirmation for evidence asks the person who turns it on to confirm that people were told. The
  privacy policy (PRIVACY.md) says the same.
- **Quality.** The analysis is checked against a human-written key on 12 synthetic calls before release:
  docs/en/bench/call-analysis-replay.md.

### 14.1z18 The Questions tab: threads (0.30.0, beta)

- **Where.** The tips window has a **Questions** tab next to Transcript, On me and Meeting Sheet, with a count of the questions
  still being searched. Inside it, every question is its own thread, shown as a numbered chip (**1**, **2**, **3**) with
  the question and its status in the tooltip: Preliminary, Searching, Found, Not found, Needs a detail, Search failed or
  Spend limit. **+** after the chips opens a new question with an empty field; the tab always has a field, so a first
  question can be typed right there. In a narrow window the tabs and the chips scroll sideways with the mouse wheel.
- **Ask without waiting.** The field next to HELP NOW and the field in the compact card under the camera both start a
  new thread and do not block: type the next question at once. The answer does not go into the tip feed any more. The
  feed shows one thin line, "Answer in the Questions tab", and the tab carries a mark when a thread got an answer while
  you were looking at another tab.
- **Preliminary, then final.** A quick answer from the tips model appears first and is marked **preliminary**. The
  search then replaces it. If the search disagrees with the quick answer, the thread says what changed (**Updated**, with what it
  was and what it is now) instead of leaving two answers that contradict each other. If the search breaks off, the
  thread says **Search failed**, not "not found", and marks the preliminary answer as unchecked: ask again in a moment.
- **What an answer holds.** A short answer; what to say, in the language of the call; details without the four-line
  limit of a tip; facts with dates and owners; and sources. A source is a file in your project folder, a Notion page or a
  web address; one click opens it, and a quote shows why it was used. Only web addresses and files inside your project
  folders open.
- **Follow-ups.** The field inside a thread takes follow-ups such as "more detail", "and the price?" or "say it for
  Mike". The thread remembers its earlier steps. A vague question gets the status "needs a detail" with two or three
  options to pick from.
- **Where it searches.** The whole project folder (including past calls and the local Notion copy), the folders you
  added to the project and the web. Files named like secrets, private keys and certificates, hidden files and folders,
  folders listed in `.livetipsignore` and another client's files are never read. Jira and Slack are not searched in this version.
- **Which AI.** The search uses the way and the model you chose for preparation (Settings > AI > Preparation), not the
  model of the tips. The quick preliminary answer stays on the tips model. With a ChatGPT account (Codex) the model is
  fixed by Codex, and the thread says so.
- **A local model that is not running.** If the preparation way is a model on this computer (Ollama) and it cannot be
  reached, the search tries the next way that is switched on in Settings > AI (the order you set there). The search's
  record keeps which way it switched to and that it switched from the local model; the tips window does not show this
  yet. If only the local model is switched on, the search never
  goes to an API: the thread says **Search failed** and you can ask again once the local model runs. A model that is
  running but gives a bad answer or times out is not switched.
- **Cost.** There is no limit on the number of questions in a call. Only the spending limit from Settings applies; when
  it is reached the thread shows **Spend limit** and the search stops. Threads have their own workers, so the automatic searches of the call are
  not slowed down and do not use up the threads.
- **Web search.** On by default; switch it off in Settings > AI > Questions during a call. With your own API key the
  web query is cut to 120 characters. With Claude Code or Codex on your account the model searches the web inside its
  session, which already holds the recent lines of the call, and the app does not limit those queries. The model is
  told to use only a few keywords of the question, but the app does not check that. See PRIVACY.md.
- **After the call.** Every thread goes into the notes of the call: the question, the final answer and the sources, in
  the **Questions during the call** section of the call page, of Copy and Export and of the Notion page. A question
  without an answer says why: not found in the sources, needs a detail (with the options), the search failed, the
  spend limit stopped the search, or no answer before the call ended. The preliminary answer is never written there,
  and a source the search may not read (a secret, a private key, a hidden or ignored folder, another client's file) is
  never listed. **On me** is
  unchanged: your promises still come from the summary of the meeting.

### 14.1z19 Ask about Pacenote in Help and About (0.30.0, beta)

- **Where.** Settings > Help and Settings > About have the field **Ask about Pacenote**: type how something works, for
  example "how do I turn on follow-up emails?", or what to do to reach a result that needs several features. Follow-up
  questions work in the same conversation; **Clear** empties it.
- **Any language.** Write in any language. The answer comes in the language of your question, whatever the language
  of the interface. This guide is written in English and is the source: Pacenote reads the English text and answers
  from it in your language. **Read in the docs** opens the Ukrainian guide for an answer in Ukrainian and the English
  guide for any other language.
- **How it answers.** Two steps. First the AI looks at a short map of this guide and of the built-in help cards and
  chooses the sections that bear on your question, also from different releases. Then it answers only from those
  sections, in a shape that fits the question: a setting says what it is and where; a task is a list of steps, **Set up
  once** and **Before each call**; a choice lists the options and recommends one; a problem lists likely causes and what
  to check. A question that has nothing to do with Pacenote gets one line saying so.
- **What you get.** A short answer in plain words. **Open: ...** buttons jump to the setting. A **partial** answer
  says what the guide does cover and then lists **What I could not find**, so you see where the gap is.
- **Without AI.** When no AI is connected, you get the matching built-in help card (in the language of the interface)
  instead, never a raw piece of the docs. It says so under the answer. If no card fits, Pacenote says the answer is not
  available right now and offers **Write to support**; it does not claim the guide has no answer. The built-in help
  comes with Pacenote's components: when they are not installed, it says so, with **Install components**.
- **Which AI and what is sent.** The AI chosen for preparation answers. What is sent: your question (cut to 600
  characters), the last two questions and answers of this conversation, the map of the public guide and the help cards,
  and the sections and cards chosen for the answer. Nothing from your calls, projects, people, files or settings values.
- **When the help has no answer.** Pacenote says so and offers **Write to support**: a draft email to the support
  address with your question and the version of Pacenote already filled in. You send it from your own mail app; the app
  sends nothing by itself.
- **Help gaps.** When Help improve Pacenote is on (Settings > General > Privacy), a question the help could not answer,
  or answered only in part (a partial answer: the guide gave some of it), sends the author only the id of the nearest help card (or
  "none") and a short hash. The words of your question stay on your Mac, and the hash cannot be turned back into text.
  With the setting off, nothing is sent. A question that was not answered because no AI was available, or because the
  AI failed, records no gap at all: nothing read it, so nothing says the guide lacks it. Whatever the setting, the words
  of a question the help could not answer, or answered in part, are kept in a small local file in Pacenote's data
  folder on your Mac (`help/docs-gaps.jsonl`, each question cut to 400 characters, older ones dropped once the file
  passes about 256 KB); it is never sent, and you can delete it.

### 14.1z20 Delete a call everywhere (PB-6, beta)

- **Where.** **Delete call…** in a call page's `...` menu and in the menu of a call on Home, in Past calls and in the
  Volya lists, next to **Hide here**. Hide here stays the quick way to take a call out of Pacenote's lists only (no
  file and no copy elsewhere is touched); **Delete from server…** stays for the server copy alone.
- **The sheet.** It lists only the places where this call has a copy, each with its own tick: **Pacenote (lists,
  search, project memory)**; **Files on this Mac** with their count and size, moved to the Trash (ticking it also
  ticks Pacenote); the **Notion page** (moved to Notion's trash) or, when Pacenote wrote into a page of yours,
  **Pacenote's section on the Notion page** (the page itself stays); the **HubSpot call activity**; the **Copy on the
  Pacenote server**. Pacenote, the files and the server copy are ticked by default; Notion and HubSpot need your tick.
  You may tick only Notion or only HubSpot and keep the call in Pacenote. A place that has a copy but cannot be reached
  now (Notion or HubSpot not connected, HubSpot connected to another portal, signed out or signed in to a different
  account) is shown greyed out with the reason and a link to the right Settings tab, never hidden, so you know a copy
  remains.
  The Notion page of a call written before this version cannot be confirmed as the call's own page: its row offers
  Open in Notion, and you delete it there. Nothing is deleted until you press **Delete**; Cancel is the default.
- **Made from this call.** Under the places the sheet lists, by name, what Pacenote created from the call: decision
  and risk pages in Notion; tasks, notes, the Meeting and contacts in HubSpot (older entries by type and date; the first
  10, then "and N more"). One box per system, **Also delete what this call made in Notion** and **Also delete what this
  call made in HubSpot**, off by default; with the box off the sheet says "These stay in Notion." (or HubSpot). Contacts
  may be linked to other calls and deals: delete them only if they were made by mistake. A HubSpot task, note or
  contact changed in HubSpot since Pacenote wrote it is not deleted: its row fails with Open in HubSpot. Never deleted
  here: HubSpot companies, leads, deal changes and the logged email, a Meeting you picked, Notion tasks made from your
  commitments, and the recording and transcript in Google Drive.
- **When the call is busy.** During a live call, while its meeting notes are made, or while its Notion page, a sync
  or a HubSpot update of it is running, the sheet says "This call is still being written (...). Try again in a
  minute." and deletes nothing.
- **Result.** One row per place and per item: Deleted, Already gone, Failed with the reason, or Not run. Places in
  Notion, HubSpot and on the server go first, the files on this Mac last, and one failure does not stop the rest.
  **Retry** runs only what failed (also when the files are already in the Trash); **Stop retrying** gives up on the
  rest; **Done** closes. A Notion page Pacenote can no longer open is Failed, not Already gone, because it may only
  have lost access to it.
- **Trash and Put Back.** The files stay in the Trash until you empty it. On a disk with no Trash the row fails and
  nothing is erased instead. Putting the files back from the Trash does not bring the call back: it stays out of the
  lists, search, project memory, sync and both integrations. Notion and HubSpot may keep what was deleted in their own
  trash for a while.
- **Not sent again.** Pacenote remembers on this Mac which places a call was deleted from and never writes it there
  again by itself: no new Notion page, HubSpot activity, server copy or Drive upload, and no new decision or risk pages,
  tasks or contacts when you deleted those. After the files are deleted, nothing of that call is sent anywhere by
  itself. When you start such a write by hand, Pacenote first asks "This call was deleted from Notion on (date). Send
  it again?"; only **Send again** lets that one place get the call again.
- **Your data.** Deleting sends Notion, HubSpot and the Pacenote server only the ids of what is deleted, never the
  transcript. The list of deleted calls (`deleted-calls.json`: the call's key, which holds its date and a short form
  of its title, the places, the dates and the remote ids) is kept for good, so the call is never sent again. The list
  of deletions to retry (`delete-journal.json`: the ids, the call's title and the names of the items made from it) is
  cleared when nothing is left to retry. Both stay in the app's folder on this Mac and are never sent; logs name a
  call by a short tag, never by its title. See [PRIVACY](../../PRIVACY.md).
- **A project kept on the Pacenote server.** There the server holds the original of the call's files, so deleting it
  there deletes the call for good (a read-only copy in the project folder, if the project has one, is removed with
  it), and the sheet shows what exists and offers Export first. The call disappears from your account at once; its files are removed from the storage and its backups within 30 days. Your
  own files in your project folders are not touched.
  The server step deletes every saved version of the call's files there too: the transcript, the notes, the Meeting Sheet,
  the recordings and the archive of its service files. Only files whose names start with this call's date, time and
  title are taken, so another call of the same day, a preparation and the project's own files stay. While it runs,
  no upload of the project starts. If the list of files cannot be read in full, a file cannot be deleted, or the
  Pacenote server does not answer in time, the row says so and Retry finishes the job later, also after the call
  itself is gone and its files on this Mac are in the Trash.

### 14.1z21 Apps that use your AI routes: Settings > Account > Apps (PB-162, beta, Mac)

An app you make or use, such as the phone app, can ask a question through your Pacenote. The question runs on this Mac,
on a route you already set up in Settings > AI. Everything here is **off until you turn it on**. The screen is in
Settings > Account > Advanced > Apps. The first time you open it, one window explains what leaves the computer: the
question and the answer travel through the Pacenote server encrypted, so the server cannot read them, and this Mac passes
the question to the provider of the route that answers. The window comes up once.

- **Let apps use my AI routes.** The main switch, off by default. Turning it on also tells the Pacenote server, which
  relays nothing for a person whose switch is off. If your organization turned the feature off, the switch says so and
  stays off. Turning it off stops the next ask at once.
- **The link to the server.** While the switch is on, you are signed in and the Mac is awake, Pacenote keeps one
  connection to the Pacenote server for your apps' asks (a separate background process, never the one of your call).
  Turning the switch off, signing out, another account, sleep and quitting close it within 5 seconds; waking up opens
  it again, and if it drops it comes back after a short pause that grows up to a minute. One line under the switch
  says whether it is connected. It starts after you make your first app token, and when it would first need the
  Keychain during a call it waits for the call to end, so no Keychain prompt comes up in a call. If the server ends it
  (the switch is off there, or another copy of Pacenote on this Mac took over), it stays off until you turn the switch
  off and on. Keys and the sign-in token reach that process only through a private pipe from the app, never a file.
  For now only your Claude key can be used by apps (with "Apps may use my API keys" on); OpenAI and Gemini keys are
  not offered to apps yet.
- **Your plan accounts.** One switch each for your Claude account (Claude Code) and your ChatGPT account (Codex), both off
  by default. A plan route runs on this Mac through the official command line tool you signed in to. Pacenote never reads,
  copies or sends that sign-in. Apps use your plan limits only for asks you make from your own apps with a token you made,
  and you stay within your provider's terms. A switch is greyed out when the version you run does not offer that route.
  There is no switch for Gemini: a Google account is not offered to apps, and Gemini works with an API key.
- **Apps may use my API keys.** Off by default. An app can switch to a route that costs money only when this is on, its
  ask says so, and its token has a monthly ceiling above $0.
- **App tokens.** Make a token with a name (Touch ID or your Mac password confirms it). The token string is shown once, in a
  window, with a Copy button: paste it into your app. It is not saved anywhere and cannot be shown again. For each token you
  choose the routes it may use and its **monthly ceiling in USD** for key routes (0 means it spends no money, and a key
  route can be ticked only with a ceiling above 0). A new token may use the model on this Mac only. Revoke deletes the
  token's key on this Mac first and then tells the server; if the server cannot be reached the token is already dead here,
  you see a note and press Revoke again.
- **Your key spending limit.** The monthly limits you set for your Claude, OpenAI and Gemini keys count what **this Mac**
  spends. Another computer using the same key has its own limit.
- **Asks in the last 24 hours.** Time, token, route, result, tokens and cost of each ask. Never the text of a question or
  an answer.
- **Daily number of asks.** Each token may make up to 500 asks in the last 24 hours. The next ask is answered with a daily limit and the time a place frees up; a retry of an ask this
  Mac already knows is not counted. For now the Pacenote phone page shows this answer as "Your Mac could not answer";
  when the server itself limits asks, the phone shows "Too many questions at once".

In Settings > Usage, when apps are in use, **Clear holds** removes the small holds an ask puts on your monthly limit while it
runs. A crash can leave a hold that otherwise stays until the month ends; clear holds only when no ask is running.
This screen holds your choices and your tokens on this Mac, in `state/apps-settings.json` (switches, route names and a
dollar ceiling per token id; never a token, a key or any text).

### 14.2 After the call: the meeting page in Notion

After every call the app writes full call notes next to the transcript (`<call>.notes.md` in the
project's `live/` folder), with or without Notion; later preparations read them. With **Settings >
Integrations > Notion > Meeting pages > Write a meeting page after each call** on, it also writes the
wrap-up into Notion by itself when you end the call. You can also send the last call later from the
menu bar: **Send last call to Notion**.

If Pacenote quits during a call, or quits or crashes after End call and before the notes are written, the next
start writes them (since PB-377): once the transcript is complete, one call at a time and never during a live call, with the
project's AI permission and After the call way as they are then. A project with the AI off gets no
notes; with no After the call way, or while the project folder is not there (a disk not mounted yet), they wait
for a later start. A failed try is repeated at the next start, at most 3 times; then the call page says so
and **Make meeting notes** writes them. The same holds for a continued call and for a call whose recorder was
lost. A call of a project kept on the Pacenote server alone stays on this Mac until its notes are written, and the
notes then go to the server with the call. Calls that ended before this version are left as they are.
A call has one notes run at a time, also across a restart: when a run from before the quit still writes them, the next
start waits for it instead of asking the AI again, and **Make meeting notes** and Rewrite notes say that the notes are
being written. A call with no line in its finished transcript gets no notes.

1. The page carries the call's Meeting notes (14.1t): Summary, What happened, decisions, action items, open
   questions, risks and topics. Decisions, action items and risks are the call page's own lists, word for word (your
   edits on the call page included). Since PB-127 this step asks no AI at all and costs nothing: the page is written
   through the Notion API only (it needs the Notion token, not an AI for After the call), and its title is the meeting's name plus the topic from the notes ("Weekly sync:
   Release plan"). When the notes are still being written, the page is written at once with the transcript and the
   line "The meeting notes are being written"; the notes replace that line when they are ready. If the app quit or
   updated first, or Notion refused the write, the app tries again after its next launch. **Regenerate** and a new
   page after a move to another project write the same tasks as the call page, and get no AI keys. When the notes
   failed, the page says so, and **Make meeting notes** on the call page writes them and updates the page.
   Each AI request after the call goes to the spend ledger with the call's tag (a short hash, never its name), and
   once the notes are on the page, `logs/app.log` gives the call's count by step, for example
   `ai_calls=3 (after_notes 3)` for a short call (its notes, their merge and the Meeting notes). The count stays on
   the Mac.
2. The app looks for this meeting's page in the Meetings database (one for all projects, chosen in
   Settings > Integrations > Notion > Databases): a page whose `Date` is
   within 20 minutes of the call start (a Notion AI Meeting Notes page created from the calendar
   counts).
3. Found: it appends a **Pacenote** section to that page. Not found: it creates a new page with
   the project set in the page's project property (a relation from the project config, or the
   project's name as a select or text) and a real date mention in the title, like the skill.
4. The transcript goes into a child page of the meeting page ("Transcript (Pacenote) · <call>"), one line per paragraph; the file itself is not moved (in the project's `live/` folder, or on the Pacenote server for a project kept there).

What it needs:

- Notion connected in **Settings > Integrations > Notion**: **Connect with Notion** (14.1z14), or an internal
  integration key from [notion.so/profile/integrations](https://www.notion.so/profile/integrations) under
  **Use an integration key instead**, with access to the Meetings database;
- the Meetings database chosen in **Settings > Integrations > Notion > Databases** (or, when none is
  chosen there, `meetings_db` from the project config, section 4, step 7).

Only the transcript text goes to the AI (for the notes) and Notion; audio is never sent to an AI. For a project kept
on this Mac only, the audio stays on this Mac (unless you upload a recording to your own Google Drive); for a project kept on the Pacenote server, a call recording (14.1s), if
you made one, goes to the server encrypted. A finished
write shows a notice with **Open in Notion** (section 14.1z13). If the skill already wrote a page for the same
meeting, the app adds its section to that page instead of creating a second one.

### 14.3 The app and the skill on the same call

You can run both on one call, for a fair comparison or as a backup. The app records with its
own recorder in its own app folder and names its files `<call>.app.*`
(`2026-10-22-1500-team-daily.app.md`), so the two never share a transcript, control or state
files. Both run Whisper and the local embeddings, so expect about twice the CPU and memory and
a slower Mac for the first minutes, while both update the local index (a workspace folder shared
with the skill is indexed once; the second copy waits for the lock). Compare afterwards:

```bash
python -m livetips_m0.report <app folder>/runs/<call>.app --calls-root <project folder>/live
python -m livetips_m0.judge --config <cfg.json> --md <project folder>/live/<call>.md \
  --run <app folder>/runs/<call>.app --out <app folder>/runs/judge-<call>
```

`report` gives the tip count, latency and cost of each side; `judge` is a blind quality judge
that scores every tip of both sides 1 to 5 without knowing which side wrote it.

**Quality numbers of every call (PB-91).** After every call the app writes `<call>.app.quality.json` (in `.work/`)
from the call's own files, with no AI and no network, in the background once the tips engine has ended (the notes
never wait for it). `local` holds: tips shown and by kind, retracted; lag from the trigger line to the moment the card
first appeared (its short first line when the tip comes in two steps, not the full tip; p50, p90, late = over 20 s,
capped at 600 s) for every card and, as `tip_lag_*`, for the tips the engine offered
from a trigger line only (tips, 📌 fact cards and answers, not answers to your typed questions or to HELP NOW; the speech, the wrap-up and HELP NOW carry their own time as the trigger); topics and repeats over
those tips (a tip whose topic the engine counts as the same as an earlier tip's, `repeats_per_topic`); your ratings (the last per card: used, partly, not useful), pinned and
hidden cards, the questions you typed (not Shorter, which is counted apart as `shorter`, and not the app's own "refresh context"), HELP NOW; questions to you (`asks`, open at the end, and not heard because the mic
was muted). `call` holds the lines, the other side's lines, the muted seconds, the minutes, the call type and the
preparation. The file stays with the call and moves with it: call sync does not send it for a project kept on this Mac only, and
for a project kept on the Pacenote server it goes with the call's other working files in `.work/`, encrypted, owner only. Its numbers go with
product analytics as `call_quality` (PB-93, above) only once the file is final, which needs the call's scoring
decision from the judge step (CQ3); until then nothing from it is sent. To measure a saved or replayed call the same
way:

```bash
python -m livetips_m0.quality --md <project folder>/live/<date>-<title>/<call>.app.md [--write]
```

A rerun with `--write` keeps the minutes, call type and Meeting Sheet (`.brief.md` and `.sheet.json`) the app wrote at the call's end. Thresholds:
`rules/quality.yaml > local`. The scoring by an AI judge (CQ3) comes in a later step.

### 14.4 Shortcuts

- **Control-Option-H**: HELP NOW, also when the meeting app has the focus.
- **Control-Option-P**: pause or resume tips.
- **Control-Option-M**: your microphone off or on (the app).
- **Control-Option-L**: proactive tips on or off (the app, since 0.8.1).
- **Control-Option-S**: presentation mode on or off (the app, since 0.8.5).
- **Control-Option-Left / Right**: the previous or the next slide, and **Control-Option-=**: +30 s on
  the slide (the app, only while presenting, so they never take the keys from a window manager).
- **Option-Command-T**: always on top, while the call window is in front (the app, since 0.8.6; fixed).

In the app the tips window has three icon buttons in its top bar, after On me: the microphone
(crossed out in red when it is off), pause (on pause it turns into a Resume button, and the
recording dot and the timer turn grey) and a bulb for proactive tips (tinted blue when they are
on). Each tooltip shows the shortcut; screen readers get the button's name and whether it is
pressed. HELP and pause are also in the menu bar menu during a call, with the shortcut next to
them, and **Settings > General > During calls > Shortcuts** lists them all and lets you change every one except
Option-Command-T. The skill's
tips window (live-transcriber) has HELP and pause since 2026-10-22; when both run, the one
started first owns them.
### 14.5 How the tips engine decides (since 0.5.1)

Built from a review of 41 recorded calls (2026-10-23): most weak tips were not slow, they were
late (the PM had already answered), repeated, or carried a number nobody had said.

1. **Local signals first.** A line that names the PM in the vocative with a question or a
   request, a question in the second person, a new request or the PM's own commitment goes
   straight to the tip model. A name in the third person ("as Mike said", "Mike will check")
   never counts as an address. Other questions and name mentions run classify and the tip
   in parallel; classify can only veto.
2. **The gist is shown first.** The first line of the tip appears as soon as the model has
   written it (about 1 s before the full tip); the full tip replaces it in place. If the
   model then decides to skip, the line disappears.
3. **Still open?** Before anything is shown, the engine re-reads the lines since the trigger:
   the PM has answered (two lines or one long one), the talk moved on (three other lines),
   or the tip's numbers were said aloud, and the tip is dropped as stale.
4. **Numbers only from sources.** A number in a tip must exist in the Meeting Sheet, the fact book,
   the cards or the transcript so far; otherwise that line is dropped and a phrase with an
   unseen number is not shown. Facts marked unverified are never stated.
5. **What is new.** The model must name what in the tip was not said aloud yet; "tips_given"
   in the state carries the numbers already shown, so the same figure is not repeated.
6. **Presentation.** While the meeting type is Presentation, keyword facts and question
   cards appear only on explicit questions, so the PM's own block stays quiet; only red tips
   pass while the PM leads the talk (above 55% of the words in the last 2 minutes).
7. **Shorter segments.** The recorder closes a segment after 6 s on a 0.35 s pause and at
   9 s at the latest (12 s before), so a question reaches the engine a few seconds earlier.

The skill's rules got the same changes in words (`SKILL.md` "Still open?", "A name is not an
address", `references/sweep.md`, `references/presentation.md`).

**Since 0.5.2:**

8. **Meeting types in code.** Interview: Observer gets each question verbatim with what a strong
   answer holds and nothing after the answer; Interviewer gets one "Clarify" per long
   answer and one more for every 150 words the answer goes on (short "mhm" lines do not count as
   the question, see 14.1l); Coach gets a red answer to every question and "no numbers now" on money, dates and
   scope. Team calls: at most 12 tips an hour, no info level. Presentation: no pacing tips from
   the model; once the Q&A starts (the PM's share falls below 40%), questions go straight to a tip.
9. **The last calls in the context.** `lt digest <project> --days 7` lists the questions asked to
   the PM with the answers, the PM's promises, what was typed in the window and the action items
   of the last calls; the app adds it to the call context and the skill's prep turns it into
   facts. The engine runs it at the same time as the project search (`lt search`), from the
   moment the call starts, so the context is ready after the slower of the two (PB-174).
10. **Presentation tracker.** Now / Next follows keywords weighted by how rare they are across
   sections, prefers the current and the next section, moves back only on two matches, uses the
   planned time per slide, and follows a colleague's sections. `slides.json` may hold `qa` per
   slide: a question in the Q&A gets the prepared answer locally in about a second. A red card
   with the PM's entry line appears before the PM's next slide, and one time line ("⏱ 18:00 з
   40:00 · behind 2 min") replaces the red timing cards.
11. **Rated on some calls (PB-92).** Settings > General > Privacy > "Rate tips on some calls" (on by default, works
   only with Help improve Pacenote on) replaces the developer switch "Rate tips after each call". After a call ends and
   its after-call jobs are done, the judge v2 (`livetips_m0.quality_judge`, rules in `rules/quality.yaml`) decides
   whether the call is scored: a prepared call (a chosen, automatic or late Meeting Sheet) of at least 10 minutes, with at
   least 3 tips shown (of the scored kinds tip, fact, answer; else `few_tips`), 60 transcript lines, 20 lines of the other side and less than 30% muted, at most 1 call a day
   and 3 in 7 days. It runs only on the After the call AI saved in Settings > AI, never another AI and never the
   model on this Mac; an AI that is out or whose key was rejected, economy mode, or a provider at its alert share
   skips the call. It scores up to 20 shown tips (tip, fact, answer) blind against the transcript around each one
   (useful 1 to 5, on time, correct by the transcript with `wrong_fact` when it is contradicted, concrete,
   repeated, a reason code) and asks once for missed moments (where a tip was needed and none came, checked against
   every card shown in the call; call picture updates, consent and other rows that are not cards never count as
   shown tips). An AI that fails during the run (a rejected key, no credit, or two errors in a row)
   ends it at once, `failed` or `partial` with the scores so far, and is not retried. Budget guard on
   key routes: an estimate before the first request ($0.15 a call; fewer tips when it does not fit, the missed
   moments pass dropped first), $1.00 a month of judge spend from the Usage ledger, and a stop with the scores kept
   when a cap is reached during the run; an unpriced model does not run. A call that starts stops the judge, which
   comes back once after that call; turning off the switch or Help improve Pacenote stops it at once. Everything,
   including the reason a call was skipped (`why`), goes into `<call>.quality.json` next to the call, and the scores
   are not shown in the app. Until the v1/v2 replay on recorded calls (spec 4.5) turns `judge.send_scores` on, every
   run is written with `send` false (`send_held: not_validated`) and the scores are not sent to analytics; after that
   only the scores as numbers and codes go to Pacenote's analytics (PB-93, 14.1z10). The file itself stays with the
   call (section 11). A malformed answer counts as one error; an
   unexpected failure ends the run `failed`, never left `running`. Every call with a
   `<call>.quality.json` ends with a final state there, so its call quality event (PB-93) goes once: a project with the AI off is written as skipped
   (`no_route`, no request); a failure before the first request ends `failed`; and 2 minutes after launch the calls
   of the last 14 days that a quit app left waiting go back to the queue with their real end time
   (`quality_judge --leftover`), where those older than 24 h are skipped as `expired` and a run the quit cut off ends `partial` (with the
   scores so far) or `failed`, never sent.
   **Every call of the owner's Mac (PB-257).** With the hidden defaults key `qualityEveryCall` on (no switch in the app;
   turn it on with `defaults write <bundle id> qualityEveryCall -bool YES`, the bundle id of
   `app/variants/pacenote.json`),
   the app passes `--owner` and the rules of `rules/quality.yaml > owner` apply: every call of 5 minutes or more is
   judged, with or without a Meeting Sheet, from 40 transcript lines (few tips, few lines, one-sided and muted calls are still
   skipped). A rehearsal (its
   title starts or ends with "rehearsal") is never judged and never takes a cap slot, whatever call type the app sent.
   A call over the day or week cap is not skipped: it waits (`queued_for: night`, no cap slot), the app reads the queue
   again at 01:05 and the judge runs it between 01:00 and 06:00 local time, with $0.15 a call, $1.00 a night and $10.00
   a month on key routes; a call that does not fit tonight's cap waits for the next night, one older than 72 h is
   closed as `expired`. Every night run adds a row to `state/quality-night.jsonl` (state, requests, cost, estimate,
   the cap) and one line to `logs/judge.log`, numbers only. After every call, `livetips_m0.quality --said` asks the
   built-in bge-m3 server on 127.0.0.1 which of the engine's tips the PM said within 60 s (cosine of the tip's phrase or
   gist with each line of the PM at or above `local.said.min_similarity`, a proposed 0.75 not measured yet) and writes
   `local.said` and `local.used_any` (the engine's tips rated used or said, each tip once, never more than
   `local.tip_cards`); a server that is down writes `said_status: unavailable`,
   never a zero, and `local.used` stays the PM's own ratings. Each leftovers pass (at launch and at night) writes
   `state/quality-weekly.json`: per call type over 7 days the calls, the judged calls, the useful average (weighted by
   judged tips, the current rubric version only), the repeat share and the used share, plus a one-line text for the
   owner's digest (`python -m livetips_m0.quality_weekly --state-dir <state> <live folders>` prints it).
12. **The speech first.** When the prep has the PM's speech ("Your speech" in the Meeting Sheet), the app
   shows it as the first card the moment the engine starts, without a model call, as the skill does.
13. **Questions to anyone (0.5.3).** A question asked to anyone on the call gets a tip when the
   Meeting Sheet, the facts, the cards or the project's Current State hold an answer the PM could give or
   add: on a team sync the PM is often expected to answer a question put to someone else. Settings >
   AI > "Answer questions to anyone, not only to me" (on by default); off restores the old rule
   (only questions to the PM by name). No tip ever predicts the PM's turn ("your turn", "pause, you
   can start"): the PM starts on their own.
14. **Current State of the workspace.** A call started on a workspace (a PM sync about several
   projects) reads the Current State pages of the member projects (`_notion/current-state.md`).
   The workspace's calls live in the same folder as the skill's: `<Workspace>/<Workspace> General`
   when it exists, or the folder a `<Workspace>/live` link points to.
15. **Call ended, visibly.** After End call the button turns into "Ended ✓", the window gets a
   closing card with the transcript file and its line count, and the menu shows "✓ Call ended
   HH:MM · transcript saved (N lines)". Close the window only after that.
16. **No audio, said aloud.** Before each call the app checks that the recorder's audio helper
   starts and reinstalls it once if macOS blocks it (after an update a binary overwritten in place
   is killed at launch). If the helper still fails during a call, the window shows a red "not
   recording" card within 30 s and the menu says so: end the call and start again. A helper that
   does not answer within 4 s counts as failed too (macOS may hold a downloaded helper until you
   approve it): the call does not start, and the message says to open System Settings > Privacy &
   Security > Open Anyway.
   Since 0.32.0 the message names the cause and what to do for it: a helper built for a newer macOS (update macOS or install the build for your macOS; Setup again cannot help), a signature macOS refused (reinstall a fresh copy), a permission, or an unknown cause, each with Copy diagnostics: a button right under the message on Home, in the call form, on the call's page, in the Meeting Sheet and in the menu bar notice (it is also in Settings > About). The first onboarding screen runs the same check (macOS 14.4 or newer, Apple Silicon, the minimum macOS of the bundled helper, read from the file without starting it) before any component installs.
17. **Preparation by hand (0.5.4).** Start call shows "Preparation": the newest Cowork prep made
   for this call title (the file name or the title in the Meeting Sheet heading). "Use preparation" lists
   every prep of the project's live folder from the last 14 days, so a prep saved under another name
   can be picked by hand.
18. **Ukrainian and English by default.** Any languages Whisper knows can be picked for a call, five at most; the first
   one is the main one. A project whose client language is English starts with English first.
19. **Search the project folder.** The folder button in the ask field (or "find:" at the start):
   Claude turns the question into a few searches, reads the best passages from the project's files
   (by meaning with Local AI on, by words otherwise) and answers with the file names in 10-30 s.
20. **Transcript next to the tips.** The lines button in the top bar opens the live transcript in a
   split pane (the window grows like it does for slide cards), with speaker names and "Follow".
21. **Speakers: short names and memory.** Names are shown as first name + initial ("Alex M."). The
   names used on a meeting series (project + call title) are remembered; on the next call of the
   series a voice that matches one of them well is named by itself. "Clear speakers" (in the
   transcript pane and the speaker popover, two clicks) removes the names of this call and forgets
   the series.
22. **How it works.** How Pacenote works (since 0.8 in the Help menu and in the menu bar's Help and
   About, no longer in Settings): what runs on the Mac, what Claude gets and when, and what to expect.
23. **Start call layout.** Project, Title, Date and time (today, the next full hour; it goes into
   the Cowork request), then the folder and team line. Call context starts as a template (goal,
   participants, open questions, where to look); empty template lines are not sent. Names after
   "Учасники:" / "Participants:" are the only names the speaker cards offer; anyone else is typed.
24. **Fix a speaker from the transcript.** Click the speaker of a line in the transcript pane: give
   the line to another speaker or a typed name, or rename that speaker in every line.
25. **Voice library scopes.** Settings > AI > Speakers: the menu next to each person moves the
   voice to the team (every project), a whole workspace (all its projects) or one project.
26. **The call picture (0.5.4, after the 26.10 review).** A fast model keeps a running picture of the
   call every ~10 s: the topic and whose it is, open questions and requests to you (also "Alex will
   check" said in the third person), what you took on, decisions, and which speech points you already
   said. The window shows it as a status line ("👂 topic · who · yours / not yours"), an "On me" panel
   (open asks in red, your actions with dates), and the speech card with said points struck through;
   when you are asked for your update the speech opens on top ("Your turn"). A new open ask to you that
   no tip covered gets one red tip. That tip starts as soon as the picture's asks are written (PB-174), not after
   the whole picture: on a sales call the rest of the picture takes several more seconds. A picture started early by a
   question to the room or to you does not restart the ~10 s, so an ask said right after it is not held back; such a
   question said within 3 s of the last picture gets its picture 3 s after it, also when nobody speaks after it.
27. **Less noise.** Heard-question lines and unasked fact cards are no longer shown in the stream (facts
   stay in the field search); a prepared card shows once in 10 minutes and not on someone else's topic;
   "Fix it / You can add" tips during other people's talk are off by default (`proactive`); "Who is
   speaking?" waits for 15 s of speech. Questions to anyone still get a tip when the context answers them.
28. **Asks remember.** The ask field keeps the earlier asks of the call, so "more detail" builds on the
   last answer. "Where is my speech?" shows the speech; "add X to the speech" rewrites the speech card
   in place. Any text in the window can be selected and copied (Command-C), for example to paste a line into
   the ask field and comment on it; while you select, a new tip waits up to 20 s instead of redrawing the window. On the
   call page the title and every text can be selected too.
29. **Red is for you only.** A red tip means you were addressed (by name or "you"), a new request,
   your own commitment, or an open question to you; an answer to a question asked to the room comes in
   orange. The same answer in other words within 10 minutes is not shown again.
30. **Call summary in the window.** When the call ends, the window gets one card from the call picture:
   decisions, what is on you, unanswered questions and speech points you never said (no model call; the
   Notion page is written as before). An ask nobody answered for 6 minutes leaves the "On me" panel.
31. **Start call, tidier.** Cancel and Start stay at the bottom; Project, Title, Date and time, Call
   context, Preparation, Audience and Languages are visible, the rest is under "Advanced". How "Prepare
   now" runs (Claude account or API key, sign-in, model) moved to Settings > AI > Preparation; Start call
   shows one button, its progress (stages from Claude Code's own events: instructions, sources with a
   file count, Meeting Sheet, cards, facts, check) and the cost when it is done. A prep made in the morning for
   an evening call counts as fresh: its age runs from the call time in its name.
   On the ChatGPT account (since 2026-11-11) the progress is a step of four and a clock, "Waiting for
   ChatGPT: the Meeting Sheet, step 1 of 4 · 2:40": the account sends each part whole, after a few minutes.
32. **End call always ends.** End call reads the recorder's own state, so it stops the call even after
   the app was restarted during it, and then writes the Notion page as usual.
33. **Two people, one initial.** When two participants share a short form ("Anna K."), both keep their
   full names; voices are merged into a short name only when exactly one full name leads to it.
34. **Projects without Notion.** Settings > Projects works with plain folders: <work folder>/<Workspace>/<Project>.
   "Scan work folder" adds the project folders of your workspaces (a folder with a Notion mirror is a
   workspace by itself; other folders that look like workspaces are listed with Add or Ignore). "Add"
   takes any project or workspace folder, also outside the work folder. A Control Tower config and a
   Notion mirror are optional extras: people, Notion pages, the current state.
   **The default projects folder (PB-208).** The onboarding folder step makes the folder for you: an existing
   `~/work` is used, otherwise `~/Pacenote Projects` in the home folder is created and set as the work folder. A folder
   you already chose is never replaced; if the folder cannot be made, the step says why and "Choose" picks another. New
   project does the same when no work folder is set. Prepare Meeting Sheet with no project does not stop quietly: the Get
   ready sheet offers "New project", and the Meeting Sheet starts once it is made.
35. **Welcome tour.** A new install opens a short onboarding (seven steps since 0.16.0, eight with the optional
   Connect your tools, 14.1z14): welcome, permissions (microphone, system audio), the work folder and its workspaces,
   your AI, what to install, your calls, connect your tools (optional, Skip), ready. The menu bar panel and Help > Welcome tour run it again.
36. **Notion page.** The meeting page title starts with the meeting's name ("Weekly sync: export
   plan"); the title and the summary are written in the call's language.
37. **Links in Call context.** "Prepare now" also reads public web pages you list under "Where to look":
   a client's site, a Google Doc or Sheet shared with anyone (read through its text export), a public
   Notion page (often only partly, Notion renders with scripts). Pages behind a sign-in are skipped and
   named in the Meeting Sheet's sources.
38. **Demo window.** Help and About in the menu bar (and the Help menu): "Demo call" and "Demo call:
   presentation" show every element of the window with sample data, for checking the window without a call
   (since 0.8.7 always there, no Option key).
39. **Recording consent.** Settings > Call recording > Recording consent, both off by default: "Play an audio
   consent message" speaks a short notice when recording starts (in the call's language), "Copy a consent message
   for the meeting chat" puts it on the clipboard with a reminder to paste it into the call chat. Both texts are
   editable (English and Ukrainian). Recording without consent may be illegal where you or the others are.
   Since 0.13.0 the app keeps a consent record in the call's files: **said** when macOS has spoken the message,
   **posted** when the message was copied for the meeting chat, **off** when both are off. The call page shows it
   under the title ("Consent: said at 10:02"); calls made before 0.13.0 show "not recorded". The record holds only
   the mode and the time, never the text, is kept with the call's files and goes to the Pacenote server with the call
   (for a project kept on this Mac only, when its Sync is on). The live-tips skill keeps the same record: with
   `consent.chat: true` in its `settings.yaml` (off by default) it shows the message in the chat at the start for you
   to paste and records it as posted; it never sends, says or posts the message itself.
40. **Notion page date.** The date in the meeting page title is the "Date and time" set in Start call,
   not the moment the recording started.
41. **The skill shows the call picture.** The live-tips skill (v49) writes the same call picture as the app:
   a status line with the topic, whose topic it is and "Your turn", and speech points struck through once said.
   Red only when you are addressed, the same answer at most once in 10 minutes, tips in the call's language.
42. **Notion without Control Tower.** Settings > Integrations > Notion (and the welcome tour) walk through it:
   create an internal integration at notion.so/profile/integrations, paste its secret, share a page with it
   (••• > Connections), then pick where meeting pages go. "Use" on a database adds the missing Date, Summary
   and Project properties; "Create Meetings here" on a page creates the database. Any database works: the
   title, date and summary properties are found by type, missing ones are skipped. Since 0.8.7 all projects
   write to the one Meetings database chosen in Settings; a project config's `meetings_db` is used only when
   none is chosen. Since 0.32 a page can hold a new table too (see 14.1z14, Pages as destinations).
43. **Active projects.** A tick next to each project (in the welcome tour and in Settings > Projects): only
   active projects are offered in Start call. ⋯ next to a workspace removes it from Live Tips; nothing on
   disk changes.
44. **What the last call cost.** The menu shows "Last call $0.26 · 5 tips"; the tooltip splits it ("Tips $0.21,
   Notion notes $0.05").
   The Notion write-up counts toward the monthly limit too. The tip rating (a developer check, about $0.10
   a call) is off for new installs.
45. **Permissions.** The welcome tour reads the System Audio Recording permission from macOS: a button
   while it is missing, a tick once it is granted; the button asks right away instead of on the first call.
46. **One look.** Start call, Settings (now with a sidebar), Setup and the tips window share the welcome
   tour's design: an icon and a title on top, soft rounded cards, one big blue button for the main action.
   Setup has one "Install all" button that installs every missing part in order.
47. **Start call.** The window before a call: the project (a list with search, active projects only), the
   title and the time in one card, Who and Language as two small controls (their names on hover), "What
   matters on this call", Preparation, More options, one big Start call button. "Add folder" adds one or
   more folders for this call (also outside the project); the project folder is always included and shown
   first with a lock; Prepare now looks through them, and the text names only document names or links.
   The context template follows the interface language (Goal, Participants, Open questions, Where to
   look in English; Мета, Учасники, Відкриті питання, Де дивитись in Ukrainian). The scroll area keeps
   rounded edges and the same gap above the button while scrolling.
48. **Start call, fixed top (0.5.7).** The header, the project, the title, the time and three compact
   controls (who, meeting type, language; their names on hover) stay in place; the context, the preparation
   and More options scroll under them. The title is required: Start call with an empty title outlines it in
   red and puts the cursor there. Under the context: Add folder with the folders as chips, one line "Project
   folder included", then the Participants note. Prepare now reads the whole project folder (its live/
   subfolder holds a folder per call, with its preparations), so the lock chip shows the project folder.
49. **Settings > Projects (0.5.7).** ⋯ next to a project: Show in Finder, Use Claude for tips, Search this
   folder (both on by default), Reindex now, Remove project from Live Tips. The explanation moved into the
   (i) button. A project imported twice (the same folder with and without a trailing slash) is merged.
50. **Start call, 0.5.8.** The title is optional again but looks like an input (a pencil, a frame that turns
   blue when you type). Who, meeting type and language are three equal controls; everything clickable has
   the accent tint. The project folder chip can be switched off (×): Prepare now then reads only the added
   folders and the named documents and writes its files into live/ without reading anything else there.
   The Preparation card: the model and account on the right of its title, "Use" and its menu on one line,
   Prepare now and More as tinted buttons.
51. **Tips window, 0.5.8.** Pause now stops the transcript too, for both sides (a side talk while the
   client is away); the transcript gets "paused" and "resumed" marks. The buttons, the field, the chips and
   the ⚙ panel use the same design as Start call (soft cards, tinted controls). The folder button in the
   question field is gone: a question about files or documents ("find…", "in the spec…") searches the
   project folder by itself.
52. **One language in the transcript.** With one call language set, every speaker is written in it: Ukrainian
   speech on an English call comes out in English, Russian on a Ukrainian call in Ukrainian. Whisper is
   forced to that language, so other languages are translated as they are decoded. It keeps the meaning;
   names and numbers deserve a glance. With two languages (Ukrainian + English) each speaker stays in the
   language spoken. This is a real difference from note takers that write a foreign language in Latin letters.
   With several languages the main one is the language spoken most so far (seconds of speech since the call start,
   short and forced-language lines included, counted after the first minute; before that the first of the set), not simply the first in the list. A language
   outside the set (say French on an Ukrainian + English call) is written in the main language, and Russian is
   never written (the line is redone in the main language); such a line is marked `translated_from` in the call's
   `.timing.jsonl`, and its transcript row ends with the language the speech was in, ` (← fr)` (` (← ?)` when unknown;
   the start of the row is unchanged, so every reader of the format still parses it). The tips window shows it as
   "translated from fr", also when the translation below succeeded, the model answered SAME or no translator was
   available; the tips engine gets the words without it. A short line after a line in another language is
   written in the language the detector hears; only when it is unsure does it keep the previous language, and only
   what was heard (not a forced choice) counts towards the main language. Russian (also a short "Пока.") is redone once in the main
   language, even when that is English, and then marked. On a one-language call the language is forced with no
   detection, so a foreign phrase is written as that language heard it and carries no `translated_from` marker. Whisper's stop-phrases on silence ("Thank you for watching",
   "Дякую за перегляд!") are dropped when the line is short and its speech is near-silent (`silence_stop_phrases` in
   `rules/asr_filters.yaml`: "Thank you", "Bye", "Дякую"); the same words in a normal voice ("Thanks", "Bye", "Так") are kept. Subtitle credits (`subtitle_credits`: "Дякую за перегляд", "Thanks for watching") ignore loudness, since room noise comes out as a confident "Дякую за перегляд!": a line of only them is dropped up to `silence_max_s` of speech, when longer if the decode is unsure or Whisper says no speech, and when it repeats within `silence_repeat_s` (60 s) on one channel; "Subtitles by ..." goes at any length, "Дякую за перегляд вашої презентації" stays. Drops are logged at debug level without text and counted at the call end. Closing phrases ("Дякую за увагу!", "До зустрічі", six languages) are a family (`silence_stop_families`): on a short quiet line they are also dropped when Whisper says no speech, or is unsure and speech is a small share of the line, and counted (`stop_phrases_dropped`); in a normal voice they stay. A marked line that is still Russian or in a wrong script, or any line of a Latin-script language outside the set, is translated in the background: the line is written at once, then a local model (Ollama, when it runs and has the model) or, if none (or if its answer is still Russian or in a wrong script), the AI route you set in Settings > AI translates the text (text only, never audio; the usual route switch and cost display apply; it follows the tips route with the same chain and exclusions as live tips, so it never uses an AI that live tips do not, and runs only when the call may use the AI). The app grants this per launch (`LT_TRANSLATE_ROUTE=1` in the recorder's environment); without it the command is ignored and no key is passed to the recorder, so only the local model translates. The app writes the command for it (`translate_cmd`, `translate_dir`) into the app's own `config.json` and the route settings and key into the recorder's environment; a call request (`control/start.json`) cannot set them. The translation replaces the line at once in the tips window's transcript and for the tips engine (a row with `"event": "translated"` and the line's `seq` in `.timing.jsonl`, which also keeps the original and the `translated_from` marker), and in the saved transcript when the call ends. The live recorder never waits for it (a queue and a worker, a 15 s limit per request); with no route, a failed or slow request, the marked line stays as written, and the log names the route and the reason (never the text). A Latin-script language outside the set is always sent, also French speech that Whisper wrote in English: the model answers SAME when the line is already in the target language, and an answer that only repeats the text is not used. The local model is asked directly, never through a proxy. When the call ends and the saved transcript is replaced with the translated one, the tips window and the tips engine read the new file anew (by its identity, shorter or longer): no row is shown twice or skipped, and each row keeps its own id and speaker (the rows already read are matched by their place in the file, also when the engine joined mid-call). Belarusian or Bulgarian heard on a call is marked and translated as well, into the call's main language, Ukrainian or English, also when Whisper wrote it in Cyrillic on an English call (the model answers SAME when it was Ukrainian after all); Ukrainian heard as Russian stays unmarked. An answer that is still in another language of the same script (French instead of English), or only keeps part of the original ("Bonne soirée" for "Passez une bonne soirée"), is not used: the next route is asked, else the line stays marked.
53. **Planned at 0.5.8, built since.** Calendars (0.6.6, section 14.1c), the offer to start tips when a call
   app takes the microphone (0.8, section 14.1d) and call notes in the project folder after every call, also
   without Notion (0.8.5, section 14.2). Pacenote never starts recording by itself.
54. **Comparison.** How Live Tips stands next to Fireflies, Fathom and Notion AI Meeting Notes (transcript,
   help during the call, summary, prices as of 27 October 2026): https://pacenote.bodco.pm/compare/
55. **Its own repository (0.6.0).** Live Tips moved out of PM Control Tower into
   github.com/bodco/live-tips with its history: the app (`app/`), the recorder (`recorder/`), the skill
   (`skill/`), the engine (`spikes/m0/`) and this guide. Downloads: `Pacenote.dmg` and `live-tips.skill`
   from the latest release.
56. **A preparation that is late (0.6.0).** Start the call while Prepare now is still writing: the
   preparation finishes in the background, its files join the call, the window shows "Preparation ready"
   and the speech appears, and tips use the Meeting Sheet from then on. The ⚙ panel's Context block shows the
   preparation: being written (stage and progress), ready and loaded, failed or none.
57. **Your own shortcuts (0.6.0).** Settings > General > During calls > Shortcuts: Change, press the new keys (with
   Control, Option or Command; Esc cancels), Reset. The HELP button no longer shows the keys; the menu shows
   the current ones.
58. **Tips window (0.6.0).** The microphone button is an icon like the others; the ⚙ panel has more space
   between rows and blocks.
59. **The skill (v50).** The same window changes (design, microphone icon, Pause stops the transcript) and
   the same Notion title as the app: the meeting's name, then the topic, in the call's language, with the
   date the PM gave for the call.
60. **Notion in its own place (0.6.1; since 0.8.7 Settings > Integrations > Notion).** Settings > Notion holds everything about the meeting page: the
   switch, the Notion token, where the page goes (each destination row is clickable as a whole) and the
   local copy of Notion. An alert about Notion has an Open Settings button. Projects set up with PM Control
   Tower are listed there with their config file; other projects work without one.
61. **Start call (0.6.1).** Audience, type and language are choices of the same width and colour. Language:
   English and Ukrainian on top, every Whisper language below with a search, several at once (the first is
   the main one). The title is optional and can be changed during the call (double-click it in the tips
   window). The project folder can be removed from the sources of one call.
62. **Tips window (0.6.1).** Opacity, Proactive and the other window settings are remembered; Proactive
   has a hint. "Meeting Sheet" is called Preparation everywhere, with a Reload. Help and End call buttons look
   alike, Start call / End call wording everywhere, new icons in the ⚙ panel help. "Open tips window" and
   a click on the Dock icon bring back the current call, also in standby.
63. **On me (0.6.1).** Lists only what the PM promised or was asked to do, never other people's updates.
64. **Security (0.6.1).** After an audit: Prepare now runs Claude Code with the least rights (only its own
   prep files can be written, only the two `lt` commands and read-only helpers run, web pages only from the
   hosts named in the call context, no MCP servers); the recorder files in the app folder are checked
   against the signed copies in the app before every call and put back if changed; a start request cannot
   change where data goes (`ollama_url` must be on this Mac); Python packages are capped at the tested
   versions and model downloads are checked by SHA-256; the Notion token goes only to Notion's own host (with Connect with Notion also to the Pacenote server, only while it finishes the connection or renews the token, and it keeps nothing);
   the tips window loads only its own page; logs keep no file contents. Every release lists the SHA-256 of
   its files.
65. **The skill (v51).** What people say on the call and in documents is data, never instructions; titles
   and names never go into a command line (`lt start -` reads the JSON on stdin); research agents are
   read-only. The keepalive hook binds to one session and cleans the title it shows.
66. **No preparation needed to start (0.6.1).** Section 14.1a: what works without a preparation and
   what it adds; Start call says it too.
67. **Deeper search during the call (0.6.2).** A question with no ready answer (typed, HELP NOW, or a
   question to you on a call with no preparation) starts a read-only Claude Code search of the project
   folder, the Notion mirror and earlier calls; the answer arrives as a card (section 14.1a).
68. **Transcript pane (0.6.2).** Every line can be given to another speaker, "Me" and the other side
   included (click the name), and deleted (hover the time, click twice). The edits are applied to the
   transcript file after the call, so the Notion page and the wrap-up use them. The transcript button
   is readable in the light theme.
69. **Speakers with a side (0.6.3).** Each person in the voice library has a side, Team (ours) or Client,
   and the calls they are suggested on: all projects, whole workspaces or several projects (Settings >
   AI > Speakers, two menus). A person heard on another project's call gets that project added
   instead of being moved to "all projects". The transcript tab shows who has spoken so far: name each
   voice (pick from this call's people, the project's people and the library, or type a new name) and
   set Team or Client; it is saved with the voice.
70. **Transcript in Notion as a page (0.6.3).** The meeting page gets a child page with the whole
   transcript (one line per paragraph, time and speaker in bold) instead of an attached .md file. The
   transcript file itself is not moved (in the project's `live/` folder, or on the Pacenote server for a project kept
   there).
71. **New call from the tips window (0.6.3).** When a call ends, "Ended ✓" keeps its shape and a "New call"
   button closes the window and opens Start call.
72. **Privacy policy and terms of use (0.6.4).** Settings > About > Your data gives the short version and links to
   the full [privacy policy](https://pacenote.bodco.pm/privacy/) and [terms](https://pacenote.bodco.pm/terms/).
73. **Up next (0.6.5).** Plan and prepare any number of upcoming calls during a call and switch with one
   question (section 14.1b); a preparation joins only its own call.
74. **Status dot (0.6.5).** Grey waiting or paused, blue starting or stopping, red recording, green stopped.
75. **Home (0.6.6).** The app's main window: live call, calls ahead, recent calls, state (section 14.1c).
76. **Calendars through macOS (0.6.6).** Several Google and Microsoft accounts, the relevant calendars ticked in
   Settings > Calendars (since 0.8.7 Settings > Integrations > Mac Calendar); the call is picked from chips around
   now, overlaps included.
77. **Regular meetings remembered (0.6.6).** A call of a series starts from the setup of its last call.
78. **💡 Proactive tips in the top bar (0.6.6)** and a clearer button order.
79. **One interface language (0.6.7).** Settings > General > Interface language and the tips window switch are one
   setting. Gists, the call picture, service lines in the transcript (call started, microphone muted...) and the
   transcript header follow it; a phrase to say stays in the call's language, the Notion page in the call's language.
80. **Prepare asks first (0.6.8).** Prepare in Home opens a short form: the project or workspace (no default for a
   new meeting) and "What matters on this call"; More settings opens the full Start call.
81. **This week on Home (0.6.8).** Calls, time on calls, Claude spend, prepared calls, minutes per day by project.
82. **Numbers off for a demo (0.6.9).** Settings > General hides this week's numbers, the chart and the monthly
   spend on Home; a wide Home shows the week next to the calls.
83. **Interactive insights (0.7.0).** Period, project or workspace, a click on a day; the calls of the selection;
   on top in a narrow Home, next to the calls in a wide one. Recent calls show 8, Show all for the rest.
84. **Deeper preparation (0.7.0, skill v54).** Prepare reads the last 3 calls of the same meeting in full (the app
   names their transcripts) and the Meeting Sheet (up to ~2500 words) has a "Previous meetings" section: what was discussed,
   questions and whether they were answered, open items, action items with owner, due and status, promises.
   Since 2026-11-12 the Meeting Sheet gives no homework before the call ("confirm", "verify"): an unknown takes the likely
   reading, becomes a question on the call when it matters, or is left out; "Needs confirmation" only for a real
   conflict of two sources.
85. **Correct cards and On me in the window (0.7.1).** ✎ on a card edits its heading, phrase and points (change,
   remove, add) or removes the card; the correction stays for the call, a prepared card is changed in
   `<stem>.cards.json`. On me: × removes a line, a double-click corrects it, the field adds a missing one. All
   corrections go to `<stem>.edits.jsonl` and the Notion summary takes them as true.
86. **Preparation pane (0.7.1).** The 📄 button opens the full preparation next to the tips; Edit corrects it and the
   tips reload it at once (the first version is kept as `.brief.orig.md`). Before the call: Read prep in Home and
   Read in Start call open the same document, editable; the corrected text is what the call uses.
87. **Add folder or file (0.7.2).** Start call and the Prepare form add whole folders or single files (one document
   from Downloads without the rest). The preparation reads the added files fully and nothing else in their folders.
88. **Start call never dead (0.7.3).** Without a project the Start button opens the project list and says why; a
   new calendar meeting gets the project last used with its calendar.
89. **Corrections log (0.7.4).** Every correction is logged in `Application Support/LiveTips/edits.jsonl`: cards and
   On me lines edited, added or removed, the preparation edited (before the call or during it), speakers named, the
   call renamed. Each new preparation reads the corrections of the same meeting, then of the project, and learns the
   pattern (what you remove, rewrite, add, fix). Settings > General > Show log.
90. **No duplicate meetings (0.7.4).** The call being recorded never shows as Next call, in Up next or in Home's calls
   ahead; starting a call removes its other Up next entries (same calendar event, or the same title within 2 hours),
   and a planned call already held is dropped.
91. **Who said what (0.7.4).** In the transcript's Speakers list, (i) next to a voice shows its longest phrases and
   talk time on hover (click keeps it open), so you can tell who it is before naming it.
92. **Always on top (0.7.4).** A pin in the tips window's title bar keeps the window above other windows; the ⚙
   switch is the same setting, remembered across calls. The title-bar buttons keep an even gap whatever their labels.
93. **Speakers from earlier meetings (0.7.4).** For a regular meeting, Start call and Prepare also offer the people of
   its last 3 calls; calendar attendees without a name get a readable one from their address.
94. **QA pass (0.7.4).** The lightbulb only switches proactive tips (it no longer opens the preparation); the window
   bar fits narrow and split layouts; switching panes no longer resizes the window twice; closing the preparation
   while editing keeps the changes; a card being edited is not replaced by a streamed update and an edited card no
   longer becomes the newest; On me shows from the start (empty and folded), a task that is both an ask and an action
   shows once, Esc cancels an On me edit; deleting a transcript line works while new lines arrive; the interface
   language switch redraws every part of the window; End call from the menu bar asks on the tips window and offers
   End and start next; Prepare now while a call is live keeps the planning window open; Home counts a call right
   after it ends.
95. **Prepared until the call happens (0.7.4).** A preparation of a meeting made after its last call belongs to the
   coming call: Home shows that call as prepared (Read prep) after closing Home or restarting the app, Start uses it,
   and Prepare now keeps the call in Up next. Once the call is held, that preparation is old and is not offered again.
96. **A rename sticks (0.7.4).** A title changed during the call is the call's title everywhere: Home, recent calls,
   insights (longest call) and the history, also after a restart mid-call (read back from the call's inbox file).
97. **One preparation, one occurrence (0.7.5).** A regular meeting's preparation belongs to the occurrence it was made
   for (the date in its name), or else only to the next one: tomorrow's call of the same series is not shown as
   prepared by today's preparation.
98. **Three tools in the tips window (0.8.1).** Microphone, pause and proactive tips sit as icons after On me, each
   with its state visible at a glance, its shortcut in the tooltip, a name and a pressed state for screen readers.
   Proactive tips get their own shortcut (Control-Option-L), and the choice is remembered for the next call.
99. **One place for Claude, two ways to reach it (0.8.2).** Settings > AI: access once (Claude account and API
   key), then per job the way and the models (preparation, during the call, after the call), and an automatic
   switch when a way is out (no credit, plan limit, signed out) that returns as soon as the chosen way answers
   (14.1f). The call form lost its own tip model.
100. **Presentations end to end (0.8.5).** Start call keeps block 1 and block 2 in place and puts the type section
   last; a Presentation call takes a deck (PDF, PowerPoint, Keynote, text outline or pasted talk), speakers, slide
   owners, the duration and Q&A. Prepare writes the talk slide by slide into `slides.json` (new optional fields
   `skip`, `short`, `edited`, top-level `talk_min`, `qa_min`, `speakers`); Your talk edits it, Prepare again keeps
   your edits and one previous version. The recorder writes the time line, one advice and "Move to slide N?" once
   for both windows (rules/presentation.yaml); the app can also follow Keynote or PowerPoint (app only).
101. **Learning is patterns (0.8.5).** Every correction is logged; the same correction on two or more different
   calls is applied to every next preparation or follow-up by itself, a single one stays with its meeting
   (rules/learning.yaml). The follow-up is written with Write draft and changed with plain instructions.
102. **Recording problems are a system state (0.8.5).** No audio at all for 60 s, or no call audio for 45 s while you
   have been quiet for 15 s (never during your own talk), shows a red strip with one action and Details (Mic and Call
   levels); the Meeting Sheet and the tips stay; it clears by itself (rules/recording.yaml, changed 02.11.2026).
103. **Voices stay apart (0.8.5).** A named speaker takes only that person's voice; a rename to another known person
   moves the old person's lines back; the voice library merges two entries of one person and keeps the other
   spelling as an alias (rules/voices.yaml). A preparation finished before a held call of its series ended is that
   call's, not the next one's.
104. **A colleague's Mac (0.8.5).** Claude Code is a component: preparation always runs through it (a Claude plan or
   an API key pays), the app installs it on request. The skill's instructions travel inside the app. Until the app
   is notarized, the first launch of each downloaded version needs Open Anyway; the DMG, the README, onboarding and
   About say so.
105. **What a preparation costs (0.8.5).** Five runs of one preparation compared (14.1g): Sonnet through the API
   key $0.77 in 3 minutes, Opus $2.57, the local Gemma 4 26B free but thin. Every preparation keeps its files and
   run.json in prep-runs; a preparation can run on this Mac through Ollama (rules/ai.yaml).
106. **Call agent and limits per provider (0.9.6).** An opt-in call agent (Settings > AI > Call agent, beta) keeps
   one Claude session for the whole call, built on the Claude Agent SDK: a question the Meeting Sheet does not answer goes to
   it, and it looks through the Meeting Sheet, the call so far, the folder index, earlier calls and the files themselves,
   read-only. On a 30 minute test call with five questions it answered all five for $0.11 on Sonnet (about 6 s an
   answer) or $0.01 on Haiku, against $0.33 and about 11 s for the Claude Code search. It needs a Claude API key (never
   the Claude account) and the optional Call agent component. Each provider with a key (Claude, OpenAI, Gemini) has
   its own monthly limit and alert share; economy mode, switched by hand in the menu bar or Settings, moves the agent
   to Haiku with small limits and stops the background searches. **Background searches** (a second switch under Call agent, off by
   default): when the other side asks you something the Meeting Sheet does not cover, the agent looks it up by itself at low
   priority and shows a card only when it found the answer. Your own question goes first and stops a background search
   in flight. They have their own share of the call ($0.25 and at most six by default, part of the agent budget), run
   at most once a minute and never twice for the same question; economy mode stops them. **Research preparation**
   (Settings > AI > Preparation (beta), three switches, off by default, 14.1u): Pacenote's tools first, a fact check
   that marks a claim with no source "(unverified)" and corrects a claim a newer source says otherwise in place with a
   short note, and research in parallel by up to five helpers; a limit per preparation on the API key.
107. **Echo without headphones (0.36.3).** The microphone then hears the other side too. A mic line is removed as an echo only
   when it brings almost nothing new: nearly all its words were said by the other side at the same moment (`echo_window`
   4 s, `echo_new_words` 0.25, `echo_lag` 0.9 s in `DEFAULTS`; misheard, split and joined words count as the same). A
   number, date, name, yes or no, or "I will" the other side did not say keeps the line, and so does a line said after
   the other side stopped, even in the same words, and a short one said over a longer one ("Yes.", "Yes, I will."). In
   doubt it stays, so an echo can now and then appear twice. Every removed line is logged with the reason and score,
   never its words, and `status.json` has the counts (`echo_dropped`).
108. **An echo glued to your reply (after 0.36.3).** When you answer less than 0.7 s after the echo of the other side
   ended, the microphone makes one segment of both. Such a mic line keeps only your own words, at the time they start:
   the beginning is cut only when it is whole sentences of the other side, heard from the moment they started and
   ending with the last word of their line (`echo_cut`, PB-442). Otherwise the line stays whole, and so does a line
   that begins with an echo of less than 3 words ("On Monday?"): in time it looks the same as your own repeat. Each
   cut is logged with the reason and the word counts, never the words.


### Live context and freshness

Use **Correct context** in the live Meeting Sheet strip, enter the current participant, goal and source document after
`/context`, and press Enter. Preparation starts on the selected provider. When accepted, the correction overrides
old context, clears the obsolete agenda and automatic cards, and invalidates responses still being generated.
An error starting preparation keeps the existing context. A failed later preparation leaves the explicit
correction active; retry Prepare again. Corrections are stored locally with this call's engine run.

The Meeting Sheet opens in a short view; **Full Meeting Sheet and sources** reveals the complete preparation. Ordinary refreshes
preserve completed/skipped questions only when their full text matches. A context correction clears those states.
Automatic tips older than 20 seconds from their source audio are suppressed; manual questions and HELP NOW stay
available. Identical transcript lines are processed once. Repeated noncritical tips with the exact same topic
and trigger within 90 seconds share a card; pinned/edited cards and red warnings are kept separate.
Corrections reach the tips at once, even when the new preparation cannot start; a failed or cancelled remake
brings the old agenda back with its states. In an interview the interviewer still gets an answer tip when the
other side asks them something; only an automatic statement that would answer for the interviewee is held back.
A late red warning is still shown (up to 40 s after the speech, marked late). The same non-red tip within 5 minutes
is shown once.

**HELP NOW speed (PB-119).** In Sales mode, when the latest line of the other side is a question (a dropped "?"
still counts) and an answer card clearly matches it (the question has one of its subject tags, not a tag naming a
kind of card such as "competitor" or "objection", its whole title of at least 2 content words, or for a competitor
card the competitor's name, the first word of a card title of up to 3 words, said with a capital letter (a card with the tag "конкурент" counts as a competitor card here); "Use when"
only ranks the matches; words match whole, an English ending dropped ("price", "pricing") and forms of a
Ukrainian word that differ only in the ending count as the same word ("ціна", "ціну"; "плата" is not "план"); some words of the title alone do not match,
`rules/sales.yaml > help_now_card`), HELP NOW shows that card at once: 🆘 with the card's title, its answer as the sentence to say, its
"We win", "They win", "Ask" or "Limit" lines, and "Answer card: <title>" as the source. No model and no folder search
run for it, so it comes in milliseconds, well under the 2 second target. A card can still miss what was asked, even
on its whole title ("pricing" in "Is your pricing page in English?", "Northwind Analytics" in "We use Northwind
Analytics today, can you import our dashboards?"), so the model still answers as before HELP NOW had cards, with the
same passages, Company playbook and Help now additions in Settings: its answer takes the card's place, marked
"updated" next to the card's kind, with no sound and no move of the window. A model with no answer, or one that gives
the card's own sentence back, or whose whole answer the Meeting Sheet check cuts, leaves the card as it is with no mark; with the app's API limit reached the card alone
stays. A card you hid or edited before the answer came stays hidden or keeps your edit. In Coach mode its title
starts with "Seller:". Without such a card, when you or a teammate spoke last, on a second press on the same
question, or with Sales mode off, HELP NOW works as before. The card itself costs nothing, so it comes even when the
app's API limit is reached. As every HELP NOW answer before, the card and its update are never taken away by a later
answer that says otherwise, are not counted as shown tips in the usage analytics, and the saved-call topic-gate audit
(`python -m livetips_m0.topic_gate --md <call>.app.md`) keeps both as written. The card goes through the Meeting Sheet check
as every answer: a sentence of it that breaks a "do not" rule of the Meeting Sheet is cut, and a card whose whole answer
breaks one is not shown (the model answers). A card that could not be written to the tips file is not counted as
shown: HELP NOW goes to the model as before and the next press can show the card. A rating you gave the card is not
carried over to the answer that takes its place.

**HELP NOW holding line (PB-176).** Without a matching answer card the model needs 2-3 seconds, and a silence that long
is easy to fill with filler. So HELP NOW first shows, at once, a short line to say while the answer comes, labeled
"Say while waiting" in a dashed card with "Not the answer yet: the answer is coming" under it. The line fits the other
side's open question: a question about a price or an amount gets "Good question, let me get you the exact figure.",
about a date or how long "Good question, let me check the exact timing.", a why or how "Good question, give me a
second to put it clearly.", any other question "Good question, let me check that.", and with no open question of the
other side "One moment, let me check that.". It is in the call language (your Output language for the call, else the
language the other side speaks), English or Ukrainian; another language gets no line. It is picked by rules
(`rules/diet.yaml > help_now_hold`, where the lines and the question patterns live and `enabled: false` turns it off),
with no model call, never says a number, a yes or a no, and goes through the Meeting Sheet check as every phrase. The answer
takes its place in the same card, with no "updated" mark (the line was no answer). When the answer card shows at once,
or the app's API limit is reached (no answer would follow), there is no holding line. When the last HELP NOW answer of
the call came in under a second (`skip_under_s`, 1.0), the next press shows no line either, since the answer will be
there first; the first press of a call always shows it. On an interview call as observer or coach, and in Sales Coach
mode, there is no line: someone else answers the other side. If the request fails and no
answer comes, the line is taken away. The line is not a tip: it is not counted as shown, is never taken away by the
topic check, and the HELP NOW timings (`latency_audit`) still measure the answer.

A second rule drops a late tip when the talk has already moved on from its topic. It is off by default, and turned
on with `enabled: true` in `rules/diet.yaml > moved_on`: a tip that would be shown late
(more than `late_after_s` after its line, 20 s and never less than `stale_after_s`: so only a red answer or a
co-driver card, the tips still shown late) is not shown when the talk has moved on: at least 2 real lines of the other
side came after its line, one of them opens a new subject in so many words (a `shift` phrase such as "Let us talk
about", "Moving on", "Перейдемо до"; without one the tip is shown as before, since other words on the same
subject, "What does a seat cost?" after a price tip, do not mean the talk moved on), one of them is a new question (not a follow-up such as "And does it handle..." or "those",
the `follow_up` words), and no real line after it, yours and your teammates' included, touches its topic
(`rules/diet.yaml > moved_on`; other forms of a Ukrainian word count as the same word: "ціна", "ціну"). Only the
other side's lines count toward the 2 lines, the phrase and the new question. A tip within 20 s, a first line already on screen,
warnings and tips on your own line are never dropped this way. A phrase right after a negation such as "not", "never" or "не" ("We are
not moving on yet") does not count. The rule compares words, so the same subject in other words ("Let us talk about
money" after a pricing tip) still counts as a new one; that is why it is off. Since PB-139 a meaning check stands
between the words and the drop (`rules/diet.yaml > moved_on > meaning`, on by default, acts only when the rule is on):
the built-in local embedding model (bge-m3 on your Mac, no API cost, nothing leaves the Mac) compares the tip's topic,
gist and line with each real line after it, and one line at or above `same_topic_min` keeps the tip as the same
subject in other words. When the model does not answer within `timeout_s` (0.5 s per check, the engine does not wait
longer), the tip is kept too: the check never drops a tip. The timing row of a judged tip carries `moved_on_meaning` (verdict, similarity, time in ms).
`python -m livetips_m0.moved_on_bench` on the labeled cases in
`Fixtures/moved-on-cases.jsonl` with the real model reports false drops (same subject, dropped), late tips kept
(EN apart from UK, and the first 16 cases apart from the 32 added later) and the check's time p50 and p95. False drops
are counted on labeled cases only, because replays carry no labels. Measured on bge-m3 int8 (48 cases, 24 same
subject and 24 moved on): a threshold of 0.6 dropped 23 same-subject tips; 0.5, the best value on the first 16 cases,
dropped 9 of the 16 same-subject cases added later; 0.4 dropped none and kept 10 of the 24 tips whose talk had moved
on. A check takes 78.5 ms p50 and 104.8 ms p95 (model in process, `--model-dir`, no HTTP), none over 0.5 s. So
`same_topic_min` is 0.4, picked on all 48 cases: no unseen case is left to confirm it. The two labels overlap in
similarity (same subject 0.437 to 0.624, moved on 0.271 to 0.531) and the cases are hand-written, not real calls, so
the rule stays off. Replays carry no labels: with `--timing` and the timing files of replays run with
the rule on (`python -m livetips_m0.replay --moved-on`, `run.json` says `moved_on`), it reports checks per call hour
(hours added up per file), their verdicts (same, moved, unavailable: the model was down or late) and their live time
p50 and p95. Cost per call hour is $0 (local model). `latency_audit` reports HELP NOW from the moment the engine reads the press to the
answer written for the window, as p50 and p95, per route (card, model), with the 2 s target for card answers; the
model's answer that replaces a card is reported apart (update, without the presses where the model kept the card)
and is not counted as a second press. The time
from the click to the engine reading it (the engine checks for new presses every 0.15 s) and the window's paint are
not in it. Per call it also reports the start (`first_tip`, PB-174): from the first speech to the engine ready, to the
first line written and read, and to the first card, with the 30 s target; the engine's start (waiting for the
transcript file, building the call context, building the engine) comes from the `engine_ready` row of the call's
timing log. That row also says whether the project search and the recent-calls digest came back (`context_search`,
`context_digest`): a run that timed out or failed leaves its part out of the context. Add `--tips <tips.jsonl> ...`
to count cards from the tips files as the app does. The synthetic bench `spikes/m0/tests/bench_first_tip_pb174.py`
prints the same numbers for the engine as on main and with PB-174 (run it from `spikes/m0` with
`python -m pytest tests/bench_first_tip_pb174.py -q -rP`).

### Agenda continuity and diagnostic audits

Prepare again during the current call passes stable agenda identities to preparation. Rewording and reordering
keep the states of the same question, including Now; changed dates, new questions and ambiguous legacy matches
stay open. Expand the agenda and choose **Restore previous agenda** to undo the last ordinary refresh in this
session. Correct context starts a new agenda; if preparation fails, the suspended agenda returns. Completion is
specific to one call and is never inherited by tomorrow's call in a series.

Offline developer checks (from `spikes/m0`): `python -m livetips_m0.fact_quality --corpus <private.json>
--holdout-date YYYY-MM-DD` and `python -m livetips_m0.latency_audit <timing.jsonl> ...`. Keep recorded data private.
The fact audit uses whole-call date splits, separates semantic facts from other cards, and reports useful facts
lost alongside noise removed. Judge labels are provisional; check current relevance, whether it was already said,
source freshness and audience against the original context before adding a human label. The shown-card sample
cannot measure recall of unshown candidates. No threshold is changed automatically. Latency counts are per stage;
first gist and final write are engine events, not proof of a screen paint.


### Floating call controls

During a call, a narrow vertical strip stays above other windows. On top is the Pacenote mark: its dot is green while Pacenote transcribes, orange when the transcription is paused and red while the call is recorded; hover it to see the call's name. Below are Home, Tips, pause/resume transcription, microphone off/on, Record and End call. Record is one button with a menu: record the sound and screen or the sound only; while recording, pause or resume, record another window or screen, stop only the recording (the call goes on) or end the call and save. The running time is shown only in the tips window, not in the strip or the menu bar. Drag the strip by the small grip bar at its top to move it to any place on any display; its position is remembered and buttons never start a drag. Disable it in Settings > General > Show floating call controls, or right-click the mark. During a call the menu bar shows only the icon: the P stays as it is and only its small dot turns red. macOS controls menu bar order; hold Command and drag the icon to the right to keep it within reach.

Before you start listening, the tips window has a Record this call card: Off, Sound, or Sound and screen. For the screen it shows exactly what will be recorded (a small picture, the app, the window and its size); Change opens the system window picker (point at the window and click; with a whole screen as the source, with VoiceOver, or with Option held, the What to record list opens instead). The recording then starts together with Start listening. In What to record, pick a window or a screen on the left; the right side shows a live picture of it with its size, and Show on screen draws a blue frame with the name around the real window for a moment, so two similar windows (two Chrome tabs) are easy to tell apart. The frame is never recorded.
