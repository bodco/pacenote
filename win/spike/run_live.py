"""W2 spike: a live call on Windows without a microphone, through the unchanged recorder (recorder/src/transcriber.py).

  python run_live.py out/en --mode loopback|file [--asr fw|wcpp] [--model small] [--slug portal] [--lang en]

What happens:
  1. recorder/ is copied into .run/lt (the recorder writes control/, state/, logs/ next to its src/, like the Mac's
     ~/work/Tools/LiveTips). config.json there: no tips window, no Ollama layer.
  2. In this process the recorder module is imported and only three things are swapped, nothing in recorder/ is edited:
     Whisper -> faster-whisper (win_whisper.py, --asr fw) or whisper.cpp (win_whispercpp.py, --asr wcpp),
     the audiocap binary -> audiocap_win.py, SIGHUP -> SIGBREAK.
  3. "me" (microphone) comes from me.wav in real time (file source).
     "them" (system audio): --mode loopback plays them.wav to the default speakers and the recorder captures it with
     WASAPI loopback, the real device path; --mode file feeds them.wav directly (CI path, no sound card needed).
  4. After the call length + tail the run touches control/stop; the recorder writes the transcript and its sidecars.
  5. Writes <run>/result.json: the transcript path and per-channel line counts. score.py does WER and latency.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
RUNTIME = HERE / ".run" / "lt"


def prepare_runtime(speakers: bool) -> Path:
    src = REPO / "recorder"
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME / "src", ignore_errors=True)
    (RUNTIME / "bin").mkdir(parents=True, exist_ok=True)
    shutil.copytree(src / "src", RUNTIME / "src")
    for d in ("control", "state", "logs"):
        shutil.rmtree(RUNTIME / d, ignore_errors=True)
    cfg = json.loads((src / "config.json").read_text(encoding="utf-8"))
    cfg.update({"prompter": False, "semantic_enabled": False, "speakers_enabled": speakers})
    (RUNTIME / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    return RUNTIME


def ensure_speaker_model(root: Path) -> bool:
    model = root / "models" / "wespeaker_en_voxceleb_resnet34_LM.onnx"
    if model.exists():
        return True
    try:
        import urllib.request
        sys.path.insert(0, str(root / "src"))
        import transcriber as T
        model.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(T.SPEAKER_MODEL_URL, model.with_suffix(".part"))
        model.with_suffix(".part").replace(model)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"speaker model not available: {e!r}", flush=True)
        return False


def wav_seconds(p: Path) -> float:
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / w.getframerate()


def play(path: Path, delay_s: float, stop: threading.Event) -> None:
    """Play them.wav to the default output device (what a call app does)."""
    import numpy as np
    import soundcard as sc
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    time.sleep(delay_s)
    sys.path.insert(0, str(HERE))
    from audiocap_win import pick_output
    spk = pick_output(sc)
    print(f"playing {path.name} on {spk.name}", flush=True)
    step = rate // 2
    with spk.player(samplerate=rate, channels=1) as p:
        for i in range(0, len(a), step):
            if stop.is_set():
                return
            p.play(a[i:i + step])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("call", type=Path, help="folder from synth_call.py (me.wav, them.wav, reference.json)")
    ap.add_argument("--mode", choices=["loopback", "file"], default="loopback")
    ap.add_argument("--model", default=os.environ.get("PN_WIN_MODEL", "small"))
    ap.add_argument("--asr", choices=["fw", "wcpp"], default=os.environ.get("PN_WIN_ASR", "fw"),
                    help="fw = faster-whisper (win_whisper.py), wcpp = whisper.cpp (win_whispercpp.py)")
    ap.add_argument("--slug", default="portal")
    ap.add_argument("--tail", type=float, default=12.0, help="seconds after the audio ends before stop")
    ap.add_argument("--no-speakers", action="store_true")
    ap.add_argument("--output", default=os.environ.get("PN_LOOPBACK_DEVICE", ""),
                    help="part of the output device name to play to and capture from (default: the default output)")
    ap.add_argument("--run", type=Path, help="run folder (default: <call>/run-<mode>-<model>[-wcpp])")
    a = ap.parse_args()

    call = a.call.resolve()
    ref = json.loads((call / "reference.json").read_text(encoding="utf-8"))
    lang = ref["lang"]
    suffix = "" if a.asr == "fw" else f"-{a.asr}"
    run = (a.run or call / f"run-{a.mode}-{a.model}{suffix}").resolve()
    shutil.rmtree(run, ignore_errors=True)
    project = run / "project"
    project.mkdir(parents=True)

    root = prepare_runtime(speakers=False)
    speakers = not a.no_speakers and ensure_speaker_model(root)
    if speakers:
        cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
        cfg["speakers_enabled"] = True
        (root / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")

    os.environ["PN_WIN_MODEL"] = a.model
    if a.output:
        os.environ["PN_LOOPBACK_DEVICE"] = a.output
    os.environ["PN_AUDIO_FILE_MIC"] = str(call / "me.wav")
    os.environ["PN_WCPP_LOG"] = str(run / "wcpp_calls.jsonl")   # whisper.cpp only: per-call attempts
    os.environ["PN_AUDIO_EPOCH_FILE"] = str(run / "audio_epoch.txt")   # restarts resume the files, see audiocap_win
    if a.mode == "file":
        os.environ["PN_AUDIO_FILE_SYSTEM"] = str(call / "them.wav")
    else:
        os.environ.pop("PN_AUDIO_FILE_SYSTEM", None)

    sys.path.insert(0, str(root / "src"))
    sys.path.insert(0, str(HERE))
    if os.name == "nt":
        sys.path.insert(0, str(HERE / "compat"))   # fcntl shim, see compat/fcntl.py
    import faulthandler
    faulthandler.dump_traceback_later(float(os.environ.get("PN_HANG_DUMP_S", "1800")), exit=False)
    import transcriber as T
    if a.asr == "wcpp":
        import win_whispercpp as asr_backend
    else:
        import win_whisper as asr_backend

    # --- the three swaps -------------------------------------------------------------------------------
    T.Whisper = asr_backend.make_whisper_class(T)
    if not hasattr(signal, "SIGHUP"):
        signal.SIGHUP = signal.SIGBREAK   # the recorder stops cleanly on a closed console window
    real_popen = subprocess.Popen
    capwin = str(HERE / "audiocap_win.py")

    class Popen(real_popen):   # audiocap -> audiocap_win.py, same arguments
        def __init__(self, args, *pa, **kw):
            if isinstance(args, (list, tuple)) and args and str(args[0]) == str(T.BIN):
                args = [sys.executable, capwin, *args[1:]]
                kw.pop("start_new_session", None)
            super().__init__(args, *pa, **kw)
    T.subprocess.Popen = Popen
    # ----------------------------------------------------------------------------------------------------

    dur = wav_seconds(call / "me.wav")
    stop_play = threading.Event()
    warm = float(os.environ.get("PN_WARMUP_S", "0"))

    def stopper() -> None:
        # wait until the recorder reports "recording", then let the call run
        st = T.STATE / "status.json"
        t0 = time.time()
        while time.time() - t0 < 600:
            try:
                if json.loads(st.read_text(encoding="utf-8")).get("state") == "recording":
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        print(f"recorder is recording after {time.time() - t0:.1f} s", flush=True)
        time.sleep(dur + a.tail)
        stop_play.set()
        T.CONTROL.mkdir(parents=True, exist_ok=True)
        (T.CONTROL / "stop").touch()
        print("stop sent", flush=True)

    threading.Thread(target=stopper, daemon=True).start()
    if a.mode == "loopback":
        # the mic file starts with the recorder's audiocap; start the speakers at the same moment
        def starter() -> None:
            st = T.STATE / "status.json"
            while True:
                try:
                    if json.loads(st.read_text(encoding="utf-8")).get("state") == "recording":
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(0.2)
            play(call / "them.wav", warm, stop_play)
        threading.Thread(target=starter, daemon=True).start()

    sys.argv = ["transcriber.py", "--project-dir", str(project), "--title", ref["title"], "--slug", a.slug,
                "--me-lang", lang, "--langs", lang]
    t0 = time.time()
    code = T.main()
    wall = time.time() - t0

    mds = sorted(p for p in (project / "live").rglob("*.md") if not p.name.endswith(".named.md"))
    result = {"mode": a.mode, "asr": a.asr, "model": a.model, "lang": lang, "exit": code, "wall_s": round(wall, 1),
              "audio_s": round(dur, 1), "transcripts": [str(p) for p in mds], "runtime": str(root)}
    (run / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
