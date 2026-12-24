"""PB-356 (P-22): before and after numbers for the speech model's thread cap and the recorder's priority on Windows.

Not a pytest test (no test_ prefix): a one-command measurement the gate or a person runs with the line's venv Python,
which has faster-whisper. It plays a WAV (16 kHz mono, any length) in real time: a feeder puts one segment on the queue
every seg_s seconds of wall time, as the call's segmenter does, and the decode loop takes them like the recorder does.

    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --wav <call.wav> --hub <data>/models --threads 0 --priority normal
    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --wav <call.wav> --hub <data>/models --threads cap --priority below
    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --wav <call.wav> --hub <data>/models --threads 3 --priority below

(<data> is the line's folder, for example C:/Users/<you>/AppData/Roaming/LiveTips-dev; --hub is its models folder, as sidecar.rs sets PACENOTE_WHISPER_HUB.) --langs uk,en (the default of a call)
runs the language detector on every segment before the decode, as the recorder does with two languages.
--deadline-s N stops after N seconds of wall time and still prints the numbers (stopped_early, segments_done,
behind_at_end_s), so a run that falls far behind is measured instead of killed by a time limit.

One command for the gate or a person, no WAV needed (Windows): it builds a synthetic reference call with the system's
text-to-speech (neutral invented text, no real call content, in a temp folder) and runs the three setups one after the
other, each in its own process, then prints their JSON lines and a summary line:

    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb356_measure.py --hub <data>/models --all

It takes about 3 x (300 s + model load), 16 to 22 minutes; --ref-s 120 gives a short run of about 7 to 9 minutes.

--threads 0 is main's behaviour (the library default, 4 threads in CTranslate2), cap is the call rule of this branch
(min(4, max(3, physical cores - 2))), 3 is what a 4-core PC gets. One JSON line goes to stdout with numbers only, never
text of the call. It starts no audiocap and no window: capture gaps and webview CPU need a live call.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import whisper_fw as FW  # noqa: E402

BELOW_NORMAL = 0x0000_4000
NORMAL = 0x0000_0020


def set_priority(which: str) -> str:
    """The recorder's priority class as call.rs gives it (below) or main's (normal). Windows only."""
    if sys.platform != "win32":
        return "n/a"
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.GetPriorityClass.argtypes = [ctypes.c_void_p]
    h = k32.GetCurrentProcess()
    k32.SetPriorityClass(h, BELOW_NORMAL if which == "below" else NORMAL)
    return hex(k32.GetPriorityClass(h))


def thread_count() -> int:
    """Threads of this process (Toolhelp32 on Windows, /proc elsewhere); -1 when unknown."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class TE32(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
                        ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", wintypes.LONG),
                        ("tpDeltaPri", wintypes.LONG), ("dwFlags", wintypes.DWORD)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k32.Thread32First.argtypes = [ctypes.c_void_p, ctypes.POINTER(TE32)]
        k32.Thread32Next.argtypes = [ctypes.c_void_p, ctypes.POINTER(TE32)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        snap = k32.CreateToolhelp32Snapshot(0x4, 0)   # TH32CS_SNAPTHREAD
        if not snap or snap == ctypes.c_void_p(-1).value:
            return -1
        e = TE32()
        e.dwSize = ctypes.sizeof(TE32)
        pid, n = os.getpid(), 0
        ok = k32.Thread32First(snap, ctypes.byref(e))
        while ok:
            n += 1 if e.th32OwnerProcessID == pid else 0
            ok = k32.Thread32Next(snap, ctypes.byref(e))
        k32.CloseHandle(snap)
        return n
    try:
        return len(os.listdir(f"/proc/{os.getpid()}/task"))
    except OSError:
        return -1


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != FW.SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit("the WAV must be 16 kHz mono 16-bit (ffmpeg -i in -ar 16000 -ac 1 out.wav)")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


REF_TEXT = (
    "Mike: Good morning, Emily. Let us go through the release plan for next week. "
    "Emily: Sure. The build is ready, the tests are green, and the documentation needs one more pass. "
    "Mike: What about the customer demo on Thursday? Do we have the slides and the sample data? "
    "Emily: The slides are done. The sample data is generated, so there is nothing private in it. "
    "Mike: Good. The main risk I see is the server migration, it could take longer than one day. "
    "Emily: Then we move the migration to Monday and keep Friday as a buffer. I will write it down as a decision. "
    "Mike: Agreed. One more thing, the support team asked for a short summary of the changes. "
    "Emily: I can send it tomorrow after lunch, with the list of fixed issues and the known limits. "
)

# The setups of the before and after table, in the order they run.
SETUPS = [("main", ["--threads", "0", "--priority", "normal"]),
          ("branch", ["--threads", "cap", "--priority", "below"]),
          ("four_core_pc", ["--threads", "3", "--priority", "below"])]


def tile_to(audio: np.ndarray, seconds: float) -> np.ndarray:
    """Repeat (or cut) the speech to exactly this many seconds, so every run plays the same reference call."""
    n = int(seconds * FW.SR)
    if len(audio) == 0:
        raise SystemExit("the text-to-speech output is empty")
    reps = -(-n // len(audio))
    return np.tile(audio, reps)[:n]


def write_wav(path: Path, audio: np.ndarray) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(FW.SR)
        w.writeframes((np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes())
    return path


def tts_command(text_file: Path, out: Path) -> list[str]:
    """Windows text-to-speech (System.Speech) straight to a 16 kHz mono 16-bit WAV."""
    ps = ("Add-Type -AssemblyName System.Speech; "
          "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
          "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
          f"$s.SetOutputToWaveFile('{out}', $f); "
          f"$s.Speak([System.IO.File]::ReadAllText('{text_file}')); $s.Dispose()")
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps]


def make_ref_wav(folder: Path, seconds: float) -> Path:
    """The synthetic reference call: REF_TEXT spoken by the system voice, repeated to `seconds`. Windows only."""
    if sys.platform != "win32":
        raise SystemExit("--wav is required off Windows (the reference call uses Windows text-to-speech)")
    txt, raw = folder / "ref.txt", folder / "ref-tts.wav"
    txt.write_text(REF_TEXT, encoding="utf-8")
    subprocess.run(tts_command(txt, raw), check=True, timeout=600)
    return write_wav(folder / "ref.wav", tile_to(check_speech(read_wav(raw)), seconds))


def check_speech(audio: np.ndarray) -> np.ndarray:
    """A silent or tiny reference would give flattering queue numbers: refuse it."""
    if len(audio) < 10 * FW.SR or float(np.sqrt(np.mean(audio ** 2))) < 0.01:
        raise SystemExit("the text-to-speech output is shorter than 10 s or silent: no valid reference call")
    return audio


def _child(argv: list[str]) -> str:
    """One setup in its own process, so threads, priority and CPU time of one run never leak into the next.
    A failed setup prints its error and gives an error row, so the other setups still run."""
    r = subprocess.run([sys.executable, str(Path(__file__).absolute()), *argv], capture_output=True, text=True)
    lines = r.stdout.strip().splitlines()
    if r.returncode != 0 or not lines:
        sys.stderr.write(r.stderr)
        return json.dumps({"error": f"exit {r.returncode}"})
    return lines[-1]


def run_all(a, rest: list[str]) -> int:
    with tempfile.TemporaryDirectory(prefix="pb356-") as tmp:
        wav = a.wav or str(make_ref_wav(Path(tmp), a.ref_s))
        # a run that falls far behind still ends and reports; a given file keeps the given limit (0 = none)
        deadline = a.deadline_s if (a.wav or a.deadline_s) else a.ref_s + 120.0
        rows = {}
        for name, setup in SETUPS:
            line = _child(["--wav", wav, *rest, *setup, "--deadline-s", str(deadline)])
            rows[name] = json.loads(line)
            print(json.dumps({"setup": name, **rows[name]}), flush=True)
    keys = ("cpu_threads", "cpu_pct_of_machine", "cpu_pct_of_one_core", "process_threads_peak", "queue_peak_segments",
            "queue_peak_s", "fell_behind", "behind_at_end_s", "lag_after_end_s")
    print(json.dumps({"summary": {n: {k: r.get(k) for k in keys} for n, r in rows.items()},
                      "reference": "file" if a.wav else f"synthetic text-to-speech, {a.ref_s:g} s"}))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default="", help="16 kHz mono WAV; with --all it may be left out (synthetic reference)")
    ap.add_argument("--all", action="store_true", help="run the three setups (main, branch, 4-core PC) one by one")
    ap.add_argument("--ref-s", type=float, default=300.0, help="length of the synthetic reference call for --all")
    ap.add_argument("--threads", default="cap", help="0 (library default, main), cap (this branch) or a number")
    ap.add_argument("--priority", choices=["normal", "below"], default="below")
    ap.add_argument("--repo", default="Systran/faster-whisper-small")
    ap.add_argument("--hub", default="", help="the model cache (default: asr_choice.hub_dir())")
    ap.add_argument("--langs", default="uk,en", help="the call's languages; more than one runs the detector too")
    ap.add_argument("--seg-s", type=float, default=6.0, help="segment length (the segmenter's normal soft cut)")
    ap.add_argument("--max-s", type=float, default=0.0, help="play only this many seconds (0 = the whole file)")
    ap.add_argument("--deadline-s", type=float, default=0.0,
                    help="stop after this many seconds of wall time and report what was done (0 = no limit); a run "
                         "that falls far behind then still gives its numbers instead of being killed")
    a = ap.parse_args(argv)
    if a.all:
        rest = ["--repo", a.repo, "--langs", a.langs, "--seg-s", str(a.seg_s), "--max-s", str(a.max_s)]
        return run_all(a, rest + (["--hub", a.hub] if a.hub else []))
    if not a.wav:
        ap.error("--wav is required without --all")

    prio = set_priority(a.priority)
    threads = FW.call_threads() if a.threads == "cap" else int(a.threads)
    hub = a.hub
    if not hub:
        import asr_choice as ASR
        hub = str(ASR.hub_dir())
    from faster_whisper import WhisperModel  # type: ignore
    model = WhisperModel(a.repo, device="cpu", compute_type="int8", cpu_threads=threads, download_root=hub,
                         local_files_only=True)   # threads passed raw: 0 here is main's behaviour
    shim = FW.Shim(model)
    langs = [x.strip() for x in a.langs.split(",") if x.strip()] or ["en"]
    FW.warm(shim, langs[0])

    audio = read_wav(Path(a.wav))
    if a.max_s > 0:
        audio = audio[: int(a.max_s * FW.SR)]
    step = int(a.seg_s * FW.SR)
    segs = [audio[i:i + step] for i in range(0, len(audio), step)]
    q: "queue.Queue[np.ndarray | None]" = queue.Queue()
    peak = {"n": 0, "s": 0.0}
    decode_s = [0.0]
    threads_seen = [0]
    done = {"n": 0, "audio_s": 0.0}
    stopped = False

    def feeder():
        t0 = time.perf_counter()
        for i, sg in enumerate(segs):
            due = t0 + (i + 1) * a.seg_s           # a segment exists only once its audio has been spoken
            time.sleep(max(0.0, due - time.perf_counter()))
            q.put(sg)
            n = q.qsize()
            if n > peak["n"]:
                peak["n"], peak["s"] = n, n * a.seg_s
        q.put(None)

    cpu0, wall0 = os.times(), time.perf_counter()
    th = threading.Thread(target=feeder, daemon=True)
    th.start()
    last_arrival_wall = wall0 + len(segs) * a.seg_s
    while True:
        sg = q.get()
        if sg is None:
            break
        t = time.perf_counter()
        lang = langs[0]
        if len(langs) > 1:          # the restricted detector: the most likely of the call's languages
            probs = shim.language_probs(sg)
            lang = max(langs, key=lambda x: probs.get(x, 0.0))
        shim.transcribe(sg, language=lang)
        decode_s[0] += time.perf_counter() - t
        threads_seen[0] = max(threads_seen[0], thread_count())
        done["n"] += 1
        done["audio_s"] += len(sg) / FW.SR
        if a.deadline_s > 0 and done["n"] < len(segs) and time.perf_counter() - wall0 >= a.deadline_s:
            stopped = True
            break
    wall1, cpu1 = time.perf_counter(), os.times()
    spoken_s = min(len(audio) / FW.SR, (wall1 - wall0))    # audio that had been spoken by the time the loop stopped
    audio_s = len(audio) / FW.SR
    cpu_s = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
    logical = os.cpu_count() or 1
    print(json.dumps({
        "threads_arg": a.threads, "langs": langs, "cpu_threads": threads, "physical_cores": FW.physical_cores(), "logical": logical,
        "priority": a.priority, "priority_class": prio, "process_threads_peak": threads_seen[0],
        "audio_s": round(audio_s, 1), "wall_s": round(wall1 - wall0, 1),
        "decode_per_audio_s": round(decode_s[0] / max(audio_s, 1e-9), 3),
        "queue_peak_segments": peak["n"], "queue_peak_s": round(peak["s"], 1),
        "lag_after_end_s": round(max(0.0, wall1 - last_arrival_wall), 1),
        "cpu_pct_of_machine": round(100.0 * cpu_s / max(wall1 - wall0, 1e-9) / logical, 1),
        "cpu_pct_of_one_core": round(100.0 * cpu_s / max(wall1 - wall0, 1e-9), 1),
        "fell_behind": peak["n"] > 1 or stopped,
        "stopped_early": stopped, "segments_done": done["n"], "segments_total": len(segs),
        "behind_at_end_s": round(max(0.0, spoken_s - done["audio_s"]), 1),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
