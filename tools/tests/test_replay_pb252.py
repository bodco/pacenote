"""PB-252 (AC4): the 08.12 replay. The recorder's local layer replayed (tools/replay_local.run, the live Sheet's cards)
on an invented call with the shape of the 08.12 call: a Ukrainian Sheet, an English call. Before the fix only the
best outcome card showed, 4 minutes in; now the Phase 2 focus card shows on the client's first mention, each red line
point and limit once, the dates point 72 minutes in, and the best outcome card only near the end."""
import json
from pathlib import Path

import replay_local as R

FIX = Path(__file__).resolve().parents[2] / "spikes" / "m0" / "tests" / "fixtures" / "sheet" / "client-sync-redlines-pb252.call.json"


def test_replay_of_the_0812_shape(tmp_path):
    case = json.loads(FIX.read_text(encoding="utf-8"))
    t0 = R.T._iso_ts(case["sheet"]["meeting_ref"]["start"])
    lines = [R.RLine(t0 + off, t0 + off + 1.0, ch, lang, text, R.T.hhmmss(t0 + off)) for off, ch, lang, text in case["lines"]]
    paths = R.run(lines, None, None, R.build_cfg(None, []), None, tmp_path, "pb252", semantic=False,
                  extra_cards=R.T.sheet_cards(case["sheet"]))
    rows = [json.loads(x) for x in paths["tips"].read_text(encoding="utf-8").splitlines() if x.strip()]
    shown = [(r["card"], r["src"]) for r in rows if r.get("kind") == "card"]
    at = lambda off: R.T.hhmmss(t0 + off)  # noqa: E731
    assert shown == [("ms-f-my_focus-p2", at(150)),
                     ("ms-red-f-red-numbers.money", at(2220)),
                     ("pm-scope", at(2510)), ("pm-free", at(2600)), ("pm-prod", at(2700)), ("pm-blame", at(2800)),
                     ("ms-red-f-red-p2", at(3300)),
                     ("ms-red-f-red-numbers.date", at(4335)),
                     ("ms-best", at(4460))]
