"""PB-122 engine-T2: the `.speakers.json` allowlist split and the deterministic `.work` archive.

Spec: research/pacenote-server-sot-spec-2026-11-25.md 2.4 (acceptance test), 2.3 (`stripped`), 4.4 (voice store).
Example names are American only."""
import copy
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from livetips_m0.sx3 import archive as A
from livetips_m0.sx3 import classify as C
from livetips_m0.sx3 import speakers as S

CALL = "2026-11-18-1512-pacenote-sync"
PREP = "2026-11-18-1515-pacenote-sync"          # a preparation stamped after the call start (spec 2.4: Verbatim lives here)
FOLDER = "2026-11-18-pacenote-sync"
CALL_REL = f"live/{FOLDER}"

VEC = [0.12345, -0.5, 0.25, 0.0625]


def speakers_doc() -> dict:
    return {
        "clusters": {
            "S0": {"name": "Mike", "side": "team", "seconds": 61.5, "first": "00:00:04", "how": "library",
                   "score": 0.83, "named_by": "meet", "sample": {"start": 3.0, "end": 9.5, "emb": VEC},
                   "first_quote": {"t": "00:00:04", "text": "Hi, this is Mike."},
                   "last_quote": {"t": "00:10:01", "text": "Talk soon.", "vec": VEC},
                   "suggestions": [{"name": "Mike", "score": 0.83, "vec": VEC}, {"name": "Emily", "score": 0.4}],
                   "centroid": VEC, "embs": [VEC, VEC], "mood": "calm"},
            "S1": {"name": None, "side": None, "seconds": 12.0, "first": None, "last_quote": None,
                   "suggestions": [], "score": VEC, "centroid": None},
        },
        "roster": [{"name": "Mike", "side": "team", "src": "call", "emb": VEC}, {"name": "Emily", "side": None, "src": "invited"}],
        "overrides": {"S1": "Emily"}, "merged": {"S2": "S0"}, "remember": {"Mike": True}, "skipped": ["S9"],
        "rev": 7, "updated": "10:02:11", "source": "live", "edited_at": 1796000000.5,
        "lib_added": {"Mike": [VEC, VEC]}, "future_key": {"deep": VEC}, "version": 1,
    }


def app_speakers_doc() -> dict:
    return {"clusters": {"S0": {"name": "Emily", "seconds": 3.0, "centroid": VEC}}, "rev": 2, "lib_added": {"Emily": [VEC]}}


EMAIL = "emily.stone@example.com"
PASTED = "Pasted by Mike:\n  line one\n\tline two\r\nno trailing newline"
VERBATIM = "## Verbatim\n\nMike: \"We can start on Monday.\"\nEmily: \"Send it to " + EMAIL + ".\"\n"
RESEARCH = "Pricing page of Example Corp.\nContact: " + EMAIL + "\n"


def make_project(root: Path, order=1, mtime=1_700_000_000) -> Path:
    files = {
        f"{CALL_REL}/{CALL}.md": b"# Transcript\n",
        f"{CALL_REL}/prep-{PREP}.sheet.md": ("# Meeting Sheet\n\n" + VERBATIM).encode("utf-8"),
        f"{CALL_REL}/.work/prep-{PREP}.sheet.json": json.dumps({"verbatim": VERBATIM, "id": "s1"}).encode("utf-8"),
        f"{CALL_REL}/{CALL}.notes.md": b"# Notes\n",
        f"{CALL_REL}/.work/{CALL}.speakers.json": json.dumps(speakers_doc()).encode("utf-8"),
        f"{CALL_REL}/.work/{CALL}.app.speakers.json": json.dumps(app_speakers_doc()).encode("utf-8"),
        f"{CALL_REL}/.work/{CALL}.voices.json": json.dumps({"lines": {"1": VEC}}).encode("utf-8"),
        f"{CALL_REL}/.work/{CALL}.sheet.sources.json": json.dumps({"pasted": PASTED, "email": EMAIL}).encode("utf-8"),
        f"{CALL_REL}/.work/{CALL}.app.tips.jsonl": b'{"tip": "ask about price"}\n{"tip": "\xc3\xa9"}\n',
        f"{CALL_REL}/.work/{CALL}.brand-new.json": b'{"unclassified": true}',
        f"{CALL_REL}/.work/my-notes.txt": b"the person's own file",
        f"{CALL_REL}/.work/web/example.com/example-com-pricing.txt": RESEARCH.encode("utf-8"),
    }
    items = sorted(files.items(), reverse=(order == 2))
    for i, (rel, data) in enumerate(items):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.utime(p, (mtime + i * 997, mtime + i * 997))
    return root


def all_lists_of_numbers(obj, found=None):
    found = [] if found is None else found
    if isinstance(obj, list):
        if any(isinstance(x, (int, float)) and not isinstance(x, bool) for x in obj):
            found.append(obj)
        for x in obj:
            all_lists_of_numbers(x, found)
    elif isinstance(obj, dict):
        for v in obj.values():
            all_lists_of_numbers(v, found)
    return found


# ------------------------------------------------------------------ the acceptance test of 2.4

def test_acceptance_unpacked_plaintext_has_no_vectors_and_is_byte_identical_twice(tmp_path):
    a = make_project(tmp_path / "a", order=1, mtime=1_700_000_000)
    b = make_project(tmp_path / "b", order=2, mtime=1_650_000_000)       # other creation order and mtimes
    r1 = A.build_work_archive(a, CALL_REL)
    r2 = A.build_work_archive(b, CALL_REL)
    assert r1.data == r2.data and r1.data is not None
    assert A.build_work_archive(a, CALL_REL).data == r1.data
    entries = A.unpack(r1.data)
    assert f"{CALL}.voices.json" not in entries and not any(n.endswith(".voices.json") for n in entries)
    assert f"{CALL}.brand-new.json" not in entries and "my-notes.txt" not in entries     # unclassified is `own`
    assert sorted(entries) == list(entries) == sorted(
        [f"{CALL}.app.speakers.json", f"{CALL}.app.tips.jsonl", f"{CALL}.sheet.sources.json", f"{CALL}.speakers.json",
         f"prep-{PREP}.sheet.json"])
    for name in (f"{CALL}.speakers.json", f"{CALL}.app.speakers.json"):
        doc = json.loads(entries[name])
        assert all_lists_of_numbers(doc) == []
        text = entries[name].decode("utf-8")
        for bad in ("centroid", "embs", "lib_added", "future_key", "mood", "0.12345", '"emb"', '"vec"'):
            assert bad not in text, bad
    doc = json.loads(entries[f"{CALL}.speakers.json"])
    assert set(doc) == {"clusters", "roster", "overrides", "merged", "remember", "skipped", "rev", "updated", "source", "edited_at"}
    assert set(doc["clusters"]["S0"]) == {"name", "side", "seconds", "first", "how", "score", "named_by", "sample",
                                           "first_quote", "last_quote", "suggestions"}
    assert doc["clusters"]["S0"]["sample"] == {"start": 3.0, "end": 9.5}
    assert doc["clusters"]["S0"]["last_quote"] == {"t": "00:10:01", "text": "Talk soon."}
    assert doc["clusters"]["S0"]["suggestions"] == [{"name": "Mike", "score": 0.83}, {"name": "Emily", "score": 0.4}]
    assert "score" not in doc["clusters"]["S1"]          # a number list under an allowed key drops the key
    assert doc["roster"] == [{"name": "Mike", "side": "team", "src": "call"}, {"name": "Emily", "side": None, "src": "invited"}]
    assert r1.stripped is True


def test_the_suffix_test_fails_on_an_unclassified_suffix():
    assert C.sidecar_class(".brand-new.json") is None
    rel = f"{CALL_REL}/.work/{CALL}.brand-new.json"
    assert C.classify(rel).origin == C.ORIGIN_OWN


def test_verbatim_pasted_text_researched_page_and_email_are_present_and_byte_equal(tmp_path):
    root = make_project(tmp_path)
    up = A.upload_objects(root, CALL_REL)
    objs = {o.rel: o for o in up.objects}
    assert objs[f"{CALL_REL}/{CALL}.md"].kind == "transcript"
    sheet = objs[f"{CALL_REL}/prep-{PREP}.sheet.md"]                 # the Meeting Sheet with its Verbatim block, uncut
    assert sheet.kind == "sheet_md" and sheet.data == (root / CALL_REL / f"prep-{PREP}.sheet.md").read_bytes()
    assert VERBATIM.encode("utf-8") in sheet.data
    web = objs[f"{CALL_REL}/.work/web/example.com/example-com-pricing.txt"]
    assert web.kind == "web_pages" and web.data == RESEARCH.encode("utf-8")
    archive = objs[A.archive_rel(CALL_REL, CALL)]
    assert archive.kind == "work_archive"
    inner_sheet = A.unpack(archive.data)[f"prep-{PREP}.sheet.json"]
    assert inner_sheet == (root / CALL_REL / ".work" / f"prep-{PREP}.sheet.json").read_bytes()
    assert json.loads(inner_sheet)["verbatim"] == VERBATIM
    inner = A.unpack(archive.data)[f"{CALL}.sheet.sources.json"]
    assert inner == (root / CALL_REL / ".work" / f"{CALL}.sheet.sources.json").read_bytes()
    assert PASTED in json.loads(inner)["pasted"] and EMAIL.encode() in inner
    assert not any(o.rel.endswith(".voices.json") or o.rel.endswith("my-notes.txt") for o in objs.values())
    assert objs[f"{CALL_REL}/{CALL}.md"].stripped is False and archive.stripped is True
    assert set(up.archive.residue) == {f"{CALL}.speakers.json", f"{CALL}.app.speakers.json"} and up.archive.skipped == ()
    assert up.unassigned == ()


# ------------------------------------------------------------------ the split

def test_split_properties():
    doc = speakers_doc()
    up, residue = S.split_speakers(doc)
    again, residue2 = S.split_speakers(up)
    assert again == up and residue2 == []                          # splitting the upload half changes nothing
    assert S.merge_back(up, residue) == doc                         # upload plus residue rebuilds the original
    assert doc == speakers_doc()                                    # the input is not touched
    assert all_lists_of_numbers(up) == []


def test_every_dropped_piece_is_in_the_residue_with_its_path():
    _, residue = S.split_speakers(speakers_doc())
    paths = {tuple(e["path"]) for e in residue}
    for p in [("lib_added",), ("future_key",), ("version",), ("clusters", "S0", "centroid"), ("clusters", "S0", "embs"),
              ("clusters", "S0", "mood"), ("clusters", "S0", "sample", "emb"), ("clusters", "S0", "last_quote", "vec"),
              ("clusters", "S0", "suggestions", 0, "vec"), ("clusters", "S1", "score"), ("clusters", "S1", "centroid"),
              ("roster", 0, "emb")]:
        assert p in paths, p


@pytest.mark.parametrize("key,value", [
    ("rev", [1, 2]), ("rev", True), ("rev", float("nan")), ("updated", ["a"]), ("source", {"a": 1}), ("edited_at", "x"),
    ("overrides", {"S1": [0.1]}), ("overrides", ["S1"]), ("merged", {"S1": 3}), ("remember", {"Mike": "yes"}),
    ("remember", {"Mike": [1.0]}), ("skipped", [1, 2]), ("skipped", "S1"), ("roster", [{"name": ["x"]}]),
    ("roster", ["Mike"]), ("roster", {"a": 1}), ("clusters", [VEC]), ("clusters", "x"),
])
def test_a_value_of_another_shape_drops_the_whole_key(key, value):
    up, residue = S.split_speakers({key: value})
    assert key not in up
    assert any(e["path"] == [key] for e in residue)
    assert all_lists_of_numbers(up) == []


def test_bad_rev_keeps_a_good_neighbour():
    up, residue = S.split_speakers({"rev": [1, 2], "updated": "10:00:00"})
    assert up == {"updated": "10:00:00"} and residue == [{"path": ["rev"], "value": [1, 2]}]


@pytest.mark.parametrize("field,value", [
    ("name", ["x"]), ("side", 3), ("seconds", "9"), ("seconds", True), ("first", VEC), ("how", {"a": 1}), ("score", VEC),
    ("named_by", [1]), ("sample", [1.0, 2.0]), ("sample", {"start": VEC}), ("first_quote", VEC), ("first_quote", {"t": VEC}),
    ("last_quote", {"text": 5}), ("suggestions", VEC), ("suggestions", [VEC]), ("suggestions", [{"name": "Mike", "score": VEC}]),
])
def test_a_speaker_field_of_another_shape_is_dropped(field, value):
    up, residue = S.split_speakers({"clusters": {"S0": {"name": "Mike", field: value}}})
    assert all_lists_of_numbers(up) == []
    if field != "name":
        assert field not in up["clusters"]["S0"]
    assert {"path": ["clusters", "S0", field], "value": value} in residue
    assert S.merge_back(up, residue)["clusters"]["S0"][field] == value


def test_a_cluster_that_is_not_an_object_is_dropped():
    up, residue = S.split_speakers({"clusters": {"S0": VEC, "S1": {"name": "Emily"}}})
    assert up == {"clusters": {"S1": {"name": "Emily"}}}
    assert residue == [{"path": ["clusters", "S0"], "value": VEC}]


def test_nulls_of_the_real_writer_stay():
    doc = {"clusters": {"S0": {"name": None, "seconds": 0.0, "first": None, "last_quote": None, "suggestions": [], "side": None}}}
    up, residue = S.split_speakers(doc)
    assert up == doc and residue == []


def test_split_bytes_refuses_what_it_cannot_prove():
    for raw in (b"not json", b"[1, 2]", b'"x"', b"\xff\xfe", b""):
        with pytest.raises(ValueError):
            S.split_speakers_bytes(raw)
    up_bytes, residue = S.split_speakers_bytes(json.dumps(speakers_doc()).encode("utf-8"))
    assert up_bytes == S.canonical_bytes(json.loads(up_bytes)) and residue


def test_canonical_bytes_are_stable():
    a = S.canonical_bytes({"b": 1, "a": {"y": "é", "x": 2}})
    assert a == '{"a":{"x":2,"y":"é"},"b":1}'.encode("utf-8")
    with pytest.raises(ValueError):
        S.canonical_bytes({"a": float("nan")})


def test_unparseable_speakers_file_is_never_packed_raw(tmp_path):
    root = make_project(tmp_path)
    p = root / CALL_REL / ".work" / f"{CALL}.speakers.json"
    p.write_bytes(b'{"clusters": {"S0": {"centroid": [0.1, 0.2]}} oops')
    r = A.build_work_archive(root, CALL_REL)
    assert f"{CALL}.speakers.json" not in A.unpack(r.data)
    assert any(n == f"{CALL}.speakers.json" for n, _ in r.skipped)
    assert b"0.1" not in r.data


# ------------------------------------------------------------------ the archive

def test_the_archive_is_a_zip_without_variable_metadata():
    data = A.pack({"b.txt": b"two", "a/c.txt": b"one"})
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        assert [i.filename for i in infos] == ["a/c.txt", "b.txt"]
        for i in infos:
            assert i.date_time == (1980, 1, 1, 0, 0, 0) and i.compress_type == zipfile.ZIP_STORED
            assert i.external_attr == 0o100644 << 16 and i.create_system == 3 and i.extra == b"" and i.comment == b""
    assert A.unpack(data) == {"a/c.txt": b"one", "b.txt": b"two"}
    assert A.pack({"b.txt": b"two", "a/c.txt": b"one"}) == A.pack({"a/c.txt": b"one", "b.txt": b"two"})


def test_pack_refuses_unsafe_names():
    for bad in ("../x", "/x", "a//b", "", "a\\b", "./a"):
        with pytest.raises(ValueError):
            A.pack({bad: b"x"})


def test_archive_changes_when_a_file_changes_and_not_when_only_mtime_does(tmp_path):
    root = make_project(tmp_path)
    r1 = A.build_work_archive(root, CALL_REL)
    p = root / CALL_REL / ".work" / f"{CALL}.app.tips.jsonl"
    os.utime(p, (1, 1))
    assert A.build_work_archive(root, CALL_REL).data == r1.data
    p.write_bytes(p.read_bytes() + b"x")
    assert A.build_work_archive(root, CALL_REL).data != r1.data


def test_a_call_without_upload_files_has_no_archive(tmp_path):
    work = tmp_path / CALL_REL / ".work"
    work.mkdir(parents=True)
    (work / f"{CALL}.voices.json").write_text("{}", encoding="utf-8")
    r = A.build_work_archive(tmp_path, CALL_REL)
    assert r.data is None and r.entries == () and r.stripped is False
    assert A.build_work_archive(tmp_path, "live/2026-01-01-none").data is None


def test_a_symbolic_link_is_not_packed(tmp_path):
    root = make_project(tmp_path)
    link = root / CALL_REL / ".work" / f"{CALL}.cards.json"
    try:
        link.symlink_to(root / CALL_REL / f"{CALL}.md")
    except (OSError, NotImplementedError):
        pytest.skip("no symbolic links here")
    r = A.build_work_archive(root, CALL_REL)
    assert f"{CALL}.cards.json" not in A.unpack(r.data)


def test_call_folder_must_be_inside_the_project(tmp_path):
    for bad in ("../x", "/abs", "live/../x"):
        with pytest.raises(ValueError):
            A.build_work_archive(tmp_path, bad)


# ------------------------------------------------------------------ the voice store

def test_residue_goes_to_the_voice_store_and_back(tmp_path, ):
    root = make_project(tmp_path / "p")
    store = tmp_path / "voices"
    r = A.build_work_archive(root, CALL_REL)
    assert set(r.residue) == {f"{CALL}.speakers.json", f"{CALL}.app.speakers.json"}
    path = S.save_residue(store, "call-123", r.residue)
    assert path.parent == store and path.read_bytes() == S.canonical_bytes(json.loads(path.read_bytes()))
    loaded = S.load_residue(store, "call-123")
    assert loaded == r.residue
    up = json.loads(A.unpack(r.data)[f"{CALL}.speakers.json"])
    assert S.merge_back(up, loaded[f"{CALL}.speakers.json"]) == speakers_doc()
    assert S.load_residue(store, "other-call") == {}
    assert "0.12345" in path.read_text(encoding="utf-8")            # the vectors are here and nowhere else


def test_an_empty_residue_never_replaces_stored_vectors(tmp_path):
    store = tmp_path / "voices"
    _, residue = S.split_speakers(speakers_doc())
    S.save_residue(store, "c1", {"x.speakers.json": residue})
    S.save_residue(store, "c1", {"x.speakers.json": []})
    S.save_residue(store, "c1", {"x.speakers.json": [{"path": ["new_key"], "value": "v"}]})   # a small later residue
    stored = S.load_residue(store, "c1")["x.speakers.json"]
    assert all(e in stored for e in residue) and {"path": ["new_key"], "value": "v"} in stored


def test_the_two_speaker_files_of_one_call_do_not_collide(tmp_path):
    store = tmp_path / "voices"
    S.save_residue(store, "c1", {"x.speakers.json": [{"path": ["a"], "value": 1}]})
    S.save_residue(store, "c1", {"x.app.speakers.json": [{"path": ["b"], "value": 2}]})
    assert S.load_residue(store, "c1") == {"x.speakers.json": [{"path": ["a"], "value": 1}],
                                           "x.app.speakers.json": [{"path": ["b"], "value": 2}]}


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "a\\b", ".hidden", "x" * 200, "a b", "é"])
def test_call_id_cannot_leave_the_store(tmp_path, bad):
    with pytest.raises(ValueError):
        S.save_residue(tmp_path, bad, {"x.speakers.json": [{"path": ["a"], "value": 1}]})
    with pytest.raises(ValueError):
        S.load_residue(tmp_path, bad)


def test_a_damaged_store_file_is_an_error_not_an_empty_answer(tmp_path):
    (tmp_path / "speakers-c1.json").write_bytes(b"{broken")
    with pytest.raises(ValueError):
        S.load_residue(tmp_path, "c1")
    with pytest.raises(ValueError):
        S.save_residue(tmp_path, "c1", {"x.speakers.json": [{"path": ["a"], "value": 1}]})


def test_merge_back_skips_what_the_file_no_longer_has_and_keeps_newer_values():
    up = {"clusters": {"S1": {"name": "Emily"}}}
    residue = [{"path": ["clusters", "S0", "centroid"], "value": VEC}, {"path": ["clusters", "S1", "name"], "value": "Old"},
               {"path": ["clusters", "S1", "centroid"], "value": VEC}, {"path": ["roster", 3, "emb"], "value": VEC}]
    out = S.merge_back(up, residue)
    assert out == {"clusters": {"S1": {"name": "Emily", "centroid": VEC}}}
    assert up == {"clusters": {"S1": {"name": "Emily"}}}


def test_speakers_module_has_no_unsafe_imports():
    src = (Path(S.__file__).read_text(encoding="utf-8") + Path(A.__file__).read_text(encoding="utf-8"))
    for banned in ("import fcntl", "import resource", "import termios", "import pwd", "os.kill"):
        assert banned not in src


# ------------------------------------------------------------------ review round additions

OTHER = "2026-11-18-1830-pacenote-sync"         # a second call the same day with the same title: the same folder
OTHER_PREP = "2026-11-18-1800-pacenote-sync"


def add_second_call(root: Path) -> dict:
    doc2 = {"clusters": {"S0": {"name": "Emily", "centroid": [9.5, 9.25]}}, "lib_added": {"Emily": [[9.5]]}}
    files = {
        f"{CALL_REL}/{OTHER}.md": b"# Second transcript\n",
        f"{CALL_REL}/{OTHER}.notes.md": b"# Second notes\n",
        f"{CALL_REL}/prep-{OTHER_PREP}.sheet.md": b"# Second sheet\n",
        f"{CALL_REL}/.work/prep-{OTHER_PREP}.sheet.json": b'{"id": "s2"}',
        f"{CALL_REL}/.work/{OTHER}.speakers.json": json.dumps(doc2).encode("utf-8"),
        f"{CALL_REL}/.work/{OTHER}.tips.jsonl": b'{"tip": "second"}\n',
    }
    for rel, data in files.items():
        (root / rel).write_bytes(data)
    return doc2


def test_two_calls_of_one_folder_get_two_archives_without_each_others_files(tmp_path):
    root = make_project(tmp_path)
    doc2 = add_second_call(root)
    assert A.calls(root, CALL_REL) == (CALL, OTHER)
    with pytest.raises(ValueError):
        A.build_work_archive(root, CALL_REL)                         # the folder is not one call: name it
    a = A.build_work_archive(root, CALL_REL, CALL)
    b = A.build_work_archive(root, CALL_REL, OTHER)
    ea, eb = A.unpack(a.data), A.unpack(b.data)
    assert not any(OTHER in n or OTHER_PREP in n for n in ea)
    assert not any(CALL in n or PREP in n for n in eb)
    assert f"prep-{PREP}.sheet.json" in ea and f"prep-{OTHER_PREP}.sheet.json" in eb   # each preparation with its call
    assert set(eb) == {f"{OTHER}.speakers.json", f"{OTHER}.tips.jsonl", f"prep-{OTHER_PREP}.sheet.json"}
    assert set(a.residue) == {f"{CALL}.speakers.json", f"{CALL}.app.speakers.json"}
    assert set(b.residue) == {f"{OTHER}.speakers.json"}
    assert S.merge_back(json.loads(eb[f"{OTHER}.speakers.json"]), b.residue[f"{OTHER}.speakers.json"]) == doc2
    # a partition: every upload file of the folder is in exactly one archive
    every = {n for n in os.listdir(root / CALL_REL / ".work")
             if C.classify(f"{CALL_REL}/.work/{n}").sidecar_class == C.CLASS_UPLOAD}
    assert set(ea) | set(eb) == every and not set(ea) & set(eb)
    assert {c: r.data for c, r in A.build_folder_archives(root, CALL_REL).items()} == {CALL: a.data, OTHER: b.data}
    # the objects of each call, and two archive paths
    ua, ub = A.upload_objects(root, CALL_REL, CALL), A.upload_objects(root, CALL_REL, OTHER)
    ra, rb = {o.rel for o in ua.objects}, {o.rel for o in ub.objects}
    assert not ra & rb
    assert A.archive_rel(CALL_REL, CALL) in ra and A.archive_rel(CALL_REL, OTHER) in rb
    assert f"{CALL_REL}/prep-{OTHER_PREP}.sheet.md" in rb and f"{CALL_REL}/{OTHER}.notes.md" in rb
    assert f"{CALL_REL}/prep-{PREP}.sheet.md" in ra
    assert not any(OTHER in r or OTHER_PREP in r for r in ra)
    # researched pages name no call: in a folder of two calls they go to neither, and the caller is told
    page = f"{CALL_REL}/.work/web/example.com/example-com-pricing.txt"
    assert page not in ra | rb and ua.unassigned == ub.unassigned == (page,)


@pytest.mark.parametrize("preps,calls_,want", [
    (["1515"], ["1512"], {"1515": "1512"}),                    # stamped after the start
    (["1700"], ["1512", "1830"], {"1700": "1830"}),             # nearer to the later call
    (["1520"], ["1512", "1830"], {"1520": "1512"}),
    (["1651"], ["1512", "1830"], {"1651": "1830"}),             # exactly between (99 min each way): the later call
    (["0900", "1000"], [], {"0900": "prep", "1000": "prep"}),  # preparations only: each is its own unit
])
def test_a_preparation_goes_to_the_nearest_call(tmp_path, preps, calls_, want):
    work = tmp_path / CALL_REL / ".work"
    work.mkdir(parents=True)

    def stem(t):
        return f"2026-11-18-{t}-pacenote-sync"
    for t in calls_:
        (work / f"{stem(t)}.tips.jsonl").write_bytes(b"{}\n")
    for t in preps:
        (work / f"prep-{stem(t)}.sheet.json").write_bytes(b"{}")
    found = A.calls(tmp_path, CALL_REL)
    for p, c in want.items():
        unit = f"prep-{stem(p)}" if c == "prep" else stem(c)
        assert unit in found
        assert f"prep-{stem(p)}.sheet.json" in A.unpack(A.build_work_archive(tmp_path, CALL_REL, unit).data)
    assert len(found) == (len(calls_) or len(preps))


def test_a_call_known_only_by_its_transcript_still_owns_its_preparation(tmp_path):
    d = tmp_path / CALL_REL
    (d / ".work").mkdir(parents=True)
    (d / f"{CALL}.md").write_bytes(b"# Transcript\n")                   # no sidecar of the call in .work yet
    (d / f"prep-{PREP}.sheet.md").write_bytes(VERBATIM.encode("utf-8"))
    (d / ".work" / f"prep-{PREP}.sheet.json").write_bytes(b'{"id": "s1"}')
    assert A.calls(tmp_path, CALL_REL) == (CALL,)
    assert set(A.unpack(A.build_work_archive(tmp_path, CALL_REL).data)) == {f"prep-{PREP}.sheet.json"}
    # a second call known only by its transcript: the 1800 preparation's sheet and its sidecar go to it together
    (d / f"{OTHER}.md").write_bytes(b"# Second\n")
    (d / f"prep-{OTHER_PREP}.sheet.md").write_bytes(b"# Second sheet\n")
    (d / ".work" / f"prep-{OTHER_PREP}.sheet.json").write_bytes(b'{"id": "s2"}')
    ub = {o.rel for o in A.upload_objects(tmp_path, CALL_REL, OTHER).objects}
    assert f"{CALL_REL}/prep-{OTHER_PREP}.sheet.md" in ub
    assert set(A.unpack(A.build_work_archive(tmp_path, CALL_REL, OTHER).data)) == {f"prep-{OTHER_PREP}.sheet.json"}


def test_an_unknown_call_is_an_error_not_an_empty_archive(tmp_path):
    root = make_project(tmp_path)
    for bad in (OTHER, f"prep-{PREP}"):
        with pytest.raises(ValueError):
            A.build_work_archive(root, CALL_REL, bad)
        with pytest.raises(ValueError):
            A.upload_objects(root, CALL_REL, bad)


def test_nan_in_a_speakers_file_keeps_it_out_instead_of_failing_the_store(tmp_path):
    with pytest.raises(ValueError):
        S.split_speakers_bytes(b'{"rev": 1, "clusters": {"S0": {"centroid": [NaN, Infinity]}}}')
    root = make_project(tmp_path)
    (root / CALL_REL / ".work" / f"{CALL}.speakers.json").write_bytes(b'{"rev": NaN}')
    r = A.build_work_archive(root, CALL_REL)
    assert f"{CALL}.speakers.json" not in A.unpack(r.data) and f"{CALL}.speakers.json" not in r.residue
    assert any(n == f"{CALL}.speakers.json" for n, _ in r.skipped)
    S.save_residue(tmp_path / "voices", "c1", r.residue)            # what is left saves without error


def test_stripped_only_when_bytes_differ(tmp_path):
    work = tmp_path / CALL_REL / ".work"
    work.mkdir(parents=True)
    (work / f"{CALL}.speakers.json").write_bytes(S.canonical_bytes({"rev": 1}))
    assert A.build_work_archive(tmp_path, CALL_REL).stripped is False


def test_shapes_the_real_writers_produce():
    # recorder/src/fromfile.py 268-310 (file transcripts) and transcriber.py snapshot, 4457-4468 (roster suggestions
    # without a score), 5015-5030 (live snapshot)
    doc = {
        "clusters": {
            "S1": {"name": "Mike", "seconds": 61.5, "first": "00:00:04", "first_quote": {"t": "00:00:04", "text": "Hello there Mike"},
                   "last_quote": {"t": "00:09:59", "text": "Bye"}, "suggestions": [{"name": "Mike", "score": 0.91}],
                   "side": "team", "how": "voice", "score": 0.91, "sample": {"start": 3.1, "end": 8.1},
                   "centroid": [0.1, 0.2], "embs": [[0.1, 0.2]]},
            "S2": {"name": None, "seconds": 3.0, "first": "00:01:00", "first_quote": None, "last_quote": None,
                   "suggestions": [{"name": "Emily", "score": None}], "side": None, "how": None, "score": None,
                   "sample": None, "centroid": None, "embs": []},
        },
        "roster": [{"name": "Emily", "side": None, "src": "invited"}], "overrides": {}, "merged": {}, "skipped": [],
        "rev": 1, "updated": "10:00:00", "source": "file", "remember": {"S1": True, "S2": True}, "edited_at": 1796000000.1,
        "lib_added": {"Mike": [[0.1, 0.2]]},
    }
    up, residue = S.split_speakers(doc)
    assert {e["path"][-1] for e in residue} == {"centroid", "embs", "lib_added"}
    assert up["clusters"]["S2"]["suggestions"] == [{"name": "Emily", "score": None}]
    assert up["clusters"]["S2"]["sample"] is None
    assert S.merge_back(up, residue) == doc


def test_a_huge_integer_drops_the_key_and_does_not_crash(tmp_path):
    raw = b'{"rev": ' + b"9" * 400 + b', "updated": "10:00:00"}'
    up_bytes, residue = S.split_speakers_bytes(raw)
    assert json.loads(up_bytes) == {"updated": "10:00:00"} and [e["path"] for e in residue] == [["rev"]]
    root = make_project(tmp_path)
    (root / CALL_REL / ".work" / f"{CALL}.speakers.json").write_bytes(raw)
    r = A.build_work_archive(root, CALL_REL)
    assert f"{CALL}.speakers.json" in A.unpack(r.data)


def test_pinned_bytes_are_the_same_on_every_machine():
    """hmac_plain is compared across machines: these digests must not change with the platform or Python version."""
    import hashlib
    assert hashlib.sha256(A.pack({"b.txt": b"two", "a/c.txt": b"one"})).hexdigest() == \
        "4ce86c579961b7271ef5eb7fc15c0737961ff423cb831c7c0e8f74ac2e3928f8"
    assert hashlib.sha256(S.canonical_bytes({"b": 0.12345, "a": [1, 2.5, "é"], "c": None})).hexdigest() == \
        "9a3bf2599abcbe65229609a4c1b101a47f2e13a594394ca755dfa9951285a9e5"
