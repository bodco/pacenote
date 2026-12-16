"""PB-254 (owner 15.12, rules/voices.yaml > same_person, invite_hint): one name per speaker for the whole call.

- Two speakers whose top library candidate is the same person with high confidence are one speaker (merged), so the
  notes never show "Speaker N" next to that person.
- With exactly one external participant in the invite, an unknown voice is named after them without asking, but only
  when the voice is not similar to any saved voice of another person (and every other invitee has a saved voice to
  tell them apart). Otherwise the speaker stays unnamed: "the client" or "a colleague", never another person's name.
Synthetic voice prints only (Mike, Emily); no call text."""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "recorder/src/transcriber.py"
sys.path.insert(0, str(ROOT / "spikes/m0"))


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb254", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb254"] = mod
    spec.loader.exec_module(mod)
    return mod


def vec(*pairs):
    """vec((0, 1.0), (3, 0.9)): a unit voice print with these weights."""
    v = np.zeros(16)
    for i, w in pairs:
        v[i] = w
    return list(v / np.linalg.norm(v))


LIB = {"Mike T.": (vec((0, 1)), "client"), "Emily R.": (vec((1, 1)), "team"), "John D.": (vec((2, 1)), "client")}


def tracker(T, tmp_path, participants=(), lib=None, **cfg):
    p = tmp_path / "voices.json"
    people = {n: {"embeddings": [e] * 3, "calls": 2, "side": side, "where": ["all"]}
              for n, (e, side) in (LIB if lib is None else lib).items()}
    p.write_text(json.dumps({"people": people}), encoding="utf-8")
    c = {"participants": list(participants), "name_aliases": ["Mike K."], **cfg}
    return T.SpeakerTracker(c, tmp_path / "s.speakers.json", library=T.VoiceLibrary(p))


def say(sp, t, start, emb, dur=5.0):
    sid = sp.observe(t, start, start + dur, emb, dur, "words")
    sp.after_line(sid)
    return sid


# Two prints of Mike's voice too far apart to join or automerge (cosine 0.40) but both clearly Mike's (0.75 each).
MIKE_A = vec((0, 1), (3, 0.735), (4, 0.51))
MIKE_B = vec((0, 1), (3, -0.735), (4, 0.51))
# Two voices that only meet in a (polluted) saved print: 0.74 each to Mike, 0.10 to each other.
FAR_A = vec((0, 1), (3, 0.9))
FAR_B = vec((0, 1), (3, -0.9))


# ---------------------------------------------------------------- 1. the same person is one speaker

def test_two_speakers_with_the_same_top_candidate_are_merged(T, tmp_path):
    sp = tracker(T, tmp_path)                         # no participants: nobody is named by voice, still merged
    a = say(sp, "10:00:01", 0, MIKE_A)
    b = say(sp, "10:00:10", 10, MIKE_B)
    assert sp.resolve(b) == sp.resolve(a)
    assert len(sp.clusters) == 1


def test_a_second_speaker_of_a_named_person_joins_that_person(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily R."])
    a = say(sp, "10:00:01", 0, MIKE_A)
    assert sp.clusters[a]["name"] == "Mike T."
    b = say(sp, "10:00:10", 10, MIKE_B)
    assert sp.resolve(b) == a
    assert sp.label("10:00:10", b) == "Mike T."       # never "Speaker 2" next to Mike


def test_a_name_the_pm_gave_to_another_voice_is_not_merged_by_the_library(T, tmp_path):
    # review r0: the voice sounds like Mike's saved print, yet the PM says it is Emily R.; a second Mike-like voice
    # must neither merge into her nor be named Mike by itself (the PM just showed that print is not reliable here)
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily R."])
    a = say(sp, "10:00:01", 0, MIKE_A)
    sp.apply_setting("speaker_name", f"{a}|Emily R.")
    a = sp.resolve(a)
    assert sp._top(a) == "Mike T."                    # the name check of _same_person is what keeps them apart
    b = say(sp, "10:00:10", 10, MIKE_B)
    b = sp.resolve(b)
    assert b != a
    assert sp.clusters[a]["name"] == "Emily R."
    assert sp.clusters[b]["name"] is None             # "the client", never Mike
    assert sp.merge_same_people() == 0


def test_a_mike_like_voice_is_not_named_mike_after_the_pm_renamed_one(T, tmp_path):
    # the same with a person who has no saved voice yet: the PM's name becomes her print, Mike's print stays
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily S."])
    events = []
    sp.emit = events.append
    a = say(sp, "10:00:01", 0, MIKE_A)
    sp.apply_setting("speaker_name", f"{a}|Emily S.")
    a = sp.resolve(a)
    b = say(sp, "10:00:10", 10, MIKE_B)
    b = sp.resolve(b)
    assert b != a
    assert sp.clusters[a]["name"] == "Emily S."
    assert sp.clusters[b]["name"] is None             # "the client", never Mike
    assert sp.merge_same_people() == 0
    say(sp, "10:00:20", 20, MIKE_B, dur=20.0)         # enough speech for "Who is speaking?"
    assert any(e.get("kind") == "speaker_ask" and sp.resolve(e.get("sid")) == b for e in events)


def test_the_real_mike_is_still_named_after_a_wrong_match_was_corrected(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily S."])
    a = say(sp, "10:00:01", 0, MIKE_A)                # 0.75 to Mike's print: named Mike, the PM corrects it
    sp.apply_setting("speaker_name", f"{a}|Emily S.")
    b = say(sp, "10:00:10", 10, vec((0, 1), (6, 0.2)))  # 0.98 to Mike's print, far from Emily S.
    assert sp.clusters[sp.resolve(b)]["name"] == "Mike T."


def test_two_unlike_voices_are_not_merged_by_one_saved_print(T, tmp_path):
    sp = tracker(T, tmp_path)
    a = say(sp, "10:00:01", 0, FAR_A)
    b = say(sp, "10:00:10", 10, FAR_B)
    assert sp.resolve(b) != sp.resolve(a)
    assert sp.merge_same_people() == 0


def test_a_voice_as_close_to_someone_not_invited_is_not_named(T, tmp_path):
    lib = {"Mike T.": (vec((0, 1)), "client"), "Emily R.": (vec((1, 1)), "team"),
           "John D.": (vec((0, 0.6), (2, 0.8)), "client")}              # John is not invited, sounds a bit like Mike
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily R."], lib=lib)
    a = say(sp, "10:00:01", 0, vec((0, 0.9), (2, 0.44)))                  # 0.90 to Mike, 0.89 to John
    assert sp.clusters[a]["name"] is None


def test_unsure_top_candidates_are_not_merged(T, tmp_path):
    sp = tracker(T, tmp_path)
    a = say(sp, "10:00:01", 0, vec((0, 1), (3, 1.2)))       # 0.64 to Mike: below the bar
    b = say(sp, "10:00:10", 10, vec((0, 1), (3, -1.2)))
    assert sp.resolve(b) != sp.resolve(a)


def test_merged_auto_name_is_still_not_learned(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily R."])
    a = say(sp, "10:00:01", 0, MIKE_B)
    b = say(sp, "10:00:10", 10, MIKE_A)
    keep = sp.resolve(a)
    assert sp.resolve(b) == keep and sp.clusters[keep]["name"] == "Mike T." and keep in sp.auto


def test_named_md_has_no_speaker_n_for_a_merged_person(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Mike T.", "Emily R."])
    md = tmp_path / "call.md"
    rows = []
    for i, emb in enumerate([MIKE_A, MIKE_B, MIKE_A, MIKE_B]):
        t = f"10:00:{10 * i + 1:02d}"
        sid = say(sp, t, 10 * i, emb)
        rows.append(f"[{t}] Other [{sid}] (en): words\n")
    md.write_text("# Live transcript\n\n" + "".join(rows), encoding="utf-8")
    named = sp.finalize(md, "Other")
    text = named.read_text(encoding="utf-8")
    assert "Speaker" not in text and text.count("Mike T.") == 4


# ---------------------------------------------------------------- 2. the invite's one external participant

def test_one_external_invitee_names_an_unknown_voice_without_asking(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], lib={"Emily R.": (vec((1, 1)), "team")},
                 people_team=["Emily R."])
    events = []
    sp.emit = events.append
    a = say(sp, "10:00:01", 0, vec((5, 1)))           # a voice the library does not know
    assert sp.clusters[a]["name"] == "Emily S."
    assert a in sp.auto                                # not learned until the PM confirms it
    ev = [e for e in events if e.get("kind") == "speaker_auto"]
    assert ev and ev[-1]["how"] == "invite" and ev[-1]["score"] == 0.9
    assert not [e for e in events if e.get("kind") == "speaker_ask"]


def test_no_hint_when_the_voice_is_like_another_saved_person(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], people_team=["Emily R."])
    a = say(sp, "10:00:01", 0, vec((2, 1), (5, 0.3)))   # sounds like John D. (saved, not invited)
    assert sp.clusters[a]["name"] is None


def test_no_hint_with_two_external_invitees(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S.", "Mike W."], lib={"Emily R.": (vec((1, 1)), "team")},
                 people_team=["Emily R."])
    a = say(sp, "10:00:01", 0, vec((5, 1)))
    assert sp.clusters[a]["name"] is None


def test_no_hint_when_a_colleague_on_the_invite_has_no_saved_voice(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Mike W.", "Emily S."], lib={"Emily R.": (vec((1, 1)), "team")},
                 people_team=["Mike W."])
    a = say(sp, "10:00:01", 0, vec((5, 1)))           # may be Mike W. (a colleague whose voice is not saved)
    assert sp.clusters[a]["name"] is None


def test_a_colleague_with_a_saved_voice_is_never_given_the_hint(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], lib={"Emily R.": (vec((1, 1)), "team")},
                 people_team=["Emily R."])
    a = say(sp, "10:00:01", 0, vec((1, 1), (6, 0.3)))   # Emily R.'s voice
    assert sp.clusters[a]["name"] in (None, "Emily R.")


def test_a_second_unknown_voice_takes_the_hint_back(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], lib={"Emily R.": (vec((1, 1)), "team")},
                 people_team=["Emily R."])
    a = say(sp, "10:00:01", 0, vec((5, 1)))
    assert sp.clusters[a]["name"] == "Emily S."
    b = say(sp, "10:00:10", 10, vec((6, 1)))          # another unknown voice: which one is Emily S. is no longer known
    assert sp.resolve(b) != a
    assert sp.clusters[a]["name"] is None and sp.clusters[sp.resolve(b)]["name"] is None


def test_a_name_the_pm_confirmed_is_never_taken_back(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], lib={"Emily R.": (vec((1, 1)), "team")},
                 people_team=["Emily R."])
    a = say(sp, "10:00:01", 0, vec((5, 1)))
    sp.apply_setting("speaker_name", f"{a}|Emily S.")   # the PM confirms
    say(sp, "10:00:10", 10, vec((6, 1)))
    assert sp.clusters[a]["name"] == "Emily S."


# review r3 B1: a hint name is checked again as the speaker grows. Line 1 of a colleague is often under the bar
# (0.48 to her saved voice), so the hint fires; her next lines make the voice clearly hers.
FIRST_LINE = vec((1, 0.48), (7, 0.877))                # 0.48 to Emily R.: not "like a saved voice" yet
HERS = vec((1, 1), (7, 0.5))                           # 0.89 to Emily R., joins the first line (0.82)


def test_a_hint_name_goes_when_the_voice_turns_out_to_be_a_saved_colleague(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], people_team=["Emily R."])
    events = []
    sp.emit = events.append
    md = tmp_path / "call.md"
    a = say(sp, "10:00:01", 0, FIRST_LINE)
    assert sp.clusters[a]["name"] == "Emily S."        # the hint fired on the first line
    rows = ["[10:00:01] Other [%s] (en): words\n" % a]
    for i in range(5):
        t = f"10:00:{10 * (i + 1) + 1:02d}"
        sid = say(sp, t, 10 * (i + 1), HERS)
        assert sp.resolve(sid) == sp.resolve(a)        # one speaker throughout
        rows.append(f"[{t}] Other [{sid}] (en): words\n")
    a = sp.resolve(a)
    assert float(np.dot(sp.clusters[a]["centroid"], np.array(vec((1, 1))))) >= 0.8
    # the real client sounds like another saved (not invited) person, so the "second unknown voice" rule does not apply
    j = say(sp, "10:01:10", 70, vec((2, 1), (8, 0.3)))
    rows.append(f"[10:01:10] Other [{j}] (en): words\n")
    assert sp.clusters[a]["name"] == "Emily R."        # the library decides once the hint name is gone
    assert a not in sp.hinted and sp.hint_off
    assert sp.clusters[sp.resolve(j)]["name"] is None  # "the client"
    assert any(e.get("kind") == "speaker_auto" and e.get("sid") == a and e.get("name") == "" for e in events)
    md.write_text("# Live transcript\n\n" + "".join(rows), encoding="utf-8")
    named = sp.finalize(md, "Other")
    assert "Emily S." not in named.read_text(encoding="utf-8")
    saved = json.loads((tmp_path / "s.speakers.json").read_text(encoding="utf-8"))["clusters"]
    assert "Emily S." not in [c["name"] for c in saved.values()]   # (still offered as a suggestion to pick)


E_A = vec((1, 1), (3, 0.735), (4, 0.51))               # 0.75 to Emily R.: named by the library
E_D = vec((1, 1), (3, -0.3), (7, 0.5))                  # 0.86 to Emily R., closer to FIRST_LINE than to E_A


def test_a_hint_name_that_drifts_to_a_named_colleague_becomes_that_colleague(T, tmp_path):
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], people_team=["Emily R."])
    md = tmp_path / "call.md"
    rows = []
    for i in range(3):
        t = f"10:00:{i * 6 + 1:02d}"
        s1 = say(sp, t, i * 6, E_A)
        rows.append(f"[{t}] Other [{s1}] (en): words\n")
    s1 = sp.resolve(s1)
    assert sp.clusters[s1]["name"] == "Emily R."
    s2 = say(sp, "10:00:30", 30, FIRST_LINE)
    rows.append(f"[10:00:30] Other [{s2}] (en): words\n")
    assert s2 != s1 and sp.clusters[s2]["name"] == "Emily S."
    for i in range(6):
        t = f"10:00:{40 + i * 3:02d}"
        sid = say(sp, t, 40 + i * 3, E_D)
        rows.append(f"[{t}] Other [{sid}] (en): words\n")
    md.write_text("# Live transcript\n\n" + "".join(rows), encoding="utf-8")
    text = sp.finalize(md, "Other").read_text(encoding="utf-8")
    assert sp.resolve(s2) == sp.resolve(s1)            # one person is one speaker
    assert "Emily S." not in text and "Speaker" not in text


def test_a_library_merge_is_not_blocked_by_an_auto_name(T, tmp_path):
    # review r3: only a name the PM gave keeps two speakers apart; a roster or hint name the voice contradicts does not
    sp = tracker(T, tmp_path)
    a = say(sp, "10:00:01", 0, MIKE_A)
    sp.clusters[a]["name"] = "Emily S."                # a series roster name, not the PM's
    sp.auto.add(a)
    b = say(sp, "10:00:10", 10, MIKE_B)
    assert sp.resolve(b) == sp.resolve(a)
    assert sp.clusters[sp.resolve(a)]["name"] != "Emily S."


def test_a_hint_name_the_pm_confirmed_by_a_merge_stays(T, tmp_path):
    # review r3 (60): the PM gives another speaker the hint name, the two merge: the name is the PM's now
    sp = tracker(T, tmp_path, ["Mike K.", "Emily R.", "Emily S."], people_team=["Emily R."])
    a = say(sp, "10:00:01", 0, vec((5, 1)))
    assert sp.clusters[a]["name"] == "Emily S."
    b = say(sp, "10:00:10", 10, vec((2, 1), (8, 0.3)), dur=1.6)
    assert sp.resolve(b) != a
    sp.apply_setting("speaker_name", f"{sp.resolve(b)}|Emily S.")
    a = sp.resolve(a)
    assert sp.clusters[a]["name"] == "Emily S."
    assert a not in sp.auto and a not in sp.hinted     # confirmed: learned, never taken back


# ---------------------------------------------------------------- 3. the text: "the client" or "a colleague"

def test_an_unnamed_colleague_is_a_colleague_in_the_prompt(tmp_path):
    from livetips_m0.engine import SpeakerNames
    from livetips_m0.transcript import parse_line
    p = tmp_path / "call.speakers.json"
    p.write_text(json.dumps({"clusters": {"S2": {"side": "team"}, "S3": {}}}), encoding="utf-8")
    sp = SpeakerNames(p)
    assert sp.who(parse_line("[10:00:05] Other [S2] (en): Hi.", 1, "Me")) == "Colleague [S2]"
    assert sp.who(parse_line("[10:00:07] Other [S3] (en): Hi.", 2, "Me")) == "Other [S3]"


def test_cards_say_a_colleague_for_a_colleague_tag():
    from livetips_m0 import tip_filter as TF
    assert TF.plain_names("Colleague [S2] asked about the export", False) == "A colleague asked about the export"
    assert TF.plain_names("Other [S3] asked about the export", False) == "The client asked about the export"
    assert TF.plain_who("Colleague [S2]", False) == "A colleague"
    assert TF.plain_who("Колега [S2]", True) == "Колега"
    assert TF.plain_who("Other [S3]", False) == "The client"
    assert TF.who_label("Colleague [S2]", ["Mike T."], False) == "A colleague"
    assert TF.who_label("Emily R.", ["Mike T."], False) == "The client"   # a name the map does not have
