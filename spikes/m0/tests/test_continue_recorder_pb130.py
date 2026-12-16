"""PB-130 (Continue call): the recorder continues the same transcript (resume_file). One header, one resume marker in the
window language written before the first status names the file, row seqs after part 1's, the original start, part 1
speakers kept, the stale .named.md removed at the first part 2 row; anything that is not this project's call transcript is
refused. The live capture loop needs the Mac's audio, so main() is driven only up to its first status write."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).absolute().parents[3] / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))

PART1 = ("# Live transcript: Weekly sync with Northwind\n\n- Project: northwind\n- Start: 2026-11-26 14:30:00\n"
         "- Languages: Me = en, allowed = en\n\n"
         "[14:30:05] Me (en): hello everyone\n[14:30:09] Other [S1] (en): hi, Emily here\n"
         "[14:30:15] Other [S2] (en): Jacob here\n\n--- end of recording 14:40:00 ---\n")


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb130", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb130"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def call(tmp_path):
    proj = tmp_path / "northwind"
    d = proj / "live" / "2026-11-26-weekly-sync-with-northwind"
    (d / ".work").mkdir(parents=True)
    md = d / "2026-11-26-1430-weekly-sync-with-northwind.app.md"
    md.write_text(PART1, encoding="utf-8")
    timing = d / ".work" / "2026-11-26-1430-weekly-sync-with-northwind.app.timing.jsonl"
    timing.write_text("".join(json.dumps({"event": "row", "seq": s, "t": "14:30:0%d" % s, "ch": "me", "text": "x"}) + "\n"
                              for s in (1, 2, 3))
                      + json.dumps({"event": "translated", "seq": 2, "text": "y"}) + "\n", encoding="utf-8")
    return proj, md, timing


def _run_main_to_first_status(T, tmp_path, monkeypatch, req):
    """main() with a control request; stops at the first status that names a file (or the refusal), returns
    (status, transcript text at that moment, exit code or None)."""
    root = tmp_path / "app"
    for sub in ("control", "state"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "control" / "start.json").write_text(json.dumps(req), encoding="utf-8")
    monkeypatch.setattr(T, "ROOT", root)
    monkeypatch.setattr(T, "CONTROL", root / "control")
    monkeypatch.setattr(T, "STATE", root / "state")
    monkeypatch.setattr(sys, "argv", ["transcriber.py", "--from-control"])
    seen = {}

    class Stop(Exception):
        pass

    real = T.write_json_atomic

    def spy(path, data):
        if Path(path).name == "status.json":
            seen.setdefault("status", dict(data))
            if data.get("file"):
                seen["text"] = Path(data["file"]).read_text(encoding="utf-8")
                raise Stop()
        return real(path, data)
    monkeypatch.setattr(T, "write_json_atomic", spy)
    try:
        rc = T.main()
    except Stop:
        rc = None
    return seen.get("status"), seen.get("text"), rc


@pytest.mark.parametrize("lang,mark", [("en", "--- call continued "), ("uk", "--- дзвінок продовжено ")])
def test_resume_writes_the_marker_before_the_first_status(T, call, tmp_path, monkeypatch, lang, mark):
    """T6/T9/T12 (AC6, AC7): no second header, the marker in the window language is in the file when the first status
    with the file is written, the `resumed` event too; the status has the original start and resumed_n 1."""
    proj, md, timing = call
    st, text, rc = _run_main_to_first_status(T, tmp_path, monkeypatch, {
        "project_dir": str(proj), "title": "Weekly sync with Northwind", "slug": "northwind", "stem_suffix": ".app",
        "ui_lang": lang, "resume_file": str(md)})
    assert rc is None and st["file"] == str(md)
    assert text.count("# Live transcript:") == 1
    assert text.startswith(PART1) and text[len(PART1):].startswith("\n" + mark)
    assert st["resumed"] is True and st["resumed_n"] == 1 and st["resumed_at"]
    assert st["started_at"].startswith("2026-11-26T14:30:00")
    assert st["tips_file"].endswith("2026-11-26-1430-weekly-sync-with-northwind.app.tips.jsonl")
    ev = [json.loads(l) for l in timing.read_text(encoding="utf-8").splitlines()][-1]
    assert ev["event"] == "resumed" and ev["n"] == 1 and ev["after_seq"] == 3
    assert sorted(p.name for p in (proj / "live").iterdir()) == ["2026-11-26-weekly-sync-with-northwind"]   # no new folder


def test_a_second_resume_gives_the_second_marker(T, call, tmp_path, monkeypatch):
    proj, md, timing = call
    req = {"project_dir": str(proj), "title": "Weekly sync with Northwind", "stem_suffix": ".app", "ui_lang": "en",
           "resume_file": str(md)}
    _run_main_to_first_status(T, tmp_path, monkeypatch, req)
    st, text, _ = _run_main_to_first_status(T, tmp_path, monkeypatch, req)
    assert st["resumed_n"] == 2 and text.count("--- call continued ") == 2


def _refused(T, tmp_path, monkeypatch, proj, path, suffix=".app"):
    st, text, rc = _run_main_to_first_status(T, tmp_path, monkeypatch, {
        "project_dir": str(proj), "title": "Weekly sync with Northwind", "stem_suffix": suffix, "ui_lang": "en",
        "resume_file": str(path)})
    return st, rc


def test_resume_file_refused(T, call, tmp_path, monkeypatch):
    """T7 (AC6): outside the project's live folder, a sidecar, a missing file, no header, a symlink out: status error,
    no resumed_n, no new file and no byte appended."""
    proj, md, timing = call
    before = {p: p.read_bytes() for p in proj.rglob("*") if p.is_file()}
    other = tmp_path / "elsewhere" / "live"
    other.mkdir(parents=True)
    outside = other / "2026-11-26-1430-x.app.md"
    outside.write_text(PART1, encoding="utf-8")
    named = md.with_name(md.name.replace(".app.md", ".app.named.md"))
    named.write_text(PART1, encoding="utf-8")
    before[named] = named.read_bytes()
    bare = md.with_name("2026-11-26-1431-y.app.md")
    bare.write_text("no header\n", encoding="utf-8")
    before[bare] = bare.read_bytes()
    link = md.with_name("2026-11-26-1432-z.app.md")
    os.symlink(outside, link)
    for path in (outside, named, md.with_name("missing.app.md"), bare, link, "relative.app.md"):
        st, rc = _refused(T, tmp_path, monkeypatch, proj, path)
        assert rc == 1 and st["state"] == "error" and st["errors"][0].startswith("resume refused:"), (path, st)
        assert "resumed_n" not in st and "file" not in st
    after = {p: p.read_bytes() for p in proj.rglob("*") if p.is_file() and not p.is_symlink()}
    assert after == {p: b for p, b in before.items() if not p.is_symlink()}
    assert outside.read_text(encoding="utf-8") == PART1


def test_resume_seqs_continue_and_translation_keeps_part1(T, call):
    """T8/T8b (AC6, AC7): seqs after part 1's largest; a part 2 row translated at close changes, part 1 bytes do not."""
    proj, md, timing = call
    r = T.begin_resume(md, timing, 1_700_000_000.0)
    assert r["last_seq"] == 3 and r["n"] == 1 and r["started"].strftime("%H:%M:%S") == "14:30:00"
    head = md.read_text(encoding="utf-8")
    w = T.Writer(md, dict(T.DEFAULTS), "", them_speech=lambda: None)
    ln = T.Line("them", 1_700_000_100.0, "en", "Bonjour tout le monde", seq=r["last_seq"] + 1)
    w.add(ln)
    w.tick()
    assert w.replace(ln, "Hello everyone") is not None
    w.close("\n--- end of recording 15:00:00 ---\n")
    text = md.read_text(encoding="utf-8")
    assert text.startswith(head) and "Hello everyone" in text[len(head):] and "Bonjour" not in text
    assert text.count("# Live transcript:") == 1


def test_resume_speakers_preloaded(T, call, tmp_path):
    """T10 (AC7): part 1 names stay on part 1 rows in .named.md, a new speaker is S3."""
    proj, md, timing = call
    sp = md.parent / ".work" / md.name.replace(".md", ".speakers.json")
    sp.write_text(json.dumps({"clusters": {"S1": {"name": "Emily Carter", "seconds": 40, "first": "14:30:09"},
                                           "S2": {"name": "Jacob Miller", "seconds": 20, "first": "14:30:15"}},
                              "overrides": {}, "merged": {}, "skipped": []}), encoding="utf-8")
    tr = T.SpeakerTracker(dict(T.DEFAULTS), sp, None)
    tr.preload(md)
    assert tr._new_cluster() == "S3"
    named = tr.finalize(md, T.DEFAULTS["them_label"])
    text = named.read_text(encoding="utf-8")
    assert "Emily Carter (en): hi, Emily here" in text and "Jacob Miller (en): Jacob here" in text


def test_resume_removes_stale_named_md_at_the_first_row(T, call):
    """T10b (AC9): the earlier parts' .named.md goes at the first part 2 row; a part 2 with no row keeps it."""
    proj, md, timing = call
    named = md.parent / ".work" / md.name.replace(".md", ".named.md")
    named.write_text("part 1 only", encoding="utf-8")
    seen = []
    hook = T.resumed_rows(seen.append, named)
    assert named.read_text(encoding="utf-8") == "part 1 only"            # nothing written yet: kept
    hook("row 1")
    assert not named.exists() and seen == ["row 1"]
    named.write_text("written again by finalize", encoding="utf-8")
    hook("row 2")
    assert named.exists() and seen == ["row 1", "row 2"]     # removed once only


def test_resume_keeps_the_earlier_parts_languages(T, call, monkeypatch):
    """The whole call's languages after part 2 (the output language of the rebuilt notes does not flip)."""
    proj, md, timing = call
    saved = {}
    monkeypatch.setattr(T.call_layout, "save_spoken", lambda t, secs, dom: saved.update(secs=secs, dom=dom))
    monkeypatch.setattr(T.call_layout, "recording_meta", lambda t: md.with_name("meta.json"))
    md.with_name("meta.json").write_text(json.dumps({"languages": {"uk": 600.0}}), encoding="utf-8")
    share = T.LangShare(["uk", "en"], 60.0)
    share.total = {"en": 100.0}
    share.call_t0 = 0.0
    assert T.save_call_languages(md, share, 1000.0, T.prior_languages(md))
    assert saved == {"secs": {"uk": 600.0, "en": 100.0}, "dom": "uk"}


def _part1_inbox(T, md):
    """What the tips window wrote in part 1 (tips.js post('setting', ...) and the text lines): pause on and off, a
    language and a microphone switch, SOS and Start; part 1 ended paused."""
    inbox = T.call_layout.sidecar_of(md, ".inbox.jsonl")
    inbox.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"t": "14:31:00", "kind": "setting", "key": "tips_paused", "value": "on"},
            {"t": "14:32:00", "kind": "setting", "key": "tips_paused", "value": "off"},
            {"t": "14:33:00", "kind": "setting", "key": "call_lang", "value": "uk"},
            {"t": "14:34:00", "kind": "setting", "key": "mic_device", "value": "builtin"},
            {"t": "14:35:00", "text": "sos"},
            {"t": "14:36:00", "kind": "setting", "key": "go", "value": "on"},
            {"t": "14:39:00", "kind": "setting", "key": "tips_paused", "value": "on"}]
    inbox.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return inbox


def test_resume_never_replays_part1_window_commands(T, call):
    """Review r1 blocker (AC6, spec 2.3, R4): the recorder reads the inbox from the size part 1 left, so a part 1 pause,
    language or mic switch, SOS or Start is not applied again in part 2 (no service lines after the marker, part 2 does
    not start paused). A command the window writes in part 2 is still read."""
    proj, md, timing = call
    inbox = _part1_inbox(T, md)
    r = T.begin_resume(md, timing, 0.0)
    assert r["inbox_from"] == inbox.stat().st_size
    assert T.read_inbox(inbox, r["inbox_from"]) == ([], r["inbox_from"])
    with open(inbox, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": "14:50:00", "kind": "setting", "key": "tips_paused", "value": "on"}) + "\n")
        f.write('{"t": "14:50:01", "text": "half')      # half-written: waits for the next poll
    lines, pos = T.read_inbox(inbox, r["inbox_from"])
    assert len(lines) == 1 and json.loads(lines[0])["t"] == "14:50:00"
    assert T.read_inbox(inbox, pos) == ([], pos)


def test_a_normal_start_still_reads_the_inbox_from_the_start(T, call, tmp_path):
    """AC15: a normal call reads every window command (offset 0), as before; a resume without an inbox starts at 0."""
    proj, md, timing = call
    inbox = _part1_inbox(T, md)
    lines, pos = T.read_inbox(inbox, 0)
    assert len(lines) == 7 and pos == inbox.stat().st_size
    assert T.read_inbox(tmp_path / "missing.inbox.jsonl", 0) == ([], 0)
    inbox.unlink()
    assert T.begin_resume(md, timing, 0.0)["inbox_from"] == 0


def test_main_takes_the_inbox_offset_before_the_first_status(T, call, tmp_path, monkeypatch):
    """main() on resume takes the offset of this call's inbox sidecar before the first status (and the window)."""
    proj, md, timing = call
    inbox = _part1_inbox(T, md)
    seen = []
    real = T.begin_resume

    def spy(*a):
        seen.append(real(*a))
        return seen[-1]
    monkeypatch.setattr(T, "begin_resume", spy)
    st, _, rc = _run_main_to_first_status(T, tmp_path, monkeypatch, {
        "project_dir": str(proj), "title": "Weekly sync with Northwind", "stem_suffix": ".app", "ui_lang": "en",
        "resume_file": str(md)})
    assert rc is None and st["inbox_file"] == str(inbox)
    assert seen and seen[0]["inbox_from"] == inbox.stat().st_size
