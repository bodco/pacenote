#!/usr/bin/env python3
"""PB-254: replay the speaker tracker on a recorded call's voice prints, with the current thresholds. No audio, no text.

  python3 tools/replay_speakers.py --voices <call>/.work/<stem>.voices.json --library <tool root>/voices/voices.json
      [--speakers <call>/.work/<stem>.speakers.json] [--participants "Mike T.,Emily R."] [--team "Emily R."]
      [--aliases "Emily K."] [--project acme] [--workspace w] [--set speaker_same_top=0.75 ...]

Lines are fed in time order (voices.json `lines`: tag, print, length). The output is JSON with counts and names only:
how many speakers the replay finds, and for each live speaker (the --speakers file gives the live names) which replay
speaker and name its lines went to. Call text is never read or printed. The library is read only (never written)."""
from __future__ import annotations

import argparse
import collections
import contextlib
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import transcriber as T  # noqa: E402


def hms_s(t: str) -> float:
    h, m, s = (int(x) for x in t.split(":"))
    return h * 3600 + m * 60 + s


def replay(voices: dict, library: Path, cfg: dict, live: dict | None = None, project: str | None = None,
           workspace: str | None = None) -> dict:
    T.log = lambda msg: print(msg, file=sys.stderr)        # never into the recorder's own transcriber.log
    # the library is opened as on the live call (transcriber main): the call's project and workspace come from its
    # voices record, so voices saved for that project only are seen; remember False: nothing is written
    project = (voices.get("project") or "") if project is None else project
    workspace = (voices.get("workspace") or "") if workspace is None else workspace
    if not project and not workspace:
        print("replay: no project or workspace (record or --project): voices saved for one project are not seen",
              file=sys.stderr)
    lib = T.VoiceLibrary(library, project=project, team_names=cfg.get("people_team") or [], remember=False,
                         workspace=workspace)
    if voices.get("lib_added"):
        lib.apply_call(voices["lib_added"], {})             # in memory only: the call's own prints would confirm it
    with tempfile.TemporaryDirectory() as d:
        sp = T.SpeakerTracker(cfg, Path(d) / "replay.speakers.json", library=lib)
        tags = {}
        for t, ln in sorted((voices.get("lines") or {}).items(), key=lambda kv: hms_s(kv[0])):
            dur = float(ln.get("dur") or 0)
            start = hms_s(t)
            sid = sp.observe(t, start, start + dur, ln.get("emb"), dur, "")
            sp.after_line(sid)
            tags[t] = (ln.get("sid"), sid)
        sp.merge_same_people()
        live_names = {}
        for s, c in ((live or {}).get("clusters") or {}).items():
            live_names[s] = (c or {}).get("name") or f"Speaker {s[1:]}"
        per_live = collections.defaultdict(collections.Counter)
        for t, (old, new) in tags.items():
            lab = sp.label(t, new) or "untagged"
            per_live[live_names.get(old, old or "untagged")][lab] += 1
        return {"project": project, "workspace": workspace, "lines": len(tags), "speakers": len(sp.clusters),
                "names": sorted(c["name"] or f"Speaker {s[1:]}" for s, c in sp.clusters.items()),
                "live_to_replay": {k: dict(v) for k, v in sorted(per_live.items())}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--voices", required=True)
    ap.add_argument("--library", required=True)
    ap.add_argument("--speakers", default="")
    ap.add_argument("--participants", default="")
    ap.add_argument("--team", default="")
    ap.add_argument("--aliases", default="")
    ap.add_argument("--project", default=None, help="project slug (default: the one in the voices record)")
    ap.add_argument("--workspace", default=None, help="workspace (default: the one in the voices record)")
    ap.add_argument("--set", nargs="*", default=[])
    a = ap.parse_args(argv)
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
    cfg = {"participants": split(a.participants), "people_team": split(a.team), "name_aliases": split(a.aliases)}
    for kv in a.set:
        k, _, v = kv.partition("=")
        cfg[k.strip()] = float(v)
    live = json.loads(Path(a.speakers).read_text(encoding="utf-8")) if a.speakers else None
    with contextlib.redirect_stdout(sys.stderr):             # the tracker's log lines go to stderr, the JSON to stdout
        out = replay(json.loads(Path(a.voices).read_text(encoding="utf-8")), Path(a.library), cfg, live,
                     a.project, a.workspace)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
