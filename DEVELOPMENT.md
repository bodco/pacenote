# LiveTips.app (beta)

Native macOS companion for the `live-tips` skill: records the call locally, transcribes it on
the Mac and asks a model for tips on events instead of polling. Status: **beta** (Pacenote; the current version is in [CHANGELOG.md](CHANGELOG.md)), a
downloadable app (see Install below); the M0 spike that measured the approach is kept further down.

The skill and the app are both supported and behave the same way. Behaviour lives in one
place, [`rules/`](rules/), which both read.

## Layout

| Path | What |
|---|---|
| `rules/` | shared rules: triggers and cue words, tip diet, priorities, call concept, ASR filters, JSON schemas, UI strings (en, uk) |
| `rules/generated/` | sections of the skill's `SKILL.md` generated from `rules/` (do not edit by hand) |
| `spikes/m0/` | M0 spike: event-driven model calls on top of live-transcriber files, real-time replay of recorded calls, latency and cost report |
| `tools/gen_skill_section.py` | regenerates the skill sections; `--check` fails when they are stale, `--compare SKILL.md` fails on drift |
| `tools/check_anonymized.py` | fails on user paths, keys, IDs, long dashes and terms from a private deny list |
| `tools/deleted_calls_left.py` | PB-368, read only (GET only, no delete option): per server project, the calls, files, revisions and bytes still on the server for calls that were deleted before PB-361, and how many files came back to the local folder (`--local <slug>=<folder>`). Proof of a deletion is 410 on `GET /v1/calls/{id}` or a tombstone in `GET /v1/sync` with a 404 on the call; anything else is "not sure". A call is its owner plus the `<date>-<hhmm>-<slug>` of its file names, left over only with exactly one proved call id in the group (a brief or sheet carries none). Token from the variable named by `--token-env` (default `PACENOTE_ACCESS_TOKEN`); output has counts and 8-character id prefixes only |
| `Fixtures/` | synthetic demo call used by the tests |
| `telemetry/` | the Cloudflare Worker and D1 schema behind the optional Help improve Pacenote (see Telemetry below) |
| `docs/` | the guide in English and Ukrainian (`docs/en`, `docs/uk`, kept in step) and the team design |
| `design/themes/` | the theme source, the only copy (see Design package and themes below) |
| `Packages/PacenoteDesign/` | the themes and the shared SwiftUI components as a versioned Swift package |
| `Packages/PacenoteCalls/` | the call parts another Mac app uses too, as a versioned Swift package (see Calls package below) |
| `Samples/HostSample/` | the smallest host app on the packages; built by `tools/tests/test_calls_package.py` |

## Names

Pacenote is the product name since 0.8. Before that the product was called Live Tips, and the name is still
inside the code on purpose: renaming it would reset macOS permissions, move the users' files and break the skill.

| What says "live tips" | What it is | Why it stays |
|---|---|---|
| `live-tips` skill (`skill/`) | the Cowork skill that runs the same loop in a chat; Pacenote's other half | skill names are what people type and what other skills call |
| `LiveTips.app`, the `LiveTips` executable, `io.github.example.livetips` | the app's file, binary and bundle id | macOS ties the microphone and screen recording permissions to them |
| `LiveTipsCore`, `Sources/LiveTips/` | Swift module and folder names | internal only |
| `~/Library/Application Support/LiveTips` (or `LiveTips-<last bundle id part>` for another bundle id), `<work>/Tools/LiveTips` (`<work>/Tools/LiveTips-dev` for a variant with `ownDataFolder`, the Dev line, PB-278), `Library/Logs/LiveTips`, `<support>/index/<key>` (PB-168; the old `<project>/.livetips-index/` is read only) | where settings, the recorder core, logs and the local search index live | moving them would lose the users' data; the skill reads the same folders; another bundle id keeps its own settings folder (`SupportFolder` in `LiveTipsCore`, e.g. `io.github.bodco.pacenote` -> `LiveTips-pacenote`, and `LT_SUPPORT_DIR` still wins); exception: `Packages/PacenoteCalls/Sources/PacenoteCallsCore/MeetingCallLock.swift` intentionally keeps `Application Support/LiveTips/call-locks` shared across builds and host apps so two apps never start calls for the same meeting |
| `livetips_m0` (Python), the prompts ("You are Live Tips, ...") | the tips engine and its model prompts | a prompt change is a behaviour change: it goes through `rules/`, not through a rename |
| `window.LiveTips`, the `liveTips` message handler | the bridge between Swift and the tips window | internal API name |
| `live-transcriber`, `recorder/` | the recorder the skill uses and the app copies | not changed without the owner |
| headings "Live Tips: ..." in older Notion pages | written before 0.8 | the app and the skill still recognise them |

Everything a person sees says Pacenote: the app name, the menu bar, windows, notifications, Notion pages and the site.

## The tips window (0.8)

`app/Resources/tips/`: `index.html`, `tokens.css` (the design tokens, the same values as `PacenoteTheme.swift` in `Packages/PacenoteDesign`),
`tips.css`, `tips.js` (the window: hero card, Earlier, agenda, On me, transcript, brief, presentation, compact mode)
and `feed.js`. The recorder and the tips engine still write the item stream the skill's window reads
(`<stem>.app.tips.jsonl`), and the app still pushes it with `addItems`, `setStatus`, `addTranscript`, `setSpeakers`,
`setPrepDoc`, `setPrep`, `setUpNext`. `feed.js` turns that into the window's state (`LiveTips.setState`); it has no
DOM and is tested with `node app/WebTests/feed.test.js`. The window answers on one WebKit handler, `liveTips`,
with `{"action": ...}` (`PrompterController.handleAction`). Open `index.html` in a browser to see it on demo data:
`?state=ready`, `?state=empty`, `?theme=dark`, `?lang=uk`, `?mode=compact`, `?mode=presentation`, `?left=4`.

## Agenda, commitments, brief freshness (0.8)

Rules: `rules/agenda.yaml`, `rules/commitments.yaml`, `rules/freshness.json`; `tools/gen_skill_section.py` renders them
into `rules/generated/skill_register.md`, and the skill keeps that text in SKILL.md (`--compare` checks it). The
engine adds the agenda and the open commitments to the call picture (`livetips_m0/agenda.py`,
`livetips_m0/commitments.py`, Engine `_situation_extra_*`) and writes the register at the end of the call; the app
reads and ticks it (`LiveTipsCore/Commitments.swift`, `Register.swift`), checks the brief (`Freshness.swift`), runs a
Refresh (`PrepRunner`, `refreshBase`) and offers to start tips when a call begins (`AutoStart.swift`). The register is
one append-only file per project, `<project>/live/commitments.jsonl`, so a project's data never mixes with another's.

## After the call (0.8)

`livetips_m0/followup.py`, `memory.py`, `rehearse.py` and `risk_notion.py` are small command-line modules the app runs
through `PyTool.swift` (one JSON object out; the key and the Notion token go to the child only). Shared rules:
`rules/followup.yaml`, `rules/risks.yaml`, `rules/rehearsal.yaml`; the skill's copy is the SKILL.md section "Risks and
the follow-up email". Native windows: `CallPage.swift` (call page, transcript, follow-up), `Memory.swift` (call
memory, series), `Rehearsal.swift`; statistics in `HomeStats.swift` (`CallMetrics`).

## Install (beta)

1. Download the dmg from the release page:
   [Pacenote.dmg](https://github.com/bodco/live-tips/releases/latest/download/Pacenote.dmg).
   Open it and drag **Pacenote** into Applications.
2. **First open:** the beta is not notarized by Apple yet, so macOS blocks the first launch. Open
   **System Settings > Privacy & Security** and press **Open Anyway** (on macOS 14 a right-click >
   **Open** also works). After that it opens normally. Check the download first against
   `SHA256SUMS.txt` in the release: `shasum -a 256 ~/Downloads/Pacenote.dmg`.
3. The **Setup** window checks what is there and installs the rest: the Python modules, the speech
   model and the local AI model. Each step gets a tick when it is done. In total it is about
   2.5 GB, and nothing needs an administrator password.
4. Add your Claude API key in Settings > Keys (it is stored in Keychain) and check the spending limits in Settings > AI.

Requirements: macOS 14.4 or newer on Apple silicon. Since 0.24.1 Setup downloads its own Python 3.13
(python-build-standalone, pinned URL and SHA-256 in `app/Resources/setup.sh`, `PY_*`); a Python 3.10 to 3.14 already
on the Mac is only the fallback when no own Python works yet. Expect rough edges: this is a beta.

Python packages (0.24.1): `app/Resources/python/{recorder,tips,voices}.lock` hold exact versions with hashes, made from
the `*.in` files by `app/buildtools/lock.sh` (needs uv); setup.sh installs them with `--require-hashes` and its `check`
compares the installed versions with the lock, so a release with new locks updates every Mac at its next Install.

### Python and package updates (release step, PB-131)

After an app update Pacenote brings its own Python and packages in line by itself (`ComponentRefresher.swift`,
`SetupModel.refreshAfterUpdate`): once per app version, in the background, never during a call or a transcription
(including standby and a transcription waiting for a call), it checks `python`, `venv`, `recorder` and `tips` and
installs again only what is out of date (a part never installed stays for Setup). `check python` is OK only when the own
Python is exactly `PY_VERSION`; `install python` unpacks and checks the new one next to the old one and swaps them only
then, so a failed download or check keeps the Python that works. A failure stops the run, keeps the version it had, shows
the reason with Retry in Settings > Components and is tried again after `ComponentRefresh.retryAfter` (3 hours);
`logs/setup.log` has the output. Other jobs on the own Python or venv (`ComponentRefresh.pythonJobs` over `ps`, the
embedding server left out) also hold it. While a step installs, `AppDelegate.launch` refuses a call with `refresh.hold`
and a transcription waits (`ComponentRefresh.startGate`); the run then stops at the next step, except that after a
`venv` rebuild `recorder` and `tips` always follow. A swap cut short (`python.old` without `python`) checks as out of
date and is repaired by `install python`. When the link downloader is installed, yt-dlp is upgraded at most once a
week under the same rule; an attempt Setup was busy for does not use up the week.

Every release (and out of turn for a security fix):

1. Check [python-build-standalone releases](https://github.com/astral-sh/python-build-standalone/releases) and the
   CPython security releases for the minor in `PY_VERSION`.
2. A new patch: `app/buildtools/lock.sh python <3.13.x> <tag>` (downloads the archive, checks its SHA-256 against the
   release's `SHA256SUMS`, writes `PY_VERSION`, `PY_TAG`, `PY_SHA`, `PY_SIZE` into `setup.sh`). It refuses another
   minor: a new minor is a deliberate decision (the upper bound of `py_supported`, `--python-version` in `lock.sh`; a
   CoreChecks test fails when they drift from `PY_VERSION`).
3. New package versions: `app/buildtools/lock.sh` (needs uv), then commit the locks with the release.
4. Say it in the CHANGELOG ("Python 3.13.x" or the packages and why).

## Using Pacenote: start a call

1. Menu bar icon (or the Dock icon) > **Start call…**
2. **Project**: recordings, notes and the prep live in this project's folder. A workspace is for general calls about several projects.
3. **Title**: a short name of the call, e.g. "Weekly sync". It also links the call to its prep (see below), so keep the same title you gave the prep.
4. **Call context** (optional, strongly recommended): what the call is about and where to look, e.g. "pricing for phase 2, see the estimate and last week's notes". Before the call starts Claude gets this text, the project's current state (`_notion/current-state.md`) and the project files that local search finds for it.
5. **Audience**, **Meeting type**, **Microphone**, **Languages**, then **Start**.

### Prep made in Cowork

A prep is a brief, fact cards and, for a presentation, an outline and slides that Claude builds in Cowork from your project files, Notion and the tracker 10-30 minutes before the call. Tips are much better with it.

- **How to make one:** in Start call press **Copy request for Cowork** and paste it into Cowork in the same project. The request already names the call title, time and your context.
- **Where it lands:** `<project folder>/live/prep-<date>-<HHMM>-<title>.brief.md`, `.cards.json`, `.facts.json` (plus `.outline.json` and `.slides.json` for a presentation).
- **Which prep is used:** on Start the app takes `prep-*` files younger than 3 hours from that folder. Only a prep whose name matches the call title is used ("Weekly Sync" matches `...-weekly-sync`); a prep made for another call is never used, so its brief and internal facts cannot leak into the wrong meeting. Each file kind is taken separately, so a prep without slides still gives the brief and the facts.
- **How to check before Start:** the **Prep** block says "Prep found: <title>" in green when a prep matches the title. When the only fresh prep is for another call, it says so in orange and that prep is not used. In every state there is a button that copies the Cowork request for this call (title, time, project, call context), so the next prep can be made while an older one is still in the folder. The block rechecks the folder every 5 seconds and when the project or the title changes.
- **Without a prep:** the call still works. Claude uses the call context, the project's current state and local search, and the local layer (fact cards, the "❓" question cards, HELP NOW) runs as usual.

### Standby: open the window before the call

**Recording starts: When the call begins** (in Start call) opens the tips window early, while you
wait for the others. Nothing is recorded and there are no microphone warnings yet. Recording
starts by itself when the other side has been speaking for about 5 seconds, or at once when you
press the green **Start** in the window. The red **End call** ends the call. The Cowork skill has
the same standby.

### Presentation: split view

With meeting type **Presentation** and a prep that has slides (`<stem>.slides.json`), the tips
window splits into 2 halves: slide cards with the full text of your speech, and the usual tips
stream.

- Cards scroll one slide at a time (snap); move with the arrows, the ◀ ▶ buttons or the wheel.
- A timer with a limit in minutes scales the time of each slide to fit. **Auto** turns the slides
  on schedule with a short signal and warns 10 s before the end of a slide. The pace line shows
  your words per minute.
- **Trim** hides the paragraphs marked as safe to skip. **My slides / All slides** switches between
  your part and the whole deck.
- Paragraph kinds: read aloud, may skip, a hint (not to be read), a colleague's line right before
  your part.
- At the end a table compares the plan with the actual time of every slide.
- 📑 hides or shows the cards, ⇄ swaps the 2 sides (remembered). The window grows towards the
  cards, so the tips stream stays where you put it.

### See-through window

In the tips window, ⚙ > Display > **Opacity** fades only the window background. The text stays fully opaque and
gets a soft halo in the background colour, so it stays readable over whatever is behind the
window, even at low opacity.

### FAQ

- **Do I need Cowork open during the call?** No. Pacenote calls the Claude API itself with your key from Keychain. Cowork is only needed for the prep and for the wrap-up you ask for later.
- **Can I change the microphone during the call?** Yes, in the tips window (Mic menu). "System default" follows macOS; choosing a device keeps it even if macOS switches.
- **What is Local AI?** A small model on this Mac (built-in bge-m3, or your Ollama) that matches facts and cards by meaning and powers HELP NOW and project search. Settings > AI explains the engines and how to add another one.
- **Which "❓" cards are shown?** Only for a line that really asks (a "?" or a question word first; never a greeting, small talk, an exclamation or a cut sentence, PB-248) and that names you, has a work word (estimate, deadline, status, price, release…), or a question about time or amount ("when…?", "how much…?"). Rule: `rules/triggers.yaml` > `question_card`.
- **What does it cost?** Usually $0.10 to $1.20 per hour of a call; the menu shows this call and this month against the limits from Settings.
- **Does it write to Notion?** Yes, if Settings > General > "Write the call summary to Notion" is on and the Notion token in Keys can see the project's Meetings DB. After the call it appends a "Live Tips" section (wrap-up and the transcript file) to this meeting's page, found by `Date` within 20 min of the start, or creates the page. Menu bar > "Send last call to Notion" does it later. Details: docs, section 14.2.
- **Can the app and the Cowork skill record the same call?** Yes. The app writes only `<call>.app.*` files with its own recorder, so nothing is shared; expect about twice the CPU. `livetips_m0.report` and `livetips_m0.judge` compare the two afterwards (docs, section 14.3). `livetips_m0.judge` (rubric v1, app and skill) is now a developer command only; the app runs the selective judge v2 `livetips_m0.quality_judge` (PB-92, `rules/quality.yaml`, tests `spikes/m0/tests/test_quality_judge_pb92.py` and CoreChecks `qualityJudgePB92`). How far its scores can be trusted is measured with `livetips_m0.judge_calibration` (PB-95: golden set, agreement per judge model, `research/pacenote-judge-calibration-2026-12-04.md`); a change to the judge's prompt, rubric or request code needs a `rubric.version` bump and a new row in `rules/quality.yaml > calibration.fingerprints`, or `test_judge_calibration_pb95.py` fails.
- **Speakers?** As in the skill: the "Who is speaking?" card offers the project's people, names you give appear in tips and in the Notion summary and are remembered in `<app folder>/voices`. On or off: Settings > AI > Speakers.
- **Interviews?** Start call > Meeting type Interview > Your role: Observer (someone else interviews a candidate), Interviewer (you ask) or Coach (you are the one being interviewed). Tips follow the role, as in the skill.
- **A different model for one call?** Start call > Tip model. Settings > AI sets the default.
- **What if Claude is slow?** With "Second request when Claude is slow" on (Settings > AI), a request with no answer after 2 s (classify) or 3 s (tip), or one that fails at once, is sent again and the first good answer wins. Both are billed and counted in the limits.
- **Whose voices are remembered?** Your team's for every project, a client's for that project only, nobody's on a call marked Public call in Start call. Settings > AI > Speakers lists the library; Forget removes a person.
- **Notion mirror?** Settings > Integrations > Notion > Local copy of Notion > Set up sync runs the bundled `notion-mirror/mirror.py` from the app with its config, state and logs in `Application Support/<app folder>/notion-mirror/` (PB-167, `LiveTips/NotionMirror.swift`, rules in `LiveTipsCore/NotionMirrorBuiltin.swift`, CoreChecks `notionMirrorBuiltinPB167`). Every 2 hours at background priority, paused during calls, preparations and Meeting Sheet builds. A mirror you run yourself is left alone until you press Move into Pacenote.
- **Shortcuts?** Control-Option-H is HELP NOW and Control-Option-P pauses tips, also while the meeting app has the focus. They are shown in the menu bar menu, on the HELP button and in Settings > General > Shortcuts.
- **Where are the files?** Transcript, tips and wrap-up data: `<project folder>/live/`. App logs: `<app folder>/logs/`.

## How tips are decided (0.5.1)

Local signals route a line (vocative name + request, second-person question, new request, the PM's commitment go straight to the tip model; a name in the third person never counts). The gist is shown first and the full tip replaces it. Before showing, the engine checks the tip is still open (the PM has not answered, the numbers were not said) and that every number exists in the brief, facts, cards or transcript. Presentation: keyword facts and question cards only on explicit questions. Details: docs, section 14.5.

## M0 spike

Measures whether direct, event-driven model calls reach the target: from the end of the
question to the tip on screen, median 5 s or less, p90 8 s or less.

```
cd spikes/m0
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q tests
cp config.example.json my.json        # set model ids, labels, name aliases, secrets file
.venv/bin/python -m livetips_m0.replay --config my.json --md /path/to/<stem>.md --out runs/r1
.venv/bin/python -m livetips_m0.report runs/r1 --calls-root /path/to/live
```

The replay feeds each transcript line at the moment the recorder wrote it (from
`<stem>.md.timing.jsonl`), so the real ASR lag is included. Keep `--speed 1` for latency numbers.
Outputs go to the run folder only: `<stem>.app.tips.jsonl`, `.app.llm.jsonl` (role, model,
tokens, cache reads and writes, cost, timings), `.app.timing.jsonl` (spans per event).

The local layer (keyword and semantic facts, cards, the "❓" items; `recorder/src/transcriber.py`) has its own replay,
with the same classes, the thresholds from the app's `config.json` and the same embedding model:

```
<work>/Tools/LiveTips/.venv/bin/python tools/replay_local.py --md /path/to/<stem>.md --out /tmp/rl \
    --config <work>/Tools/LiveTips/config.json --embed-url http://127.0.0.1:11435 --compare
```

The replay clock replaces the wall clock, so cooldowns and the topic window behave as live. `--compare` lists what
showed live and not in the replay and the other way round, and the semantic decisions by reason
(`below threshold`, `not a question, topic not held`, `cooldown`). Run it on the Mac against the running engine:
`--model-dir` runs the int8 model in-process anywhere, but on another CPU its vectors differ slightly (cosine about
0.985), which moves the cases near a threshold. The same holds for batching: the model quantizes each request as a whole, so lines are embedded one per request, as live. The live `<stem>.semantic.npz` seeds the fact and card vectors.
The output holds call text: keep `--out` outside the repository.

The embedding server's memory (PB-473, measured on an M1 Max with ONNX Runtime 1.23.2): the int8 session rests at about
940 MB of physical footprint, and ONNX Runtime keeps the buffers of the largest model call for the server's life. So a
CPU model call holds at most `MAX_CALL_TOKENS` padded tokens (texts x the longest of them, 8 x 512, `embed_server.py`):
16 texts of 512 tokens peak at about 1.32 GB instead of 1.71 GB, in the same time. Calls of up to 8 texts, and of up to
16 texts of at most 256 tokens, are unchanged, so their vectors are the same. Switching the arena or memory patterns
off saved under 100 MB, and switching prepacking off saved nothing and doubled the time of a line.

### Pipeline

1. Local cue detection on each final line (no model): name of the PM, question, second person,
   new requirement, commitment by the PM, frustration. Cue words are in `rules/triggers.yaml`.
2. Strong signals go straight to the `tip` role. Weaker ones go to `classify` (fast model) first.
3. The `tip` role streams JSON with `gist` first; the time the gist is complete is logged.
4. The diet runs in code: rate limit for non-red tips, no non-red tip while the PM speaks,
   one tip per topic. Invalid model output is never shown.
5. Prompt caching: rules, call header with brief, and the fact book are three cached system
   blocks; the transcript tail is the only volatile part.

### Providers

`livetips_m0/providers.py` keeps the model behind a small interface: Claude API (streaming,
prompt caching), any OpenAI-compatible server (for a local model; not measured yet), and a fake
provider for tests.

### Spending limit

`budget` in the config: a soft and a hard limit per call and a hard monthly cap kept in a small
local ledger. At the hard limit model tips stop and only the local layer runs.

## Meeting Sheet (0.10.0)

The preparation of every call type except Transcript builds a Meeting Sheet instead of a brief. User guide: docs,
section 14.1x. The design rules: every AI route is equal (the sources, access checks, size and readers are shared
and run before any model), nothing is cut silently, every fact has a source, a locator, a date and a status, the
PM's edits survive a refresh, Google uses no restricted scope.

**Layout.**

| Part | Where | What |
|---|---|---|
| Sidecar package | `spikes/m0/livetips_m0/sheet/` | `schema.py` (validator), `presets.py` (rules + the PM's presets), `readiness.py` (rules, auto questions, stale), `method_gaps.py` (PB-112, Sales on only: a question and a Gaps row per open criterion of the call's method, `value.ask` for "Unknown, ask on the call"; words and places in `rules/sales.yaml > prep.gaps`), `merge.py` (`protect_edits`), `sources.py` (link kinds, access, fix actions, Move to Sources, candidates with "why"), `readers.py` (pdf, pptx in `presentation.xml` order, xlsx, docx, csv, md, txt, html; stdlib only), `size.py` (tokens per script, windows, plans), `prompt.py` (one contract for all routes), `build.py` (passes, merge, conflicts, refresh diff, the report), `derive.py` (files for the live layer), `web.py` + `linkedin.py` (crawl plan, robots.txt, captured pages, the profile parser), `lookup.py` (the folder search during a call: `FolderIndex` reads the folders once in the background at call start, refreshed lazily after 300 s; a search has `lookup_max_s`, default 1 s), `aftercheck.py` (questions and best outcome after the call) |
| Rules | `rules/meeting-sheet.yaml` | The block library (title, fields, `only_if_data`, which live file a block feeds), the presets (blocks, quick or expert, readiness rules), the readiness rules, settings (`stale_months: 6`, `remind_minutes: 30`, `default_mode` rules, auto questions), the qualification methods (names from `rules/sales.yaml`) |
| Windows | `rules/ai.yaml > windows` | Context window, output and reserve per route and model, from the providers' documentation; `pass_cap` 250,000 tokens per pass, `near_share` 0.8; unverified numbers are marked `unverified: true` |
| Swift models | `LiveTipsCore/MeetingSheet.swift`, `SheetPipeline.swift`, `MeetingSheetOps.swift`, `BrowserCapture.swift` | Codable models with tolerant enums (an unknown value round-trips), the pure logic of Quick/Expert, diff counts, edits, export, the browser's plan and contact scrubber |
| Runner | `LiveTips/SheetRunner.swift` | Starts the sidecar with the route's key in the child's environment only, mirrors progress into `PrepRunner.shared` (Up next, the tips window and the queue work unchanged), asks before switching routes inline (`pendingSwitch`, shown by `SheetSwitchPrompt`; never an NSAlert), and a queued run or a run during a live call switches, writes `route_switch` into the report and posts a notice (`switchNotice`), ledger and usage lines. `PrepRunner.start` hands every call type except Transcript to it |
| UI | `LiveTips/MeetingSheet*.swift`, `UpcomingCallPage.swift`, `PacenoteBrowser.swift` | Quick and Expert (S1-S5), the sheet, readiness, sources, versions tabs, export (PDF through WKWebView), Settings > Meeting Sheet, the reminder, the Pacenote browser (non-persistent `WKWebsiteDataStore`) |
| Recorder | `recorder/src/transcriber.py` (`SheetLive`) | Reads `<stem>.sheet.json` directly: questions, Ask now, red lines, facts with source numbers, best outcome, slides, stand-up; drops the copies `derive.py` made from the same sheet |
| Custom presets | `<appRoot>/meeting-sheet/presets/*.yaml` | The PM's own presets; delete moves the file to `presets/_deleted/` |

**CLI.** `cd spikes/m0 && python -m livetips_m0.sheet <command> --request <request.json>` (or `--sheet <path>`).
Commands: `validate`, `readiness`, `presets`, `new`, `sources`, `candidates`, `size`, `build`, `refresh`, `derive`,
`export`, `webplan`, `webfetch`. Output is JSON on stdout; `build` and `refresh` print progress lines
(`{"progress": 0.4, "stage": "model", "pass": 1, "passes": 2}`) and end with `{"done": true, ...}` or
`{"error": ...}`. Exit codes: 0 ok, 1 invalid sheet, 2 unknown command, 3 bad input, 4 too much for one pass (choose
`plan: passes` or `compress`), 5 the model did not answer. A request (only `meeting` is required; invented names):

```json
{"meeting": {"title": "Lumenfield intro", "start": "2026-11-13T16:00:00+02:00", "event_id": "..."},
 "participants": {"ours": [{"name": "Mike Carter"}], "theirs": [{"name": "Emily Parker", "company": "Lumenfield"}]},
 "preset": "sales_intro", "blocks": ["header", "company", "qualification", "questions"], "method": "bant",
 "mode": "expert", "language": "en", "context": "free text; links in it come back as suggestions",
 "route": "code|api|codex|openai|gemini|local", "plan": "one|passes|compress",
 "sources": [{"path": "~/deck.pptx", "deck": {"owners": {"2": "Jake T."}, "minutes": 20, "qa_minutes": 5}},
             {"uri": "https://docs.google.com/document/d/<id>/edit"}, {"type": "linkedin_manual", "text": "..."}],
 "google": {"connected": true, "copies": {"<id>": "<live/google/...md>"}}, "notion": {"connected": false},
 "project": {"slug": "lumenfield", "root": "~/work/..."}, "base": "<root>/live/prep-2026-11-13-1600-lumenfield-intro"}
```

**Files of a call** (`<base>` = `prep-<yyyy-MM-dd-HHmm>-<slug>` in `<project>/live/`, so the live layer finds them by
name as before): `<base>.sheet.json` (the sheet), `<base>.sheet.md` (a readable copy), `<base>.sheet.v<N>.json`
(versions), `<base>.sheet.sources.json` (the report: per source used / reason / access / facts citing it, passes,
failures, tokens, cost, time), `<base>.sheet.request.json`. Text copies for Claude go to `live/.sheet-cache/<base>/`;
pages from the Pacenote browser to `live/sources/`. After a call: `<stem>.sheet-live.json` (questions asked) and
`<stem>.sheet-check.json`.

**Schema v1** (`"schema": "pacenote.sheet/1"`): `sheet` {id, title, meeting_ref, mode quick|expert, preset, language,
route, project, call_type, audience, participants, goal, blocks[], sources[], size_report, readiness, versions[],
built_at, refreshed_at, diff, deleted_facts[] (PB-100: ids the person deleted; Refresh and auto questions keep them
out, and the older values whose superseded_by is one of them)}; `block` {id, type, title, visible, only_if_data, order, method, facts[],
edited_by_user}; `fact` {id, label, text, source_ids[], locator {quote, line, page, url, slide, cell}, checked_at,
status found|not_found|needs_check|conflict|stale|edited, conflict_with[], origin model|user|readiness, value {level,
key, owner, due}, diff}; `source` {id, n, type, uri|path, title, size_tokens, chars, access ok|denied|unsupported|
pending, access_reason, fix_action, used full|summarized|truncated|skipped|not_used, reason, pass, auto, why[], deck,
modified_at}; `gap` {id, rule, text, block, fact, action add_question|find_again|mark_checked|drop_check|
assign_owner|add_source, severity blocker|warning}. Unknown keys are allowed; `schema.validate` checks types, enums,
unique ids, references and that a model fact marked found has a source and a date. The Swift models mirror it
(`meeting_ref.where` is `place` in Swift).

**Conflicts and stale facts.** Only attribute blocks (company, contact, tech stack, project context, qualification,
interview candidate, signals, header, fit) can conflict: the same label, different values, different sources. When
both sources are dated and differ, the newer wins (`found`) and the older is `stale` with `conflict_with` (shown as
"was X"); `conflict` remains when the dates are equal or unknown. A source's date is the date in its file name, else
its modification time. A fact is `stale` when all its dated sources are older than `stale_months`. `edited` and
`user` facts never go stale and are never replaced (`merge.protect_edits`).

**Derive, the fallback for live.** `derive.py` writes from the sheet `<base>.brief.md` (a generated readable copy,
first line `# Live Brief: ... Meeting Sheet`), `<base>.cards.json`, `.facts.json`, `.agenda.json` and, for a deck
source, `.slides.json`, so the recorder and the engine work with or without `SheetLive`. Derived cards and facts
carry `sheet_fact` (or `"sheet": true`); the recorder drops them when it reads the sheet itself, so nothing shows
twice. Without a `.sheet.json` the live layer behaves exactly as in 0.9.7 (golden replays unchanged).

**Tests.**

```
cd spikes/m0 && .venv/bin/python -m pytest -q tests -k sheet     # schema, presets, readiness, pipeline, web, live
cd app && swift build && swift run CoreChecks                      # meetingSheet0100, sheetPipeline0100,
                                                                   # meetingSheetUI0100, browserCapture0100
node app/WebTests/feed.test.js                                    # the sheet's questions in the tips window
```

Fixtures are invented only (`spikes/m0/tests/fixtures/sheet/`: Lumenfield, Orbit; people Emily Parker, Mike Carter,
Sarah M., Jake T.); never real leads. `tools/check_anonymized.py` and the em dash test run in the full pytest suite.
The web tests run a local `http.server` with its own robots.txt; never test against other people's profiles.

## Call recording (0.9.5)

`LiveTipsCore/RecordingCore.swift`: the settings (`AppConfig.recording`), the quality presets and their size an hour,
the file names (`<project>/video/<stem>.recording[-N].mp4|m4a`, `<stem>.recording.json`) and how the call's window is
found (`MeetingWindow`); `CoreChecks` covers them. `LiveTips/CallRecorder.swift`: ScreenCaptureKit (a display without
Pacenote's windows, or one window) and an AVCaptureSession for the microphone, both sounds mixed by their timestamps
into one AAC track, AVAssetWriter with 10 s fragments; pause keeps one file, stop and start make parts. Started by
`CallEngine.startCallRecording` (the request's `recording`) and by the tips window (`{"action": "rec"}`), stopped with
the call and before the app quits. `RecordingPicker.swift` (the window list), `RecordingSettingsPane.swift` (Settings
> Call recording), `RecordingRow.swift` (the call page), `DriveRecordings.swift` (resumable upload, `drive.file`, the
queue in UserDefaults). Since 0.11.0 (B7b): the folder ids per Google account in `Application Support/LiveTips/drive-folders.json`
(`LiveTipsCore/DriveCore.swift`: `DriveFolderStore`, migrated once from the UserDefaults keys `driveFolder|...`, which
stay for a downgrade); a saved id is used while Drive gives it (`DriveFolderState`: 404, trash, no write access or a
403 other than a rate limit is gone, everything else is "later"), a new "Pacenote" is made only with no saved id; every
Drive request has `supportsAllDrives=true`, searches also `includeItemsFromAllDrives` and `corpora=allDrives`. The
transcript in Drive (`DriveTranscript`, `<stem>.drive.json` next to the transcript) is rendered from `<stem>.named.md`
or `<stem>.md`, sent as `text/markdown` in one multipart request and updated with `PATCH` on the same id when its hash
changes. CoreChecks: `pacenoteDriveB7b`. `--rec-drive-test <file> [out.json]` uploads into the saved folder > Test. `--drive-b7b-test <file> <out.json>` runs the B7b paths against the live Drive in the same Test folder (video upload and rename, transcript made and updated in place, an unknown saved folder stops with Folder not available); the output has no tokens or emails. `--drive-b7b-cleanup <out.json> <id...>` moves such test files to the Drive trash. `--render-sheet-shots` also draws Settings > Call recording (six Drive states), the call page's recording line (three) and Settings > Account (signed out, signed in) from demo data (`LT_SHEETSHOTS_ONLY=settings-recording,row-recording,settings-account`); in that mode PacenoteAccount and DriveRecordings make no network calls and read no Keychain. PB-158: it also draws Settings > AI > Project memory (`LT_SHEETSHOTS_ONLY=settings-memory`: on with an update in progress and a failed project, collapsed, off, no projects, a long project name, the inline delete question, the engine-missing line, the large-store line and the narrowest pane at 700 pt) in English and Ukrainian, light and dark, from a fixed EvidenceService state (`SheetShotsMemory.swift`); no engine runs and no store is read. The recorder (`recorder/`) is not involved: the transcript works as before.

Sizes on this Mac: `"/Applications/Pacenote.app/Contents/MacOS/LiveTips" --rec-bench /tmp/rb 15` (better through
`open -n Pacenote.app --args --rec-bench /tmp/rb 15`, so the app's Screen Recording permission applies) records the main
screen with every preset and format and writes `bench.json`.

## Privacy

Audio and voice prints never leave the Mac, and a call recording leaves it only to the PM's own Google Drive when the
PM uploads it. With a Pacenote account (optional) the server keeps the account and its devices; from B8 also
summaries, decisions, tasks, call details and the Meeting Sheet, never audio, video or transcripts. In a team (PB-115)
the events of the calendars the person ticked go too, each only as title, start, end, number of other people and call
link (`LiveTipsCore/TeamCalendar.swift` decides which events, whether a request is made at all and builds the body,
CoreChecks `teamCalendarSX1`;
`LiveTips/TeamCalendarSync.swift` sends it and loads a lead's Home; contract in `docs/team/README.md`). Only text goes to the model API. Keys are read at
runtime (Keychain in the app, an environment variable or a secrets file in the spike) and are
never printed or logged.

## Pacenote account (0.11.0, B7)

Optional sign-in to the Pacenote server (private repository `bodco/pacenote-server`, https://pacenote-api.bodco.pm).
The design is the server ADR, section 5.1; the server API is `openapi.yaml` in that repository.

| Part | File | What it does |
|---|---|---|
| Core | `LiveTipsCore/PacenoteServer.swift` | The server address (override in UserDefaults `pacenoteServerURL`: https, or http to 127.0.0.1), the Keychain session (`SecretStore.Key.pacenoteSession`: refresh token, its expiry, email, name), parsing of TokenPair, `/v1/me`, `/v1/devices` and problem bodies, the sign-in body. Checked in CoreChecks (`pacenoteAccountB7`) |
| Service | `LiveTips/PacenoteAccount.swift` | Sign-in: the browser, `LoopbackReceiver` and PKCE like the Google accounts, but `GoogleScopes.signIn` (`openid email profile`) and `authURL(offline: false)`: no Google refresh token, the Google access token of the exchange is dropped. The ID token goes once to `POST /v1/auth/google`. Access token (15 min) in memory, refresh token (60 days, rotated) in the Keychain. **One refresh at a time** (`refreshing` task): the server revokes the device when a rotated refresh token comes back. A 401 on refresh ends the session here; no network or 5xx keeps it |
| Settings | `LiveTips/AccountSettingsPane.swift` | Settings > Account: sign in, the account and workspace, devices (sign out one or everywhere), Delete server data (two confirmations, `DELETE /v1/me`), what goes to the server and what never does |

The sign-in is separate from the Google accounts in Integrations on purpose: a person can sign in with one account and
keep calendars and Drive on another. The server checks the ID token's `aud` against `PN_GOOGLE_CLIENT_IDS`, which the
deploy takes from `PACENOTE_GOOGLE_CLIENT_ID`, the same value `bundle.sh` writes into `google_oauth.json`. Nothing
about calls is sent yet (B8).

### Two-factor sign-in (PB-12, owner 25.11)

TOTP (RFC 6238: SHA-1, 6 digits, 30 s), 10 one-time recovery codes, replace, turn off, the organization policy and the
staff reset. The server keeps the secret and the hashed recovery codes and checks every code; the app shows, asks and
sends. **The server and console part is in the server repository and was not in this branch.** The contract below is
what the app expects (`LiveTipsCore/TwoFactor.swift`); the server PR must match it or this file changes with it.

| What | Contract the app uses |
|---|---|
| State | `/v1/me` `auth.two_factor`: `enabled` (bool, required), `required` (an organization or the staff rule), `offer` (offer enrolment once, set by a support reset), `recovery_codes_left`, `enabled_at`. No `two_factor`: the section shows only the Touch ID switch, nothing else changes |
| Sign-in | A right password on `POST /v1/auth/email/login`, `/v1/auth/password/reset` or `/v1/auth/google/link` answers 401 `type: two_factor_required` with `challenge_id` and `expires_in` (default 300). Then `POST /v1/auth/two-factor/verify` `{challenge_id, code}` or `{challenge_id, recovery_code}` gives the TokenPair. Errors: `invalid_code` (`attempts_left`), `code_expired` or `challenge_expired` (back to the password), 429 `locked` with `Retry-After` (same counter as passwords). Google sign-in never gets a challenge |
| Turn on | `POST /v1/me/two-factor/setup` `{}` gives `{setup_id, secret (Base32), otpauth_uri}`; the app keeps `otpauth_uri` only when it is TOTP / SHA1 / 6 / 30 with the same secret, else builds it. `POST /v1/me/two-factor/confirm` `{setup_id, code}` turns it on and returns `recovery_codes` (10) |
| Replace | `setup` with `{code}` or `{recovery_code}` while on; the old secret stays valid until `confirm`, which swaps them (no new recovery codes) |
| Recovery codes | `POST /v1/me/two-factor/recovery-codes` with `{code}` or `{recovery_code}`: a new set of 10, the old set stops working. Recovery codes hold a letter; the app sends them lowercased, letters and digits only |
| Turn off | `DELETE /v1/me/two-factor` with `{code}` or `{recovery_code}`; 403 `two_factor_required_by_org` while required |
| Wrong code in Settings | confirm, setup with proof, recovery-codes and turn off answer a wrong code with 403 `invalid_code` (`attempts_left` optional), never 401: the app reads a 401 as an expired token, refreshes it and sends the same request again, which would spend a second attempt |
| Required, not set up | The server may refuse any other route of that account with 403 `two_factor_enrollment_required`; `/v1/me`, the two-factor routes, token refresh and sign-out must stay open. The app treats it like `required` in `/v1/me`. The server sets `required` only for accounts with a password (two-factor sign-in guards email and password; a Google-only account is never held on the gate) |

The app: `SignInWindow.swift` (step `twoFactor`, analytics sub `code` so the catalog stays as it is; `enrollStep`, the
setup gate), `PacenoteAccount.swift` (`pendingTwoFactor`, `verifyTwoFactor`, the settings calls; a reset or a Google link
that ends with the code records its events after the code; `askTwoFactorIfNeeded`: an offer opens Settings > Account
once per launch, never during a call (`UpdateService.callIsLive`); a requirement turns on `twoFactorGate`). The gate
(`PacenoteServer.gate` case `twoFactorSetup`, `gatedToSignIn`): while an organization requires two-factor sign-in and it
is off, the sign-in window shows the setup with Sign out in place of Cancel, and Home, onboarding, Settings and a new
call wait; a live call is never cut (the gate comes after it). It stays until the person closes the setup, so the
recovery codes are shown first; closing it while still off starts the setup again. `TwoFactorSettings.swift` (the
section and the sheet; the QR is drawn with CoreImage on the Mac; Copy marks the clipboard
`org.nspasteboard.ConcealedType`). Touch ID or the Mac password (`SecretStore.Key.signInLock`, LocalAuthentication
`.deviceOwnerAuthentication`): with it on, the saved session read at start waits in `lockedSession` and the sign-in
screen offers Unlock (asked by itself once per start); nothing reaches the server before that. An item that is there
but cannot be read counts as on. It is a screen lock: the session item in the Keychain has no Touch ID access control
(the combined secrets item would then ask for every key); a follow-up if that is wanted. CoreChecks `twoFactorPB12`.

### Service emails (PB-14, owner 25.11)

The emails (invitation, 2FA recovery code, security notices, inactive account warnings, plan request, new device
sign-in) are sent by the server (`pacenote_server/mail.py`: capture mode, suppression list, `mail_log`, the Platform >
Style look, EN and UK templates) and are built in the server repository. **They are not in this branch.** The app part
is the invitation's Accept link; the contract the server email must follow:

| What | Contract the app uses |
|---|---|
| Link | `pacenote://invite/<invite id>`, the id the lower-case UUID of `GET /v1/invites` `id` (`LiveTipsCore/CallLink.swift`, `InviteLink.url`). One trailing `/` is accepted; the server builds the link without it. Anything else after `invite/` (not a UUID, a nested path, no id) is a damaged invite link: it waits the same way and gets the "no longer open" notice on Home, never the call link one (`InviteLink.pick`, `isInvite`). An invite link among the opened URLs wins over a call link |
| In the email | Accept points to a console page that tries the link and, without the app, offers the console sign-up; the app link is never the only way |
| What the app does | Waits for sign-in, a required 2FA setup, onboarding and Home like a call link (`pendingInviteLink`, `CallLink.stillWanted`, 3 minutes; `InviteLink.step`), then `GET /v1/invites` (`PacenoteAccount.inviteLinkProblem`) and Settings > Account, where the open invite is on top with Join... It never accepts: any web page can open a `pacenote://` link, so joining stays a click in the app |
| After the server answers | The app checks again (`InviteLink.after`): a newer link (invite or call) came during the request: this answer is dropped, the newest link wins; the app left Home (sign-out, a required 2FA setup; a live call alone does not, like a call link): the link waits again, still dropped 3 minutes after it first came; else the screen opens |
| Not open | The id is not among the open invites after a good load: Home with the notice `org.invite.link.notOpen` (expired after 14 days, answered, withdrawn or sent to another email; ask for a new one). No answer from the server, or a 200 answer that is not a JSON list (`PacenoteServer.inviteList`): Settings > Account, nothing is claimed |

For the language of the emails the app sends `locale` (`en` or `uk`, the app language) only at register and forgot
password; a later change of the app language does not reach the server. CoreChecks `inviteLinkPB14`.

### Start link (PB-161)

`pacenote://start?project=<slug or name>` or `pacenote://start?meeting=<occurrence id or iCalendar UID>`, optional
`title`. The scheme is the one `bundle.sh` already registers (`CFBundleURLTypes`, `<bundle id>.call-link`). The
contract, the same for the future Windows client:

| What | Contract |
|---|---|
| Parse | `LiveTipsCore/StartLink.swift`, `StartLink.parse`: host `start`, no path (one `/` allowed), no user, port or fragment; keys only `project`, `meeting`, `title`, each at most once, exactly one of `project` and `meeting`; values trimmed, not empty, no control characters; `project` at most 200 characters and without `/` or `\`, `meeting` at most 512, `title` at most 200. Anything else (a token, a key, `record=1`) refuses the whole link: `StartLink.pick` gives `.malformed`, Home shows `startLink.bad` |
| Resolve | `StartLink.resolve`: a project by slug, else by name (any case; archived projects are not passed); a meeting by `CalendarService` occurrence id, else by iCalendar UID (the first occurrence that has not ended, else the latest). Not found: `startLink.noProject` or `startLink.noMeeting` on Home. `StartLink.step`: a meeting not found while `GoogleService.firstLoadPending` (Google accounts saved, first load after start not done) waits; `GoogleService.loaded` clears the flag after `refreshAll` and calls `takePendingCallLink` again |
| What the app does | `AppDelegate.application(_:open:)` keeps it in `pendingStartLink` (a start link wins over a call link, an invite link wins over both, the newest arrival clears the others) and `takePendingCallLink` waits for Home and `PacenoteServer.gate == .home` (signed in, 2FA setup done, onboarded), 3 minutes at most (`CallLink.stillWanted`). Then it only opens a form: a project goes to `StartCallWindow.startNow` (Quick prep), a meeting to `StartCallWindow.getReady` (its Up next model when there is one), a live call to the plan form (`StartCallWindow.show`, switching asks first). It never calls `launchAsync`: recording starts with the person's Start |
| Why inside `takePendingCallLink` | the PB-164 call graph guard counts every function of the six surfaces as a root; the start link reaches only sinks the call link already reaches, so it lives in the same entry point instead of adding a root |

CoreChecks `startLinkPB161` (parse, refusals, resolve, built links parse back, the app block never starts a call, i18n en
and uk).

## Plans and entitlements (0.19.0, B3; server 0.9.0, D41, D42)

What a plan opens comes from the server signed; the app only shows it. Spec: `research/pacenote-b2-entitlements-spec-2026-11-17.md`
(Project docs), contract: `claude/b6-entitlements-contract.md`.

| Part | File | What it does |
|---|---|---|
| Core | `LiveTipsCore/Entitlements.swift` | Built-in public keys (`pn-ent-1`), JWS EdDSA check (CryptoKit), the record of an organization (plan, `trial`, modules, quotas), the catalog (built-in version 1 and the signed `/v1/catalog`), the cache `<app root>/state/entitlements.json` (the signed strings as they came), `resolve` by spec 6.3 (`signedOut`, `live`, `stale(days)`, `soloFallback`), `Rights.level/can/quota/state` with the four states, `due`, `featureModules` (What Pacenote can do -> module), `priceText`. CoreChecks `entitlementsB3` |
| Store | `LiveTips/EntitlementsStore.swift` | Fetches `/v1/catalog` and `/v1/entitlements` with `If-None-Match` at launch, after sign-in, when organizations change, every 6 hours, after a 402/403 plan or quota answer and when `entitlements_etag` in `/v1/me` differs. A new cache is taken only when it resolves `live` |
| Requests | `LiveTips/PacenoteAccount.swift` | Every request carries `Pacenote-Problems: 2` (403 `type: plan`, 402 `type: quota`); the user and device ids from the access token go into the session |
| Gates | `LiveTips/ModuleGate.swift` | `ModuleGate.allow(module, level)` at the entries of spec 2.1: Meeting Sheet (Quick, Expert), call start (`live_tips`), recording (audio, video), Drive upload, transcribe, search, series, follow-up, rehearsal, Notion ticks, and Try it in What Pacenote can do. Local modules are judged by the organization new calls go to. A closed entry opens `LockedModuleWindow` and logs `module_locked`; `ModuleBadge` marks entries in lists |
| Settings | `LiveTips/AccountSettingsPane.swift` (`AccountPlanSection`) | Plan per organization (`display_as`, Custom for a hidden plan), the beta mark (planned price struck through, 0, `billing_notice_days`), trial, limits, Request another plan (console `/org/{id}/plan`), stale and fallback lines |
| Telemetry | `LiveTips/TelemetrySender.swift` | The weekly batch goes to `<server>/v1/telemetry/batch` (202), on no answer or 5xx to the Worker (200) |

Not gated yet (inline, no single entry): `registers`, `learning`, `call_agent`, `sales` inside the Meeting Sheet; they
get a gate when a plan first closes one of them. Server modules are still checked by the server; `Org.teams` and
`Org.orgProjects` still come from `/v1/me` flags (the server derives them from the same plan).

## Screenshots for the website

The pictures on the Pacenote pages are made by the app itself, on demo data:

```bash
"/Applications/Pacenote.app/Contents/MacOS/LiveTips" --shots ~/Desktop/livetips-shots
```

It writes the demo projects (Orbit SaaS Launch, Internal Delivery Playbook in the Northwind Studio
workspace) and demo voices to `/Users/Shared/LiveTipsDemo`, never reads your own projects or the
Keychain, opens Start call, Start call in plan mode during a (faked) live call (`plan-call`), Home on demo calendars and demo transcripts (`home`), Settings (General, Notion, AI, Projects), the tips window and the
presentation mode, and saves each as `<name>-dark.png` and `<name>-light.png` at 2x. Convert them to
WebP and put them in the website's `public/live-tips/shots/`. Run it again after every visible change
in the app, so the site always shows the current windows.

Both shot modes (`--shots` and `--render-sheet-shots`) use a fixed demo state (PB-2), so that two runs of the same build
give the same pictures and a screenshot compare before a release shows only real UI changes. `main.swift` turns on
`ShotDemo` (`LiveTipsCore/ShotDemo.swift`) in these two branches only:

- a frozen clock, Wednesday 18 Nov 2026 10:25 local time (`ShotDemo.now`, used by the demo data, Home, Up next, the menu
  bar and the calendar; the tips page gets the same instant through a document-start script);
- live timers drawn as fixed text and the brand animations (route mark, listening ring, level bars) as a still frame;
- fixed component and permission state (`LiveTips/ShotDemoState.swift`): every required part installed, the call agent
  installed, the link downloader and the local model not installed, the app notarized, microphone, system audio and screen
  recording granted, a fixed free disk space; the live checks (`setup.sh check`, Ollama, `spctl`, disk sizes) do not run;
- the demo folders are removed and written again at the start of every run (`<out>/work` only when an earlier shot run
  wrote it: its `.pacenote-sheet-shots` marker, or from a build before the marker a support config pointing at
  `<out>/work/projects` and `<out>/work/app`; an empty folder counts too, `ShotDemo.claimWorkFolder`; any other folder
  there stops the run with exit code 2 and is not touched), and files written outside them get the frozen date too; the Meeting Sheet reminder sends nothing;
- before each picture the run waits for the background loads (`ShotDemoState.settle`) and, for the tips window, for the
  page and its fonts (`ShotDemoState.webReady`); a picture taken at the wait limit leaves a `PB-2 shot demo` line in the
  system log.

`tools/tests/test_shot_demo_pb2.py` fails on a new `Date()` in a shot screen (including `let now = Date()` passed on) and
on any `timeIntervalSinceNow` in the app target, until it uses `ShotDemo.now` (or `ShotDemo.isToday` and friends) or is
listed there with the reason it never reaches a picture. Other spellings of the real clock are not checked.

Outside the shot modes `ShotDemo.now` is `Date()` and nothing changes. Tests: CoreChecks `shotDemoPB2`,
`tools/tests/test_shot_demo_pb2.py`.

## Learning from corrections (0.9.3, 0.9.4)

The app and the skill learn from what you change and from how you rate tips. The rules are in `rules/learning.yaml`; they
are implemented twice, in Python (`spikes/m0/livetips_m0/learning.py`) and in Swift (`LiveTipsCore/Learning.swift`), and
the same input must give the same standing lessons in both. That is pinned by one shared fixture,
`rules/fixtures/learning-patterns.json`:

- `records`: the corrections log lines of several invented calls (`followup_instruction`, `brief_edit`,
  `card_onme_remove`, `tip_rating` with `tip_partly` or `tip_not_useful` and a reason chip), each with a file and a series;
- `expect`: the standing patterns that must come out (`kind`, `text`, `calls`). A pattern is standing when it repeats on
  two or more different calls (`calls: 2`); a rating on one call stays with that call.

Both suites read the fixture: `spikes/m0/tests/test_learning.py` (pytest) and the `CoreChecks` target of the Swift package
(`app/`, `swift run CoreChecks`). To change a rule, change `learning.yaml`, both implementations and the fixture in one
commit and run both suites. The log is `edits.jsonl`, schema 2: each line also carries `surface` (live, preparation,
after the call, speakers), `meeting_type`, `route` (the way to the AI of the job), `app_version` and `rules_version`.
The tips of a new call get the standing lessons as `tip_lessons` (`edits_log`), a preparation gets them through
`EditLog.promptBlock`. Use invented American names in the fixture, as everywhere in the repository.

## Telemetry (0.9.4, Help improve Pacenote)

Off by default. When a person turns it on (Settings > General > Privacy, needs the usage log on), the app sends the lines of
its usage log once a week (checked at launch and every 6 hours), complete days only, never days from before it was turned
on, with one random install id per Mac (made when sharing is turned on, kept until it is turned off). Never call text,
comments, names, projects, files, titles or emails. Show what is sent writes the next batch to `usage/next-batch.json`.

| Where | What |
|---|---|
| `rules/usage.yaml > telemetry` | the setting, the endpoint, the schedule and the list of what is never sent; the events and their parameters are in the same file |
| `LiveTipsCore/Telemetry.swift`, `LiveTips/TelemetrySender.swift`, `UsageLog.swift`, `SettingsView.swift` | building the batch, sending it, the usage log, the switch and Show what is sent (`CoreChecks` covers the batch) |
| `telemetry/worker.js` | the Cloudflare Worker `pacenote-telemetry`: `POST /v1/batch`, `GET /v1/health` |
| `telemetry/schema.sql` | the D1 tables: `batches` (one row per batch, the hour of arrival, the payload) and `event_counts` (the same events summed per day, event, parameters and version) |
| `telemetry/README.md`, `telemetry/wrangler.toml` | the short description and the deploy config |

**What `validate` in `worker.js` checks again on the server.** The header is schema 1 with an install id (hex digits and
dashes, 8 to 40 characters); `app_version`, `rules_version` and `ui_lang` are short plain strings; `from` and `to` are days
(`YYYY-MM-DD`); at most 20,000 events, each with a lower-case snake_case name of up to 40 characters, a day and flat
parameters (strings up to 80 characters, numbers, booleans: anything nested or longer refuses the whole batch with 400);
route names are checked the same way. A body over 256 KB gets 413, and an install may send 3 batches a day at most
(429). The Worker stores the hour of arrival, never an IP address or a user agent. `validate` has no automated test yet:
after changing it, try a good and a bad batch against a local `wrangler dev`.

**Deploy.** From a Mac where `wrangler` is signed in: `npx wrangler deploy` with a config that has the real D1 id. The
`wrangler.toml` in this repository carries a placeholder instead of the id on purpose: `tools/check_anonymized.py` rejects
UUIDs, so the working config (a copy with the real `database_id` and `main` pointing at `telemetry/worker.js`) is kept
outside git. A new database gets its tables from `schema.sql` (`wrangler d1 execute`). The endpoint address is in
`rules/usage.yaml`; a custom domain instead of `workers.dev` would be a change there and in the Worker's routes.

**Looking at the data.** Cloudflare dashboard > Storage and databases > D1 > `pacenote-telemetry` > Console, for example
`SELECT event, params, SUM(n) FROM event_counts GROUP BY 1, 2`. One test row from the first check (install id of zeros,
version `0.9.4-test`) is still there; delete it only with the owner's agreement.

## Default style per build (0.28.0, PB-152)

- `buildtools/bundle.sh` writes `PNDefaultStyle` into Info.plist from the variant's `defaultStyle`
  (`app/variants/<id>.json`); `PACENOTE_DEFAULT_STYLE` (`roadbook`, `broadsheet`, `volya` or `daybook`; any other value stops the
  build) still overrides it. In `swift run` or CoreChecks the default is Broadsheet. `AppConfig.buildDefaultStyle` reads it; a fresh config, a config without a style and the one-time 0.28.0
  pass (Roadbook moves to the build default, `appearanceStyleBuildPass` marks it done) use it. The mode never changes.
  `PNStyle.buildDefault` in PacenoteDesign stays Roadbook: the shot modes reset to it.

## Build variants (PB-23)

- One file per variant in `app/variants` (`pacenote.json`, `volya.json`): `name`, `bundleID`, `defaultStyle`, `mark`
  (shape `route-p` and four `#RRGGBB` colors for `buildtools/make_icon.swift`), `urls` (`api`, `console`, `site`,
  `website`, `privacy`, `terms`, `appcast`, `telemetry`, `source` (the GitHub repository for About and the manual
  update check); `api` and `console` required, the rest https or empty),
  `entitlementKeys` (key id to public key) and `shared` (fields kept equal to another variant on purpose: only `name`,
  `bundleID`, `defaultStyle`, `mark`). No host or key of any variant is written anywhere else in the app.
- `buildtools/bundle.sh <version> <build> [identity] [variant]` (or `LIVETIPS_VARIANT`) reads the file through
  `buildtools/variant.py` (`env`, `plist`, `check`, `name`, `validate`). Pacenote builds to `$SCRATCH/LiveTips.app`
  as before, another variant to `$SCRATCH/variant-<id>/LiveTips.app`. `LIVETIPS_BUNDLE_ID`, `LIVETIPS_APP_NAME`,
  `PACENOTE_DEFAULT_STYLE` and `PACENOTE_SPARKLE_FEED` still override the file for older scripts.
- Info.plist gets `PNVariant` (id, the URLs except the feed, the entitlements keys); `BuildVariant.current`
  (LiveTipsCore) reads it. A bundle without it has no addresses; an unbundled run (`swift run`, CoreChecks) reads
  `app/variants/pacenote.json` from the source tree (`PN_VARIANT=volya` picks another file).
- Before signing, `variant.py check` scans Info.plist, the binary and the bundled text files; another variant's host,
  key id, key or bundle id stops the build. The name is checked only where it names the app: `CFBundleName` and
  `CFBundleDisplayName` in Info.plist and `InfoPlist.strings` (a permission text or a comment saying Pacenote is not an
  identity). CoreChecks `variantPB23` checks the configs, the resolver and that no variant's host, key or bundle id is
  hard-coded in `Sources/LiveTips`, `Sources/LiveTipsCore` or the trees bundle.sh copies into the app, with a test
  Volya that has its own name and bundle id (`--pb23-rev <rev>` scans the sources of an older commit, `PB23_LIST=1`
  lists the hits). When a `LiveTips` binary newer than the sources sits next to CoreChecks (`swift build`), it is
  scanned too. pytest: `tools/tests/test_variant_build.py`.
- The app gets its bundle id (the Keychain service of its secrets) from `BuildVariant.appBundleID`: `Bundle.main`'s,
  or the source tree variant's `bundleID` in an unbundled run. The Application Support folder goes by the id's shape
  (`SupportFolder`): `LiveTips` for an id ending in `.livetips` (Pacenote's existing folder), `LiveTips-<last part>` for
  any other. `variant.py validate` stops when two variants with different ids would share a folder.

## Clean VM smoke test (PB-213)

`tools/release/vm_smoke/vm_smoke.py` runs a DMG through onboarding on clean macOS VMs (14.4, then the latest) with Tart.
Dry run: `python3 tools/release/vm_smoke/vm_smoke.py --dmg <Pacenote.dmg> --dry-run`. Disk check, ownership rule,
prerequisites and status (the live run is NOT VERIFIED): `tools/release/vm_smoke/README.md` (`README.uk.md`). Tests:
`tools/tests/test_vm_smoke_pb213.py` (a fake Tart; no VM, no download).

## Artifact gate (PB-202)

`tools/release/artifact_gate.py` checks a built app without AI tokens and without the network. Run it on the Mac, after
`bundle.sh`, on the integration build once per release:

```bash
python3 tools/release/artifact_gate.py ~/Library/Caches/livetips-build/LiveTips.app [variant]   # pacenote by default
python3 tools/release/artifact_gate.py --dmg <Pacenote.dmg> [--app-name Pacenote.app] [--no-readme]   # PB-244, the image
```

Notarization decides how `helpers-quarantine` runs. On the Mac, the quarantined helpers of an ad-hoc signed test app
did not answer `--help` within 20 s. PB-214 (`docs/qa/PB-214-qa.md`) showed why with the unified log: Gatekeeper presents
its "not from an identified developer" prompt (`show prompt: 1`, `type=NotDeveloperID`, `CoreServicesUIAgent: present
code-evaluation prompt`) and the helper waits in `_dyld_start` for the answer, which Open Anyway gives; from a copy in
Applications and from the mounted DMG alike. With no quarantine, or with the approved flag, it starts at once, and an
unapproved run can put a prompt on that Mac's screen. The app never runs such a helper (the recorder uses
`APPROOT/bin/audiocap`; `setup.sh install core` and `CallEngine.verifyCore` both strip the quarantine from what they
copy there; `tools/tests/test_pb214_quarantine_first_open.py` guards both). So the gate
first asks `spctl -a -t exec -vv` (read only, no dialog). Only `source=Notarized Developer ID` with rc 0 counts as
notarized. Anything else, including a missing `spctl` or a timeout, counts as not notarized: the helpers then run from
the temp copy with any quarantine removed, and the line says `quarantine part skipped, build not notarized (...)`.
The beta is not notarized (see Install above), so today's builds take that path and the gate stays green on a healthy
build without dialogs. A notarized build runs the helpers from a second temp copy that carries the quarantine
attribute; that path is not yet verified on a real notarized build.

One line per check, `PASS <check>: <detail>` or `FAIL <check>: <detail>`, then a summary line that names the failed
checks (a runner that keeps only the tail of the output still shows them). Every check runs even after a
failure; exit 0 only when all pass, 1 when a check failed, 2 for a bad argument or a machine that is not a Mac. A crash,
a missing tool or a timeout is a FAIL line. The app is never written to or launched: copies go to a temp folder.

| Check | What it proves |
|---|---|
| `files` | the files `bundle.sh` always copies are in the app: `REQUIRED_FILES` (the paths it names) plus `GLOB_COPIES` (fonts, `<lang>.lproj/InfoPlist.strings`, `skill/references/*.md`, expanded from the repo; a wildcard that matches nothing fails) |
| `minos` | every Mach-O slice (found by magic bytes, dylibs and frameworks too) has a minimum macOS <= `MIN_OS`, read from `app/buildtools/bundle.sh` (the only copy); a Mach-O with no minimum OS fails |
| `codesign` | `codesign --verify --deep --strict` |
| `identifiers` | the app is `<bundleID>`, `Helpers/audiocap` is `<bundleID>.audiocap`, `core/bin/audiocap` is `<bundleID>.recorder-audiocap` (`bundleID` from the variant file, or `LIVETIPS_BUNDLE_ID` as in `bundle.sh`) |
| `info-plist` | `CFBundleIdentifier` and `LSMinimumSystemVersion` match the variant and `MIN_OS` |
| `helpers-quarantine` | both `audiocap` helpers run `--help` (exit 0, `usage`, within 20 s): from a copy that carries `com.apple.quarantine` when the build is notarized, otherwise without quarantine and the line says the quarantine part was skipped |
| `fresh-approot` | in an empty temp APPROOT `setup.sh install core` works, `setup.sh check core` says `OK` and the installed `bin/audiocap --help` runs (the network steps of setup, Python and packages, are not part of it) |

`probe` means `setup.sh check core` plus the installed helper; the engine's Python module probe is left out because it needs the network installs. The quarantine value (notarized builds only) is `0083` in the `flags;hex time;agent;uuid` shape (PB-214 compared the shape with real downloads on the Mac: Chrome writes
`0081`; a Safari download was not available, so the Safari value itself is not observed); a DMG tagged with it passes the
attribute on to the app copied out of it.

Not checked on purpose: files `bundle.sh` writes only when something is set (`google_oauth.json`, the icon, Sparkle's
optional XPC parts). Tests: `tools/tests/test_artifact_gate_pb202.py` (parsers, version compare and the file list run
anywhere); with `ARTIFACT_GATE_APP=<built app>` on a Mac it also runs the real gate and three broken copies (newer
minos, a missing file, a changed sealed resource). On any Mac with clang (so in `mac_build.py --steps tools`) the
`test_fixture_app_*` tests build a tiny ad-hoc signed app for `MIN_OS` and prove that `minos`, `codesign` and
`identifiers` pass on it and fail on a raised minos (`vtool`), a changed sealed resource and a wrong helper identifier,
and that `helpers-quarantine` passes on it without writing the quarantine attribute (it is not notarized) and fails on
a helper that prints no usage. Tests with a fake `sh` (they run anywhere) cover the notarized and the not notarized
path, a missing or timed out `spctl` and a helper that times out. `test_no_required_entry_is_stale_against_bundle_sh` fails when
`bundle.sh` stops copying a required name. The release gate will run the command above once on the integration build,
once the owner session wires it into `private/team/gate.py`.

### The disk image (PB-244)

`tools/make_dmg.py --app <Pacenote.app> --volname "Pacenote <version>" --out <file>.dmg --readme "app/buildtools/dmg/Read
me first.txt" --version <version>` makes the image every build line ships: the app, an `Applications` link, "Read me
first.txt", `.background/background.tiff` (the 1x and 2x pictures of `tools/dmg/` joined by `tiffutil`) and a
`.DS_Store` that fixes the window (640 x 468, no toolbar or sidebar; everything sits in the top 440 pt because Finder's
bounds may count the title bar), Pacenote on the left and Applications on the right. The `.DS_Store` is written by the script (`tools/dmg/vendor/`: `ds_store` and `mac_alias`, MIT, with their
licenses; the same pair dmgbuild uses) on a writable copy and the copy is converted to UDZO, so no Finder AppleScript or
GUI session is needed and it runs over SSH. The layout numbers live in `make_dmg.py` only; `tools/dmg/make_background.py`
redraws the pictures from them (standard library only). `tools/check_dmg.py <dmg or mounted folder>` is the release gate
check (format UDZO, `.DS_Store`, `.background`, the link to /Applications, one app with the right name, the first step of
"Read me first", the layout in the `.DS_Store`, the background set; `--app-name` and `--no-readme` for the own build
line). `python3 tools/release/artifact_gate.py --dmg <Pacenote.dmg> [--app-name ...] [--no-readme]` is the artifact
gate step for the image: it gives a copy the quarantine attribute (as a download has), checks the format is UDZO,
mounts it with hdiutil the way Finder does (no `-readonly`, no `-mountpoint`, so it lands under `/Volumes` and a
writable image shows up as a writable volume), checks that the app there is what `AppLocation.classify` calls a disk
image (PB-206's Move to Applications offer: a path under `/Volumes/` on a read-only volume), then runs the
`check_dmg` checks on the mounted folder. It launches nothing; the offer on screen is checked by a person on the Mac.
The build scripts in `private/` and the release gate call these tools once the owner session wires them. Tests: `tools/tests/test_pb244_dmg_layout.py`; the
last test builds and checks a real image and runs on a Mac only (`mac_build.py --steps tools`). How Finder draws the
window is not observable from a script: look at it once on a Mac after a layout change.

## Updates (0.16.0, Sparkle 2)

- Sparkle comes from SwiftPM (`app/Package.swift`, pinned in `Package.resolved`); `buildtools/bundle.sh` copies
  `Sparkle.framework` into `Contents/Frameworks`, signs its helpers and the framework, and writes `SUFeedURL`
  (the variant's `urls.appcast`, `https://pacenote.bodco.pm/appcast.xml` for Pacenote; a variant without an appcast
  builds with updates off) and `SUPublicEDKey` into Info.plist from `PACENOTE_SPARKLE_PUBLIC_KEY` in
  the build machine's environment. PB-24 (SEC-02): `buildtools/sparkle_keys.sh` checks it before `swift build`;
  missing or not a Sparkle EdDSA public key (base64 of 32 bytes), the build stops. A developer build with updates off
  sets `PACENOTE_SPARKLE_OFF=1` (the log then says "sparkle: no PACENOTE_SPARKLE_PUBLIC_KEY in the environment,
  updates are off in this build"). With `SUPublicEDKey` Sparkle installs only updates whose EdDSA signature matches;
  without it `UpdateService` keeps updates off. `tools/tests/test_sparkle_key_pb24.py` also checks that no tracked
  file holds a private key or `sign_update`'s key file option.
- The private EdDSA key never enters this repository: it lives in the maintainer's login Keychain with an offline copy
  outside the repo. Sign a release DMG with Sparkle's `sign_update` (in the SwiftPM artifacts of the build folder) and
  write the feed with `tools/make_appcast.py`; the feed's source is `public/pacenote/appcast.xml` of the website
  sources, published with the site after the DMG is in the GitHub release.
- `UpdateService.swift`: scheduled finds never open Sparkle's window (gentle reminders): the menu bar dot, the line on
  Home and Settings > About > Updates say it. No background checks during a call; a restart waits for the call to end.
- Testing an update without publishing: build a higher build number into a DMG, sign it, write an appcast with an
  `http://127.0.0.1:<port>/` enclosure, serve the folder locally and point the app at it with
  `defaults write <bundle id> updateFeedOverride http://127.0.0.1:<port>/appcast.xml` (Sparkle refuses `file://`).
  `defaults delete <bundle id> updateFeedOverride` returns to the real feed.

## The website (pacenote.bodco.pm)

The site is separate from PM Control Tower, the author's other project, and has no source in this repository. Its pages
are part of the PM Control Tower website source (github.com/bodco/tower.bodco.pm, Astro 5): the content in
`src/content/pages/{en,uk}/pacenote*.md` (the product page, `-details`, `-pricing`, `-compare`, `-privacy`, `-terms`)
and `changelog.md`, the routes in `src/pages/pacenote/` and `src/pages/uk/pacenote/`. One source gives two builds:

| Build | What it makes |
|---|---|
| `npm run build` | the PM Control Tower site; `/pacenote/*` there are redirects to pacenote.bodco.pm (`scripts/pacenote-redirects.mjs`, `src/data/pacenote-domain.json` with `"live": true`) |
| `npm run build:pacenote` | `PACENOTE_KEEP=1 astro build`, then `scripts/csp.mjs`, then `scripts/pacenote-site.mjs dist dist-pacenote`: the standalone Pacenote site |

`dist-pacenote/` is the built site and nothing else. It is copied into github.com/bodco/pacenote.bodco.pm (built files
only, never edited by hand) and served by GitHub Pages from `main` under the custom domain (`CNAME`, a DNS record
`pacenote` pointing at `bodco.github.io`). Publishing happens only on the owner's command, together with a release.

What makes it its own site:

- `src/components/PacenoteHeader.astro` and `PacenoteFooter.astro`. `Base.astro` renders them for `brand="pacenote"` instead
  of the PM Control Tower header and footer. The header has Overview, How it works, Pricing, Compare, the language and
  theme switches, GitHub and Download. The footer has the product pages, the downloads, `CHANGELOG.md` and the guide on
  GitHub, the privacy policy and terms of this site, Analytics settings, and "Also by bodco: PM Control Tower".
- `Base.astro` with `brand="pacenote"` also sets the accent, the favicon, the title suffix, the share image and the
  breadcrumbs and JSON-LD that point at Pacenote; `Feature.astro` makes the breadcrumbs "Pacenote / page".
- `src/pages/pn404/[v].astro` is the 404 page. It is built only with `PACENOTE_KEEP=1`, so the PM Control Tower build
  has no such page; `pacenote-site.mjs` writes it as `404.html`.
- `scripts/pacenote-site.mjs` copies the six pages (`SUBS`: the home, `details`, `pricing`, `compare`, `privacy`,
  `terms`) in both languages, the assets, Pacenote's own `favicon.svg`, `favicon-32.png` and `apple-touch-icon.png`, and
  writes `site.webmanifest` for Pacenote. It rewrites the links (everything outside `/pacenote/` goes to
  https://tower.bodco.pm, `/pacenote/x/` becomes `/x/`, also in canonical, hreflang and og:url), writes `sitemap.xml` with
  hreflang, `robots.txt`, `CNAME`, `.nojekyll` and the README of the site repository (the text is in this script), and
  `csp.mjs` recomputes the Content-Security-Policy.
- The version lives in `src/data/pacenote-version.json`, the `v:` fact of the details and compare pages, the "Version"
  fact of the product page and the "New in" list there; every release adds a row to `changelog.md` (English and Ukrainian).

Before publishing: `npm run check:text` (fails on a long dash, on the numbers 11 to 22 written as words and on words
from the local `.private-words`), `npm run build:pacenote`, a look at `dist-pacenote` (`python3 -m http.server 8765
--directory dist-pacenote`, then http://127.0.0.1:8765/, English and Ukrainian, light and dark, a narrow window), and
`npm run build` compared before and after: every file outside `/pacenote/` must stay the same, except `lastmod` in the
sitemap. The privacy policy and terms of the app (`PRIVACY.md`, `TERMS.md` and the Ukrainian files) are the short
versions of the site's pages and are compared with them at every release; the section about the website itself exists
only on the site.

## Call folders (0.26.2)

One folder per call: `<project>/live/<YYYY-MM-DD>-<slug>/`, made by `CallLayout.folder` (`LiveTipsCore/CallLayout.swift`,
`recorder/src/call_layout.py`, `spikes/m0/livetips_m0/call_layout.py`; the rules are in `rules/call_layout.yaml` and the
three implementations are checked against it). On top only what a person reads (`.md`, `.app.md`, `.notes.md`,
`.app.notes.md`, `.brief.md`, `.app.brief.md`, `prep-*.sheet.md`); everything else of the call is in `.work/`.
`CallLayout.place(name, in:)` decides where a name goes, `sidecar(of:_:)` replaces `stem + suffix` everywhere, `files(live:)`
lists both layouts. In `live/` itself stay `commitments.jsonl`, `rehearsal-lessons.jsonl`, `lessons.md`, `sources/`. Code
never builds a call path by hand and never lists `live/` directly.

PB-247: a rehearsal (title or slug opens or closes with "rehearsal") never feeds project memory. The rule and the
lessons store are one module in two identical copies, `recorder/src/rehearsal_memory.py` and
`spikes/m0/livetips_m0/rehearsal_memory.py` (pytest compares them; the bundle lists the recorder copy). A new reader of
past calls or of a register filters with `rehearsal_memory.is_rehearsal` / `commitments.from_rehearsal`; a reader of
the folded register for a real call uses `commitments.load_real` (no rehearsal item, tick or join; `open_items` for the
tips and `sheet/tracker.collect` do), while writers and the cleanup keep `commitments.load`. The live lookup
(`sheet/lookup.py`: `walk_files`, `deep_files`, `_register_scoped`) skips rehearsal folders, `rehearsal-lessons.jsonl`
and the register events a rehearsal wrote. `prepcontext._excluded_reason` and `sheet/sources.folder_files` (the
preparation's folder sources and the evidence ingest) skip a rehearsal folder or file kept outside `live/` (excluded
reason "rehearsal").

- **Migration.** `CallMigration.runAtLaunch()` (`LiveTips/CallMigration.swift`, 8 s after launch, off the main thread) runs
  `CallLayout.migrate(live:)` for every active project, workspace and the app's own `live/`. Move only; a call with a file
  written in the last 10 minutes (`quietSeconds`, 600 s) is skipped until the next launch; a clashing name is left and counted;
  idempotent. `CallHistory.relocate` rewrites the paths of `history.json` from the report, so notion links, hidden
  flags and cost stay. The log line in `logs/app.log` has counts and folder names only, never titles.
- **Dry run.** `migrate(live:dryRun: true)` touches nothing and reports what would move. `Pacenote --call-folders-dry-run
  <out.txt>` writes that for every live folder (calls, file counts, busy, conflicts) for a look before a release.
- **Reassign** (`CallReassignService`): moves the call's files, removes the old call folder only when it is empty.
  `prep-*` files are not moved with a reassign.
- **Skill and tools.** `skill/SKILL.md` (section Call folders), `recorder/bin/lt` and the sidecars write into the call
  folder (`mkdir -p .work` first) and take paths only from `lt start` or `status.json`.
- **Checks.** CoreChecks `callFolders`, `callFoldersB4`; pytest `spikes/m0/tests/test_call_folders.py`.

## Prompts in Settings (PB-8)

The PM's additions to a default prompt (Settings > General > Advanced > During calls > Prompts). The rules are in
`rules/prompts.yaml`; `LiveTipsCore/PromptAdditions.swift` and `spikes/m0/livetips_m0/prompt_additions.py` implement it and
are checked against it (CoreChecks `promptAdditionsPB8`, pytest `spikes/m0/tests/test_prompt_additions_pb8.py`).

- **Store and transport.** `<app>/state/prompt-additions.json`; every engine child gets its path in `LT_PROMPT_ADDITIONS`
  (`AIRoute.env`, `PrepRunner`, `SheetRunner`). A new spawn of the engine must set it too.
- **Where it is added.** Always on the finished text (after `.format`), at the very end of the prompt, through
  `prompt_additions.append` or `.block` (Swift: `PromptAdditions.append` for the Claude Code brief). A new prompt that a
  user may change gets an id in `rules/prompts.yaml` and both twins.
- **Stamp.** `<stem>.prompts.json` in `.work/` (`write_stamps` / `writeStamps`), copied with the prep files at the call
  start (`CallEngine`, `lt adopt_prep`). A run loads the store once at its start (`PA.load()`) and passes that snapshot
  to every `append` and to `write_stamps`, so an edit during a long run changes neither. **Log.**
  `state/prompt-additions-log.jsonl`, never sent; both files are skipped by Export diagnostics. **Telemetry.**
  `prompt_additions {prompt, has_additions}` only.
- **Default text.** `python -m livetips_m0.prompt_additions --defaults` reads the live constants; Settings shows that.

## Help cards (PB-178)

Two card files exist today, and they are not the same (65 cards in `docs/help/cards.yaml`, 64 in `rules/help_cards.yaml`,
the last one added by PB-193). **The model reads `rules/help_cards.yaml`** (`docs_ask.py`, `CARDS_FILE`): its cards are the
pieces Help > Ask about Pacenote hands to the AI and the answer when no AI route works. **`docs/help/cards.yaml`** is the
source of `tools/gen_help_cards.py`, which writes `app/Sources/LiveTipsCore/HelpCatalog.swift`; CoreChecks
`helpCardsPB178` checks that file, and `AskAbout` does not read it. Reconciling the two files is a separate chore.

**The docs map (PB-193).** Before the model picks anything, `docs_map.py` builds a short map from the English guide
`docs/en/live-tips.md` (one line per heading, large headings split into labeled parts) and from `rules/help_cards.yaml`
(one line per card with its words in both languages). Step 1 reads the map and names sections by short ids, code turns
the ids into the text of those sections, and step 2 answers from that text. The map is rebuilt from the two files on
every run, so after a docs or card edit nothing else needs refreshing. Spec: `docs/specs/PB-193-ask-reasons-over-docs.md`.

`docs/help/cards.yaml` holds one card per feature or settings group (what it does, how to turn it on and off, where,
limits, setting ids, docs anchor, topic; EN and UK). How to write a card: `docs/help/README.md`; the full rules: spec
`docs/specs/PB-178-ask-about-pacenote.md`, sections 3 and 9.

- **After every change to the cards or to the headings of `docs/<lang>/live-tips.md`:** `python3 tools/gen_help_cards.py`
  (checks, then writes `app/Sources/LiveTipsCore/HelpCatalog.swift`; never edit that file by hand).
- **At every release** (the CHANGELOG and docs step): `python3 tools/gen_help_cards.py --report` lists settings entries
  with no card and docs headings no card links to; `--seed` adds a stub card for each new entry. Write the stub's text, set
  `status: reviewed`, run the sync. A stub is never shipped.
- **Checks.** `tools/check_help_cards.py` (pytest `tools/tests/test_help_cards.py`): setting ids exist, docs anchors are
  live headings and EN/UK keep the same headings, card shape in both languages (320 characters, no em dash, no code, no
  Ukrainian first names), `help.ask.*` strings in both languages, the generated catalog is current. CoreChecks
  `helpCardsPB178` (`HelpCardsChecks.swift`) repeats the ids against the compiled `SettingsSearch.entries` and the freshness.

## Responsiveness (PB-99, owner 25.11)

The target: a click shows something within 100 ms, and the main thread is not busy for more than 250 ms on Home and
Get ready. How to check it on a real Mac: use those screens, then `grep "stall:" logs/app.log`.

- **Measuring.** `MainThreadWatch` (`LiveTips/Responsiveness.swift`, started at launch, off in the shot harness) posts a
  probe to the main thread every 0.1 s from a background queue, one at a time; a probe that waits more than 250 ms
  (`StallMeter.budget`) writes `stall: main thread busy <ms> ms (screen <last screen_view name>)` to `logs/app.log`.
  A stall from about 350 ms on is always caught, a shorter one sometimes; the number is a lower bound.
- **Start call.** `AppDelegate.launchAsync` (Home hero, the Home auto-start banner, the upcoming call page, Get ready)
  answers the refusals at once (module, sign-in, base set), then runs `CallEngine.preflight()` (core file check, audio
  helper probe up to 4 s, Local AI wake up to 6 s) off the main thread and the rest of `launch` on it with
  `start(preflighted: true)`. `CallStartState` (a `PendingGate`) shows Starting… on every Start button (a spinner on all
  but the Home hero's primary button) and drops a second click until the start ends. The other callers (menu bar panel,
  Start call form, the tips window's switch) keep the sync `launch`, which answers Starting… while an async start runs.
  `adoptPrep` no longer waits for `lt prep-check` on the main thread: the tips window, the tips engine and the consent
  come after it, in the old order; a check still running after 20 s is given up (`PrepDoneOnce`, one app.log line), so
  the call goes on.
- **Get ready.** A second Get ready on the same call (model id or calendar event) brings the open window forward
  (`SheetPrepWindow.openWindow`): no second window, no second Up next entry. `SheetCLI.run` writes the request and
  builds the process (config, Keychain environment) off the main thread unless the caller passes `started`.
  `SheetFiles.earlier` is kept 3 s per call like `path`.
- **Checks.** CoreChecks `responsivenessPB99` (the gate, the 250 ms budget, the log line, the prep completion running
  once, no sync `launch` in Home, the auto-start banner, the call page and Get ready).

## Speech model memory on the Mac (PB-463)

The recorder's memory grew by 0.7 to 1.6 GB during a call (28.12: 2.35 to 3.22 GB on an 8 GB M2, 2.7 to 4.0 GB on a
32 GB M1 Max). The cause is MLX's buffer cache: MLX keeps freed buffers for reuse, and by default the cache may grow
as large as its memory limit. The model itself (MLX active memory) does not grow.

- **Measuring.** The recorder logs `mlx memory: active A GB, cache C GB, peak P GB` when the model has loaded, every
  `log_every_s` seconds of a call (300) and at its end (`rules/asr.yaml > mlx_memory`, `transcriber.mlx_memory_line`,
  numbers only). The peak is the peak since the previous line. The lines come from the call loop, never the speech
  thread, and only when `mlx.core` is already loaded; Windows (faster-whisper) never logs them.
- **The limit.** Right after the model loads (`Whisper.__init__`, after the warm-up decode) `mx.set_cache_limit` is set by
  the computer's memory: 256 MB up to 8 GB, 512 MB up to 16 GB, 1024 MB for 24 GB and more (`cache_limit` there). The MLX
  calls are the top-level ones of MLX 0.29.3 (`get_active_memory`, `get_cache_memory`, `get_peak_memory`,
  `reset_peak_memory`, `set_cache_limit`), with the older `mx.metal` names as a fallback.
- **Measured 30.12** (M1 Max 32 GB, MLX 0.29.3, mlx-whisper 0.4.3, Large v3 Turbo, a 12 min synthetic English
  recording made with `say`, cut into 89 phrases of 2 to 14 s with a fixed seed, two call languages, the real
  `transcriber.Whisper`; the process footprint read with `footprint`, in MB as it prints them; 12 runs in a scratch
  folder, in the order off, 256, 2048, off, 256, off, 512, 1024, off, 256, 512, off):

  | Cache limit | Peak footprint (MB) | MLX cache at the end (MB) | RTF |
  |---|---|---|---|
  | none (5 runs) | 3631 to 3722 (the first run: 2713 after the load, still rising at the end) | 1872 to 1875 | 0.110 to 0.122 |
  | 2048 MB | 3722 (the limit was not reached in 12 min) | 1872 | 0.124 |
  | 1024 MB | 2910 | 1025 | 0.121 |
  | 512 MB (2 runs) | 2397, 2400 | 512 | 0.109, 0.119 |
  | 256 MB (3 runs) | 2182 to 2197 | 258 | 0.110, 0.121, 0.132 |

  MLX active memory was 1543 MB at the end of every run. The text of all 89 phrases was the same in all 12 runs.
  Against the neighbouring run without a limit the speed was: 256 MB -0.3% and +1.8% (+10% in the first pair, while
  Swift builds of other work held the load average at 120 to 164), 512 MB -0.8% and +4.1%, 1024 MB +1.9%. The runs
  without a limit differ by up to 11% among themselves, so these differences are the noise of a shared Mac, not the
  limit. One more 256 MB run in the recorder's thread shape (load and limit on the main thread, decoding on a worker
  thread, a memory line every second from the main thread): cache at most 267 MB, the same text, RTF 0.109, no error.
  The limit also covers Transcribe a recording (`fromfile.py` loads through `new_whisper`). Not measured: an 8 GB Mac,
  a call longer than 12 minutes, the voices and the line embedding during a call (only the speech model ran), the other
  models (q4, Small, the file model).

## Performance log: which release has right numbers (PB-464)

`PerfSampler` (`logs/perf.jsonl`, `logs/perf-calls.jsonl`) read the process list wrongly on the Mac up to and including
0.36.3: `proc_listallpids` returns the number of pids, and the sampler divided it by 4 as if it were bytes, so it saw
about a sixteenth of the processes, and the old ones (a long-running app, its recorder) were the ones left out.
Pacenote's own parts, the app itself included, were often missing from a line, and the load of Pacenote (and so
`other_cpu_pct`, the Mac's load minus Pacenote's) was wrong. **0.36.4, the first release after 0.36.3, is the first with right
numbers.** Do not compare `perf.jsonl` and `perf-calls.jsonl` of 0.36.3 or older with newer ones (the `n` of a role,
the CPU, memory, disk and energy of the parts, `other_cpu_pct`); the machine-level fields (load, power, thermal state,
memory pressure, swap, `sys_cpu_pct`, GPU) were right before. A part whose role could not be read at its first sight is
asked again at the next readings (up to `PerfSampler.roleTries` = 4 readings, then it is settled as none) instead of
being kept as "none" for the whole call.
Windows has its own reader (`perf.rs`) and is not affected. Check: CoreChecks `perfSamplerPB464`.

## Design package and themes (PB-144)

One source, one generator, one package. In Ukrainian: [Packages/PacenoteDesign/README.uk.md](Packages/PacenoteDesign/README.uk.md).

- **Source.** `design/themes/` holds the themes, the only copy in git: `_themes.js` (Roadbook, Broadsheet),
  `themes.volya.js` (Volya), `themes.daybook.js` (Daybook and the project colours of the Day screen), `_web.js` (the web-only tokens: borders, hero type, the web-only Classic values) and `_shared.js` (the spacing
  scale `SPACE` and the CSS stack of each font family `FONT_STACK`, written into `PN.Space`, `--space-1..6` of the
  tips `tokens.css` and the web font stacks; the lock covers it) and `_classic.js` (Classic, the app's values: `PNTheme.classicLight` and `classicDark` in `PNTheme+Tokens.swift` and the shared-role variables of the tips `:root`, in the GENERATED CLASSIC block of `tokens.css`; the lock covers it; the web Classic takes its published colours, fonts, caps and radii from it too, PB-160 task 4). Each style has Light and Dark.
- **Generator.** `python3 scripts/gen-theme.py` writes `Packages/PacenoteDesign/Sources/PacenoteDesign/PNTheme+Tokens.swift`,
  the generated block of `app/Resources/tips/tokens.css`, the web console theme `design/themes/web/theme.css` and
  `design/themes/web/webtheme_tokens.py`, and `Packages/PacenoteDesign/themes.lock`. `--check` exits 1 when any of
  them is out of date; `tools/tests/test_design_package.py` and `test_theme_volya.py` run it.
- **Version.** The package version is `Packages/PacenoteDesign/VERSION` with a section per version in its
  `CHANGELOG.md`. A changed source, or a changed generated JSON (a rule of the generator such as `NEW_DEFAULTS`; `themes.lock` records both hashes), under an unchanged version stops the generator (exit 2): bump the version, add the
  section, run it again. A bumped version without its `## VERSION` section in the package `CHANGELOG.md`, or a missing
  or unreadable `themes.lock`, stops it too. So a new theme reaches a client app only with a new version.
- **Package.** `Packages/PacenoteDesign` has `PNTheme`, `PNStyle`, `PNThemeModel`, `PN` (colours, radii, spacing,
  type), the button styles, `PNBadge`, the cards (`ltCard`, `IconTile`, `WindowHeader`, `LTPrimaryButton`), the text
  roles and the mark (`RouteMark`, `PacenoteSymbol`, `PacenoteWordmark`, `Brand`). The app depends on it by path
  (`app/Package.swift`) and re-exports it once (`@_exported import PacenoteDesign` in `main.swift`), so app files need
  no import. Still in the app: Pacenote screens, the spinner, the level bars, the menu bar icon, the own controls
  (`PNControls.swift`) and the Volya component kit (`Volya/VolyaComponents.swift`, which uses the app's strings and
  spinner; a later step). The package has no font files: the app's are in `app/Resources/Fonts`, and `main.swift` adds the sources'
  folder to `PNFonts.directories` for runs outside the bundle.
- **Tags.** A package release is tagged `design-vMAJOR.MINOR.PATCH` in this repo (the app's tags stay `vX.Y.Z`). A
  client app pins a checkout of the repo at that tag and depends by path, or uses a mirror made with
  `git subtree split --prefix Packages/PacenoteDesign` and tagged `MAJOR.MINOR.PATCH` (SwiftPM needs `Package.swift`
  at a repository root for a URL dependency). Details in the package README.
- **Server.** The server's `scripts/gen-web-theme.py` builds the same two web files from the same two sources. The
  one-line change there: its source folder default becomes this repo's `design/themes`
  (`REPO.parent / "app" / "design" / "themes"` in the workspace layout, or `PACENOTE_REDESIGN_SRC`). Its output then
  equals `design/themes/web/` except the header comment; the alternative is to copy the two generated files.
- **Boards.** The canvas board generator is `design/boards/build.py`. It embeds `design/themes/_themes.js` in every
  board, and an `%%INCLUDE(name)%%` of a file that exists in `design/themes/` (the web boards include `_web.js`, and
  `_classic.js` comes in right before it) is read from the repo, not from the board sources:
  `python3 design/boards/build.py --src <folder with NAME.src.html> --out <folder> NAME...`. The board sources stay
  with the boards.

## Calls package (PB-145)

The call parts another Mac app uses with the same implementation. In Ukrainian:
[Packages/PacenoteCalls/README.uk.md](Packages/PacenoteCalls/README.uk.md).

- **Package.** `Packages/PacenoteCalls` (version in `VERSION`, sections in its `CHANGELOG.md`), library
  `PacenoteCallsCore`, Foundation only. 0.1.0 has `CallHost` (what a host app provides: storage root, user, org,
  server client, display name, log), `MeetingCallLock` and `CallStartPlan`. It imports nothing of the app and reads
  no app state; `tools/tests/test_calls_package.py` checks that. The app (`LiveTipsCore`, `LiveTips` and
  `CoreChecks`) depends on it by path in `app/Package.swift` and imports it where used.
- **One call per meeting.** `AppDelegate.launchAsync` takes `MeetingCallLock.acquire` for the call's calendar event
  off the main thread, before `CallEngine.prepareStart` writes the start's files (not when a call already runs here:
  `beginOpen` answers that as before; a lock the engine still keeps from the last call is freed first, so Pacenote
  never refuses itself). `launchCommit` frees it when the start fails and hands it to `CallEngine.meetingLock`, which frees it when the recorder ends. A host app holding the
  same meeting refuses the start with `call.heldElsewhere` ("This meeting's call is already running in {app}"). The
  key is the calendar event id (`MeetingCallLock.calendarEventID`, which `CalendarService` uses for its ids); a call
  without a calendar event takes no lock. Only a held lock (`EWOULDBLOCK`) refuses; any other error gives no guard
  rather than a refused call. The lock is a `flock` (freed by the system when an app quits or crashes)
  in `~/Library/Application Support/LiveTips/call-locks`, opened with `O_CLOEXEC` so the recorder never inherits it.
  An orphan recorder left by a quit app holds no lock. Checks: CoreChecks `callLockPB145` (a real second process
  holds the lock).
- **Start plan.** `CallStartPlan.plan(for:)`: `.hostApp` opens only the tips window; `.pacenote(openMeeting:)` is
  what `launchCommit` uses and keeps the old behaviour.
- **Sample host.** `Samples/HostSample` (a command line program, no window) depends on both packages by path and
  starts a call the host way. The gate's `swift` step builds `app/`; the sample is built by the `tools` step
  (`test_sample_host_builds`; `PN_SAMPLE_SCRATCH` points it at a cache).
- **Tags.** A package release is tagged `calls-vMAJOR.MINOR.PATCH`. A host app pins a checkout at that tag and
  depends by path, or uses a mirror made with `git subtree split --prefix Packages/PacenoteCalls`, as for the design
  package. Details in the package README.
- **0.2.0 (stage 2).** `CallHost` gains `calendar`, `aiRoutes` and `callEnded(_:)`, each with a default (a 0.1.0
  host builds unchanged). Calendar: `CallCalendarSource`, `CallCalendarDay.events(on:from:)`, `CallCalendarEventID`
  (`GoogleService` makes its "g:" ids with `CallCalendarEventID.google`, `CalEvent.fromGoogle` uses `isGoogle`).
  Brief freshness: `CallBriefFreshness` holds the rules of `rules/freshness.json` (the scan and the stale rule,
  used by `Freshness.compute`) and Home's "prepared" rules (used by `StartCallModel.prepFits` and
  `adoptExistingPrep`); `LiveTipsCore.PrepOwnership` is gone (its checks in `prepOwnership` now call the package).
  After the call: `CallSession` (lock, then one `callEnded` event) and `CallServerSync` (only relative paths below
  the client's base URL, only through `CallServerClient`). Pacenote's own call end is unchanged (the engine frees its
  `meetingLock` as before). AI routes: `CallAIRoutePlan` and `CallAIRouteReport`; `LiveTipsCore` now depends on the
  package for `AIRouteAdapter`, which maps Pacenote's routes to kinds (`local` model on this Mac, `code`/`codex`
  signed-in account, the keys) and gives `AppConfig.AIRoutes.order` (and so `AIRoute.order`) Pacenote's own order
  (`AIChain.order`) through `.pacenote(order:)`, unchanged. The notes after a call log one route report line in
  `logs/app.log` ("AI route: after_notes: answered by ..."). The account sign-in (PB-98) stays in the app. Checks:
  CoreChecks `callsPackagePB145s2` (calendar ids and the day, every freshness boundary, the session with its lock and
  event, the sync paths with a fake client, the route order and reports, and the adapter equal to `AIChain.order`
  for every job, chain and choice).
- **Not yet.** The Meeting Sheet views (Quick and Expert), the tips window (`PrompterController`, `Resources/tips/`)
  and the call engine are still in the app: they reach nearly every app file (`StartCallModel`, `SheetDraft`,
  `PrepRunner`, `AIRoute`, `CallEngine`), so they move in later slices behind `CallHost`.

## Build cache

Every build uses one shared SwiftPM scratch folder, `~/Library/Caches/livetips-build`
(`buildtools/bundle.sh` takes it from `LIVETIPS_SCRATCH`, the default is this folder). Rules:

- Build in the shared folder. A separate `livetips-build-<name>` is only for a worktree that builds
  at the same time as another session; it is removed when that work ends.
- Bundles made for checks and screenshots (`out-N`, `rel-N` inside the cache) are throwaway.
- At the end of a work session or before a handoff run `buildtools/prune_cache.sh`
  (`--dry-run` first to see the list). It keeps the compiled state and the newest 3 `out-*` and
  `rel-*`, and removes the other bundles and per-worktree caches older than a day.

Without this the cache grew by several GB a day (14 GB in November 2026).

## Quality gates (ub-mode)

Since 0.8.3 the code is held to [ub-mode](https://github.com/unclebob/ub-mode): every function under CRAP 10
([crapper](https://github.com/unclebob/crapper)), no duplicated structure scoring 0.8 or more
([dryer](https://github.com/unclebob/dryer)), and mutation testing of each changed file
([mutator](https://github.com/unclebob/mutator)). The tools need Python 3.11+. Run them from the folder you
analyze; their output goes to `.metrics/` (ignored by git):

```bash
cd spikes/m0
~/code/Tools/crapper/crapper --coverage-command 'python -m coverage run -m pytest -q tests && python -m coverage lcov -o target/coverage/python/lcov.info'
~/code/Tools/dryer/dryer --threshold 0.8
~/code/Tools/mutator/mutator --use-existing-coverage --test-command 'python -m pytest -q -x tests/test_routing.py' livetips_m0/routing.py
```

The tools cover Python and TypeScript. The Swift app and the tips window's JavaScript are not covered by
them; they keep their own checks (`CoreChecks`, `app/WebTests`).

Baseline on 2026-10-28, worst first, is the work list: the tips engine (`spikes/m0`) has 299 functions, 100
of them at CRAP 10 or more (the largest: `Engine._run_situation`, `Engine._run_tip`, `live.run`); the recorder
(`recorder/src`) has 267 functions, 50 with complexity 10 or more (`transcriber.main` is the largest) and one
duplicate pair; `routing.py` is done. Each change brings the functions it touches under the gate.

Status on 2026-10-29 (0.8.4): every function of the shipped engine (`spikes/m0/livetips_m0`) is under CRAP 10;
what is left over the gate are the developer bench scripts (`asr_bench`, `embed_bench`, `embed_equiv`,
`semantic_eval`, `skill_baseline`, `report`), which the app never runs. dryer finds no duplicate
pair at 0.8. The Notion mirror (`notion-mirror/`, the same file as `tools/notion-mirror` in pm-control-tower),
`tools/` and `keepalive/` have tests of their own and are under the gate (the mirror's own `--selftest` is left
as it is). The recorder (`recorder/`) is not changed without the owner, so its numbers stay as above.
How the behaviour is pinned before a split: `tests/test_golden.py` replays a synthetic call through the engine in
9 configurations and compares every output file; `notion-mirror/tests/test_mirror_golden.py` runs the mirror
four times against a fake Notion and compares the written tree.

