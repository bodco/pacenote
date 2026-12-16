"""PB-193 T5: the optional bge-m3 semantic hint of Help > Ask about Pacenote (spec section 8): the hint into step 1, the
fallback picker, the ranking of an expanded heading, the cosine half of the off-topic recheck and the no-AI card choice.
It never gates: with the server absent, slow or half-filled every path behaves as before.

No model and no network: a local fake HTTP server (an ephemeral port, never 11435) answers `POST /api/embed` with vectors
built from a few concept words, so a Ukrainian or German question lands near the English section."""
import http.server
import json
import threading
import time

import pytest

from livetips_m0 import docs_ask, docs_map, docs_semantic
from livetips_m0.providers import FakeProvider

CARDS = """
- id: lag
  setting_ids: [general.lag]
  anchor: {en: why-is-the-transcript-behind, uk: чому-транскрипт-відстає}
  title: {en: Transcript lag, uk: Відставання транскрипту}
  what: {en: Shows how many seconds the transcript is behind the call., uk: Показує відставання транскрипту.}
  how: {en: Nothing to turn on., uk: Нічого вмикати.}
  where: {en: Settings > General, uk: Налаштування > Загальні}
  limits: {en: Only when the computer is slow., uk: Лише коли комп'ютер повільний.}
  words:
    en: [lag, behind, delay, slow]
    uk: [відставання, затримка]
- id: web-search
  setting_ids: [ai.thread.web]
  anchor: {en: web-search-in-questions, uk: пошук-в-інтернеті}
  title: {en: Web search, uk: Пошук в інтернеті}
  what: {en: Lets a typed question look things up on the web., uk: Дозволяє пошук.}
  how: {en: Turn it on in Settings > AI., uk: Увімкніть у Налаштування > ШІ.}
  where: {en: Settings > AI, uk: Налаштування > ШІ}
  limits: {en: Only a short query goes out., uk: Лише короткий запит.}
  words:
    en: [web, internet, search, online]
    uk: [інтернет, пошук]
"""

GUIDE = """# Pacenote

## Running a call

### Why is the transcript behind?

When the computer is slow the transcript lags. Mike can keep talking.

### Web search in questions

A typed question may use a short web query.

### Zebra export

The zebra export saves a report for Emily.
"""

# concept words (any language) -> one dimension each; a text with none of them points at the last dimension only
CONCEPTS = (("transcript", "транскрипт", "transkript", "lag", "behind", "відста"),
            ("web", "search", "пошук", "інтернет", "suche", "internet"),
            ("zebra", "report", "звіт"),
            ("weather", "wetter", "погод"))


def vec(text):
    low = text.lower()
    v = [float(sum(low.count(w) for w in words)) for words in CONCEPTS] + [0.0]
    if not any(v):
        v[-1] = 1.0                      # no concept word: points the last dimension, orthogonal to every concept
    return v


class Fake:
    """A fake bge-m3 server on an ephemeral port."""

    def __init__(self, delay=0.0, status=200):
        self.delay, self.status, self.calls = delay, status, []
        owner = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.calls.append(body["input"])
                time.sleep(owner.delay)
                self.send_response(owner.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                try:
                    self.wfile.write(json.dumps({"embeddings": [vec(t) for t in body["input"]]}).encode())
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.close()


_HELD = []


def closed_port():
    """A port nothing listens on: bound and never listened, and kept, so no other test can take it."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    _HELD.append(s)
    return s.getsockname()[1]


def write_repo(root, guide=GUIDE):
    (root / "rules").mkdir(exist_ok=True)
    (root / "rules" / "help_cards.yaml").write_text(CARDS, encoding="utf-8")
    for lang in ("en", "uk"):
        (root / "docs" / lang).mkdir(parents=True, exist_ok=True)
        (root / "docs" / lang / "live-tips.md").write_text(guide, encoding="utf-8")
    return root


@pytest.fixture
def repo(tmp_path):
    return write_repo(tmp_path)


@pytest.fixture
def dmap(repo):
    return docs_map.build_map(repo)


def sem_for(dmap, root, port=None, **kw):
    return docs_semantic.Semantic(dmap, root / "support", port=port, **kw)


def cache_file(root):
    return root / "support" / "help" / "map-vectors.json"


def gid(dmap, title):
    return next(e["id"] for e in dmap.entries if e["kind"] == "guide" and e["title"] == title)


def cid(dmap, card_id):
    return next(e["id"] for e in dmap.entries if e["kind"] == "card" and e["card_id"] == card_id)


# ---------------------------------------------------------------- the server absent, never started

def test_server_absent_gives_no_hint_and_no_delay_over_04s(repo, dmap):
    sem = sem_for(dmap, repo, port=closed_port())
    t0 = time.monotonic()
    assert sem.prepare("Why is the transcript behind?") is False
    assert time.monotonic() - t0 < 0.4
    assert sem.hint() == "" and sem.rank() == [] and sem.top_score() == 0.0
    assert not cache_file(repo).exists()                     # nothing written when nothing was embedded


def test_the_server_is_never_started(repo, dmap, monkeypatch):
    import os
    import subprocess

    def boom(*a, **k):
        raise AssertionError("docs_semantic must never start a process")
    for name in ("Popen", "run", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, boom)
    for name in ("system", "spawnv", "spawnl", "startfile"):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, boom)
    assert sem_for(dmap, repo, port=closed_port()).prepare("anything") is False


def test_default_semantic_reads_the_port_from_the_environment(repo, dmap, fake, monkeypatch):
    monkeypatch.setenv("LT_EMBED_PORT", str(fake.port))
    sem = docs_semantic.default(dmap, repo / "support")
    assert sem.prepare("transcript lag") is True
    assert fake.calls


# ---------------------------------------------------------------- ranking by meaning

def test_ukrainian_question_ranks_the_english_section_above_an_unrelated_one(repo, dmap, fake):
    sem = sem_for(dmap, repo, port=fake.port)
    assert sem.prepare("Чому транскрипт відстає від розмови?") is True
    ids = [r["id"] for r in sem.rank()]
    assert ids.index(gid(dmap, "Why is the transcript behind?")) < ids.index(gid(dmap, "Zebra export"))
    assert sem.rank()[0]["id"] in (gid(dmap, "Why is the transcript behind?"), cid(dmap, "lag"))
    assert sem.top_score() > docs_semantic.OFFTOPIC_COSINE
    cards = [r for r in sem.picks() if r["kind"] == "card"]
    assert cards[0]["id"] == cid(dmap, "lag")


def test_a_short_follow_up_is_read_with_the_previous_question(repo, dmap, fake):
    sem = sem_for(dmap, repo, port=fake.port)
    assert sem.prepare("and on Windows?", [{"q": "why is the transcript behind", "what": "x"}]) is True
    assert sem.rank()[0]["id"] in (gid(dmap, "Why is the transcript behind?"), cid(dmap, "lag"))
    assert "why is the transcript behind" in fake.calls[0][0]


def test_rank_can_be_limited_to_some_ids(repo, dmap, fake):
    sem = sem_for(dmap, repo, port=fake.port)
    sem.prepare("transcript lag")
    among = [gid(dmap, "Zebra export"), gid(dmap, "Web search in questions")]
    assert {r["id"] for r in sem.rank(among=among)} == set(among)


def test_hint_lists_the_top_ids_with_titles(repo, dmap, fake):
    sem = sem_for(dmap, repo, port=fake.port)
    sem.prepare("transcript lag")
    lines = sem.hint().splitlines()
    assert lines[0] == docs_semantic.HINT_LABEL and "ignore" in lines[0]            # labeled as a hint (spec 4.1)
    assert lines[1].split(" | ")[0] in (gid(dmap, "Why is the transcript behind?"), cid(dmap, "lag"))
    assert len(lines) == docs_semantic.HINT_IDS + 1


# ---------------------------------------------------------------- the cache

def many_headings(n=70):
    return "# Pacenote\n\n" + "\n\n".join("## Topic {}\n\nText of topic {} for Mike.".format(i, i) for i in range(n))


def test_cache_is_keyed_by_the_map_key_and_filled_per_batch(tmp_path):
    root = write_repo(tmp_path, many_headings())
    dm = docs_map.build_map(root)
    f = Fake()
    try:
        sem = sem_for(dm, root, port=f.port)
        assert sem.prepare("zebra") is True
        data = json.loads(cache_file(root).read_text(encoding="utf-8"))
        assert data["key"] == dm.key and data["model"] == docs_map.EMBED_MODEL
        embedded = [e for e in dm.entries if e["kind"] != "guide" or e["pickable"]]
        assert set(data["vectors"]) == {e["id"] for e in embedded}
        sizes = [len(c) for c in f.calls[1:]]                # call 0 is the question
        assert sizes and max(sizes) <= docs_semantic.BATCH and len(sizes) == -(-len(embedded) // docs_semantic.BATCH)
        before = len(f.calls)
        warm = sem_for(dm, root, port=f.port)
        assert warm.prepare("zebra again") is True
        assert len(f.calls) == before + 1                    # a warm start embeds the question only
    finally:
        f.close()


def test_cold_start_is_incremental_and_a_half_filled_index_is_not_used(tmp_path):
    root = write_repo(tmp_path, many_headings())
    dm = docs_map.build_map(root)
    embedded = [e for e in dm.entries if e["kind"] != "guide" or e["pickable"]]
    texts_seen = []

    def flaky(texts, timeout):
        texts_seen.append(list(texts))
        return None if len(texts_seen) == 3 else [vec(t) for t in texts]     # question, batch 1, then a failure
    first = docs_semantic.Semantic(dm, root / "support", embedder=flaky)
    assert first.prepare("zebra") is False                   # incomplete: behaves as absent
    assert first.rank() == [] and first.hint() == "" and first.top_score() == 0.0
    saved = json.loads(cache_file(root).read_text(encoding="utf-8"))["vectors"]
    assert len(saved) == docs_semantic.BATCH                 # the finished batch is kept
    seen2 = []

    def good(texts, timeout):
        seen2.append(list(texts))
        return [vec(t) for t in texts]
    second = docs_semantic.Semantic(dm, root / "support", embedder=good)
    assert second.prepare("zebra") is True
    assert sum(len(t) for t in seen2) == 1 + len(embedded) - docs_semantic.BATCH      # only what was missing
    assert second.rank()


@pytest.mark.parametrize("raw", [
    "{not json", "[]", "null", '{"key": "other", "model": "bge-m3", "vectors": {"s1": [1, 0]}}',
    '{"vectors": "oops"}', '{"key": "KEY", "model": "bge-m3", "vectors": {"s1": "text", "s2": [1, 2, 3], "s3": [1]}}',
    '{"key": "KEY", "model": "bge-m3", "vectors": {"s1": [1, 0, 0, 0], "s2": [1, 0]}}', "\x00\x01 binary",
])
def test_a_corrupt_or_foreign_cache_file_is_ignored(repo, dmap, fake, raw):
    f = cache_file(repo)
    f.parent.mkdir(parents=True)
    f.write_text(raw.replace("KEY", dmap.key), encoding="utf-8")
    sem = sem_for(dmap, repo, port=fake.port)
    assert sem.prepare("transcript lag") is True
    assert json.loads(f.read_text(encoding="utf-8"))["key"] == dmap.key           # rewritten whole and valid
    assert sem.rank()


def test_the_cache_is_written_atomically_without_leftovers(repo, dmap, fake):
    sem_for(dmap, repo, port=fake.port).prepare("transcript lag")
    assert sorted(p.name for p in cache_file(repo).parent.iterdir()) == ["map-vectors.json"]


def test_an_unwritable_support_dir_does_not_break_the_ranking(repo, dmap, fake, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    sem = docs_semantic.Semantic(dmap, blocker / "sub", port=fake.port)           # a file where a folder must be
    assert sem.prepare("transcript lag") is True and sem.rank()


# ---------------------------------------------------------------- the deadline

def test_a_slow_server_is_cut_at_the_deadline(repo, dmap):
    slow = Fake(delay=3.0)
    try:
        sem = sem_for(dmap, repo, port=slow.port, deadline=0.5)
        t0 = time.monotonic()
        assert sem.prepare("transcript lag") is False
        assert time.monotonic() - t0 < 1.5
        assert sem.rank() == []
    finally:
        slow.close()


def test_a_bad_answer_counts_as_absent(repo, dmap):
    bad = Fake(status=500)
    try:
        assert sem_for(dmap, repo, port=bad.port).prepare("transcript") is False
    finally:
        bad.close()
    for wrong in (lambda t, to: [[1.0]], lambda t, to: [[1.0, 0.0]] * (len(t) + 1), lambda t, to: [["a"]] * len(t)):
        assert docs_semantic.Semantic(dmap, repo / "support", embedder=wrong).prepare("x") is False


# ---------------------------------------------------------------- the hooks in ask()

def step_fake(step1, answer=None):
    answer = answer if answer is not None else {"answered": True, "verdict": "full", "type": "meaning",
                                                 "what": "It shows how far behind the call the text is.", "how": "",
                                                 "where": "", "limits": "", "setting_ids": [], "docs": []}

    def respond(model, user):
        out = step1 if "<map_data>" in user else answer
        return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
    return FakeProvider(respond)


def pick(sections=(), cards=(), **kw):
    return dict({"type": "meaning", "language": "en", "question_standalone": "", "sections": list(sections),
                 "cards": list(cards), "offtopic_reply": ""}, **kw)


def ask(root, q, prov, semantic, lang="en", history=None, debug=None):
    return docs_ask.ask(q, lang, history=history, repo_root=root, provider=prov, model="claude-sonnet-5-5",
                        support_dir=root / "support", semantic=semantic, debug=debug)


def tag(user, name):
    a, b = "<{}>\n".format(name), "\n</{}>".format(name)
    return user.split(a, 1)[1].split(b, 1)[0] if a in user else None


def test_ask_without_semantic_never_touches_the_embed_module(repo, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("semantic is off unless asked for")
    monkeypatch.setattr(docs_semantic, "Semantic", boom)
    monkeypatch.setattr(docs_semantic, "default", boom)
    prov = step_fake(pick(sections=["s3"]))
    assert ask(repo, "why is the transcript behind", prov, None)["answered"] is True
    assert "<hint_data>" not in prov.calls[0]["user"]


def test_the_hint_goes_into_step_1_as_tagged_data_and_is_not_a_gate(repo, dmap, fake):
    prov = step_fake(pick(sections=[gid(dmap, "Zebra export")]))          # the model picks something else: it wins
    dbg = {}
    res = ask(repo, "Чому транскрипт відстає?", prov, sem_for(dmap, repo, port=fake.port), "uk", debug=dbg)
    hint = tag(prov.calls[0]["user"], "hint_data")
    assert hint.splitlines()[0] == docs_semantic.HINT_LABEL
    assert hint.splitlines()[1].split(" | ")[0] in (gid(dmap, "Why is the transcript behind?"), cid(dmap, "lag"))
    assert dbg["material"] == "step1" and res["answered"] is True
    assert "Zebra export" in prov.calls[-1]["user"]                      # the model's pick, not the hint's


def test_the_hint_is_sent_again_with_the_step_1_retry(repo, dmap, fake):
    prov = step_fake("not json at all")
    ask(repo, "Чому транскрипт відстає?", prov, sem_for(dmap, repo, port=fake.port), "uk")
    step1 = [c for c in prov.calls if "<map_data>" in c["user"]]
    assert len(step1) == 2 and all("<hint_data>" in c["user"] for c in step1)


def test_server_down_means_no_hint_and_the_old_behaviour(repo, dmap):
    prov = step_fake(pick(sections=[gid(dmap, "Why is the transcript behind?")]))
    res = ask(repo, "why is the transcript behind", prov, sem_for(dmap, repo, port=closed_port()))
    assert "<hint_data>" not in prov.calls[0]["user"] and res["answered"] is True


def test_fallback_picker_uses_the_semantic_hits_when_step_1_fails(repo, dmap, fake):
    prov = step_fake("not json at all")                                  # step 1 and its retry: no valid id
    dbg = {}
    ask(repo, "Warum hinkt das Transkript hinterher?", prov, sem_for(dmap, repo, port=fake.port), debug=dbg)
    assert dbg["material"] == "fallback"
    last = prov.calls[-1]["user"]
    docs = tag(last, "docs_data")
    assert docs.lstrip().startswith("[why-is-the-transcript-behind]")                    # best meaning first
    assert tag(last, "cards_data").splitlines()[0].count("Transcript lag")


def test_without_the_server_the_same_failure_ends_on_the_default_material(repo, dmap):
    prov = step_fake("not json at all")
    dbg = {}
    ask(repo, "Warum hinkt das Transkript hinterher?", prov, sem_for(dmap, repo, port=closed_port()), debug=dbg)
    assert dbg["material"] == "default"


def big_guide():
    item = lambda name: "- **{}.** ".format(name) + ("Details are here for Mike. " * 170)
    return GUIDE + "\n## Big section\n\n" + "\n".join(item(n) for n in ("Zebra export notes", "Transcript lag notes",
                                                                         "Web search notes", "Extra notes"))


def test_expanded_heading_parts_are_ranked_by_meaning_before_document_order(tmp_path, fake):
    root = write_repo(tmp_path, big_guide())
    dm = docs_map.build_map(root)
    big = gid(dm, "Big section")
    assert not dm.get(big)["pickable"]
    parts = [e["id"] for e in dm.entries if e["kind"] == "part" and e["parent"] == big]
    assert len(parts) >= 3
    web = next(p for p in parts if "Web search" in dm.get(p)["label"])
    prov = step_fake(pick(sections=[big]))
    dbg = {}
    ask(root, "Suche im Internet", prov, sem_for(dm, root, port=fake.port), debug=dbg)
    assert dbg["expanded"][big][0] == web and parts[0] != web


def test_offtopic_with_a_strong_semantic_candidate_is_read_once_more(repo, dmap, fake):
    prov = step_fake(pick(type="offtopic", offtopic_reply="Pacenote only."))
    dbg = {}
    res = ask(repo, "Warum hinkt das Transkript hinterher?", prov, sem_for(dmap, repo, port=fake.port), debug=dbg)
    assert dbg["material"] == "recheck" and len(prov.calls) == 2
    assert res["answered"] is True                                       # step 2 read it and answered
    assert "Why is the transcript behind?" in prov.calls[-1]["user"]


def test_offtopic_with_a_weak_semantic_match_ends_after_one_call(repo, dmap, fake):
    prov = step_fake(pick(type="offtopic", offtopic_reply="Pacenote only."))
    res = ask(repo, "Wie wird das Wetter morgen?", prov, sem_for(dmap, repo, port=fake.port))
    assert len(prov.calls) == 1 and res["verdict"] == "offtopic" and res["gap"] is False


def test_the_recheck_still_lets_step_2_say_offtopic(repo, dmap, fake):
    prov = step_fake(pick(type="offtopic", offtopic_reply="Pacenote only."),
                     answer={"verdict": "offtopic", "blocks": [{"kind": "p", "text": "Pacenote only."}]})
    res = ask(repo, "Warum hinkt das Transkript hinterher?", prov, sem_for(dmap, repo, port=fake.port))
    assert res["verdict"] == "offtopic" and res["gap"] is False


# ---------------------------------------------------------------- no AI: the card by meaning

def test_no_ai_picks_the_card_by_cosine_when_the_words_do_not_match(repo, dmap, fake):
    res = ask(repo, "Warum hinkt das Transkript hinterher?", None, sem_for(dmap, repo, port=fake.port), "uk")
    assert res["source"] == "card" and res["answered"] is True and res["topic"] == "lag"
    assert res["what"].startswith("Показує") and res["gap"] is False and res["docs_lang"] == "uk"


def test_no_ai_with_a_weak_cosine_is_unavailable_never_a_gap(repo, dmap, fake):
    res = ask(repo, "Wie wird das Wetter morgen?", None, sem_for(dmap, repo, port=fake.port))
    assert res["verdict"] == "unavailable" and res["reason"] == "no_ai" and res["gap"] is False


def test_no_ai_without_the_server_is_unavailable_for_a_foreign_language(repo, dmap):
    res = ask(repo, "Warum hinkt das Transkript hinterher?", None, sem_for(dmap, repo, port=closed_port()))
    assert res["verdict"] == "unavailable" and res["reason"] == "no_ai"


def test_a_confident_lexical_card_does_not_call_the_server(repo, dmap, fake):
    res = ask(repo, "web search internet online", None, sem_for(dmap, repo, port=fake.port))
    assert res["topic"] == "web-search" and fake.calls == []


def test_a_failed_step_2_also_picks_the_card_by_meaning(repo, dmap, fake):
    prov = FakeProvider(lambda model, user: json.dumps(pick(sections=[gid(dmap, "Zebra export")]))
                        if "<map_data>" in user else "not json")
    res = ask(repo, "Warum hinkt das Transkript hinterher?", prov, sem_for(dmap, repo, port=fake.port))
    assert res["source"] == "card" and res["topic"] == "lag" and res["gap"] is False


def test_a_batch_that_cannot_finish_is_not_started(tmp_path):
    root = write_repo(tmp_path, many_headings())
    dm = docs_map.build_map(root)
    now = [0.0]

    def slow(texts, timeout):
        now[0] += 2.0                                        # every request takes 2 s of the 5 s budget
        return [vec(t) for t in texts]
    sem = docs_semantic.Semantic(dm, root / "support", embedder=slow, deadline=5.0, clock=lambda: now[0])
    assert sem.prepare("zebra") is False                    # question 2 s, batch 1 2 s, 1 s left: batch 2 is not started
    assert len(json.loads(cache_file(root).read_text(encoding="utf-8"))["vectors"]) == docs_semantic.BATCH


# ---------------------------------------------------------------- the command line turns it on

def test_the_cli_uses_the_server_for_the_no_ai_card(repo, fake, monkeypatch, capsys):
    monkeypatch.setenv("LT_EMBED_PORT", str(fake.port))
    monkeypatch.setenv("LT_SUPPORT_DIR", str(repo / "support"))
    monkeypatch.delenv("LT_AI_STATE", raising=False)
    monkeypatch.setattr("livetips_m0.routing.provider_from_env", lambda **k: None)
    assert docs_ask.main(["--question", "Warum hinkt das Transkript hinterher?", "--lang", "uk",
                          "--repo-root", str(repo)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["topic"] == "lag" and out["source"] == "card" and out["gap"] is False
    assert cache_file(repo).exists()
