"""PB-254 acceptance 4 on recorded calls, only where they are (the owner's Mac): skipped without data, so a skip is
NOT a pass. Run it by hand and read the skip line:

  PB254_REPLAY_LIBRARY=<tool root>/voices/voices.json \
  PB254_REPLAY_CALLS="<call>/.work/<stem>.voices.json:<call>/.work/<stem2>.voices.json" \
  python3 -m pytest -q -rs tools/tests/test_replay_real_calls_pb254.py

The call's invite, comma lists: PB254_REPLAY_PARTICIPANTS (required), PB254_REPLAY_TEAM, PB254_REPLAY_ALIASES (the
PM's names). Run one call at a time when the invites differ. The tracker sees only the remote channel ("them").
Each call needs its <stem>.speakers.json next to the voices file (the live names). The check per call: the call's
project is known, the replay finds exactly 2 remote speakers (PB254_REPLAY_SPEAKERS to change it) and no live named
speaker's lines go to another person's name. Only counts and names are compared; call text is never read or printed.
Note: today's library may already hold prints learned from these calls, so names are weaker evidence than the count."""
import collections
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

LIB = os.environ.get("PB254_REPLAY_LIBRARY", "")
CALLS = [c for c in os.environ.get("PB254_REPLAY_CALLS", "").split(os.pathsep) if c.strip()]
WANT = int(os.environ.get("PB254_REPLAY_SPEAKERS") or 2)


def _unnamed(name: str) -> bool:
    return name == "untagged" or name.startswith("Speaker ")


def swaps(live_to_replay: dict) -> list[str]:
    """Live named speaker -> another person's name, or one replay name taking two live named people."""
    bad, taken = [], collections.defaultdict(set)
    for live, got in live_to_replay.items():
        for name in got:
            if not _unnamed(live) and name != "untagged":
                taken[name].add(live)               # also an unnamed "Speaker N" that took two named people
            if not _unnamed(name) and not _unnamed(live) and name != live:
                bad.append(f"{live} -> {name}")
    bad += [f"{sorted(v)} -> {k}" for k, v in taken.items() if len(v) > 1]
    return bad


def test_swaps_finds_a_wrong_name_and_a_merge_of_two_people():
    assert swaps({"Mike T.": {"Mike T.": 3, "Speaker 2": 1}, "Speaker 2": {"Mike T.": 2}}) == []
    assert swaps({"Mike T.": {"Emily R.": 1}}) == ["Mike T. -> Emily R."]
    assert "['Emily R.', 'Mike T.'] -> Mike T." in swaps({"Mike T.": {"Mike T.": 2}, "Emily R.": {"Mike T.": 1}})
    assert swaps({"Mike T.": {"Speaker 1": 2}, "Emily R.": {"Speaker 1": 1}}) == ["['Emily R.', 'Mike T.'] -> Speaker 1"]


@pytest.mark.skipif(not (LIB and CALLS), reason="PB-254 acceptance 4 NOT verified: set PB254_REPLAY_LIBRARY and "
                                                "PB254_REPLAY_CALLS (recorded calls live on the owner's Mac only)")
@pytest.mark.parametrize("voices", CALLS or ["-"])
def test_a_recorded_call_replays_with_two_remote_speakers_and_no_swap(voices):
    import json
    import replay_speakers as R
    vp = Path(voices)
    sp = vp.with_name(vp.name.replace(".voices.json", ".speakers.json"))
    live = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else None
    assert live is not None, f"no live speakers file next to {vp.name}"
    split = lambda k: [x.strip() for x in os.environ.get(k, "").split(",") if x.strip()]  # noqa: E731
    assert split("PB254_REPLAY_PARTICIPANTS"), "set PB254_REPLAY_PARTICIPANTS (the call's invite): without it nobody is named"
    cfg = {"participants": split("PB254_REPLAY_PARTICIPANTS"), "people_team": split("PB254_REPLAY_TEAM"),
           "name_aliases": split("PB254_REPLAY_ALIASES")}           # optional: the invite of the call, as on live
    out = R.replay(json.loads(vp.read_text(encoding="utf-8")), Path(LIB), cfg, live)
    print(json.dumps({k: out[k] for k in ("project", "workspace", "lines", "speakers", "names", "live_to_replay")},
                     ensure_ascii=False))                     # counts and names only
    assert out["project"] or out["workspace"], "the call's voices record has no project: replay is not like live"
    assert out["speakers"] == WANT, out["names"]
    assert swaps(out["live_to_replay"]) == []
    named_live = [s for s in out["live_to_replay"] if not _unnamed(s)]
    assert not named_live or any(not _unnamed(n) for n in out["names"]), \
        "the replay named nobody, so the swap check proved nothing (is PB254_REPLAY_PARTICIPANTS the call's invite?)"
