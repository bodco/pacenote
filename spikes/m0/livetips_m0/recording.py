"""Call recording (Pacenote 0.9.5), the logic of LiveTipsCore/RecordingCore.swift and CallConsent.swift re-homed in the
core for the Windows client, which records with its native helper (win/media, pnmedia.exe: Windows Graphics Capture,
WASAPI, Media Foundation). The sound of the call, or the sound and the screen, saved next to the calls in
<project>/video/<stem>.recording[-N].mp4 (.m4a for sound only), described by <stem>.recording.json. Off by default.
Nothing here is ever sent to an AI.

One-shot commands (one JSON object on stdout):
  python -m livetips_m0.recording settings --data <dir> [--set '{"auto": true}']
  python -m livetips_m0.recording plan --data <dir> --transcript <md> --kind audio|video [--source window:<hwnd>]
      the next part's file and the helper's arguments (pnmedia record ...), from Settings
  python -m livetips_m0.recording saved --transcript <md> --file <path> --kind video --seconds 12.5 --source "..."
      the part is saved: it goes into <stem>.recording.json (under the lock the recorder takes for its language fields)
  python -m livetips_m0.recording pick --windows <json file>   the call's window among the helper's window list
  python -m livetips_m0.recording consent --tips <file> --mode said|posted|none [--recorded]
  python -m livetips_m0.recording show --transcript <md>       the parts of a call for its page
"""
from __future__ import annotations

import argparse
import json
import ntpath
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import call_layout

# ---------- settings (RecordingSettings) ----------

DEFAULTS = {
    "auto": False,             # every call starts recording by itself (the kind below)
    "kind": "video",           # audio | video
    "quality": "light",
    "codec": "hevc",           # hevc | h264; Windows falls back to h264 when this PC has no HEVC encoder
    "source": "display",       # display | window
    "display": "",             # "" the main screen, else the helper's display id
    "windowPick": "ask",       # ask | auto
    "mic": True,
    "drive": "manual",
    "driveAccount": "",
    "transcriptDrive": "off",
    # consent (AppConfig consentSay, consentChat, texts): Settings > Call recording on Windows
    "consentSay": False,
    "consentChat": False,
}
CHOICES = {"kind": ["audio", "video"], "codec": ["h264", "hevc"], "source": ["display", "window"],
           "windowPick": ["ask", "auto"], "drive": ["manual", "auto"],
           "transcriptDrive": ["off", "with_recording", "every_call"]}
CONSENT_TEXT = {
    "en": "Hi all, a note-taking assistant on my computer transcribes this call for my notes. Tell me if you would rather I turn it off.",
    "uk": "Привіт усім, помічник на моєму комп'ютері транскрибує цей дзвінок для моїх нотаток. Скажіть, якщо краще його вимкнути.",
}
CONSENT_REC_TEXT = {
    "en": "Hi all, an assistant on my computer transcribes and records this call for my notes. Tell me if you would rather I turn it off.",
    "uk": "Привіт усім, помічник на моєму комп'ютері транскрибує і записує цей дзвінок для моїх нотаток. Скажіть, якщо краще його вимкнути.",
}

SETTINGS_FILE = "recording.json"


def normalize(raw: Optional[dict]) -> dict:
    """Unknown or broken values fall back to the defaults, one by one (RecordingSettings.init(from:))."""
    r = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)
    for k, d in DEFAULTS.items():
        v = r.get(k)
        if isinstance(d, bool):
            if isinstance(v, bool):
                out[k] = v
        elif k in CHOICES:
            if v in CHOICES[k]:
                out[k] = v
        elif k == "quality":
            if v in PRESETS:
                out[k] = v
        elif isinstance(v, str):
            out[k] = v[:200]
    for k in ("consentTextEN", "consentTextUK", "consentRecTextEN", "consentRecTextUK"):
        if isinstance(r.get(k), str) and r[k].strip():
            out[k] = r[k][:600]
    return out


def load(data) -> dict:
    try:
        return normalize(json.loads((Path(data) / SETTINGS_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return normalize(None)


def save(data, change: dict) -> dict:
    cur = load(data)
    cur.update(change if isinstance(change, dict) else {})
    s = normalize(cur)
    p = Path(data) / SETTINGS_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)
    return s


def default_for_call(s: dict) -> str:
    """What a new call records: off, audio or video."""
    return s["kind"] if s.get("auto") else "off"


def consent_text(s: dict, lang: str, recorded: bool) -> str:
    l = "uk" if lang == "uk" else "en"
    key = ("consentRecText" if recorded else "consentText") + l.upper()
    return s.get(key) or (CONSENT_REC_TEXT if recorded else CONSENT_TEXT)[l]


# ---------- presets (RecordingPreset) ----------

PRESETS = {
    "light": {"maxWidth": 1280, "fps": 10, "h264Kbps": 600, "hevcKbps": 380},
    "standard": {"maxWidth": 1920, "fps": 12, "h264Kbps": 1200, "hevcKbps": 750},
    "sharp": {"maxWidth": 2560, "fps": 15, "h264Kbps": 2400, "hevcKbps": 1500},
}
# The Mac writes AAC mono at 64 kbps; the Windows AAC encoder (Media Foundation) takes 96 kbps as its lowest rate.
AUDIO_KBPS = 96


def preset(qid: str) -> dict:
    return dict(PRESETS.get(qid) or PRESETS["standard"], id=qid if qid in PRESETS else "standard")


def video_kbps(p: dict, codec: str) -> int:
    return p["hevcKbps"] if codec == "hevc" else p["h264Kbps"]


def mb(kbps: int) -> int:
    return int(round(kbps * 1000 / 8 * 3600 / 1_000_000))


def mb_per_hour(p: dict, codec: str) -> int:
    return mb(video_kbps(p, codec) + AUDIO_KBPS)


def output_size(w: float, h: float, max_width: int) -> Tuple[int, int]:
    """The source's pixels, no wider than maxWidth, even numbers (Windows gives pixels, no scale)."""
    pw, ph = max(2.0, float(w)), max(2.0, float(h))
    if pw > max_width:
        ph, pw = ph * max_width / pw, float(max_width)

    def even(x: float) -> int:
        return max(2, int(round(x)) & ~1)
    return even(pw), even(ph)


# ---------- files (RecordingFiles) ----------

def stem(transcript: str) -> str:
    s = os.path.basename(str(transcript))
    if s.endswith(".md"):
        s = s[:-3]
    if s.endswith(".app"):
        s = s[:-4]
    return s


def folder(transcript: str) -> Path:
    """<root>/live/x.md or <root>/live/<date-slug>/x.md -> <root>/video"""
    return call_layout.live_folder(transcript).parent / "video"


def meta_path(transcript: str) -> Path:
    return call_layout.recording_meta(transcript)


def part_path(transcript: str, n: int, audio_only: bool) -> Path:
    name = stem(transcript) + ".recording" + (f"-{n}" if n > 1 else "") + (".m4a" if audio_only else ".mp4")
    return folder(transcript) / name


def load_meta(transcript: str) -> dict:
    try:
        d = json.loads(meta_path(transcript).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def next_part(transcript: str) -> int:
    """The next part's number: one more than the parts in the meta and the files already in video/ (a part whose meta
    was never written, after a crash, keeps its file)."""
    used = {p.get("file") for p in load_meta(transcript).get("parts") or [] if isinstance(p, dict)}
    n = 1
    while True:
        a, v = part_path(transcript, n, True), part_path(transcript, n, False)
        if a.name not in used and v.name not in used and not a.exists() and not v.exists():
            return n
        n += 1


def iso(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def add_part(transcript: str, file: str, kind: str, seconds: float, source: str = "", started: str = "",
             title: str = "", project: str = "", call_part: Optional[int] = None) -> dict:
    """The part is saved: one more entry in <stem>.recording.json, under the same lock as call_layout.save_spoken
    (RecordingMeta.update), every other field kept. Returns the meta."""
    p = meta_path(transcript)
    p.parent.mkdir(parents=True, exist_ok=True)
    f = Path(file)
    with open(str(p) + ".lock", "a", encoding="utf-8") as lk:
        call_layout._lock_exclusive(lk)
        try:
            d = json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            d = None
        if not isinstance(d, dict):
            d = {}
        for k, v in (("schema", 1), ("title", ""), ("project", ""), ("parts", [])):
            d.setdefault(k, v)
        if title and not d.get("title"):
            d["title"] = title
        if project and not d.get("project"):
            d["project"] = project
        parts = [x for x in d["parts"] if isinstance(x, dict) and x.get("file") != f.name]
        part = {"file": f.name, "kind": "audio" if kind == "audio" else "video", "source": source,
                "started": started or iso(), "seconds": round(max(0.0, float(seconds)), 2),
                "bytes": f.stat().st_size if f.exists() else 0, "driveID": "", "driveLink": "", "driveAccount": "",
                "driveError": "", "driveFolderID": "", "driveKind": ""}
        if call_part:
            part["callPart"] = int(call_part)
        parts.append(part)
        d["parts"] = parts
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), "utf-8")
        os.replace(tmp, p)
    return d


def parts_view(transcript: str) -> dict:
    """The recording line of the call page: each part that has its file, with the time and size."""
    d = load_meta(transcript)
    out = []
    for x in d.get("parts") or []:
        if not isinstance(x, dict) or not x.get("file"):
            continue
        fp = folder(transcript) / os.path.basename(str(x["file"]))
        out.append({"file": str(fp), "name": fp.name, "kind": x.get("kind", "video"), "source": x.get("source", ""),
                    "seconds": float(x.get("seconds") or 0), "bytes": int(x.get("bytes") or 0), "exists": fp.exists(),
                    "started": x.get("started", "")})
    return {"ok": True, "parts": out, "seconds": round(sum(p["seconds"] for p in out), 1),
            "bytes": sum(p["bytes"] for p in out)}


# ---------- which window is the call (MeetingWindow, with Windows exe names) ----------

APPS = {"zoom.exe": 3, "ms-teams.exe": 3, "teams.exe": 3, "webex.exe": 3, "ciscocollabhost.exe": 3,
        "atmgr.exe": 3, "slack.exe": 1, "discord.exe": 1, "skype.exe": 2}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe", "chromium.exe"}
TAB_WORDS = ["meet", "zoom", "teams", "webex", "whereby", "jitsi", "huddle", "around"]


def window_score(c: dict) -> int:
    """0 when the window is not a call; higher is more likely the call. c: exe, title, width, height."""
    if float(c.get("width") or 0) < 320 or float(c.get("height") or 0) < 200:
        return 0
    exe = ntpath.basename(str(c.get("exe") or "")).lower()   # a Windows path on every OS (the core runs in WSL tests too)
    t = str(c.get("title") or "").lower()
    if exe in APPS:
        if exe == "slack.exe":
            return 2 if "huddle" in t else 0
        if exe == "zoom.exe":
            return 4 if ("meeting" in t or "zoom" in t) else 1
        return APPS[exe]
    if exe in BROWSERS and any(re.search(r"\b" + w + r"\b", t) for w in TAB_WORDS):
        return 3
    return 0


def best_window(windows: List[dict]) -> Optional[dict]:
    """The best call window: the highest score, then the largest."""
    scored = [(window_score(w), float(w.get("width") or 0) * float(w.get("height") or 0), i, w) for i, w in enumerate(windows)]
    scored = [s for s in scored if s[0] > 0]
    if not scored:
        return None
    return max(scored, key=lambda s: (s[0], s[1], -s[2]))[3]


def window_label(w: dict) -> str:
    app = str(w.get("app") or Path(str(w.get("exe") or "")).stem)
    title = str(w.get("title") or "")
    return f"{app} - {title}" if title and title != app else app


# ---------- the helper's arguments ----------

def plan(data, transcript: str, kind: str, source: str = "", mic_device: str = "default", mic_muted: bool = False) -> dict:
    """The next part of the call's recording: its file and the pnmedia arguments, from Settings. `source`:
    window:<hwnd> or display:<id> chosen in the picker; "" takes Settings (the screen, or the call's window)."""
    s = load(data)
    audio = kind == "audio"
    n = next_part(transcript)
    out = part_path(transcript, n, audio)
    p = preset(s["quality"])
    args = ["record", "--out", str(out), "--kind", "audio" if audio else "video"]
    if not audio:
        src = source or ("display:" + s["display"] if s["source"] == "display" and s["display"] else "display:")
        args += ["--source", src, "--fps", str(p["fps"]), "--max-width", str(p["maxWidth"]),
                 "--kbps", str(video_kbps(p, s["codec"])), "--codec", s["codec"]]
    args += ["--audio-kbps", str(AUDIO_KBPS), "--mic", (mic_device or "default") if s["mic"] else "off"]
    if mic_muted:
        args += ["--mic-muted"]
    return {"ok": True, "part": n, "file": str(out), "kind": "audio" if audio else "video", "args": args,
            "needs_pick": (not audio) and not source and s["source"] == "window", "window_pick": s["windowPick"]}


# ---------- consent (CallConsent) ----------

def consent_line(mode: str, at: Optional[datetime] = None, recorded: bool = False, source: str = "app") -> Optional[dict]:
    """One consent line: the mode, the time, whether the call was recorded and where it came from; never the text."""
    if mode not in ("said", "posted", "none"):
        return None
    return {"kind": "consent", "mode": mode, "at": iso(at), "recorded": bool(recorded), "source": source}


def record_consent(tips: str, mode: str, recorded: bool = False, at: Optional[datetime] = None) -> bool:
    o = consent_line(mode, at, recorded)
    if o is None:
        return False
    line = (json.dumps(o, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(tips, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        return os.write(fd, line) == len(line)     # one write with O_APPEND: the engine's own lines are never cut
    finally:
        os.close(fd)


def consent_events(text: str) -> List[dict]:
    out = []
    for ln in text.splitlines():
        if "consent" not in ln:
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("kind") == "consent" and o.get("mode") in ("said", "posted", "none") and o.get("at"):
            out.append(o)
    return out


def consent_state(events: List[dict]) -> dict:
    """The earliest said or posted wins; then none; unknown without events."""
    def first(m):
        ts = sorted(e["at"] for e in events if e["mode"] == m)
        return ts[0] if ts else None
    said, posted = first("said"), first("posted")
    given = sorted([(t, m) for m, t in (("said", said), ("posted", posted)) if t])
    if given:
        return {"mode": given[0][1], "at": given[0][0], "said": said, "posted": posted}
    n = first("none")
    return {"mode": "none" if n else "unknown", "at": n, "said": said, "posted": posted}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="livetips_m0.recording")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("settings")
    a1.add_argument("--data", required=True)
    a1.add_argument("--set", default="")
    a2 = sub.add_parser("plan")
    a2.add_argument("--data", required=True)
    a2.add_argument("--transcript", required=True)
    a2.add_argument("--kind", default="video")
    a2.add_argument("--source", default="")
    a2.add_argument("--mic-device", default="default")
    a2.add_argument("--mic-muted", action="store_true")
    a3 = sub.add_parser("saved")
    a3.add_argument("--transcript", required=True)
    a3.add_argument("--file", required=True)
    a3.add_argument("--kind", default="video")
    a3.add_argument("--seconds", type=float, default=0)
    a3.add_argument("--source", default="")
    a3.add_argument("--started", default="")
    a3.add_argument("--title", default="")
    a3.add_argument("--project", default="")
    a4 = sub.add_parser("pick")
    a4.add_argument("--windows", required=True)
    a5 = sub.add_parser("consent")
    a5.add_argument("--tips", required=True)
    a5.add_argument("--mode", required=True)
    a5.add_argument("--recorded", action="store_true")
    a6 = sub.add_parser("show")
    a6.add_argument("--transcript", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "settings":
            s = save(a.data, json.loads(a.set)) if a.set else load(a.data)
            p = preset(s["quality"])
            out = {"ok": True, "settings": s, "default_for_call": default_for_call(s),
                   "presets": [{"id": k, **v, "mbPerHour": mb_per_hour(dict(v, id=k), s["codec"])} for k, v in PRESETS.items()],
                   "audio_mb_per_hour": mb(AUDIO_KBPS), "mb_per_hour": mb_per_hour(p, s["codec"]),
                   "consent": {l: {"plain": consent_text(s, l, False), "recorded": consent_text(s, l, True)} for l in ("en", "uk")}}
        elif a.cmd == "plan":
            out = plan(a.data, a.transcript, a.kind, a.source, a.mic_device, a.mic_muted)
        elif a.cmd == "saved":
            d = add_part(a.transcript, a.file, a.kind, a.seconds, a.source, a.started, a.title, a.project)
            out = {"ok": True, "parts": len(d.get("parts") or []), "meta": str(meta_path(a.transcript))}
        elif a.cmd == "pick":
            ws = json.loads(Path(a.windows).read_text(encoding="utf-8"))
            ws = ws.get("windows") if isinstance(ws, dict) else ws
            w = best_window([x for x in ws or [] if isinstance(x, dict)])
            out = {"ok": True, "window": w, "label": window_label(w) if w else ""}
        elif a.cmd == "consent":
            out = {"ok": record_consent(a.tips, a.mode, a.recorded)}
        else:
            out = parts_view(a.transcript)
    except (OSError, ValueError) as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
