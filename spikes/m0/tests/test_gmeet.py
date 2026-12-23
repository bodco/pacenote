"""C9 on Windows: the Google Meet record after a call (livetips_m0.gmeet), on recorded-shape Meet API answers.
Mirrors CoreChecks (meet code, transcript lines, names, MeetSpeakers) and MeetAfterCall.apply; no real meeting."""
import datetime as dt
import io
import json
import urllib.parse
from pathlib import Path

import pytest

from livetips_m0 import gcal, gmeet

UTC = dt.timezone.utc
MEET = "https://www.googleapis.com/auth/meetings.space.readonly"
CAL = ["https://www.googleapis.com/auth/calendar.events.readonly"]
CLIENT = {"client_id": "id", "client_secret": "s"}
REC = "conferenceRecords/rec-1"


def at(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def acct(email="emily@example.com", scopes=None):
    return {"email": email, "refresh_token": "rt-" + email, "scopes": scopes if scopes is not None else CAL + [MEET]}


class FakeMeet:
    """The four Meet API reads a record takes, in the shapes Google returns (conferenceRecords.list,
    participants.list, transcripts.list, transcripts.entries.list with a second page)."""

    def __init__(self, records=None, participants=None, transcripts=None, entries=None, status=None):
        self.records = records if records is not None else [{"name": REC, "startTime": "2026-12-21T10:00:04.512Z",
                                                             "endTime": "2026-12-21T10:31:00Z", "space": "spaces/x"}]
        self.participants = participants if participants is not None else [
            {"name": REC + "/participants/p1", "signedinUser": {"user": "users/1", "displayName": "Mike Brown"}},
            {"name": REC + "/participants/p2", "signedinUser": {"user": "users/2", "displayName": "Emily Clark"}},
            {"name": REC + "/participants/p3", "phoneUser": {"displayName": "+1 555 0100"}},
            {"name": REC + "/participants/p4", "signedinUser": {"user": "users/4", "displayName": "Mike Turner"}}]
        self.transcripts = transcripts if transcripts is not None else []
        self.entries = entries or []
        self.status = status or {}
        self.urls, self.auth = [], []

    def http(self, method, url, headers, body):
        self.urls.append(url)
        self.auth.append(headers.get("Authorization", ""))
        for part, st in self.status.items():
            if part in url:
                return st, {}, b'{"error": {"message": "nope"}}'
        if "/entries" in url:
            page = 1 if "pageToken=" in url else 0
            o = {"transcriptEntries": self.entries[page * 3:(page + 1) * 3]}
            if page == 0 and len(self.entries) > 3:
                o["nextPageToken"] = "next one"
            return 200, {}, json.dumps(o).encode()
        if url.endswith("/transcripts"):
            return 200, {}, json.dumps({"transcripts": self.transcripts}).encode()
        if "/participants" in url:
            return 200, {}, json.dumps({"participants": self.participants}).encode()
        if "conferenceRecords?filter=" in url:
            return 200, {}, json.dumps({"conferenceRecords": self.records} if self.records else {}).encode()
        return 404, {}, b"{}"


def post(url, form):
    return {"access_token": "at-" + form["refresh_token"]}


def entry(p, a, b, text):
    return {"name": REC + "/transcripts/t1/entries/" + a, "participant": REC + "/participants/" + p, "text": text,
            "languageCode": "en-US", "startTime": a, "endTime": b}


def spoken_entries():
    # the call's clock is UTC in these fixtures (tz=UTC everywhere they are matched)
    return [entry("p1", "2026-12-21T10:00:00Z", "2026-12-21T10:00:12Z", "Hi all"),
            entry("p4", "2026-12-21T10:00:04Z", "2026-12-21T10:00:06Z", "Hello"),
            entry("p2", "2026-12-21T10:00:18Z", "2026-12-21T10:00:22Z", "Yes"),
            entry("p1", "2026-12-21T10:00:28Z", "2026-12-21T10:00:32Z", "Ok"),
            entry("p2", "2026-12-21T10:00:38Z", "2026-12-21T10:00:55Z", "Sure, right")]


TRANSCRIPT = """# Live transcript: Weekly sync

- Start: 2026-12-21 10:00:00

[10:00:01] Them [S2] (en): hi
[10:00:05] Me (en): hello
[10:00:09] Them [S2] (en): so
[10:00:20] Them [S3] (en): yes
[10:00:30] Them [S2] (en): ok
[10:00:40] Them [S3] (en): sure
[10:00:50] Them [S3] (en): right
"""


@pytest.fixture
def call(tmp_path):
    md = tmp_path / "2026-12-21-1000-weekly-sync.app.md"
    md.write_text(TRANSCRIPT, encoding="utf-8")
    sp = tmp_path / "2026-12-21-1000-weekly-sync.app.speakers.json"
    sp.write_text(json.dumps({"clusters": {"S2": {"name": None, "suggestions": [{"name": "Emily Clark", "source": "lib"}]},
                                           "S3": {"name": ""}}, "rev": 4}), encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({"nameAliases": ["Mike Turner"]}), encoding="utf-8")
    return md, sp, data


def speakers(sp):
    return json.loads(sp.read_text(encoding="utf-8"))


# --- pure parts, as CoreChecks ---

def test_meet_code_and_non_meet_links():
    assert gmeet.meet_code("https://meet.google.com/xyz-abcd-efg?authuser=1") == "xyz-abcd-efg"
    assert gmeet.meet_code("https://zoom.us/j/1") is None
    assert gmeet.is_meet("https://meet.google.com/lookup/abc") and not gmeet.is_meet("https://teams.microsoft.com/l/x")


def test_transcript_lines_and_names():
    names = {"conferenceRecords/c/participants/p1": "Mike", "conferenceRecords/c/participants/p2": "Emily"}
    tr = gmeet.transcript_text([{"participant": "conferenceRecords/c/participants/p2", "text": "Hi", "startTime": "2026-11-05T08:01:05.120Z"},
                                {"participant": "x", "text": "Who?", "startTime": "2026-11-05T09:00:00Z"}, {"text": ""}],
                               names, at("2026-11-05T08:00:00Z"))
    assert tr == "[00:01:05] Emily: Hi\n[01:00:00] ?: Who?"
    assert gmeet.display_name({"signedinUser": {"displayName": "Mike"}}) == "Mike"
    assert gmeet.display_name({"phoneUser": {"displayName": "+1 555"}}) == "+1 555"
    assert gmeet.display_name({"anonymousUser": {}}) == "?"


MS_MD = ("[10:00:01] Them [S2] (en): hi\n[10:00:05] Me (en): hello\n[10:00:09] Them [S2] (en): so\n[10:00:20] Them [S3] (en): yes\n"
         "[10:00:30] Them [S2] (en): ok\n[10:00:40] Them [S3] (en): sure\n[10:00:50] Them [S3] (en): right\n")


def ms_spoken():
    def t(s):
        return dt.datetime(2026, 12, 21, tzinfo=UTC) + dt.timedelta(seconds=s)
    return [{"name": "Mike Brown", "start": t(36000), "end": t(36012)}, {"name": "Mike Brown", "start": t(36028), "end": t(36032)},
            {"name": "Emily Clark", "start": t(36018), "end": t(36022)}, {"name": "Emily Clark", "start": t(36038), "end": t(36055)},
            {"name": "Mike Turner", "start": t(36004), "end": t(36006)}]


def test_meet_speakers_as_corechecks():
    ls = gmeet.lines(MS_MD)
    assert len(ls) == 6 and ls[0] == (36001, "S2"), "tagged lines only"
    got = gmeet.match(ls, ms_spoken(), [], {}, me=["Mike Turner"], tz=UTC)
    assert got == {"S2": "Mike Brown", "S3": "Emily Clark"}, "voices named by time"
    assert gmeet.match(ls, ms_spoken(), [], {"S2": "Mike Brown"}, me=[], tz=UTC) == {"S3": "Emily Clark"}, "a taken name is not given twice"
    assert gmeet.match(ls, [], ["Mike Turner", "Mike Brown"], {"S3": "Emily Clark"}, me=["mike turner"]) == {"S2": "Mike Brown"}, "one voice, one free participant"
    assert gmeet.match(ls, [], ["Mike Brown", "Emily Clark"], {}, me=[]) == {}, "no guess with two voices"
    assert gmeet.match(ls, [], ["Mike B."], {"S3": "Emily Clark"}, me=[],
                       resolve=lambda n: "Mike Brown" if n == "Mike B." else n) == {"S2": "Mike Brown"}, "the library's name kept"


def test_the_users_own_name_is_never_given():
    ls = gmeet.lines(MS_MD)
    # the PM spoke at the same time as S2's lines: with the PM's name in nameAliases it is never a voice's name
    me_only = [{"name": "Mike Turner", "start": x["start"], "end": x["end"]} for x in ms_spoken()]
    assert gmeet.match(ls, me_only, [], {}, me=["mike  TURNER"], tz=UTC) == {}
    # one voice, one participant, and that participant is the PM: no name
    assert gmeet.match(ls, [], ["Mike Turner"], {"S3": "Emily Clark"}, me=["Mike Turner"]) == {}
    # an accent or a spelling the library keeps for the PM is the PM too
    assert gmeet.match(ls, [], ["Mîke Turnér"], {"S3": "Emily Clark"}, me=["Mike Turner"]) == {}
    assert gmeet.match(ls, [], ["MT"], {"S3": "Emily Clark"}, me=["Mike Turner"],
                       resolve=lambda n: "Mike Turner" if n == "MT" else n) == {}


def test_merged_voice_counts_as_its_root():
    ls = gmeet.lines(MS_MD.replace("[10:00:30] Them [S2]", "[10:00:30] Them [S9]"))
    got = gmeet.match(ls, ms_spoken(), [], {}, merged={"S9": "S2"}, me=["Mike Turner"], tz=UTC)
    assert got == {"S2": "Mike Brown", "S3": "Emily Clark"}


# --- the API and the files ---

def test_no_record(call):
    md, sp, data = call
    f = FakeMeet(records=[])
    r = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://meet.google.com/abc-defg-hij", None,
                  "2026-12-21T10:00:00Z", "2026-12-21T10:31:00Z", data=data, http=f.http, post=post)
    assert r == {"ok": True, "found": False, "reason": "no_record"}
    assert not (md.parent / ".work").exists() and not list(md.parent.glob("*.meet.md"))
    assert speakers(sp)["rev"] == 4
    q = urllib.parse.unquote(f.urls[0].split("filter=", 1)[1])
    assert q == 'space.meeting_code="abc-defg-hij" AND start_time>="2026-12-21T09:00:00Z" AND start_time<="2026-12-21T10:31:00Z"'
    assert f.auth[0] == "Bearer at-rt-emily@example.com"


def test_participants_only(call):
    md, sp, data = call
    f = FakeMeet()
    r = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://meet.google.com/abc-defg-hij", None,
                  "2026-12-21T10:00:00Z", "2026-12-21T10:31:00Z", title="Weekly sync", data=data, http=f.http, post=post)
    assert r["ok"] and r["found"] and r["participants"] == 4 and r["named"] == 0 and r["transcript"] is False
    text = Path(r["file"]).read_text(encoding="utf-8")
    assert text.startswith("# Google Meet: Weekly sync\n\n") and " · emily@example.com\n" in text
    assert "## Participants\n\n- +1 555 0100\n- Emily Clark\n- Mike Brown\n- Mike Turner\n" in text
    assert text.endswith("## Meet transcript\n\nTranscription was not turned on in Meet for this call.\n")
    o = speakers(sp)
    assert o["rev"] == 5 and o["meet"] == {"participants": ["+1 555 0100", "Emily Clark", "Mike Brown", "Mike Turner"],
                                           "named": 0, "transcript": False}
    # two unnamed voices: no guess, every one offers the participants first (the PM left out), at most 4
    s2 = o["clusters"]["S2"]
    assert s2.get("named_by") is None and not s2.get("name")
    assert s2["suggestions"] == [{"name": "+1 555 0100", "source": "meet"}, {"name": "Emily Clark", "source": "meet"},
                                 {"name": "Mike Brown", "source": "meet"}]
    assert [x["name"] for x in o["clusters"]["S3"]["suggestions"]] == ["+1 555 0100", "Emily Clark", "Mike Brown"]
    assert f.urls[1].endswith(REC + "/participants?pageSize=100") and f.urls[2].endswith(REC + "/transcripts")


def test_transcript_arriving_on_a_later_try(call, monkeypatch):
    md, sp, data = call
    monkeypatch.setattr(gmeet, "apply", _utc_apply)
    first = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://meet.google.com/abc-defg-hij", None,
                      "2026-12-21T10:00:00Z", "2026-12-21T10:31:00Z", data=data, http=FakeMeet().http, post=post)
    assert first["found"] and first["transcript"] is False and first["named"] == 0
    f = FakeMeet(transcripts=[{"name": REC + "/transcripts/t1", "state": "FILE_GENERATED"}], entries=spoken_entries())
    later = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://meet.google.com/abc-defg-hij", None,
                      "2026-12-21T10:00:00Z", "2026-12-21T10:31:00Z", data=data, http=f.http, post=post)
    assert later["found"] and later["transcript"] is True and later["named"] == 2
    o = speakers(sp)
    assert o["clusters"]["S2"]["name"] == "Mike Brown" and o["clusters"]["S2"]["named_by"] == "meet"
    assert o["clusters"]["S3"]["name"] == "Emily Clark" and o["clusters"]["S3"]["named_by"] == "meet"
    assert o["meet"]["transcript"] is True and o["meet"]["named"] == 2 and o["rev"] == 6
    text = Path(later["file"]).read_text(encoding="utf-8")
    assert "[00:00:00] Mike Brown: Hi all" in text and "[00:00:33] Emily Clark: Sure, right" in text
    assert any("pageToken=next%20one" in u for u in f.urls), "the second page of entries is read"


def _utc_apply(md, m, title="", lang="en", data=None, tz=None):
    return _real_apply(md, m, title=title, lang=lang, data=data, tz=UTC)


_real_apply = gmeet.apply


def test_a_non_meet_call_asks_nothing(call):
    md, sp, data = call
    f = FakeMeet()
    r = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://zoom.us/j/123", None,
                  "2026-12-21T10:00:00Z", None, data=data, http=f.http, post=post)
    assert r == {"ok": True, "found": False, "reason": "not_meet"} and f.urls == []


def test_missing_scope(call):
    md, sp, data = call
    f = FakeMeet()
    r = gmeet.run({"client": CLIENT, "accounts": [acct(scopes=CAL)]}, md, "https://meet.google.com/abc-defg-hij", None,
                  "2026-12-21T10:00:00Z", None, data=data, http=f.http, post=post)
    assert r == {"ok": True, "found": False, "reason": "no_account"} and f.urls == []
    # the scope was taken back in Google: 403 on the read
    f = FakeMeet(status={"conferenceRecords?filter=": 403})
    r = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://meet.google.com/abc-defg-hij", None,
                  "2026-12-21T10:00:00Z", None, data=data, http=f.http, post=post)
    assert r == {"ok": False, "error": "no_scope", "status": 403}


def test_api_errors(call):
    md, sp, data = call
    req = {"client": CLIENT, "accounts": [acct()]}
    args = (md, "https://meet.google.com/abc-defg-hij", None, "2026-12-21T10:00:00Z", None)
    r = gmeet.run(req, *args, data=data, http=FakeMeet(status={"/participants": 500}).http, post=post)
    assert r == {"ok": False, "error": "google", "status": 500}
    r = gmeet.run(req, *args, data=data, http=FakeMeet(status={"conferenceRecords": 0}).http, post=post)
    assert r == {"ok": False, "error": "offline", "status": 0}

    def gone(url, form):
        raise gcal.GoogleError(400, "invalid_grant")
    r = gmeet.run(req, *args, data=data, http=FakeMeet().http, post=gone)
    assert r == {"ok": False, "error": "reconnect", "status": 400}
    assert speakers(sp)["rev"] == 4 and not list(md.parent.rglob("*.meet.md")), "an error writes nothing"


def test_second_account_finds_the_record():
    a1, a2 = acct("mike@example.com"), acct("emily@example.com")
    seen = []

    def http(method, url, headers, body):
        seen.append(headers["Authorization"])
        if headers["Authorization"].endswith("mike@example.com") and "filter=" in url:
            return 200, {}, b"{}"
        return FakeMeet().http(method, url, headers, body)
    m = gmeet.read(CLIENT, [a1, a2], None, at("2026-12-21T10:00:00Z"), at("2026-12-21T10:30:00Z"), http=http, post=post)
    assert m["account"] == "emily@example.com" and len(m["participants"]) == 4


def test_closest_conference_when_no_code():
    recs = [{"name": "conferenceRecords/far", "startTime": "2026-12-21T09:05:00Z"},
            {"name": REC, "startTime": "2026-12-21T10:02:00Z"}]
    f = FakeMeet(records=recs)
    m = gmeet.read(CLIENT, [acct()], None, at("2026-12-21T10:00:00Z"), at("2026-12-21T10:30:00Z"), http=f.http, post=post)
    assert m["started"] == at("2026-12-21T10:02:00Z")
    assert "meeting_code" not in urllib.parse.unquote(f.urls[0])


def test_call_page_read_takes_the_transcripts_own_times(call):
    md, sp, data = call
    start, end = gmeet.call_times(md)
    assert (start.hour, start.minute) == (10, 0) and (end - start).total_seconds() == 50
    f = FakeMeet(records=[])
    r = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, None, None, None, None, data=data, http=f.http, post=post)
    assert r["reason"] == "no_record" and "meeting_code" not in urllib.parse.unquote(f.urls[0])


def test_call_folder_files_go_next_to_the_call(tmp_path):
    folder = tmp_path / "live" / "2026-12-21-weekly-sync"
    (folder / ".work").mkdir(parents=True)
    md = folder / "2026-12-21-1000-weekly-sync.app.md"
    md.write_text("\n".join(l for l in TRANSCRIPT.splitlines() if "[S3]" not in l) + "\n", encoding="utf-8")
    sp = folder / ".work" / "2026-12-21-1000-weekly-sync.app.speakers.json"
    sp.write_text(json.dumps({"clusters": {"S2": {"name": ""}}}), encoding="utf-8")
    f = FakeMeet(participants=[{"name": REC + "/participants/p1", "signedinUser": {"displayName": "Mike Brown"}}])
    r = gmeet.run({"client": CLIENT, "accounts": [acct()]}, md, "https://meet.google.com/abc-defg-hij", None,
                  "2026-12-21T10:00:00Z", None, data=None, http=f.http, post=post)
    # the Mac's call page misses this case (it reads <.work>/<stem>.md); here the transcript is passed itself
    assert r["named"] == 1 and Path(r["file"]).parent.name == ".work"
    assert json.loads(sp.read_text(encoding="utf-8"))["clusters"]["S2"] == {"name": "Mike Brown", "named_by": "meet"}


def test_cli_prints_counts_only(call, monkeypatch, capsys):
    md, sp, data = call
    monkeypatch.setattr(gmeet.gdrive, "_http", FakeMeet().http)
    monkeypatch.setattr(gmeet.gcal, "_post", post)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"client": CLIENT, "accounts": [acct()]})))
    # read() takes its http and post defaults at definition time: patch them through run's arguments
    monkeypatch.setattr(gmeet, "read", lambda *a, **k: _real_read(*a, **{**k, "http": FakeMeet().http, "post": post}))
    assert gmeet.main(["read", "--transcript", str(md), "--link", "https://meet.google.com/abc-defg-hij",
                       "--start", "2026-12-21T10:00:00Z", "--data", str(data)]) == 0
    out = capsys.readouterr().out
    o = json.loads(out)
    assert o["found"] and o["participants"] == 4
    assert "rt-" not in out and "at-" not in out and "Mike Brown" not in out, "no tokens or names in the answer"


_real_read = gmeet.read


def test_signin_reports_the_meet_scope():
    assert gcal.EXTRA["meet"] == [MEET]
    assert MEET in gcal.scopes_for(["meet"]) and MEET not in gcal.scopes_for([])
    assert gcal.is_read_only(gcal.scopes_for(["meet"]))
