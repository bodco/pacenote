"""Download the audio of a link for Transcribe a recording (Pacenote 0.8.6, rules/transcribe.yaml > link).

  fetchlink.py <url> <out dir>

Uses the optional Link downloader (yt-dlp in the core's private venv, rules/components.yaml), audio only, no
re-encoding when possible. Google Drive falls back to the plain download URL with the confirm token. Prints JSON
lines: {"stage": "download", "pct": ..} and at the end {"ok": true, "file": .., "title": .., "date": "YYYY-MM-DD"}
or {"ok": false, "error": ..}.

On Windows (W15, parity A17) the downloader is yt-dlp's own yt-dlp.exe, named by PN_YTDLP: livetips_m0.transcribe_file
checks it against the pin of the build and sets the variable. Same choice of sound, same answers."""
from __future__ import annotations

import http.cookiejar
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

SIGN_IN = ("This link needs a sign-in. Set sharing to Anyone with the link, or download the file and drop it here.")


def emit(o: dict) -> None:
    print(json.dumps(o, ensure_ascii=False), flush=True)


def source(url: str) -> str:
    """The chip of the Transcribe window: drive, youtube, vimeo, dropbox, direct (or "" when not a link)."""
    try:
        u = urllib.parse.urlparse(url.strip())
    except ValueError:
        return ""
    if u.scheme not in ("http", "https") or not u.netloc:
        return ""
    h = u.netloc.lower()
    if h.endswith("drive.google.com") or h.endswith("docs.google.com"):
        return "drive"
    if h.endswith("youtube.com") or h.endswith("youtu.be"):
        return "youtube"
    if h.endswith("vimeo.com"):
        return "vimeo"
    if h.endswith("dropbox.com"):
        return "dropbox"
    return "direct"


def drive_id(url: str) -> str | None:
    m = re.search(r"/d/([A-Za-z0-9_-]{10,})", url) or re.search(r"[?&]id=([A-Za-z0-9_-]{10,})", url)
    return m.group(1) if m else None


def needs_sign_in(msg: str) -> bool:
    m = msg.lower()
    return any(k in m for k in ("sign in", "login", "private video", "401", "403", "permission", "accounts.google.com",
                                "requested format is not available", "cookies"))


def drive_fallback(fid: str, out: Path) -> Path:
    """https://drive.google.com/uc?export=download&id=<id>, following the confirm page of large files."""
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    url = f"https://drive.google.com/uc?export=download&id={fid}"
    r = op.open(url, timeout=60)
    ctype = r.headers.get("Content-Type", "")
    if "text/html" in ctype:
        page = r.read().decode("utf-8", "replace")
        if "accounts.google.com" in page or "ServiceLogin" in page:
            raise PermissionError(SIGN_IN)
        tok = re.search(r'name="confirm" value="([^"]+)"', page) or re.search(r"confirm=([0-9A-Za-z_-]+)", page)
        uuid = re.search(r'name="uuid" value="([^"]+)"', page)
        if not tok:
            raise PermissionError(SIGN_IN)
        q = {"export": "download", "id": fid, "confirm": tok.group(1)}
        if uuid:
            q["uuid"] = uuid.group(1)
        r = op.open("https://drive.usercontent.google.com/download?" + urllib.parse.urlencode(q), timeout=60)
        if "text/html" in r.headers.get("Content-Type", ""):
            raise PermissionError(SIGN_IN)
    name = "drive-" + fid
    cd = r.headers.get("Content-Disposition", "")
    m = re.search(r'filename="?([^";]+)', cd)
    if m:
        name = Path(m.group(1)).name
    dst = out / name
    total = int(r.headers.get("Content-Length") or 0)
    got = 0
    with open(dst, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            if total:
                emit({"stage": "download", "pct": round(100 * got / total, 1)})
    return dst


FORMATS = "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/best[ext=mp4]/bestaudio/best"
PROGRESS, INFO = "PN-PROGRESS ", "PN-INFO "


def exe_args(exe: str, url: str) -> list[str]:
    """yt-dlp.exe for one link: nothing of the person's own yt-dlp setup (config, plugins, cache) and no self-update;
    the link comes after `--`, so it is never read as an option. A live stream has no end: refused."""
    return [exe, "--ignore-config", "--no-plugin-dirs", "--no-cache-dir", "--no-update", "--no-playlist", "--quiet",
            "--no-warnings", "--progress", "--newline", "--encoding", "utf-8", "--socket-timeout", "30",
            "--fixup", "never", "--match-filters", "!is_live", "-f", FORMATS, "-o", "media.%(ext)s",
            "--progress-template", "download:" + PROGRESS + "%(progress.downloaded_bytes|0)s "
            "%(progress.total_bytes,progress.total_bytes_estimate|0)s",
            "--print", "after_move:" + INFO + "%(.{title,upload_date,filepath})j", "--", url]


def via_exe(exe: str, url: str, out: Path) -> dict:
    """Downloads with yt-dlp.exe -> the info of the file; RuntimeError with yt-dlp's own words. Its unpacked files go
    into the job's folder (TEMP), so a stopped download leaves nothing behind once that folder is removed."""
    env = dict(os.environ, TEMP=str(out), TMP=str(out))
    p = subprocess.Popen(exe_args(exe, url), cwd=str(out), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    info, errors = {}, []
    for line in p.stdout:  # type: ignore[union-attr]
        line = line.strip()
        if line.startswith(PROGRESS):
            try:
                got, tot = (float(x) for x in line[len(PROGRESS):].split())
            except ValueError:
                continue
            if tot > 0:
                emit({"stage": "download", "pct": round(min(100.0, 100 * got / tot), 1)})
        elif line.startswith(INFO):
            try:
                info = json.loads(line[len(INFO):])
            except ValueError:
                continue
        elif line.startswith("ERROR:"):
            errors.append(line[6:].strip())
    rc = p.wait()
    if rc != 0 or not info.get("filepath"):
        raise RuntimeError(errors[-1] if errors else "The link gave no file (a live stream, or nothing to download).")
    return info


def error_code(msg: str) -> str:
    """The kind of a failure, for the window's own words (the Mac shows the text): network, unsupported, sign_in,
    outdated (the site changed, a newer downloader is needed), or "" when unknown."""
    m = msg.lower()
    if any(k in m for k in ("getaddrinfo", "failed to resolve", "name resolution", "timed out", "connection refused",
                            "unreachable", "connection aborted", "actively refused", "unable to connect to proxy", "could not resolve", "connection reset", "curl: (6)",
                            "curl: (7)", "curl: (28)")):
        return "network"
    if "unsupported url" in m or "is not a valid url" in m:
        return "unsupported"
    if needs_sign_in(msg):
        return "sign_in"
    if any(k in m for k in ("unable to extract", "please report this issue", "nsig", "no video formats found")):
        return "outdated"
    return ""


def failed(msg: str) -> dict:
    return {"ok": False, "error": SIGN_IN if needs_sign_in(msg) else msg[:300], "code": error_code(msg)}


def run(url: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    kind = source(url)
    if not kind:
        return {"ok": False, "error": "Not a link.", "code": "unsupported"}
    exe = os.environ.get("PN_YTDLP") or ""
    if exe:
        try:
            info = via_exe(exe, url, out)
            d = str(info.get("upload_date") or "")
            return {"ok": True, "file": str(info["filepath"]), "title": info.get("title") or "",
                    "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""}
        except (OSError, RuntimeError) as e:
            if kind not in ("drive", "dropbox"):
                return failed(str(e))
    try:
        if exe:
            raise ImportError("the downloader is PN_YTDLP")
        import yt_dlp  # type: ignore
    except Exception:  # noqa: BLE001
        yt_dlp = None
    if yt_dlp is not None:
        info_box: dict = {}

        def hook(d):
            if d.get("status") == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if tot:
                    emit({"stage": "download", "pct": round(100 * (d.get("downloaded_bytes") or 0) / tot, 1)})
            elif d.get("status") == "finished":
                info_box["file"] = d.get("filename")
        opts = {"format": FORMATS, "outtmpl": str(out / "%(id)s.%(ext)s"), "quiet": True, "noprogress": True,
                "progress_hooks": [hook], "noplaylist": True}
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(url, download=True)
                f = info_box.get("file") or y.prepare_filename(info)
            d = str(info.get("upload_date") or "")
            return {"ok": True, "file": f, "title": info.get("title") or "",
                    "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""}
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if kind not in ("drive", "dropbox"):
                return failed(msg)
    elif not exe and kind not in ("drive", "direct", "dropbox"):
        return {"ok": False, "error": "needs_component", "component": "link_downloader"}
    try:
        if kind == "drive":
            fid = drive_id(url)
            if not fid:
                return {"ok": False, "error": "This Google Drive link has no file id.", "code": "unsupported"}
            f = drive_fallback(fid, out)
        else:
            if kind == "dropbox":          # a shared Dropbox page; dl=1 gives the file itself
                url = re.sub(r"([?&])dl=0", r"\1dl=1", url) if "dl=0" in url else url + ("&" if "?" in url else "?") + "dl=1"
            name = Path(urllib.parse.urlparse(url).path).name or "download"
            f = out / name
            with urllib.request.urlopen(url, timeout=60) as r, open(f, "wb") as w:
                if "text/html" in r.headers.get("Content-Type", ""):
                    return {"ok": False, "error": SIGN_IN, "code": "sign_in"}
                w.write(r.read())
        return {"ok": True, "file": str(f), "title": Path(f).stem, "date": ""}
    except PermissionError:
        return {"ok": False, "error": SIGN_IN, "code": "sign_in"}
    except Exception as e:  # noqa: BLE001
        return failed(str(e))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__); sys.exit(2)
    res = run(sys.argv[1], Path(sys.argv[2]))
    emit(res)
    sys.exit(0 if res.get("ok") else 1)
