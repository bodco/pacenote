# PB-54: Evidence graph during the live call (GraphRAG G4)

Status: design note, step 1 of PB-54; the code follows in the same branch. Everything is behind the flag
`evidence_store` (off by default). Read before this note: G2 `docs/specs/PB-52-g2-evidence-store.md` sections 11.2 to
11.4 and 13.1, G3 `docs/specs/PB-53-g3-related-evidence-in-preparation.md` sections 7.1 to 7.4, and on this branch
`engine.py` (`on_request`, `_run_request`, `_ask_event`, `_run_deep`), `evidence/related.py` (`load_snapshot`,
`apply_rules`, `read_log`) and `evidence/search.py` (`search`).

Owner decision 27.11 (server source of truth spec, decision 19): option (a) now. The evidence graph is built and
lives on the Mac; the G2 store and its search stay as designed. The live path reaches the store through one small
interface, so a snapshot made by a server can later replace the source without touching the tip path.

## 1. What G4 does

1. **At call start** (next to `prewarm_lookup`, in a background thread) the engine loads the G3 snapshot of the call
   into memory through `evidence.live.LiveMemory.load()`, which calls `related.load_snapshot` (no store open, no
   network, no model; every line of the state-request log counts as pending, G3 7.3).
2. **HELP NOW and typed questions** (`on_request` kinds `sos` and `ask`) match the open question against the
   in-memory snapshot: words of the question against each item's text, quotes, reason and the names and aliases of
   its path cards; a card alias said in the question counts double. At most 4 items, 4000 characters. The matched
   items go into the event as one more block, "PROJECT MEMORY (prepared for this call ...)", after the folder
   passages. Set arithmetic over terms computed once per load: no SQLite, no socket, no model call; the only file
   access is the change check of section 3 (four `os.stat` calls, and a reload of the snapshot, a file under 64 KB,
   only when one of the files changed).
3. **An unexpected topic** (the question matches no snapshot item) gets a background search: `search(mode="live")`
   over the read-only store, in a thread of its own (`pacenote-memory-search`, one at a time) started by the
   request, and in the deep lookup thread the engine already starts for a question it could not answer
   (`_run_deep`, `_deep_snippets`). Its items join the passages that the existing deep lookup sends to its model, so
   the search adds no model call of its own, no card of its own and no wait on the request thread. One case does
   gain a model call: when the folders give the deep lookup nothing, it used to answer "nothing found" without a
   model; with memory items it now sends them to its model as it would folder passages (that background thread,
   never the request path). A result is kept in memory for the rest of the call, so the same question asked again
   gets it on the request path at once.

Not changed: automatic tips (`on_line`, the co-driver's `_quick_passages`), "Search the project" (`find`),
wrap-up, the after-call step. "Questions" in the task means the PM's typed questions. One automatic path gains
memory through item 3: a deep lookup the co-driver starts for a heard question uses `_deep_snippets` too (a
background thread, no new model call except the empty-folders case of item 3); its heard card itself is unchanged.

## 2. The interface (`livetips_m0/evidence/live.py`)

```python
LiveMemory.for_call(cfg, brief_path, scope, call_prefix, sheet_id) -> LiveMemory | None   # None: flag off, no uid
mem.load()                        # snapshot into memory (call start, background)
mem.passages(text) -> [dict]      # in-memory match, the request path
mem.search(text) -> [dict]        # search(mode="live"), background callers only
mem.cached(text) -> [dict]        # a finished background search of this question, else []
```

The engine imports only `livetips_m0.evidence` (the flag: `json`, `os`) until the flag is on, as `sheet/build.py`
does; `evidence.live` (and through it `related`, `search`, `store`) loads only with the flag on and a uid. The
snapshot source sits behind `load()`: a server-made snapshot (G7, option (c)) replaces the body of `load()` and
`_paths()` only.

**Where the uid and the stem come from.** The live sidecar config gets `features.evidence_store` and
`evidence.uid` from the app (`CallEngine.swift`, through the pure `EvidenceLive.sidecarBlock` in `LiveTipsCore`,
checked in CoreChecks) only while the flag is on; with it off the config is unchanged. The stem is the one G3 writes
(`related.call_stem`: the sheet base without `prep-`). The live call's brief and sheet are copies of the
preparation's, adopted by `lt prep-check` under the call's own file name (whose start minute can differ), so the stem
comes from: `evidence.stem` in the config if given; else the brief's name when it is the preparation's own
(`prep-<stem>.brief.md`); else, at load in the background, the snapshot whose `sheet_id` equals the call's sheet `id`
(`find_stem`). A sheet id names the day and a person (`sheet-2026-11-17-emily_parker`), so two calls of one day can
share it: only a snapshot whose title slug equals the call's counts, the newest wins.

Dependency, stated openly: on main the app's preparation request does not yet carry the project's uid (that is G3
S3), so in the app no snapshot is written yet and G4 finds none: the call runs as today, and only the background
store search works (when a store exists). The engine side is complete and tested with snapshots the G3 code writes.

## 3. Rules G2 and G3 hand to G4

| Rule | Where | What G4 does |
|---|---|---|
| A hide or revoke during the call reaches the in-memory copy before the next tip (G2 11.4) | `passages`, `cached`, `search` | before every use, `os.stat` of the snapshot, the state-request log, the store file and its WAL (inode, size, mtime); a change reloads through `load_snapshot` (the reconcile rewrote the snapshot, a log line is pending, or the state-only pass wrote the store) and clears the cache of background results. A background search that overlaps a reload (a hide lands while it runs; it checks again when it ends) keeps and returns nothing, since it read the store before the hide. The store file counts because the writer is the app's own `evidence exclude` process, whose last connection checkpoints and removes the WAL. Residual, as in G3: if the reconcile after a direct hide fails, the snapshot keeps the item until the next writer (no writer runs during a call); cached store results are still cleared |
| `mode="live"` only: read-only, no `query_vec`, no `ask_global`, budget 150 ms (G2 11.4) | `search` | `Store.open(readonly=True)` per search (one connection per thread), `SE.search(..., mode="live")`, no vector, no topics, `k` and `chars` limits; deviation from the 150 ms budget, stated: no ms cut, which is safe because the search runs off the request path, and `search` checks the time only after all its queries, so on a busy Mac the 150 ms cut turned a finished result into nothing (fix round 2). A reload that finds the same files (the call start's load racing a request's) keeps the cached results; only a change drops them |
| Scope applied at query time; stale label universe gives own-folder rows only (G2 5.3) | `search` | the engine's call scope (`_client_scope`, the sheet's, as the folder lookup uses); `search` itself applies the stale-universe rule |
| The call's own files never come back as a source | `search` | items whose source uri holds the call's file prefix, or this preparation's own `prep-<stem>.` files (derived), are dropped |
| Late client (G3 7.4): the call's scope differs from `snapshot.scope` | `load` | only items whose every quote uri and every path element's sources lie under today's own client folders stay; card names and aliases follow the same rule; everything else is dropped for this call. A call scope of None (the sheet says hide nothing) uses the snapshot as built: nothing is "other" for that call, the folder lookup hides nothing either, and the snapshot holds only what the build's narrower scope allowed |
| Source edited after the preparation (G3 7.4, "G4 decides") | `passages` | the item is shown as prepared, with its date and source: the quote is what the PM prepared with; the folder passages next to it carry the current text, and the event says newer facts win |
| Missing, damaged, older schema snapshot; missing, corrupt or newer store | all | `None` or `[]`: the call runs as today, never an exception into a tip |

## 4. Latency and the gate

The gate (G2 11.4) is "p95 not worse than +5%". Measured on G0 (`bench/g0/run.py`, the `lookup p95` column that
every G0 report uses), per variant A, B and C and per target call: the request path before G4 is the variant's
lookup; with G4 it is the same lookup plus `passages()` on a snapshot the G3 code wrote for that call (the stat
check included). Both are timed in the same loop, question by question, so the shared machine's noise falls on both
sides. Reported: p95 without and with G4, the ratio (gate: at most 1.05) and, for information, the p95 of the
background `search(mode="live")`, which never runs on the request path. The task's acceptance names no other p95,
and the GraphRAG plan that set the gate is not in the repo, so the gate is read as this G0 lookup p95.
Result (`docs/en/bench/g0-baseline.md`, section G4): ratio 1.015 (A), 1.016 (B), 1.015 (C); the match itself costs
0.07 to 0.12 ms at p95; no leak.

## 5. Privacy

Nothing new leaves the Mac and nothing new is written: the snapshot and the store are only read, in Application
Support. Quotes go only into the event of the tip model the call already uses, as the folder passages do today.
Logs get counts only (`memory_items` in the request's timing row), never text.

## 6. Tests

Flag off and flag on with no snapshot: the ask and HELP NOW events are byte-equal to before and `evidence.live` is
not imported. Flag on: the snapshot item reaches the HELP NOW and the typed question event; no SQLite connect and no
socket on the request thread; the model call count is unchanged. A hide through `evidence exclude` and a hide only
queued in the log, both during the call: the next request holds none of the hidden call's quotes. Late client. A
question off the snapshot starts no store search on the request thread, and the deep lookup's passages carry the
store's item; the search is `mode="live"`, read-only, without a query vector, in another thread. A cached result
never outlives a hide of a call the snapshot does not hold, with the writer in this process and as its own process;
a hide that lands while a background search runs (with and without a request reloading in between) leaves the
hidden call in neither the search's result nor the cache. A reload of the same files during a search keeps its
result, and a search slower than 150 ms still returns its items (fix round 2).
The stem: from a `prep-` brief equals `call_stem`, found by the sheet id of a real build, and never another call's of
the same day. Damaged snapshot, missing store. The G0 bench's g4 block. CoreChecks: the sidecar block with the flag on
and off (`evidenceLivePB54`).

## Підсумок українською

G4 підвантажує знімок доказів із підготовки (G3) у памʼять на старті дзвінка і використовує його для HELP NOW і
набраних питань: збіг слів питання з елементами знімка, без SQLite, мережі і моделі на шляху запиту (лише перевірка
змін файлів через `os.stat`). Тема, якої немає у знімку, отримує пошук у сховищі `search(mode="live")` у фоновому
потоці і в глибокому пошуку, який рушій уже запускає; окремого виклику моделі немає (лише коли папки нічого не дали,
глибокий пошук тепер надсилає своїй моделі елементи памʼяті замість відповіді "нічого не знайдено", у фоновому
потоці). Фоновий пошук, під час якого дзвінок приховали, не лишає і не повертає нічого; повторне завантаження тих самих файлів його результат не скидає, а повільний пошук на завантаженому Маку не обрізається за часом. Знімок шукається за `id` аркуша
(дзвінок отримує копії файлів підготовки під своєю назвою) і назвою зустрічі. Приховання дзвінка чи втрата доступу під
час дзвінка доходять до копії в памʼяті і до кешу фонових результатів перед наступним запитом (перевірка знімка,
журналу запитів, файлу сховища і його WAL). Пізній клієнт: лишаються тільки елементи з папок свого клієнта. Усе за
прапорцем `evidence_store`; вимкнений прапорець не змінює нічого. Доступ до сховища через один малий інтерфейс
`evidence.live`, щоб пізніше знімок із сервера (G7) замінив джерело без змін у шляху підказок. Ворота: p95 пошуку на
G0 для A, B і C не гірше ніж +5% (виміряно 1.5% до 1.6%, збіг коштує близько 0.1 мс).
