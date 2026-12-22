"""PB-316: count the cards of a recorded tips log that repeat an earlier one. Numbers only, never a card's text.

    python spikes/m0/tools/tips_repeat_count.py <call>.app.tips.jsonl [more logs] [--target 10] [--json]

What a call showed, as the window shows it: the cards of tip_replay.visible (the rows the Mac window draws, once
per uid), a retracted card gone, and a card that a later one replaced (retract with replaced_by) counted as one place.
A card repeats when its content words share REPEAT_JACCARD with a card shown in the REPEAT_WINDOW_S before it (the
matcher of livetips_m0.tip_replay, unchanged, so the number is comparable with the earlier replays).

The target of PB-316: under 10 repeats in 110 cards, and no distinct answer lost. "Lost" needs the list of useful
cards of the call (--keep, the same JSON as tip_replay: {"<log stem>": ["HH:MM:SS", ...]} of shown times); the
script says which of them are no longer shown. Run it on the owner's Mac on the real calls: this repository only has
the synthetic log of its tests.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import tip_replay  # noqa: E402


def read_rows(path: Path) -> list:
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            rows.append(r)
    return rows


def on_screen(rows: list, updated: dict = None) -> list:
    """The cards the window ends with, rows read in order: a retract takes its uid off the screen until the uid is
    written again (its replacement is a row of its own, in its place). updated: filled with {retracted uid: replaced_by}."""
    kept, gone = [], set()
    for r in rows:
        uid = str(r.get("uid") or "")
        if r.get("kind") == "retract":
            if uid:
                gone.add(uid)
                kept = [x for x in kept if str(x.get("uid") or "") != uid]     # its earlier rows are off the screen
                if updated is not None and r.get("replaced_by"):
                    updated[uid] = str(r["replaced_by"])
            continue
        if uid in gone and not r.get("partial"):
            gone.discard(uid)
        elif uid in gone:
            continue
        if r.get("late") and r.get("kind") == "tip" and r.get("level") != "red":
            continue                    # feed.js drops a late tip unless it is red
        kept.append(r)
    kept =[r for r in kept if str(r.get("uid") or "") not in gone]
    return [c for c in tip_replay.visible(kept) if tip_replay.window_draws(c)]


def count(rows: list, keep=()) -> dict:
    updated: dict = {}
    cards = on_screen(rows, updated)
    pairs: list = []
    n = tip_replay.repeats(cards, pairs)
    shown = {str(c.get("at") or "")[:8] for c in cards}
    live = {str(c.get("uid")) for c in cards}
    # a useful card that a shown card replaced is updated, not lost (its own row time is no longer on screen)
    at_uid = {str(r.get("at") or "")[:8]: str(r.get("uid")) for r in rows if r.get("uid") and r.get("kind") != "retract"}
    shown |= {t for t in keep if updated.get(at_uid.get(t, "")) in live}
    return {"cards": len(cards), "repeats": n, "repeat_pct": round(100 * n / max(1, len(cards)), 1),
            "retracted": sum(1 for r in rows if r.get("kind") == "retract"),
            "replaced": sum(1 for r in rows if r.get("kind") == "retract" and r.get("replaced_by")),
            "keep": len(list(keep)), "keep_lost": [t for t in keep if t not in shown],
            "repeat_pairs": pairs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("logs", nargs="+", help="<stem>.tips.jsonl files")
    ap.add_argument("--keep", help="JSON {log stem: [HH:MM:SS shown time of a useful card, ...]} (keep it off the repo)")
    ap.add_argument("--target", type=float, default=10.0, help="repeats allowed per 110 cards (default 10)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    keep = json.loads(Path(a.keep).read_text(encoding="utf-8")) if a.keep else {}
    res = []
    for p in a.logs:
        path = Path(p)
        # tip_replay's keep file is keyed by the call's stem ("demo-call.app"); the log is "demo-call.app.tips.jsonl"
        k = next((keep[n] for n in (path.name, path.name.replace(".tips.jsonl", ""), path.name.split(".")[0]) if n in keep), None)
        if keep and k is None:
            print("warning: --keep has no entry for {}".format(path.name), file=sys.stderr)
        res.append(dict(count(read_rows(path), k or []), log=path.name))
    cards, repeats = sum(r["cards"] for r in res), sum(r["repeats"] for r in res)
    per110 = round(110 * repeats / max(1, cards), 1)
    lost = sum(len(r["keep_lost"]) for r in res)
    total = {"cards": cards, "repeats": repeats, "repeats_per_110": per110, "target_per_110": a.target,
             "within_target": per110 < a.target, "keep_lost": lost}
    if a.json:
        print(json.dumps({"logs": res, "total": total}))
        return 0
    for r in res:
        print("{log}: cards {cards} | repeats {repeats} ({repeat_pct}%) | retracted {retracted} (replaced {replaced}) | "
              "useful lost {lost}/{keep}".format(lost=len(r["keep_lost"]), **r))
    print("TOTAL: cards {cards} | repeats {repeats} = {per110} per 110 | target under {t} | {ok} | useful lost {lost}".format(
        cards=cards, repeats=repeats, per110=per110, t=a.target, ok="within target" if total["within_target"] else "over target", lost=lost))
    return 0


if __name__ == "__main__":
    sys.exit(main())
