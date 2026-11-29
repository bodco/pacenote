"""PB-149: a quiet card when the other side contradicts an earlier agreement (rules/commitments.yaml > agreement_check).

Acceptance lines: 1) the register keeps the kind and the condition (older lines stay readable); 2) a line that holds us
to an agreement or a date is looked up without a model call and a mismatch gives one card with the agreed wording, the
condition and its state, a ready reply in the call's output language and the sources; 3) no card when it matches or
nothing is found, never an invented condition, the brief's rules and the tip frequency hold, once per item a call;
4) EN and UK copy, the analytics event; 5) golden transcripts and the live path budget. Fakes only."""
import json
import time
from pathlib import Path

import pytest
import yaml

from livetips_m0 import agreement as A
from livetips_m0 import commitments as R
from test_engine import _feed, _meeting_engine, _out

ROOT = Path(__file__).resolve().parents[3]
CALL1 = "2026-11-20-1000-weekly-sync.md"


def _quiet(model, user):
    if "ROLE classify" in user:
        return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
    return json.dumps({"skip": True, "reason": "nothing"})


def _register(tmp_path, extra=()):
    """A project register written by an earlier call: a conditional agreement, a plain one with a day, a target."""
    live = tmp_path / "live"
    R.record_call(live, call=CALL1, project="orbit", title="Weekly sync", people={}, actions=[
        {"what": "send the API docs by Friday", "due": "Friday",
         "condition": "if we get the API credentials", "kind": "decision"},
        {"what": "share the pilot schedule with Emily", "due": "Monday"},
        {"what": "aim for the beta release on Wednesday", "due": "Wednesday"}] + list(extra), theirs=[])
    return live


def _engine(tmp_path, live, **extra):
    extra.setdefault("agreement_check", True)        # the setting is off by default (owner 29.11); these tests turn it on
    return _meeting_engine(tmp_path, extra.pop("resp", _quiet), situation=False, proactive=False,
                           register_dir=str(live), **extra)


def _cards(tmp_path):
    tips, timing = _out(tmp_path)
    return [t for t in tips if t.get("kind") == "agreement_mismatch"], timing


# ---------- 1) the register keeps the kind and the condition; older lines stay readable ----------

def test_register_keeps_kind_and_condition_and_old_lines_fold(tmp_path):
    live = _register(tmp_path)
    items = {i["text"]: i for i in R.load(live)}
    docs = items["send the API docs by Friday"]
    assert docs["kind"] == "decision" and docs["condition"] == "if we get the API credentials"
    # the item's own words are read when the register is read, never frozen into the file
    aim = items["aim for the beta release on Wednesday"]
    assert aim["kind"] == "" and A.Index([aim]).items[0]["kind"] == "target"
    assert items["share the pilot schedule with Emily"]["kind"] == "" and items["share the pilot schedule with Emily"]["condition"] == ""
    raw = [json.loads(x) for x in (live / "commitments.jsonl").read_text().splitlines()]
    assert sum(1 for e in raw if "kind" in e or "condition" in e) == 1          # only the call picture's values
    # an add of an older version has neither key: it folds as before, with ""
    old = tmp_path / "old"
    R.append(old, [{"op": "add", "id": "c-old", "text": "send the SOW", "owner": "me", "call": CALL1, "created": "2026-11-01"}])
    it = R.load(old)[0]
    assert it["status"] == "open" and it["kind"] == "" and it["condition"] == ""


def test_condition_from_the_items_own_words_and_a_hedge_is_none():
    assert A.split_condition("send the budget by Friday if Mike approves the scope") == "if Mike approves the scope"
    assert A.split_condition("надіслати кошторис до п'ятниці, якщо отримаємо доступи") == "якщо отримаємо доступи"
    assert A.split_condition("send the deck if possible") == ""
    assert A.split_condition("send the deck by Friday") == ""
    assert A.split_condition("send the docs once we get the API credentials") == "once we get the API credentials"
    # a question or a frequency is no condition; a plain noun is no target
    assert A.split_condition("check if the export works") == ""
    assert A.split_condition("find out if Mike can join") == ""
    assert A.split_condition("send the invoice once a quarter") == ""
    assert A.kind_of("send the target list") == "" and A.kind_of("agree the project goal") == ""
    assert A.kind_of("ship the beta, the target date is Wednesday") == "target"
    assert A.kind_of("send the deck", "guess") == "" and A.kind_of("send the deck", "Assumption") == "assumption"


# review r9: a courtesy after "if" is no condition, in the item's words, in the register's field and in the call
# picture's condition; a real condition next to it is still read
COURTESY = ["share the deck if it helps", "send the recording if you want", "send the notes if useful",
            "send the case study if relevant", "share the deck if they are interested", "send the recording if you'd like",
            "share it if that's useful for you", "send it if it would help the team", "send it if you don't mind",
            "send it if time permits", "send it if you have time", "send it if applicable", "send it if we can",
            "надіслати запис, якщо хочете", "надіслати презентацію, якщо буде корисно", "надіслати, якщо зможемо",
            "надіслати запис, якщо вам цікаво",
            # a noun subject, time and chance, more Ukrainian forms (the count, not a phrase list, catches them)
            "share the deck if the client is interested", "send the recording if Emily wants it",
            "send it if the team needs it", "send it if there's time", "send it if I get a chance",
            "send it if we find time", "send it as soon as we get a chance", "надіслати, якщо знадобиться",
            "надіслати, якщо буде потреба", "надіслати, якщо є час", "надіслати, якщо зможете", "надіслати, якщо можна",
            "надіслати, якщо не складно", "надіслати, якщо клієнт захоче",
            # pinned on the safe side: one content word next to a "works" or "allows" is a hedge (no card)
            "send it if it works on staging", "send it if the budget allows"]
REAL = [("send it if work on the API finishes", "if work on the API finishes"),
        ("send it if any of the tests fail", "if any of the tests fail"),
        ("send it if required documents arrive", "if required documents arrive"),
        ("send it if they help with the data migration", "if they help with the data migration"),
        ("send it if the client wants a discount", "if the client wants a discount"),
        ("send it if Mike approves", "if Mike approves"), ("send it once Mike approves", "once Mike approves"),
        # review r10: an ask word that is a noun or a particle here does not hide a real condition
        ("send out the invoice if the client signs the NDA", "if the client signs the NDA"),
        ("send the test report if Mike approves the scope", "if Mike approves the scope"),
        ("закрити питання з доступами, якщо клієнт підпише договір", "якщо клієнт підпише договір"),
        ("напишу клієнту, якщо Майк затвердить бюджет", "якщо Майк затвердить бюджет"),
        ("send it if the budget is approved", "if the budget is approved"),
        ("надіслати, якщо клієнт підпише договір", "якщо клієнт підпише договір"),("send the budget by Friday if Mike approves the scope", "if Mike approves the scope"),
        ("надіслати кошторис до п'ятниці, якщо отримаємо доступи", "якщо отримаємо доступи"),
        ("send the docs once we get the API credentials", "once we get the API credentials"),
        ("send the docs if we get access", "if we get access"),
        ("send the contract if the client signs the NDA", "if the client signs the NDA"),
        ("send it if we can get the API credentials", "if we can get the API credentials"),
        ("share it if it helps, once we get the API credentials", "once we get the API credentials")]


@pytest.mark.parametrize("text", COURTESY)
def test_a_courtesy_clause_is_no_condition(text):
    clause = text[text.rfind("if"):] if " if " in text else text[text.rfind("якщо"):]
    assert A.split_condition(text) == "" and A.real_condition(clause) == ""
    assert A.Index([{"id": "c-1", "text": text, "status": "open", "call": CALL1}]).items[0]["cond"] == ""


@pytest.mark.parametrize("text,cond", REAL)
def test_a_real_condition_next_to_a_courtesy_is_kept(text, cond):
    assert A.split_condition(text) == cond and A.real_condition(cond) == cond


# review r10 blocker: an indirect question or a request ("ask Mike if ...", "check whether ...", "спитай, чи ...") is
# no condition, in the item's words and in the call picture's condition (grounded only from an explicit clause)
ASKED = ["Ask Mike if the budget is approved", "ask Mike and Emily if the budget is approved",
         "Mike asked if the budget is approved", "I'm asking whether the budget is approved",
         "tell me if the budget is approved", "let us know if the budget is approved",
         "check with Mike if the API credentials arrived", "I wonder if the budget is approved",
         "we are not sure if the budget is approved", "find out from Mike if the budget is approved",
         "спитай Майка, чи бюджет затвердили", "уточни в Майка, якщо бюджет затвердили",
         "перевір, чи бюджет затвердили"]


@pytest.mark.parametrize("text", ASKED)
def test_an_indirect_question_is_no_condition(text):
    assert A.split_condition(text) == "", text
    assert A.Index([{"id": "c-1", "text": text, "status": "open", "call": CALL1}]).items[0]["cond"] == ""


def test_a_condition_grounded_only_by_an_indirect_question_is_not_written():
    from livetips_m0.engine import Engine
    said = ["Other: Ask Mike if the budget is approved."]
    assert not A.grounded("if the budget is approved", said)
    gone = Engine._grounded([{"what": "send the estimate", "condition": "if the budget is approved"}], said)
    assert "condition" not in gone[0]
    # the control: the same words in an explicit condition of the agreement are written
    assert A.grounded("if the budget is approved", ["Mike: we send the estimate if the budget is approved."])
    assert A.grounded("if the budget is approved", ["Mike: ask Emily about it; we send it if the budget is approved."])


def test_a_stored_or_model_given_courtesy_is_no_condition():
    """The register's own condition field and the call picture's condition go through the same check."""
    from livetips_m0.engine import Engine
    ix = A.Index([{"id": "c-1", "text": "share the deck", "condition": "if it helps", "status": "open", "call": CALL1}])
    assert ix.items[0]["cond"] == "" and ix.check("You promised to share the deck.") is None
    said = ["Mike: we can share the deck if they are interested in the deck."]
    kept = Engine._grounded([{"what": "share the deck", "condition": "if they are interested in the deck"}], said)
    assert "condition" not in kept[0]


def test_golden_matching_line_with_a_courtesy_item_gives_no_card(tmp_path):
    """Review r9 blocker: "Share the deck if it helps" and "You promised to share the deck." match: no card."""
    live = tmp_path / "live"
    R.record_call(live, call=CALL1, project="orbit", title="Weekly sync", people={}, actions=[
        {"what": "Share the deck if it helps"},
        {"what": "send the recording", "condition": "if you want"},
        {"what": "надіслати запис демо, якщо хочете"}], theirs=[])
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): You promised to share the deck.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): You promised to send the recording.", 2, 36065.0)
    _feed(eng, clock, "[10:02:05] Other (uk): Ви обіцяли надіслати запис демо.", 3, 36125.0)
    assert _cards(tmp_path)[0] == []
    # the control: the same lines against real conditions do give the condition check its hit
    for text, line in (("share the deck if we get the API credentials", "You promised to share the deck."),
                       ("надіслати запис демо, якщо отримаємо доступи", "Ви обіцяли надіслати запис демо.")):
        hit = A.Index([{"id": "c-1", "text": text, "status": "open", "call": CALL1}]).check(line)
        assert hit and hit["reason"] == "condition", (text, hit)


def test_a_condition_nobody_said_is_not_written(tmp_path):
    """Never invents: the call picture's condition goes to the register only when a line of the call says it."""
    from livetips_m0.engine import Engine
    said = ["Mike: we can send the API docs by Friday if we get the API credentials."]
    kept = Engine._grounded([{"what": "send the API docs", "condition": "if we get the API credentials"}], said)
    gone = Engine._grounded([{"what": "send the API docs", "condition": "if the legal team signs the NDA"}], said)
    assert kept[0]["condition"] == "if we get the API credentials" and "condition" not in gone[0]
    # review r0: a name or one shared word is not the condition said
    assert not A.grounded("if Mike approves", ["Mike will join later."])
    assert not A.grounded("if we get the API credentials", ["The API is slow today."])
    assert not A.grounded("if Mike approves the revised scope", ["Mike, the scope is fine."])   # 2 of 4 is not most
    assert A.grounded("if Mike approves", ["We go ahead once Mike approves it."])
    assert not A.grounded("if approved", ["It was approved."])         # one content word: never from the call picture
    gone = Engine._grounded([{"what": "send the API docs", "condition": "if Mike approves"}], ["Mike will join later."])
    assert "condition" not in gone[0]


def test_extraction_end_to_end_keeps_a_said_condition_and_drops_an_unsaid_one(tmp_path):
    """The call picture's kind and condition survive the situation step and reach the register at the end."""
    live = tmp_path / "live"

    def resp(model, user):
        if "PREVIOUS STATE" in user:
            return json.dumps({"topic": "API docs", "owner": "Mike", "mine": True, "floor": "Mike", "asks": [], "decisions": [],
                               "speech_done": [], "risks": [], "actions": [
                                   {"id": "m1", "what": "send the API docs by Friday", "due": "Friday", "from": "Mike",
                                    "kind": "decision", "condition": "if we get the API credentials"},
                                   {"id": "m2", "what": "share the pilot schedule", "due": "Monday", "from": "Mike",
                                    "kind": "target", "condition": "if the legal team signs the NDA"}],
                               "theirs": [{"who": "Emily", "what": "send the API credentials", "t": "10:00:20",
                                           "kind": "nonsense", "condition": ""}]})
        return _quiet(model, user)
    eng, clock = _meeting_engine(tmp_path, resp, situation=True, proactive=False, register_dir=str(live),
                                 call_file=CALL1, agreement_check=True)
    assert "never a condition nobody said" in eng._situation_extra_rules()
    _feed(eng, clock, "[10:00:05] Me (en): I can send the API docs by Friday if we get the API credentials.", 1, 36005.0)
    _feed(eng, clock, "[10:00:20] Other (en): Sure, I will send the API credentials and you share the schedule.", 2, 36020.0)
    eng.write_register()
    items = {i["text"]: i for i in R.load(live)}
    assert items["send the API docs by Friday"]["condition"] == "if we get the API credentials"
    assert items["send the API docs by Friday"]["kind"] == "decision"
    assert items["share the pilot schedule"]["condition"] == "" and items["share the pilot schedule"]["kind"] == "target"
    assert items["send the API credentials"]["kind"] == ""


def test_notes_items_get_the_call_notes_source(tmp_path):
    live = tmp_path / "live"
    R.record_notes(live, call=CALL1, people={}, notes="## Meeting notes\n### Action items\n"
                   "- **Me**: send the API docs by Friday if we get the API credentials (due: Friday)\n")
    it = R.load(live)[0]
    assert it["source"] == "notes" and it["condition"] == ""     # nothing frozen; read from its words below
    hit = A.Index([it]).check("We agreed the API docs would be ready by Friday.")
    assert hit["condition"] == "if we get the API credentials"
    c = A.card(hit, t="t", src="t", who="Mike", ui_lang="en", call_lang="en", uid="u")
    assert c["items"][-1] == "Source: call 20.11 weekly sync, call notes"


def test_never_another_clients_agreement():
    acme = {"id": "a", "text": "send the API docs by Friday if we get the API credentials", "status": "open",
            "call": CALL1, "client": "Acme"}
    glob = {"id": "g", "text": "share the pilot schedule by Monday if Emily approves", "status": "open",
            "call": CALL1, "client": "Globex"}
    said = "We agreed the API docs would be ready by Friday."
    ix = A.Index([acme, glob])
    assert ix.check(said, client="acme")["item"]["id"] == "a"
    assert ix.check(said, client="globex") is None
    assert ix.check(said, client="") is None                   # two clients known, the call's unknown: none
    assert A.Index([acme]).check(said, client="")["item"]["id"] == "a"


def test_rules_and_skill_name_the_new_keys():
    cm = yaml.safe_load((ROOT / "rules/commitments.yaml").read_text(encoding="utf-8"))
    assert '"kind":"decision|assumption|target, optional"' in cm["events"]["add"]
    assert "agreement_check" in cm and "model_rule_kind" in cm
    assert "Agreement check: PB-149" in (ROOT / "skill/SKILL.md").read_text(encoding="utf-8")


# ---------- 5) golden transcripts: conditional (card), matching (none), unknown (none) ----------

def test_golden_conditional_agreement_gives_one_card(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    _feed(eng, clock, "[10:03:05] Other (en): Again, we agreed the API docs by Friday.", 2, 36185.0)
    cards, timing = _cards(tmp_path)
    assert len(cards) == 1, cards                      # at most one per item a call
    c = cards[0]
    assert c["gist"] == "Possible mismatch with what was agreed" and c["level"] == "info" and c["reason"] == "condition"
    assert c["items"][0] == "Agreed 20.11: send the API docs by Friday"
    assert c["items"][1] == "Condition: if we get the API credentials (not confirmed)"
    assert c["items"][-1] == "Source: call 20.11 weekly sync"
    assert c["phrase"].startswith('Just to be precise: on 20.11 we agreed "send the API docs by Friday" on the condition '
                                  "if we get the API credentials.")
    assert any(t.get("outcome") == "agreement_card" for t in timing)


class _Stop(Exception):
    pass


def _live_engine(tmp_path, monkeypatch, md, on=True):
    """live.run (variant app) up to its first loop step: the engine as the app starts it for this transcript."""
    from conftest import FIX
    from livetips_m0 import live as LV
    from livetips_m0.providers import FakeProvider
    from test_engine import CFG
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text((FIX / "demo-call.md").read_text())
    got = {}
    real = LV.build_engine

    def build(*a, **k):
        eng, stem = real(*a, **k)
        got["eng"] = eng
        return eng, stem

    def stop(self):
        raise _Stop

    monkeypatch.setattr(LV, "build_engine", build)
    monkeypatch.setattr(LV.LiveRun, "step", stop)
    cfg = dict(CFG, variant="app", situation=False, proactive=False,
               budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    if on:                                           # what the app's sidecar config holds with the setting on
        cfg["agreement_check"] = True
    with pytest.raises(_Stop):
        LV.run(cfg, md, tmp_path / "out", tmp_path / "status.json", provider=FakeProvider(_quiet, 0.0, 0.0))
    return got["eng"]


SAID = "We agreed the API docs would be ready by Friday."


def test_live_run_finds_an_item_of_an_earlier_call_folder(tmp_path, monkeypatch):
    """Review r5 and r6 (blocker): with call folders (live/<date>-<slug>/) each call's register is in its own folder,
    as on main. The agreement check of a later call reads the project's registers (live/ and every call folder), so an
    item written by the 20.11 call in its folder is found from the 29.11 call's folder; the write path stays main's."""
    live = tmp_path / "live"
    _register(tmp_path)                                          # an earlier flat call: live/commitments.jsonl
    R.record_call(live / "2026-11-24-weekly-sync", call="2026-11-24-1000-weekly-sync.md", project="orbit",
                  title="Weekly sync", people={}, theirs=[], actions=[
                      {"what": "send the security review by Tuesday", "due": "Tuesday",
                       "condition": "if Mike signs the NDA"}])
    md = live / "2026-11-29-weekly-sync" / "2026-11-29-1000-weekly-sync.md"
    eng = _live_engine(tmp_path, monkeypatch, md)
    assert eng.register_dir == str(md.parent)                    # where the window and the notes write, as on main
    assert len(eng.agreement_index) == 4
    hit = eng.agreement_index.check("We agreed the security review would be ready by Tuesday.")
    assert hit and hit["item"]["text"].startswith("send the security review") and hit["condition"] == "if Mike signs the NDA"
    assert eng.agreement_index.check(SAID)["item"]["text"] == "send the API docs by Friday"


def test_a_ticked_window_item_stays_done_after_the_notes_run(tmp_path, monkeypatch):
    """Review r6 (blocker): the window's tick and the notes' task of the same item land in the same register (the
    call folder, as on main), so the item stays done there and the agreement check of a later call gives no card."""
    from livetips_m0 import callnotes
    live = tmp_path / "live"
    md = live / "2026-11-29-weekly-sync" / "2026-11-29-1000-weekly-sync.md"
    eng = _live_engine(tmp_path, monkeypatch, md)
    eng.cfg["call_file"] = md.name
    eng.situation = {"actions": [{"id": "a1", "what": "send the API docs by Friday", "due": "Friday"}]}
    eng.onme_ticked = {"a1": True}
    eng.write_register()
    callnotes._register_tasks(md, "## Meeting notes\n### Action items\n- **Me**: send the API docs by Friday (due: Friday)\n"
                              "- **Me**: book the demo room for Emily (due: Monday)\n", [])
    items = [i for i in R.load(md.parent) if "API docs" in i["text"]]
    assert [i["status"] for i in items] == ["done"], items
    room = [i for i in R.load(md.parent) if "demo room" in i["text"]]
    assert len(room) == 1 and room[0]["source"] == "notes"          # the notes run wrote here, not elsewhere
    assert not (live / "commitments.jsonl").exists()               # nothing went to live/ for a foldered call
    later = A.Index(A.project_items(live / "2026-12-04-weekly-sync"))
    assert later.check(SAID) is None


def test_project_items_merge_by_id_and_a_close_in_any_copy_wins(tmp_path):
    """An item carried into the project's register (same id) is one item; done in the call folder's copy is done."""
    live = _register(tmp_path)
    folder = live / "2026-11-20-weekly-sync"
    folder.mkdir()
    (folder / "commitments.jsonl").write_text((live / "commitments.jsonl").read_text())
    docs = next(i for i in R.load(live) if i["text"] == "send the API docs by Friday")
    R.mark(folder, docs["id"], "done")
    items = A.project_items(live)
    assert len(items) == 3 and next(i for i in items if i["id"] == docs["id"])["status"] == "done"
    assert A.Index(items).check(SAID) is None
    assert len(A.project_items(folder)) == 3                     # the same from inside a call folder
    (live / "sources").mkdir()                                   # not a call folder, never read
    (live / "sources" / "commitments.jsonl").write_text('{"op":"add","id":"x","text":"send the API docs by Friday"}\n')
    assert len(A.project_items(live)) == 3


def test_project_items_across_call_folders_keep_the_client_scope(tmp_path):
    """Reading every call folder never shows another client's agreement (Index.visible on the merged set)."""
    live = tmp_path / "live"
    for folder, client in (("2026-11-20-acme-sync", "Acme"), ("2026-11-24-globex-sync", "Globex")):
        R.record_call(live / folder, call=folder[:10] + "-1000-" + folder[11:] + ".md", project="orbit", title="Sync",
                      people={}, theirs=[], client=client,
                      actions=[{"what": "send the API docs by Friday", "due": "Friday", "condition": "if we get the API credentials"}])
    ix = A.Index(A.project_items(live / "2026-11-29-weekly-sync"))
    assert len(ix) == 2
    assert ix.check(SAID, client="") is None
    assert ix.check(SAID, client="globex")["item"]["client"] == "Globex"


def _two_calls(live, second_actions, first_extra=()):
    """The same series, two calls, each with its own call folder register (each folds alone, so other ids)."""
    R.record_call(live / "2026-11-20-weekly-sync", call="2026-11-20-1000-weekly-sync.md", project="orbit",
                  title="Weekly sync", people={}, theirs=[], actions=[
                      {"what": "send the API docs by Friday", "due": "Friday",
                       "condition": "if we get the API credentials"}] + list(first_extra))
    R.record_call(live / "2026-11-24-weekly-sync", call="2026-11-24-1000-weekly-sync.md", project="orbit",
                  title="Weekly sync", people={}, theirs=[], actions=list(second_actions))


def test_the_same_agreement_on_two_calls_is_one_item_and_gives_the_card(tmp_path, monkeypatch):
    """Review r7 (blocker): an agreement recorded on two calls of a series got two ids, the two copies tied in the
    lookup and no card ever showed. Now they are one item: the first call's wording and date, its condition."""
    live = tmp_path / "live"
    _two_calls(live, [{"what": "send the API docs by Friday", "due": "Friday"}])   # mentioned again, no condition
    ids = {i["id"] for f in ("2026-11-20-weekly-sync", "2026-11-24-weekly-sync") for i in R.load(live / f)}
    assert len(ids) == 2                                         # the two copies really have other ids
    eng = _live_engine(tmp_path, monkeypatch, live / "2026-11-29-weekly-sync" / "2026-11-29-1000-weekly-sync.md")
    assert len(eng.agreement_index) == 1
    hit = eng.agreement_index.check(SAID)
    assert hit and hit["reason"] == "condition" and hit["condition"] == "if we get the API credentials"
    c = A.card(hit, t="t", src="t", who="Mike", ui_lang="en", call_lang="en", uid="u")
    assert c["items"][0] == "Agreed 20.11: send the API docs by Friday"


def test_a_condition_item_on_two_calls_still_counts_as_met(tmp_path):
    """Review r7: the condition's own item recorded on two calls was two items, condition_state found two and said
    "unknown", so a met condition gave a card. One item, done in one copy: met, no card."""
    live = tmp_path / "live"
    cred = {"what": "share the API credentials", "due": ""}
    _two_calls(live, [cred], first_extra=[cred])
    later = next(i for i in R.load(live / "2026-11-24-weekly-sync") if "credentials" in i["text"])
    R.mark(live / "2026-11-24-weekly-sync", later["id"], "done")
    ix = A.Index(A.project_items(live / "2026-11-29-weekly-sync"))
    assert len(ix) == 2
    assert ix.check(SAID) is None


def test_a_close_in_another_calls_copy_wins_and_other_agreements_stay_apart(tmp_path):
    """Done on the later call's copy (another id): no card. Another day, another condition or another owner is
    another agreement and is never merged."""
    live = tmp_path / "live"
    _two_calls(live, [{"what": "send the API docs by Friday", "due": "Friday"}])
    later = R.load(live / "2026-11-24-weekly-sync")[0]
    R.mark(live / "2026-11-24-weekly-sync", later["id"], "done")
    assert A.Index(A.project_items(live)).check(SAID) is None
    base = {"id": "a", "text": "send the API docs", "owner": "me", "status": "open", "call": CALL1, "due": "Friday",
            "condition": "if we get the API credentials"}
    for other in ({"due": "Monday"}, {"condition": "if Mike signs the NDA"}, {"owner": "Emily"}, {"client": "Acme"}):
        assert len(A._merge_copies([base, dict(base, id="b", call="2026-11-24-1000-weekly-sync.md", **other)])) == 2, other
    assert len(A._merge_copies([base, dict(base, id="b", condition="", due="")])) == 1


def test_the_card_names_the_call_that_said_the_condition(tmp_path):
    """Review r7: one copy is kept whole, never a mix, so a condition said on 24.11 is never shown as "Agreed 20.11"."""
    live = tmp_path / "live"
    R.record_call(live / "2026-11-20-weekly-sync", call="2026-11-20-1000-weekly-sync.md", project="orbit",
                  title="Weekly sync", people={}, theirs=[], actions=[{"what": "send the API docs by Friday", "due": "Friday"}])
    R.record_call(live / "2026-11-24-weekly-sync", call="2026-11-24-1000-weekly-sync.md", project="orbit",
                  title="Weekly sync", people={}, theirs=[], actions=[
                      {"what": "send the API docs by Friday", "due": "Friday", "condition": "if we get the API credentials"}])
    ix = A.Index(A.project_items(live / "2026-11-29-weekly-sync"))
    assert len(ix) == 1
    c = A.card(ix.check(SAID), t="t", src="t", who="Mike", ui_lang="en", call_lang="en", uid="u")
    assert c["items"][0] == "Agreed 24.11: send the API docs by Friday" and c["items"][-1] == "Source: call 24.11 weekly sync"
    assert c["phrase"].startswith('Just to be precise: on 24.11 we agreed "send the API docs by Friday" on the condition')


def test_merging_copies_is_cheap_at_the_call_start():
    items = [{"id": "c%d" % i, "text": "send the report number%s to Emily" % chr(97 + i % 26) * (1 + i % 3),
              "owner": "me", "status": "open", "call": "2026-11-%02d-1000-sync.md" % (1 + i % 28), "due": "Friday"}
             for i in range(1000)]
    t0 = time.perf_counter()
    A._merge_copies(items)
    assert time.perf_counter() - t0 < 0.5


def test_two_items_give_two_cards_with_production_repeat_settings(tmp_path):
    """Review r0: the same gist and the reply's template are not a repeat when the card is about another item."""
    live = tmp_path / "live"
    R.record_call(live, call=CALL1, project="orbit", title="Weekly sync", people={}, theirs=[], actions=[
        {"what": "send the API docs by Friday", "due": "Friday", "condition": "if we get the API credentials"},
        {"what": "deliver the onboarding checklist to the support team", "condition": "if the legal review is finished"}])
    eng, clock = _engine(tmp_path, live, phrase_repeat_min=0.42)       # test_engine.CFG turns this filter off
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    _feed(eng, clock, "[10:03:05] Other (en): You promised the onboarding checklist for the support team.", 2, 36185.0)
    _feed(eng, clock, "[10:04:05] Other (en): We agreed the API docs would be ready by Friday.", 3, 36245.0)
    cards, timing = _cards(tmp_path)
    assert [c["src"] for c in cards] == ["10:00:05", "10:03:05"], timing     # each item once, the same one not again
    assert not any(t.get("outcome") == "agreement_held" for t in timing)


def test_golden_matching_agreement_gives_no_card(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): You promised the pilot schedule by Monday.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): We agreed the API docs by Friday once you get the API credentials.", 2, 36065.0)
    assert _cards(tmp_path)[0] == []


def test_golden_unknown_agreement_gives_no_card(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): You promised the security review by Thursday.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): We agreed on the budget last time.", 2, 36065.0)
    assert _cards(tmp_path)[0] == []


def test_a_target_and_another_day_are_mismatches_and_two_close_items_none():
    ix = A.Index(R.fold([{"op": "add", "id": "c-1", "text": "aim for the beta release on Wednesday", "owner": "me",
                          "call": CALL1, "due": "Wednesday", "kind": "target"},
                         {"op": "add", "id": "c-2", "text": "share the pilot schedule with Emily", "owner": "me",
                          "call": CALL1, "due": "Monday"}]))
    assert ix.check("We agreed the beta release is on Wednesday.")["reason"] == "target"
    assert ix.check("You promised the pilot schedule by Tuesday.")["reason"] == "date"
    assert ix.check("You promised the pilot schedule by 12.12.") is None       # a weekday against a date: no verdict
    assert ix.check("We agreed on Tuesday that the pilot schedule comes first.") is None   # the day of the talk, not a due
    assert A.reply(ix.check("You promised the pilot schedule by Tuesday."), "en") == \
        'My notes from 20.11 say "share the pilot schedule with Emily (Monday)". Let\'s check which date we both have.'
    assert ix.check("Is the pilot schedule ready?") is None                     # no agreement, no date: no lookup
    twins = A.Index([{"id": "a", "text": "send the pilot plan", "status": "open"},
                     {"id": "b", "text": "review the pilot plan", "status": "open"}])
    assert twins.check("You promised the pilot plan by Friday.") is None


def test_condition_state_met_open_unknown():
    base = [{"id": "c-1", "text": "send the API docs by Friday", "condition": "if we get the API credentials",
             "status": "open", "call": CALL1, "due": "Friday"}]
    said = "We agreed the API docs would be ready by Friday."
    share = {"id": "c-2", "text": "share the API credentials", "owner": "Emily", "call": CALL1}
    met = A.Index(base + [dict(share, status="done")])
    assert met.check(said) is None                       # the condition was met and the day agrees: a match
    open_ = A.Index(base + [dict(share, status="open")])
    hit = open_.check(said)
    assert hit["state"] == "open"
    c = A.card(hit, t="t", src="t", who="Mike", ui_lang="en", call_lang="en", uid="u")
    assert c["items"][1] == 'Condition: if we get the API credentials (not met yet: "share the API credentials" is still open)'
    assert c["phrase"].endswith("That condition is still open, so the date depends on it.")
    assert A.Index(base).check(said)["state"] == "unknown"
    done = A.Index([dict(base[0], status="done")])
    assert done.check(said) is None                      # a done item is no mismatch


def test_condition_state_is_never_a_guess():
    """Review r0: an item that only shares the condition's words is another thing; its state says nothing."""
    base = [{"id": "c-1", "text": "send the API docs by Friday", "condition": "if we get the API credentials",
             "status": "open", "call": CALL1, "due": "Friday"}]
    said = "We agreed the API docs would be ready by Friday."
    rotate = {"id": "c-9", "text": "rotate the API credentials on staging", "call": CALL1}
    hit = A.Index(base + [dict(rotate, status="open")]).check(said)
    assert hit["state"] == "unknown" and hit["state_item"] is None
    assert "still open" not in A.reply(hit, "en")
    assert "still open" not in " ".join(A.card(hit, t="t", src="t", who="Mike", ui_lang="en", call_lang="en", uid="u")["items"])
    hit = A.Index(base + [dict(rotate, status="done")]).check(said)
    assert hit and hit["reason"] == "condition" and hit["state"] == "unknown"     # not "met": the card still shows
    # two items that each are the condition: no verdict
    two = [{"id": "c-2", "text": "share the API credentials", "owner": "Emily", "status": "done", "call": CALL1},
           {"id": "c-3", "text": "provide the API credentials", "owner": "David", "status": "open", "call": CALL1}]
    assert A.Index(base + two).check(said)["state"] == "unknown"
    issue = {"id": "c-4", "text": "API credentials issue", "status": "open", "call": CALL1}   # a noun, not a handover
    assert A.Index(base + [issue]).check(said)["state"] == "unknown"


def test_a_request_or_a_question_is_no_assertion():
    ix = A.Index([{"id": "c-1", "text": "send the API docs by Friday", "condition": "if we get the API credentials",
                   "status": "open", "call": CALL1, "due": "Friday"}])
    assert ix.check("Can you send the API docs by Friday?") is None
    assert ix.check("Could you send the API docs by Friday") is None
    assert ix.check("The API docs by Friday, right?") is None
    assert ix.check("Чи можете надіслати API docs до пятниці?") is None
    assert ix.check("We need the API docs by Friday.")["reason"] == "condition"     # a plain "by Friday" still holds us
    assert ix.check("We need the API docs by Friday. Is that okay?")["reason"] == "condition"   # a later question
    assert ix.check("You promised the API docs by Friday?")["reason"] == "condition"  # "you promised" asserts


# review r1: a line that holds nobody to anything gives no card (the speaker's or a third person's own dated action,
# a date with nothing that puts it on us); a line that needs, expects or is addressed to us still does
NO_HOLD = ["I'll review the API docs by Friday.", "No problem, I'll review the API docs by Friday.",
           "I think we'll review the API docs by Friday.", "On our side, I'll check the API docs by Friday.",
           "Emily will review the API docs by Friday.", "Let's review the API docs by Friday.",
           "I plan to review the API docs by Friday.", "I'll try to review the API docs by Friday.",
           "We will send the API docs by Friday.", "I agreed to review the API docs by Friday.",
           "I'll have the API docs ready by Friday.", "I'll get you the API docs by Friday.",
           "We'll get the API docs to you by Friday.", "I'll review the API docs by Friday if you send me the link.",
           "I'll review the API docs by Friday if you want.",
           "Перегляну API docs до пятниці.", "Я перегляну API docs до пятниці.", "Ми переглянемо API docs до пятниці."]
HOLDS = ["I'd like the API docs by Friday.", "We'll get the API docs by Friday.", "The API docs must be delivered by Friday.",
         "The API docs have to be done by Friday.",
         "I'll be expecting the API docs by Friday.", "We can only start if the API docs arrive by Friday.",
         "The API docs should be ready by Friday.", "Mike will need the API docs by Friday.",
         "Я сказав, що нам потрібні API docs до пятниці.", "Ми чекаємо API docs до пятниці."]


# review r3: an agreement marker alone does not hold us (the speaker's own promise, a third party, "you said" with
# nothing binding, a present-tense "we are agreeing"); a "you said it would" or a date with it still does
NO_HOLD += ["You said the API docs look fine.", "As you said, the API docs are a good start.",
            "They agreed the API docs are useful.", "As agreed, I will send you the API docs by Friday.",
            "Обіцяю надіслати API docs до пʼятниці.", "Ми домовляємось про API docs.", "Я погодила API docs.",
            "You told us the API docs look good.", "As we agreed, I'll send the API docs by Friday.",
            "Ми домовились, що я надішлю API docs до пʼятниці.", "Thank you, the API docs by Friday works for us.",
            "Ми обіцяли API docs до пятниці.", "As agreed, I sent you the API docs.",
            "As agreed, I'm sending the API docs today.", "Як домовились, надішлю API docs до пʼятниці.",
            "Як домовились, я надіслала API docs.", "We agreed the API docs are useful.",
            "As agreed, we sent the API docs."]
HOLDS += ["You said the API docs would be ready by Friday.", "You said you'd send the API docs.",
          "Ви казали, що надішлете API docs.", "We agreed we're waiting for the API docs.",
          "We agreed I would get the API docs by Friday.",
          "Ви казали, що API docs будуть до пʼятниці.", "As agreed, you will send the API docs by Friday.",
          "Ми домовились про API docs до пʼятниці."]
# review r5: a denied marker holds nobody; a "not" before a "but" does not deny it
NO_HOLD += ["I don't think we agreed the API docs by Friday.", "We did not agree the API docs by Friday.",
            "Не думаю, що ми домовлялись про API docs до пʼятниці.", "Ми не домовлялись про API docs до пʼятниці."]
HOLDS += ["You know, we agreed the API docs would be ready by Friday.",
          "Not to argue, but we agreed the API docs would be ready by Friday.",
          "The API docs are not ready and you promised them.", "This is still not done, we agreed the API docs."]


@pytest.mark.parametrize("line", NO_HOLD)
def test_a_line_that_holds_nobody_gives_no_card(line):
    ix = A.Index([{"id": "c-1", "text": "send the API docs by Friday", "condition": "if we get the API credentials",
                   "status": "open", "call": CALL1, "due": "Friday"}])
    assert ix.check(line) is None


@pytest.mark.parametrize("line", HOLDS)
def test_a_line_that_holds_us_still_gives_a_card(line):
    ix = A.Index([{"id": "c-1", "text": "send the API docs by Friday", "condition": "if we get the API credentials",
                   "status": "open", "call": CALL1, "due": "Friday"}])
    assert ix.check(line)["reason"] == "condition"


def test_one_day_in_two_date_formats_is_no_mismatch():
    """Review r8: "by 12/5" (December 5 for an American client) against due "5.12" gave a "date" card. A slash date
    keeps both readings (month/day and day/month), a dotted one is day.month: another date
    is a mismatch only when no reading matches."""
    def ix(due):
        return A.Index([{"id": "c-1", "text": "share the pilot schedule with Emily", "status": "open", "call": CALL1,
                         "due": due}])
    dec5 = ix("5.12")
    for same in ("You promised the pilot schedule by 12/5.", "You promised the pilot schedule by 5/12.",
                 "You promised the pilot schedule by December 5.", "You promised the pilot schedule by 5.12."):
        assert dec5.check(same) is None, same
    assert dec5.check("You promised the pilot schedule by 12/6.")["reason"] == "date"
    assert dec5.check("You promised the pilot schedule by 12.5.")["reason"] == "date"     # dotted: 12 May
    # an ISO due names no day here: the item's own weekday stays the day ("by Tuesday" against "by Friday")
    iso = A.Index([{"id": "c-2", "text": "send the API docs by Friday", "status": "open", "call": CALL1,
                    "due": "2026-12-04"}])
    assert iso.check("You promised the API docs by Tuesday.")["reason"] == "date"
    assert ix("25.12").check("You promised the pilot schedule by 12/25.") is None
    assert A.day_of("by 12/5, that is December 5") == A.day_of("12/5")                 # one day, not several
    assert A.day_of("Friday") == ("wd", 4) and A.day_of("by 12/5 or 12/6") is None


NOT_A_DAY = ["у середовищі", "до середини грудня", "до четвертого спринту", "серед інших", "сірка, серу",
             "by 3 decisions", "the other 2 may slip", "we march on", "in 4 sept", "the 5 mondays",
             "декабрь", "суботник", "неділимий", "понеділковий"]


@pytest.mark.parametrize("text", NOT_A_DAY)
def test_a_word_that_only_starts_like_a_day_is_no_day(text):
    """Review r10 blocker: weekdays and months are whole words from a closed list of forms, never a prefix."""
    assert A.day_of(text) is None, text
    assert not A.DATE_ASSERT_RX.search(text) and not A.DAY_RX.search(text), text


@pytest.mark.parametrize("text,day", [
    ("до середи", ("wd", 2)), ("у середу", ("wd", 2)), ("середою", ("wd", 2)), ("середа", ("wd", 2)),
    ("до четверга", ("wd", 3)), ("у четвер", ("wd", 3)), ("до понеділка", ("wd", 0)), ("у вівторок", ("wd", 1)),
    ("до пʼятниці", ("wd", 4)), ("до п'ятниці", ("wd", 4)), ("до п’ятниці", ("wd", 4)), ("до суботи", ("wd", 5)),
    ("у неділю", ("wd", 6)), ("by Friday", ("wd", 4)),
    ("by December 3", ("dm", frozenset({(3, 12)}))), ("by Dec 3rd", ("dm", frozenset({(3, 12)}))),
    ("by Dec. 3", ("dm", frozenset({(3, 12)}))), ("by Sept 4", ("dm", frozenset({(4, 9)}))),
    ("by May the 5th", ("dm", frozenset({(5, 5)}))), ("by 3 December", ("dm", frozenset({(3, 12)}))),
    ("by the 2nd of May", ("dm", frozenset({(2, 5)})))])
def test_a_day_in_its_inflected_forms_is_read(text, day):
    assert A.day_of(text) == day, text


def test_end_to_end_a_prefix_gives_no_date_card_a_real_day_does():
    def ix(text, due):
        return A.Index([{"id": "c-1", "text": text, "status": "open", "call": CALL1, "due": due}])
    env = ix("надати доступ до середовища", "п'ятниця")
    assert env.check("Ви обіцяли доступ до середовища у середовищі тестування.") is None
    assert env.check("Ви обіцяли доступ до середовища до середи.")["reason"] == "date"
    sprint = ix("надати план спринту", "п'ятниця")
    assert sprint.check("Ви обіцяли план спринту до четвертого спринту.") is None
    assert sprint.check("Ви обіцяли план спринту до четверга.")["reason"] == "date"
    dec = ix("send the decision log", "Friday")
    assert dec.check("You promised the decision log by 3 decisions.") is None
    assert dec.check("You promised the decision log by December 3.") is None      # weekday against date: other kinds
    dated = ix("send the decision log", "5.12")
    assert dated.check("You promised the decision log by December 3.")["reason"] == "date"
    assert dated.check("You promised the decision log by 3 decisions.") is None


def test_two_copies_with_one_day_in_two_formats_merge(tmp_path):
    """Review r8: copies of one agreement with due "5.12" and "12/5" on two calls of a series stay one item."""
    live = tmp_path / "live"
    for folder, due in (("2026-11-20-weekly-sync", "5.12"), ("2026-11-24-weekly-sync", "12/5")):
        R.record_call(live / folder, call=folder + "-1000.md", project="orbit", title="Weekly sync", people={},
                      theirs=[], actions=[{"what": "share the pilot schedule with Emily", "due": due}])
    ix = A.Index(A.project_items(live))
    assert len(ix) == 1
    assert ix.check("You promised the pilot schedule by 12/6.")["reason"] == "date"
    # a weekday due on one copy and an ISO due on the other: still one item (the text's "by Friday" is the day)
    other = tmp_path / "b" / "live"
    for folder, due in (("2026-11-20-weekly-sync", "Friday"), ("2026-11-24-weekly-sync", "2026-12-04")):
        R.record_call(other / folder, call=folder + "-1000.md", project="orbit", title="Weekly sync", people={},
                      theirs=[], actions=[{"what": "send the API docs by Friday", "due": due}])
    assert len(A.Index(A.project_items(other))) == 1


def test_a_continued_call_does_not_repeat_part_1s_card(tmp_path):
    """Review r8 (PB-130 merge): part 2's engine reads part 1's tips file; an agreement card shown in part 1 does not
    come again for the same item (once a call)."""
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    item = next(i for i in R.load(live) if i["text"] == "send the API docs by Friday")
    part1 = tmp_path / "part1_tips.jsonl"
    part1.write_text(json.dumps({"kind": "agreement_mismatch", "commitment": item["id"], "topic": item["text"]}) + "\n")
    eng.seed_from_tips(part1)
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    assert _cards(tmp_path)[0] == []


def test_the_topic_and_the_day_come_from_the_sentence_that_holds_us():
    """Review r8: the marker was found in one sentence and the item and the day were taken from the whole line, so
    "You promised the API docs. We also need the invoice by Monday." said the API docs were due Monday. Now the item,
    the day and the "agreed" flag come from the one sentence that holds us; the condition said anywhere in the line
    still means no condition card (it only ever hides a card)."""
    plain = A.Index([{"id": "c-1", "text": "send the API docs by Friday", "status": "open", "call": CALL1, "due": "Friday"}])
    cond = A.Index([{"id": "c-1", "text": "send the API docs by Friday", "condition": "if we get the API credentials",
                     "status": "open", "call": CALL1, "due": "Friday"}])
    other_day = ["You promised the API docs. We also need the invoice by Monday.",
                 "We agreed on the API docs. Can we meet by Monday?"]
    for line in other_day:
        assert plain.check(line) is None, line              # the Monday is about something else
        hit = cond.check(line)
        assert hit["reason"] == "condition" and hit["said_day"] is None, line   # the condition card stays, no day
    # the marker is about a discount, the item's words are in the next sentence
    assert cond.check("You promised a discount. The API docs are confusing.") is None
    assert plain.check("You promised a discount. The API docs are confusing.") is None
    # the condition named in the next sentence: they know it, no condition card
    assert cond.check("We agreed the API docs by Friday. I know that depends on the API credentials.") is None
    # inside one sentence, "and" opens the invoice's clause: its Monday is not the API docs' day
    assert plain.check("You promised the API docs and we need the invoice by Monday.") is None
    assert plain.check("The API docs are late and you promised the API docs by Monday.")["reason"] == "date"
    # the same with a comma, an "and" or a question: the clause that holds us, a question gives no day
    for line in ("You promised the API docs, we also need the invoice by Monday.",
                 "We agreed on the API docs, can we meet by Monday?", "You promised the API docs by Monday?"):
        assert plain.check(line) is None, line
    for line in ("You promised a discount and the API docs are confusing.",
                 "You promised a discount, the API docs are confusing."):
        assert cond.check(line) is None, line
    # a clause with no topic of its own reads its sentence; another sentence it does not (accepted miss)
    assert cond.check("The API docs are not ready and you promised them.")["reason"] == "condition"
    assert cond.check("As agreed, the API docs by Friday.")["reason"] == "condition"
    assert cond.check("The API docs are late. You promised them.") is None
    # one sentence still holds as before
    assert plain.check("You promised the API docs by Monday.")["reason"] == "date"
    assert plain.check("As agreed, the API docs by Monday.")["reason"] == "date"
    assert plain.check("Fine. You promised the API docs by Monday.")["reason"] == "date"


def test_the_other_sentence_gives_no_card_on_the_engine_path(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): You promised a discount. The API docs are confusing.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): We agreed on the pilot schedule. Can we meet by Tuesday?", 2, 36065.0)
    _feed(eng, clock, "[10:02:05] Other (en): You promised the pilot schedule. We need the invoice by Tuesday.", 3, 36125.0)
    assert _cards(tmp_path)[0] == []


def test_an_items_own_condition_does_not_hide_it_from_the_match():
    """Review r8 (non-blocking): "send the pricing page if Mike approves the budget" was scored on all its words, so
    "You promised the pricing page." (2 of 5) found nothing: the own-condition card was silent exactly when the
    condition was not said."""
    ix = A.Index([{"id": "c-1", "text": "send the pricing page if Mike approves the budget", "status": "open",
                   "call": CALL1}])
    hit = ix.check("You promised the pricing page.")
    assert hit["reason"] == "condition" and hit["condition"] == "if Mike approves the budget"
    assert ix.check("You promised the pricing page if Mike approves the budget.") is None   # the condition was said


def test_skill_section_matches_the_rules():
    """Review r8: skill/SKILL.md kept an older copy of the register section; --compare must be clean."""
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "tools/gen_skill_section.py", "--compare", "skill/SKILL.md"], cwd=ROOT,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_dotted_date_still_holds_us():
    ix = A.Index([{"id": "c-1", "text": "send the API docs by 12.12", "condition": "if we get the API credentials",
                   "status": "open", "call": CALL1, "due": "12.12"}])
    assert ix.check("We need the API docs by 12.12.")["reason"] == "condition"
    assert ix.check("I'll review the API docs by 12.12.") is None


def test_golden_own_promise_gives_no_card(tmp_path):
    """Review r1: the other side's own promise with a date ("I'll review the API docs by Friday") is no mismatch."""
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): I'll review the API docs by Friday.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): Emily will review the API docs by Friday.", 2, 36065.0)
    assert _cards(tmp_path)[0] == []


def test_golden_marker_that_holds_nobody_gives_no_card(tmp_path):
    """Review r3: "you said" about something else and "As agreed, I will ..." give no card in the engine either."""
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): You said the API docs look fine.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): As agreed, I will send you the API docs by Friday.", 2, 36065.0)
    assert _cards(tmp_path)[0] == []

# ---------- 4) EN and UK copy; the reply follows the call's output language ----------

def test_uk_window_and_uk_call(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live, tips_lang="uk")
    _feed(eng, clock, "[10:00:05] Other (uk): Ви обіцяли API docs до пятниці.", 1, 36005.0)
    cards, _ = _cards(tmp_path)
    assert len(cards) == 1
    assert cards[0]["gist"] == "Можлива розбіжність з домовленістю"
    assert cards[0]["items"][1] == "Умова: if we get the API credentials (не підтверджено)"
    assert cards[0]["phrase"].startswith("Уточню: 20.11 ми домовились")


def test_output_language_setting_wins_over_the_line(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live, output_language="uk")
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    cards, _ = _cards(tmp_path)
    assert cards[0]["gist"] == "Possible mismatch with what was agreed" and cards[0]["phrase"].startswith("Уточню:")


def test_shown_event_and_window_kinds(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_USAGE_DIR", str(tmp_path / "usage"))
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    lines = [json.loads(x) for f in (tmp_path / "usage").glob("*.jsonl") for x in f.read_text().splitlines()]
    assert {"e": "tip_shown", "p": {"kind": "agreement_mismatch"}}.items() <= {k: v for k, v in lines[-1].items()}.items()
    an = yaml.safe_load((ROOT / "rules/analytics.yaml").read_text(encoding="utf-8"))["values"]
    for k in ("tip_shown.kind", "tip_action.kind", "tip_rated.kind"):     # shown, Said it, rated used
        assert "agreement_mismatch" in an[k]
    assert "agreement_mismatch" in (ROOT / "app/Sources/LiveTipsCore/AnalyticsCatalog.swift").read_text(encoding="utf-8")


# ---------- 3) the brief's rules, the tip frequency, the PM's own lines, the switch ----------

def test_brief_rule_drops_the_reply_not_the_facts(tmp_path, monkeypatch):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    seen = []

    def guard(obj, span=None, drop=False):
        seen.append(drop)
        obj.pop("phrase", None)                      # the brief cut the whole reply
        return None
    monkeypatch.setattr(eng, "guard_phrase", guard)
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    cards, _ = _cards(tmp_path)
    assert seen == [True] and len(cards) == 1 and "phrase" not in cards[0] and cards[0]["items"]


def test_a_real_brief_rule_cuts_the_reply(tmp_path):
    """The brief says not to mention the Keyhaven discount: the reply that names it goes whole (no orphan sentence), the
    facts for the PM stay. A plain recap of a past agreement is no new promise, so a "do not promise a date" rule
    keeps it (brief_guard decides that, PB-107)."""
    import shutil
    from conftest import FIX
    from livetips_m0 import call_layout
    from livetips_m0.replay import build_engine
    from livetips_m0.providers import FakeProvider
    from test_engine import CFG
    live = tmp_path / "live"
    R.record_call(live, call=CALL1, project="orbit", title="Weekly sync", people={}, theirs=[], actions=[
        {"what": "send the Keyhaven discount offer by Friday", "due": "Friday", "condition": "if we get the API credentials"}])
    md = tmp_path / "2026-03-12-1500-demo.md"
    shutil.copy(FIX / "demo-call.md", md)
    call_layout.sidecar(tmp_path / md.name[:-3], ".brief.md").write_text(
        "**Goal:** Agree the next demo.\n\n## Red lines\n- **Pricing:** Do not mention the Keyhaven discount.\n",
        encoding="utf-8")
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")), register_dir=str(live),
               agreement_check=True)
    clock = {"t": 36000.0}
    eng, _ = build_engine(cfg, md, tmp_path / "o", lambda: clock["t"], FakeProvider(_quiet, 0.0, 0.0))
    assert eng.brief_guard() is not None and eng.brief_guard().active
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the Keyhaven discount offer comes by Friday.", 1, 36005.0)
    tips = [json.loads(x) for x in (tmp_path / "o" / "2026-03-12-1500-demo.app.tips.jsonl").read_text().splitlines()]
    cards = [t for t in tips if t.get("kind") == "agreement_mismatch"]
    assert len(cards) == 1 and "phrase" not in cards[0]
    assert cards[0]["items"][0] == "Agreed 20.11: send the Keyhaven discount offer by Friday"


def test_brief_rule_that_drops_the_card(tmp_path, monkeypatch):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    monkeypatch.setattr(eng, "guard_phrase", lambda obj, span=None, drop=False: "brief_rule")
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    cards, timing = _cards(tmp_path)
    assert cards == [] and any(t.get("outcome") == "agreement_brief_rule" for t in timing)


def test_tip_frequency_rate_and_off(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    eng.last_nonred_emit = 36000.0                   # a tip was shown 5 s ago: the gap holds the card
    _feed(eng, clock, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    cards, timing = _cards(tmp_path)
    assert cards == [] and any(t.get("outcome") == "agreement_held" and t.get("diet") == "rate" for t in timing)
    _feed(eng, clock, "[10:02:05] Other (en): We agreed the API docs would be ready by Friday.", 2, 36125.0)
    assert len(_cards(tmp_path)[0]) == 1             # held is not shown: a later line may still bring it
    off = tmp_path / "off"
    off.mkdir()
    eng2, clock2 = _engine(off, _register(off), tip_frequency="off")
    _feed(eng2, clock2, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    assert _cards(off)[0] == []


def test_the_pms_own_line_and_the_switch(tmp_path):
    live = _register(tmp_path)
    eng, clock = _engine(tmp_path, live)
    _feed(eng, clock, "[10:00:05] Me (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    assert _cards(tmp_path)[0] == []
    off = tmp_path / "sw"
    off.mkdir()
    eng2, clock2 = _engine(off, _register(off), agreement_check=False)
    assert eng2.agreement_index is None
    _feed(eng2, clock2, "[10:00:05] Other (en): We agreed the API docs would be ready by Friday.", 1, 36005.0)
    assert _cards(off)[0] == []


# ---------- the setting (owner 29.11): Settings > AI > Tips > Agreement check, off by default ----------

def _picture_resp(model, user):
    """A call picture that gives kind and condition even unasked (a model may)."""
    if "PREVIOUS STATE" in user:
        return json.dumps({"topic": "API docs", "owner": "Mike", "mine": True, "floor": "Mike", "asks": [], "decisions": [],
                           "speech_done": [], "risks": [], "theirs": [], "actions": [
                               {"id": "m1", "what": "send the security review by Tuesday", "due": "Tuesday", "from": "Mike",
                                "kind": "decision", "condition": "if we get the API credentials"}]})
    return _quiet(model, user)


def test_without_the_setting_nothing_of_the_check_runs(tmp_path):
    """Review r11 blocker: a config without agreement_check (the app before the setting, the skill) is off: no index,
    no card on the golden conditional line, no kind rule in the call picture's prompt, no kind or condition written."""
    live = _register(tmp_path)
    eng, clock = _meeting_engine(tmp_path, _picture_resp, situation=True, proactive=False, register_dir=str(live),
                                 call_file="2026-11-29-1000-weekly-sync.md")
    assert eng.agreement_index is None and eng.agreement_on is False
    assert "never a condition nobody said" not in eng._situation_extra_rules()
    _feed(eng, clock, "[10:00:05] Me (en): I send the security review by Tuesday if we get the API credentials.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): We agreed the API docs would be ready by Friday.", 2, 36065.0)
    assert _cards(tmp_path)[0] == []
    eng.write_register()
    new = [i for i in R.load(live) if i["text"] == "send the security review by Tuesday"]
    assert new and new[0]["kind"] == "" and new[0]["condition"] == ""


def test_with_the_setting_on_the_same_call_gives_the_card_and_the_rule(tmp_path):
    """The control of the test above: the same call with agreement_check true."""
    live = _register(tmp_path)
    eng, clock = _meeting_engine(tmp_path, _picture_resp, situation=True, proactive=False, register_dir=str(live),
                                 call_file="2026-11-29-1000-weekly-sync.md", agreement_check=True)
    assert eng.agreement_on is True and eng.agreement_index is not None
    assert "never a condition nobody said" in eng._situation_extra_rules()
    _feed(eng, clock, "[10:00:05] Me (en): I send the security review by Tuesday if we get the API credentials.", 1, 36005.0)
    _feed(eng, clock, "[10:01:05] Other (en): We agreed the API docs would be ready by Friday.", 2, 36065.0)
    assert len(_cards(tmp_path)[0]) == 1
    eng.write_register()
    new = [i for i in R.load(live) if i["text"] == "send the security review by Tuesday"]
    assert new and new[0]["kind"] == "decision" and new[0]["condition"] == "if we get the API credentials"


def test_the_app_path_follows_the_sidecar_setting(tmp_path, monkeypatch):
    """live.run as the app starts it: the sidecar config's agreement_check decides; without the key it is off."""
    _register(tmp_path)
    md = tmp_path / "live" / "2026-11-29-1000-weekly-sync.md"
    assert _live_engine(tmp_path / "a", monkeypatch, md, on=False).agreement_index is None
    assert _live_engine(tmp_path / "b", monkeypatch, md, on=True).agreement_index is not None


# ---------- 2) and 5) no model call for the lookup, no register read per line, the live budget ----------

def test_no_model_call_and_no_register_read_per_line(tmp_path, monkeypatch):
    lines = ["[10:00:05] Other (en): We agreed the API docs would be ready by Friday.",
             "[10:01:05] Other (en): You promised the pilot schedule by Monday.",
             "[10:02:05] Other (en): You promised the security review by Thursday."]
    calls = {}
    for name, on in (("on", True), ("off", False)):
        d = tmp_path / name
        d.mkdir()
        n = {"i": 0}

        def resp(model, user, n=n):
            n["i"] += 1
            return _quiet(model, user)
        eng, clock = _engine(d, _register(d), resp=resp, agreement_check=on)
        reads = {"n": 0}
        real = R.load
        monkeypatch.setattr(R, "load", lambda *a, **k: (reads.__setitem__("n", reads["n"] + 1), real(*a, **k))[1])
        for i, raw in enumerate(lines):
            _feed(eng, clock, raw, i + 1, 36005.0 + 60 * i)
        monkeypatch.setattr(R, "load", real)
        assert reads["n"] == 0                       # the index of the call start, never a fold per line
        calls[name] = n["i"]
    assert calls["on"] == calls["off"]               # the check adds no model call


def test_check_stays_cheap_on_a_large_register():
    items = [{"id": "c-%d" % i, "text": "deliver module %d report to client team %d" % (i, i), "status": "open",
              "due": "Friday", "call": CALL1} for i in range(2000)]
    ix = A.Index(items)
    t0 = time.perf_counter()
    for _ in range(20):
        ix.check("We agreed the module 7 report would be ready by Friday.")
        A.asserts("Thanks, that works for us.")
    per = (time.perf_counter() - t0) / 20
    assert per < 0.05, per                           # well under the live path's budget even on a busy Mac
