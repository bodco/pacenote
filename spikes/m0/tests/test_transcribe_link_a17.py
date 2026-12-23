"""W15 (parity A17): Transcribe a recording from a link on Windows: the pinned Link downloader (yt-dlp.exe) is checked
before every use, its failures have a kind, and the download is gone afterwards. No network: the downloader is a small
script here."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from livetips_m0 import transcribe_file as tf

REPO = Path(__file__).resolve().parents[3]
FETCH = REPO / "recorder" / "src" / "fetchlink.py"

FAKE_RECORDER = r'''
import json, sys
a = sys.argv
get = lambda k: a[a.index(k) + 1]
open(get("--out"), "w", encoding="utf-8").write("# Live transcript: " + get("--title") + "\n" + get("--source") + " " + get("--source-ref") + " " + get("--when") + "\n")
print(json.dumps({"stage": "done", "lines": 1}), flush=True)
'''


@pytest.fixture()
def L(monkeypatch):
    spec = importlib.util.spec_from_file_location("pn_fetchlink_a17", FETCH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fake_downloader(L, monkeypatch, body):
    """via_exe runs `python -c body` in place of yt-dlp.exe."""
    monkeypatch.setattr(L, "exe_args", lambda exe, url: [sys.executable, "-c", body, url])
    monkeypatch.setenv("PN_YTDLP", "yt-dlp.exe")


def pinned(tmp_path, body=b"the downloader"):
    exe, pin = tmp_path / "yt-dlp.exe", tmp_path / "ytdlp.json"
    exe.write_bytes(body)
    pin.write_text(json.dumps({"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}), encoding="utf-8")
    return exe, pin


def test_the_builds_pin_is_a_yt_dlp_release():
    p = json.loads((REPO / "win" / "component" / "ytdlp.json").read_text(encoding="utf-8"))
    assert p["url"] == f"https://github.com/yt-dlp/yt-dlp/releases/download/{p['version']}/yt-dlp.exe"
    assert len(p["sha256"]) == 64 and p["size"] > 1_000_000 and p["file"] == "yt-dlp.exe"


def test_only_the_pinned_downloader_is_run(tmp_path):
    exe, pin = pinned(tmp_path)
    tf.check_downloader(exe, pin)
    exe.write_bytes(b"the downloadeR")                 # the same size, another file
    with pytest.raises(tf.LinkError) as e:
        tf.check_downloader(exe, pin)
    assert e.value.code == "bad_component"
    pin.write_text("{}", encoding="utf-8")             # a broken pin never means "fine"
    with pytest.raises(tf.LinkError):
        tf.check_downloader(exe, pin)
    exe.unlink()
    with pytest.raises(tf.LinkError) as e:
        tf.check_downloader(exe, pin)
    assert e.value.code == "needs_component"


def run_link(tmp_path, capsys, exe, pin, fetch, title=""):
    src = tmp_path / "data" / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "transcriber.py").write_text(FAKE_RECORDER, encoding="utf-8")
    (src / "fetchlink.py").write_text(fetch, encoding="utf-8")
    rc = tf.main(["run", "--link", "https://youtu.be/abc", "--linkdl", str(exe), "--linkdl-pin", str(pin), "--langs", "en",
                  "--project-dir", str(tmp_path / "proj"), "--recorder", str(src / "transcriber.py"),
                  "--work", str(tmp_path / "work"), "--title", title])
    return rc, [json.loads(x) for x in capsys.readouterr().out.splitlines()]


def test_a_changed_downloader_stops_the_job_before_anything_runs(tmp_path, capsys):
    exe, pin = pinned(tmp_path)
    exe.write_bytes(b"something else")
    ran = tmp_path / "ran"
    rc, lines = run_link(tmp_path, capsys, exe, pin, f"open({str(ran)!r}, 'w')")
    assert rc == 1 and lines[-1]["stage"] == "error" and lines[-1]["code"] == "bad_component"
    assert not ran.exists() and not any((tmp_path / "work").iterdir())


def test_a_link_becomes_a_call_with_its_title_and_date_and_the_download_is_removed(tmp_path, capsys):
    pytest.importorskip("av")
    from test_transcribe_file_w15 import _wav
    sound = tmp_path / "sound.wav"
    _wav(sound)
    exe, pin = pinned(tmp_path)
    left = tmp_path / "work" / ("0" * 32)              # what a stopped job left
    left.mkdir(parents=True)
    fetch = ("import json, os, shutil, sys\n"
             f"assert os.environ['PN_YTDLP'] == {str(exe)!r}\n"
             f"f = os.path.join(sys.argv[2], 'media.m4a'); shutil.copy({str(sound)!r}, f)\n"
             "print(json.dumps({'stage': 'download', 'pct': 50.0}))\n"
             "print(json.dumps({'ok': True, 'file': f, 'title': 'Interview with Emily', 'date': '2026-12-01'}))\n")
    rc, lines = run_link(tmp_path, capsys, exe, pin, fetch)
    assert rc == 0, lines
    assert [x for x in lines if x["stage"] == "download"] == [{"stage": "download"}, {"stage": "download", "pct": 50.0}]
    md = Path(lines[-1]["md"])
    assert md.name == "2026-12-01-0000-interview-with-emily.md"
    assert "link https://youtu.be/abc 2026-12-01 00:00:00" in md.read_text(encoding="utf-8")
    assert not any((tmp_path / "work").iterdir()), "the download, the WAV and the stopped job's folder are gone"


def test_a_failed_link_passes_its_kind_and_leaves_no_call(tmp_path, capsys):
    exe, pin = pinned(tmp_path)
    rc, lines = run_link(tmp_path, capsys, exe, pin,
                         "import json; print(json.dumps({'ok': False, 'error': 'no route', 'code': 'network'}))")
    assert rc == 1 and lines[-1] == {"stage": "error", "error": "no route", "code": "network"}
    assert not (tmp_path / "proj").exists()


def test_the_downloader_gets_nothing_of_the_persons_setup_and_the_link_is_never_an_option(L):
    a = L.exe_args("yt-dlp.exe", "https://youtu.be/abc")
    assert a[-2:] == ["--", "https://youtu.be/abc"]
    assert {"--ignore-config", "--no-plugin-dirs", "--no-update", "--no-playlist", "--no-cache-dir"} <= set(a)


def test_progress_title_date_and_file_come_from_the_downloader(L, tmp_path, monkeypatch, capsys):
    fake_downloader(L, monkeypatch, "import json, os\n"
                    "f = os.path.abspath('media.m4a'); open(f, 'w').write('x')\n"
                    "assert os.path.samefile(os.environ['TEMP'], '.')\n"
                    "print('PN-PROGRESS 50.0 200.0'); print('PN-PROGRESS NA NA')\n"
                    "print('PN-INFO ' + json.dumps({'title': 'Demo', 'upload_date': '20261201', 'filepath': f}))")
    r = L.run("https://youtu.be/abc", tmp_path / "out")
    assert r["ok"] and (r["title"], r["date"]) == ("Demo", "2026-12-01") and Path(r["file"]).is_file()
    assert json.loads(capsys.readouterr().out) == {"stage": "download", "pct": 25.0}


@pytest.mark.parametrize("words,code", [
    ("Unable to download webpage: Failed to resolve 'www.youtube.com' ([Errno 11001] getaddrinfo failed)", "network"),
    ("Unable to download API page: ('Unable to connect to proxy', ...) No connection could be made because the target "
     "machine actively refused it; please report this issue on GitHub", "network"),
    ("Unsupported URL: https://example.com/", "unsupported"),
    ("[youtube] abc: Private video. Sign in if you've been granted access to this video", "sign_in"),
    ("[youtube] abc: Unable to extract player response; please report this issue on GitHub", "outdated"),
    ("something new", ""),
])
def test_a_failure_has_a_kind(L, tmp_path, monkeypatch, words, code):
    fake_downloader(L, monkeypatch, f"import sys; print({'ERROR: ' + words!r}, file=sys.stderr); sys.exit(1)")
    r = L.run("https://youtu.be/abc", tmp_path / "out")
    assert not r["ok"] and r["code"] == code and r["error"]


def test_a_downloader_that_gives_no_file_or_cannot_start_is_a_failure(L, tmp_path, monkeypatch):
    fake_downloader(L, monkeypatch, "pass")            # a live stream: yt-dlp skips it and exits with 0
    assert "no file" in L.run("https://youtu.be/abc", tmp_path / "out")["error"]
    monkeypatch.setattr(L, "exe_args", lambda exe, url: [str(tmp_path / "not-there.exe")])
    assert not L.run("https://youtu.be/abc", tmp_path / "out")["ok"]


def test_the_mac_way_is_unchanged_without_the_variable(L, tmp_path, monkeypatch):
    monkeypatch.delenv("PN_YTDLP", raising=False)
    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    assert L.run("https://youtu.be/abc", tmp_path)["error"] == "needs_component"
