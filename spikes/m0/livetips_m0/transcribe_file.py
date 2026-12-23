"""Transcribe a recording on Windows (W15, parity A17; the Mac's TranscribeWindow.swift and TranscribeLanguages.swift).

The Mac decodes the file with AVFoundation; Windows decodes it here with PyAV (in the core's lock, the library faster-whisper
reads audio with) into a 16 kHz mono WAV, then runs the recorder's `transcriber.py --from-file` (recorder/src/
fromfile.py) into a call folder of the project, so the recording is a call like any other: Home lists it, the call
page shows it. The WAV is removed afterwards; the source file is never changed.

A link (YouTube, Vimeo, Google Drive, Dropbox, a direct address) is downloaded first by the recorder's fetchlink.py
with the optional Link downloader: yt-dlp's own yt-dlp.exe, pinned in win/component/ytdlp.json and checked against its
size and SHA-256 here before every use. Its title and date fill the call's; the download is removed afterwards.

  python -m livetips_m0.transcribe_file run (--input FILE | --link URL --linkdl EXE --linkdl-pin JSON) --project-dir P --recorder <data>/src/transcriber.py
         --work DIR [--langs uk+en] [--title T] [--speakers N] [--ui-lang en]
Prints the recorder's progress lines ({"stage": "prepare|transcribe|speakers|done|error", ...}) and ends with
{"stage": "done", "md": ...} or {"stage": "error", "error": ...}.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
import wave
from pathlib import Path

from . import call_layout
from .prepcall import slugify

SR = 16000
FALLBACK = ["uk", "en"]
MAX_LANGS = 5
# every language the speech model knows (Languages.swift, win/app/src/calllang.ts)
KNOWN = set("""af sq am ar hy as az ba eu be bn bs br bg my yue ca zh hr cs da nl en et fo fi fr gl ka de el gu
ht ha haw he hi hu is id it ja jw kn kk km ko lo la lv ln lt lb mk mg ms ml mt mi mr mn ne no nn oc ps fa pl pt
pa ro ru sa sr sn sd si sk sl so es su sw sv tl tg ta tt te th bo tr tk uk ur uz vi cy yi yo""".split())
# what the file dialog offers (the Mac's Transcribe window takes the same audio and video kinds)
EXTENSIONS = ("m4a", "mp3", "wav", "aac", "flac", "ogg", "opus", "wma", "mp4", "mov", "mkv", "webm", "avi", "wmv")


def parse_langs(s: str | None) -> list[str]:
    """TranscribeLanguages.parse: "uk+en" / "uk, en" -> ["uk", "en"], known codes only, no repeats, at most 5."""
    out: list[str] = []
    for p in (s or "").replace(",", "+").replace(" ", "+").split("+"):
        c = p.strip().lower().replace("_", "-").split("-")[0]      # "en-US" -> "en"; "yue" and "haw" stay
        if c in KNOWN and c not in out:
            out.append(c)
    return out[:MAX_LANGS]


def default_langs(settings_langs: str | None, remembered: list[str] | None = None) -> list[str]:
    """PB-173: the remembered languages, else the call languages from Settings, else uk and en together. The window
    language is never an input."""
    mine = parse_langs("+".join(remembered or []))
    if mine:
        return mine
    return parse_langs(settings_langs) or list(FALLBACK)


def target(project_dir: Path, title: str, when: dt.datetime) -> Path:
    """The transcript's place: <project>/live/<date-slug>/<YYYY-MM-DD-HHMM>-<slug>.md (TranscribeWindow.addToProject),
    a new name when one is taken."""
    slug = slugify(title or "recording")
    d = call_layout.folder(Path(project_dir) / "live", when.strftime("%Y-%m-%d"), slug, create=True)
    stem = f"{when:%Y-%m-%d-%H%M}-{slug}"
    md, n = d / f"{stem}.md", 2
    while md.exists():
        md, n = d / f"{stem}-{n}.md", n + 1
    return md


def decode(src: Path, wav: Path) -> float:
    """The file's sound as 16 kHz mono 16-bit PCM, written as it is read (PyAV, the speech engine's own decoder
    library; no ffmpeg install). Returns the seconds."""
    import av  # noqa: PLC0415 (in the core's lock)

    wav.parent.mkdir(parents=True, exist_ok=True)
    frames = 0
    with av.open(str(src)) as box, wave.open(str(wav), "wb") as w:
        if not box.streams.audio:
            raise ValueError("the file has no sound")
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        rs = av.AudioResampler(format="s16", layout="mono", rate=SR)
        stream = box.streams.audio[0]
        for packet in box.demux(stream):
            for frame in packet.decode():
                for out in rs.resample(frame):
                    a = out.to_ndarray()
                    w.writeframes(a.tobytes())
                    frames += a.shape[-1]
        for out in rs.resample(None):
            a = out.to_ndarray()
            w.writeframes(a.tobytes())
            frames += a.shape[-1]
    if frames == 0:
        raise ValueError("the file has no sound")
    return frames / SR


def file_when(src: Path) -> dt.datetime:
    """When the recording was made, as far as the file says (its modified time)."""
    try:
        return dt.datetime.fromtimestamp(src.stat().st_mtime)
    except OSError:
        return dt.datetime.now()


def emit(o: dict) -> None:
    print(json.dumps(o, ensure_ascii=False), flush=True)


class LinkError(Exception):
    def __init__(self, text: str, code: str = ""):
        super().__init__(text)
        self.code = code


def check_downloader(exe: Path, pin: Path) -> None:
    """The Link downloader is there and is the pinned file, byte for byte; LinkError otherwise (nothing is run)."""
    if not exe.is_file():
        raise LinkError("Transcribing a link needs the Link downloader.", "needs_component")
    try:
        p = json.loads(pin.read_text(encoding="utf-8"))
        h = hashlib.sha256()
        with open(exe, "rb") as f:
            while b := f.read(1 << 20):
                h.update(b)
        same = exe.stat().st_size == int(p["size"]) and h.hexdigest() == str(p["sha256"]).lower()
    except (OSError, ValueError, KeyError, TypeError):
        same = False
    if not same:
        raise LinkError("The Link downloader on this PC is not the one this Pacenote was checked with. Install it again.",
                        "bad_component")


def fetch(url: str, a, job: Path) -> dict:
    """The link's file in the job folder: {"file", "title", "date"}; its progress lines pass through."""
    check_downloader(Path(a.linkdl or ""), Path(a.linkdl_pin or ""))
    p = subprocess.Popen([sys.executable, str(Path(a.recorder).with_name("fetchlink.py")), url, str(job)],
                         stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                         env=dict(os.environ, PN_YTDLP=str(a.linkdl), PYTHONIOENCODING="utf-8"))
    res: dict = {}
    for line in p.stdout:  # type: ignore[union-attr]
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and "ok" in o:
            res = o
        elif isinstance(o, dict) and o.get("stage"):
            emit(o)
    p.wait()
    if not res.get("ok") or not Path(str(res.get("file") or "")).is_file():
        raise LinkError(str(res.get("error") or "The link could not be downloaded.")[:300], str(res.get("code") or ""))
    return res


def link_when(day: str) -> dt.datetime:
    """The upload date of a link (midnight, as on the Mac), now when the site gives none."""
    try:
        return dt.datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return dt.datetime.now()


def sweep(work: Path) -> None:
    """What a stopped or crashed job left: one job runs at a time, so any job folder here is over."""
    for d in work.iterdir() if work.is_dir() else ():
        if re.fullmatch(r"[0-9a-f]{32}", d.name) and d.is_dir():
            shutil.rmtree(d, ignore_errors=True)


def run(a) -> int:
    link = (a.link or "").strip()
    src = Path(a.input or "")
    if not link and not src.is_file():
        emit({"stage": "error", "error": "The file is not there."})
        return 1
    if not link and src.suffix.lower().lstrip(".") not in EXTENSIONS:
        emit({"stage": "error", "error": "Pacenote cannot read this kind of file."})
        return 1
    langs = parse_langs(a.langs) or list(FALLBACK)
    sweep(Path(a.work))
    job = Path(a.work) / uuid.uuid4().hex
    wav = job / "audio.wav"
    try:
        if link:
            job.mkdir(parents=True, exist_ok=True)
            emit({"stage": "download"})
            try:
                got = fetch(link, a, job)
            except LinkError as e:
                emit({"stage": "error", "error": str(e), "code": e.code})
                return 1
            src = Path(got["file"])
            title = ((a.title or "").strip() or str(got.get("title") or "").strip() or "recording")[:200]
            when = link_when(str(got.get("date") or ""))
        else:
            title = (a.title or "").strip()[:200] or src.stem[:200]
            when = file_when(src)
        emit({"stage": "prepare"})
        try:
            total = decode(src, wav)
        except Exception as e:  # noqa: BLE001 (any decoder failure is the file's)
            emit({"stage": "error", "error": f"The file could not be read: {e}"[:300]})
            return 1
        out = target(Path(a.project_dir), title, when)
        args = [sys.executable, a.recorder, "--from-file", str(wav), "--out", str(out), "--langs", "+".join(langs),
                "--title", title, "--source", "link" if link else "file", "--source-ref", link or src.name, "--ui-lang", a.ui_lang or "en",
                "--when", when.strftime("%Y-%m-%d %H:%M:%S"), "--project-dir", str(a.project_dir)]
        if a.speakers and a.speakers > 0:
            args += ["--speakers", str(int(a.speakers))]
        emit({"stage": "prepare", "done_s": 0, "total_s": round(total, 1)})
        p = subprocess.Popen(args, stdout=subprocess.PIPE, cwd=str(Path(a.recorder).parent.parent), text=True,
                             encoding="utf-8", errors="replace")
        final: dict = {}
        for line in p.stdout:  # type: ignore[union-attr]
            line = line.strip()
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            if o.get("stage") in ("done", "error"):
                final = o
                continue
            emit(o)
        rc = p.wait()
        if rc != 0 or final.get("stage") != "done" or not out.exists():
            emit({"stage": "error", "error": str(final.get("error") or "The transcription did not finish.")[:300]})
            return 1
        emit({**final, "stage": "done", "md": str(out), "id": out.name, "langs": langs})
        return 0
    finally:
        shutil.rmtree(job, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=["run", "langs"])
    ap.add_argument("--input")
    ap.add_argument("--link")
    ap.add_argument("--linkdl")
    ap.add_argument("--linkdl-pin")
    ap.add_argument("--project-dir")
    ap.add_argument("--recorder")
    ap.add_argument("--work")
    ap.add_argument("--langs")
    ap.add_argument("--settings-langs")
    ap.add_argument("--title")
    ap.add_argument("--speakers", type=int, default=0)
    ap.add_argument("--ui-lang", default="en")
    a = ap.parse_args(argv)
    if a.op == "langs":
        emit({"ok": True, "langs": default_langs(a.settings_langs)})
        return 0
    if not ((a.input or a.link) and a.project_dir and a.recorder and a.work):
        emit({"stage": "error", "error": "--input or --link, --project-dir, --recorder and --work are needed"})
        return 1
    os.makedirs(a.work, exist_ok=True)
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
