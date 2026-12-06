"""PB-174: the notes after the call run every request whose input is final at once. The parts of the transcript are
asked side by side, and the Meeting Sheet check (transcript and sheet only) starts with them; merge, fix and the
meeting notes stay in order. Synthetic call (Mike and Emily), no real transcript, no network.

The fakes block until the other request has started: on the old code (one request after another) they time out."""
import json
import threading
import types

from livetips_m0 import call_layout as CLY
from livetips_m0 import callnotes as CN

WAIT_S = 5.0


def _transcript(minutes: int = 30) -> str:
    """About 5 lines a minute of invented talk, a number and a question here and there (more than one part)."""
    out = ["# Live transcript: Pilot sync", "- Languages: Me = en, allowed = en"]
    for m in range(minutes):
        for s in range(0, 60, 12):
            who = "Mike" if (m + s) % 24 else "Me"
            out.append(f"[10:{m:02d}:{s:02d}] {who} (en): We went over the rollout plan for the pilot team, step {m * 5 + s // 12}, "
                       f"and the dashboard numbers for week {m + 1} look stable, about {120 + m} active accounts so far.")
        out.append(f"[10:{m:02d}:59] Emily (en): Can we confirm the migration window for batch {m + 1} before Friday?")
    return "\n".join(out) + "\n"


def _call(tmp_path, sheet: bool = False, minutes: int = 30):
    md = tmp_path / "2026-12-06-1000-pilot-sync.md"
    md.write_text(_transcript(minutes), encoding="utf-8")
    if sheet:
        p = CLY.place("2026-12-06-1000-pilot-sync.sheet.json", tmp_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"schema": "pacenote.sheet/1", "blocks": [
            {"type": "questions", "facts": [{"id": "q1", "text": "When does the pilot start?"}]}]}), encoding="utf-8")
    return md


def _done(text, model="m", route=None):
    c = types.SimpleNamespace(text=text, error=None, model=model, input_tokens=1, cache_write_5m=0, cache_write_1h=0,
                              cache_read=0, output_tokens=1)
    if route:
        c.route = route
    return c


def _kind(system: str, user: str) -> str:
    if "Meeting Sheet" in system:
        return "sheet"
    if "You take notes of one part" in system:
        return "part"
    if system.startswith("You merge"):
        return "merge"
    if system.startswith("These details"):
        return "fix"
    return "meeting"


class Prov:
    """Answers by request kind; part i answers "PART-i" (part 1 last, so the order is the one of the parts, not of
    the answers); `gate` decides what each request waits for."""

    def __init__(self, n_parts: int, sheet: bool):
        self.lock = threading.Lock()
        self.users = {}
        self.parts_together = threading.Barrier(n_parts)
        self.sheet_started = threading.Event()
        self.sheet = sheet
        self.timeouts = []

    def complete(self, model, system, user, max_tokens, cache_ttl=None):
        k = _kind(system[0]["text"], user)
        with self.lock:
            self.users.setdefault(k, []).append(user)
        if k == "sheet":
            self.sheet_started.set()
            return _done('{"questions": [{"id": "q1", "status": "answered", "t": "10:01:00", "said": "Monday", '
                         '"follow_up": ""}], "outcome": []}', route="code")
        if k == "part":
            i = int(user.split("Part ", 1)[1].split(" ", 1)[0])
            try:
                self.parts_together.wait(WAIT_S)
            except threading.BrokenBarrierError:
                self.timeouts.append("parts")
                return types.SimpleNamespace(text="", error="parts were asked one after another", model=model)
            if self.sheet and not self.sheet_started.wait(WAIT_S):
                self.timeouts.append("sheet")
                return types.SimpleNamespace(text="", error="the sheet check waited for the notes", model=model)
            if i == 1:
                threading.Event().wait(0.2)        # part 1 answers last
            return _done(f"### Topics\nPART-{i}", route="api")
        if k == "merge":
            return _done("# Call notes: pilot sync\n## Summary\nMERGED", route="api")
        if k == "fix":
            return _done("# Call notes: pilot sync\n## Summary\nFIXED", route="api")
        return _done("## Meeting notes\n### TL;DR\nMEETING", route="api")


def test_parts_are_asked_side_by_side_in_their_order(tmp_path):
    md = _call(tmp_path)
    n = len(CN.parts(md.read_text(encoding="utf-8")))
    assert n >= 2
    prov = Prov(n, sheet=False)
    res = CN.make_notes(md, "m", "en", provider=prov)
    assert res["ok"] and not prov.timeouts, prov.timeouts
    merged = prov.users["merge"][0]
    at = [merged.index(f"## Part {i}\n### Topics\nPART-{i}") for i in range(1, n + 1)]
    assert at == sorted(at)                       # the merge reads the parts in the call's order
    assert res["steps_ms"]["parts"] >= 0 and "merge" in res["steps_ms"] and "total" in res["steps_ms"]


def test_sheet_check_runs_beside_the_parts_and_keeps_the_notes_order(tmp_path):
    md = _call(tmp_path, sheet=True, minutes=5)          # one part, the most common call: only the sheet gate holds
    n = len(CN.parts(md.read_text(encoding="utf-8")))
    assert n == 1
    prov = Prov(n, sheet=True)
    res = CN.make_notes(md, "m", "en", provider=prov)
    assert res["ok"] and not prov.timeouts, prov.timeouts
    notes = (CLY.place("2026-12-06-1000-pilot-sync.notes.md", tmp_path)).read_text(encoding="utf-8")
    assert "## Meeting Sheet check" in notes and "MEETING" in notes
    assert notes.index("## Meeting notes") < notes.index("## Meeting Sheet check")
    assert CLY.place("2026-12-06-1000-pilot-sync.sheet-check.json", tmp_path).exists()
    # the meeting notes read the notes after the fix pass (their input is final), never the merge before it
    assert "FIXED" in prov.users["meeting"][0] and "MERGED" not in prov.users["meeting"][0]
    # the made line names the AI of the notes, not the one the sheet check happened to use
    assert "via api." in notes and "via code" not in notes
    assert "sheet_check" in res["steps_ms"]


def test_the_model_on_this_mac_keeps_one_request_at_a_time(tmp_path):
    md = _call(tmp_path, sheet=True)
    n = len(CN.parts(md.read_text(encoding="utf-8")))
    seen, now, top = [], [0], [0]
    lock = threading.Lock()

    class Local:
        preferred = "local"

        def complete(self, model, system, user, max_tokens, cache_ttl=None):
            with lock:
                now[0] += 1
                top[0] = max(top[0], now[0])
                seen.append(_kind(system[0]["text"], user))
            threading.Event().wait(0.05)
            with lock:
                now[0] -= 1
            return _done('{"questions": [], "outcome": []}' if seen[-1] == "sheet" else "### Topics\nx")

    assert not CN.side_by_side(Local()) and CN.side_by_side(Prov(1, False))
    assert CN.make_notes(md, "m", "en", provider=Local())["ok"]
    assert top[0] == 1 and seen[:n] == ["part"] * n and seen[-1] == "sheet"     # the old order


def test_a_failed_part_still_fails_the_notes(tmp_path):
    md = _call(tmp_path)

    class Broken(Prov):
        def complete(self, model, system, user, max_tokens, cache_ttl=None):
            if _kind(system[0]["text"], user) == "part" and "Part 2 " in user:
                return types.SimpleNamespace(text="", error="overloaded", model=model)
            return _done("### Topics\nx")

    try:
        CN.make_notes(md, "m", "en", provider=Broken(1, sheet=False))
    except RuntimeError as e:
        assert "overloaded" in str(e)
    else:
        raise AssertionError("a failed part must fail the run")
    assert not CLY.place("2026-12-06-1000-pilot-sync.notes.md", tmp_path).exists()
