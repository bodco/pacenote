# PB-55: After the call, what was said against the previous state (GraphRAG G5)

Status: design note, step 1 of PB-55, then the code in the same branch. Behind the flag `evidence_store` (off by
default). With the flag off nothing here runs, nothing of the store is imported, and the notes, the register and the
follow-up prompt are byte-equal to today.

Read for this note: `docs/specs/PB-52-g2-evidence-store.md` (sections 7.1, 7.3, 7.4, 11.2, 11.5, 12),
`docs/specs/PB-53-g3-related-evidence-in-preparation.md` (sections 4.4, 8, 10), `docs/specs/PB-54-g4-live.md`, the
code of `callnotes.py`, `followup.py`, `commitments.py` (`record_notes`, `link_events`, `suggestions`, `fold`),
`identity.py`, `evidence/search.py` (`prepared`, `entity_card`), `evidence/ingest.py` (`ingest_register`,
`register_fold_at`), `evidence/related.py` (`source_ids`), the G0 bench `bench/g0/run.py` (`run_after`) and
`gold.yaml` (`after_call`), and in Swift `CallEngine.swift` (`writeCallNotes`, `makeMeetingNotes`,
`rewriteCallNotes`), `Evidence.swift` (`EvidenceLive.sidecarBlock`), `MeetingNotes.swift`, `CallPage.swift`.

## 1. Problem

After a call the notes' action items go into the register (`commitments.record_notes`). An item that repeats an
open task of an earlier call becomes a second task unless G1 can join them by a Tracker ID or an explicit reference
of a known client. Otherwise G1 only asks the PM ("Looks like the task from 10.11, is it the same?"). G0 counts the
result: 5 duplicates and 4 wrong identity outcomes on A, B and C alike (`results/*-2026-11-28-pb53s2r12.json`),
while confirming every G1 suggestion would leave 0 duplicates. The notes also never say what changed against what
the project already knew.

## 2. What G5 does (acceptance lines)

1. **A `### What changed` section in the after-call notes** (inside `## Meeting notes`, so the call page shows it):
   one line per task of this call (updated, new, or a possible match that was not linked) and per decision that may
   replace an earlier one. Every line carries a quote and a locator of the earlier evidence.
2. **Follow-up**: the follow-up draft gets the same changes as short statements (no locators), so an update of a
   known task is written as an update, not a new promise.
3. **Update the existing task instead of a new one**: a task of this call that matches exactly one earlier open task
   under strict rules (section 4) is joined to it in the register (`op same`), and its due date moves to the one said
   on this call.
4. **No false agreements**: a join never turns a "we will try" into an agreed commitment (section 4, modality).
5. **Fully local**: no model call, no network request; a read-only store and a local register write.
6. **Client scope and exclusions before ranking**: candidates are only the earlier tasks and decisions the store
   lets this call's scope see, with this call's own sources excluded (G2 section 11.2 step 1), before any matching.
7. **Generated summaries never count as confirmation**: notes are derived; no G5 line says "agreed" or "confirmed",
   a quote whose source is derived is marked "from notes", a G5 join is written `by: app-auto` so the store never
   treats it as a PM edit, and topic summaries are not read.

## 3. Where it runs

`callnotes` after `_register_tasks` (all three writers: the notes after a call, `--meeting`, `--rewrite`), only when
the app passed `--evidence '<json>'` and that JSON has the flag on and a project uid (the same block the tips engine
gets, `EvidenceLive.sidecarBlock`). The app passes it only with `features.evidence_store` on; Python checks the flag
again with `evidence.enabled()`. Without the argument nothing is imported. A missing, unreadable or newer store gives
no section and no register write: the notes stay as today. G5 never fails the notes (the `_write_then_check`
pattern).

`as_of` is the call end (the transcript's last write); the store is opened read-only. The store's own pass runs after
the notes (`EvidenceService.notesWritten`), so the store holds the state before this call. The live register file
decides the current status and the PM's rejections; the store decides visibility. A candidate must pass both.

## 4. Matching (the strict join)

For every task of this call that is open or a proposal and not yet joined to another call's task (the notes' items
and the call window's items alike), the candidates are the earlier tasks that:

- are open or a proposal in the register and visible in the store's scoped fold at `as_of` (`prepared(scope,
  exclude=own sources)`, the events of other clients never pass);
- were created before it, on another call;
- have the same person (`identity.same_person`, strict) and a non-empty `identity.scope_match`; on `suggest` (a
  client unknown, only the series title in common, which two clients can share, such as "Weekly sync") the earlier
  task is a candidate only when the store puts it on this scope's client (side `own` of `search.prepare`: its written
  client, a series, call or text mark naming the client; a call without a scope joins only under the one-client rule
  below); otherwise the
  section asks ("Maybe the same as ..., not linked: the earlier task has no client, only the meeting title matches");
- have a close text (`commitments.close_text`) or the same explicit reference ("item 13");
- were never rejected or split from it by the PM;
- have the same modality (both proposals or both agreed).

The join is written only when the call's client is known (a scope from the Meeting Sheet) or the project has at most
one client, and there is exactly one candidate. "At most one client" counts client folders, not folders: the union of
the store's `meta.labels` (the client folders a meeting series or an earlier sheet names, written by the last full
pass) and `client_scope.labels(root)` now, never `meta.label_universe` (every folder, docs and src included). A store
without a finished pass (no `last_pass` or no `labels`) is not a one-client project, so nothing is joined until the
first index (fails closed). A scope from the sheet always means two clients (`client_scope.decide`), so with a scope
the `suggest` check above always applies. With two or more candidates (an unlabelled look-alike under the
same title counts), a modality mismatch, or no known client,
nothing is joined; the section asks instead ("Maybe the same as ..., not linked: ..."), and G1's suggestion stays on
the Tasks tab. The join is `{"op": "same", "id": <this call's id>, "to": <earlier id>, "by": "app-auto", "source":
"g5"}`; the PM undoes it with the existing G1 split (`commitments split`), which also keeps the pair apart for good.
Like every G1 join it applies to the engine's register, preparation and the skill; the app's Tracker window does not
read `same` yet (G1 known limit, `rules/commitments.yaml`) and still lists both tasks: a follow-up task. The joined
task's due is: the latest due the PM set by hand on either task (an edit with a due not from notes, a rewrite or G5,
by time; a due the PM cleared counts), else this call's due when it names one, else the earlier task's due. The
`same` alone can move a due (G1's fold brings the due of the task with the later text or owner edit, and gives a task
without a due the other's), so G5 folds the register with the join and, when the due differs from that rule, writes
one `op edit` with it (`source: g5`, review round 6). G5 never writes `done`, `agree`, a supersede or a `pm_override`
row.

`as_of` is the transcript's modified time; when the transcript cannot be read there is no section (a fold at "now"
could see tasks of later calls).

A live call is kept in a call folder `live/<date-slug>/`, and its own register sits next to the transcript: the call
window writes it during the call (`engine.write_register`, `register_dir` of `live.py`) and `_register_tasks` adds
the notes' tasks to it after `record_notes` has matched them against the window's items and ticks. With the flag off
this stays exactly as on main. With the flag on, before G5 runs, `callnotes._carry_register` copies this call's
events of that register (and of the call folder when the app passed the `.named.md` from `.work/`) into the
project's register (`call_layout.live_folder`, `live/commitments.jsonl`), the one G5, the store and the Tracker read.
So a task ticked done in the window stays done, a window item is compared like a notes item, and the call folder's
register is left as it is. The copy is idempotent (an event already there is never written twice). It also runs
when the notes have no `## Meeting notes` section (review round 6); then G5 itself does not run: no join, no lines. A copied edit
that comes from the notes (`source: notes`, a due) or from Rewrite notes (`source: rewrite`, an owner) is left out
when the project's register already has a due on the item (also through a `same` alias) or the PM's own edit of
that field (due or owner) there, so a rerun never replaces what the PM set on the call page (review round 4). This is
narrower than `migrate_owners`' "touched" (any hand edit, drop, done or reopen), which is enough for the hand-set
owner case. Any other copied event (a server change from `CallSyncService.applyTasks`, a call-page edit made in the
call folder) is checked per kind against the project's register (review round 5): for each field of an edit (due,
owner, text) and for a status op (`done`, `drop`, `reopen`, one kind), when the project's register has a hand change
of that kind on the item (any alias; not `notes`, `rewrite` or `g5`) at the same time or later (`at` compared as a
time, a missing `at` counts as oldest), that field or op is not copied; the rest of an edit still is. A skipped
event is re-checked on every rerun and stays skipped, so a second rerun copies nothing.

The due line's "was" is the earlier task's due just before this call: the register folded without this call's joins
and without G5's due edit for this call (that edit carries `call`), so a later notes edit of the earlier task counts
and a rerun gives the same line. Review round 1
had moved `_register_tasks` itself to the project's register for every call; review round 3 found this split the
window's items from the notes' tasks and changed the flag-off register, so it was reverted. The engine keeps its
`register_dir`: pointed at the project's register it would feed the live agenda (`open_items`, not client-scoped)
other clients' open tasks. The copy runs only when the store file exists (a missing store: no section and no
register write); a store that exists but cannot be opened still gets the copy, never a join. Known limits, follow-up
tasks: a flag-off call in a call folder writes a register the Tracker does not read (main, since 0.26.2); after the
copy the two registers can drift (G5 joins and Tracker edits stay in the project's register, while
`CallSyncService` reads and writes the call folder's); calls whose notes were written with the flag off are never
copied, so G5 has no earlier tasks from them.

Reruns (`--meeting`, `--rewrite`) are idempotent: a joined task is not a candidate again, and the section is derived
from the register after the write.

## 5. The section

`### What changed` goes at the end of `## Meeting notes`, before `### Unclear`, and replaces an earlier one. Fixed
words are in the notes language (EN or UK, like the muted-microphone lines of PB-104). Each line:

- `[HH:MM:SS] Updated, not new: «this call's text» is the task «earlier text» of 2026-11-10. Due: Wednesday (was
  Friday). Source: commitments register, line 5.`
- `[HH:MM:SS] Maybe the same as «earlier text» of 2026-11-10, not linked: several earlier tasks look alike. Source:
  commitments register, line 5.`
- `[HH:MM:SS] New: «text».`
- `May replace the decision «title»: «quote» (from notes). Source: pacenote/decisions.md, line 3.`

A line about earlier evidence without a locator (no register line of the earlier task, a decision quote without a
file and line) is not written; a join stays in the register.

"May replace" because `replaces` in the decision register is the model's reading (PB-127). Decisions are looked up
by their title among the decisions the scoped store shows; one that is not visible gives no line.

What travels: the section is part of the notes file, which goes where the notes file goes today (the call page, the
server copy, export); the Notion meeting page renders only its own lists and does not show it. Its quotes are earlier task texts of the same project's register and decision titles with their
store quote, which those places already receive through the register, the Tracker and the decisions snapshot. G5
quotes no folder file (a decision line takes only a quote from `pacenote/` or `live/`), no hidden call and nothing of another client.

## 6. App

- `EvidenceLive.notesArgs(flagOn:registry:root:)` gives `["--evidence", json]` or `[]`; `writeCallNotes`,
  `makeMeetingNotes` and `rewriteCallNotes` append it.
- `MeetingNotes.parse` reads `### What changed` into `changed`; the call page shows a "What changed" block under the
  Recap when it has lines (text only, Design later). `parse_meeting` reads it the same way.

## 7. G0

Variant C's after-call runs G5 on a store of the target copy (A and B unchanged). Expected ceiling: the fixture holds
two older open "rollout checklist" tasks, so that row stays wrong (two candidates, no join, by the rule above).
`false_agreed`, `false_proposal` and `item13_cross_client` must stay 0.

## 8. Not in G5

No new UI design, no confirm or reject buttons in the section, no Swift fold of `same` (follow-up), no model
request, no reading of folder files or topic summaries, no change of G1's own rules or of the register format.

## Підсумок українською

G5 після дзвінка порівнює сказане з попереднім станом проєкту, лише з прапорцем `evidence_store` (типово вимкнено;
вимкнений прапорець: нотатки, реєстр і лист без змін). Нотатки отримують розділ `### What changed`: оновлені задачі,
нові задачі, можливі збіги без зв'язку і рішення, які можуть замінити попередні, кожен рядок з цитатою і місцем.
Задача, що повторює рівно одну відкриту задачу попереднього дзвінка (та сама людина, той самий клієнт, близький
текст або те саме посилання, однакова модальність, PM не роз'єднував), стає тією задачею (`op same`, `by:
app-auto`), а не новою; її термін береться з цього дзвінка. "Спробуємо" ніколи не стає домовленістю. Кандидати лише
з того, що сховище показує для клієнта дзвінка без власних файлів дзвінка; згенеровані нотатки ніколи не рахуються
підтвердженням. Усе локально, без моделі і мережі. Follow-up отримує ті самі зміни короткими реченнями.
