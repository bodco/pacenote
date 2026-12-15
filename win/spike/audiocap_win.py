"""W2 spike: a Windows stand-in for recorder/bin/audiocap (the Swift capture tool on the Mac).

Same contract as audiocap, so recorder/src/transcriber.py reads it unchanged:
  audiocap_win.py --source mic|system [--device default|builtin|uid:<id>]
    -> float32 mono 16 kHz little-endian PCM on stdout, until killed
  audiocap_win.py --list-inputs      -> one JSON line per input device
  audiocap_win.py --output-running   -> prints 1 or 0

Audio source is an abstraction (plan W2): mic | loopback | file.
  mic     the default (or chosen) WASAPI input
  system  WASAPI loopback of the default output device (what the call app plays)
  file    a WAV played in real time instead of the device; chosen per source with the environment:
          PN_AUDIO_FILE_MIC=<wav>, PN_AUDIO_FILE_SYSTEM=<wav> (or --file). PN_LOOPBACK_DEVICE=<part of a name> picks
          the output for system (default: the default output). After the file ends the stream goes on
          with silence, like a quiet microphone, so the recorder's stall watchdog sees a live device.

Diagnostics go to stderr (the recorder sends it to logs/audiocap-<source>.log).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np

SR = 16000
CHUNK = 1600          # 0.1 s, the size transcriber.Capture reads


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} audiocap_win: {msg}", file=sys.stderr, flush=True)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise SystemExit(f"{path}: only 16-bit WAV is supported")
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if rate != SR:
        x = np.arange(0, len(a), rate / SR)
        a = np.interp(x, np.arange(len(a)), a).astype(np.float32)
    return a


def emit(out, a: np.ndarray) -> None:
    out.write(a.astype("<f4").tobytes())
    out.flush()


def file_epoch() -> float | None:
    """PN_AUDIO_EPOCH_FILE: the wall time the file sources started, shared by all launches. A restarted capture (the
    recorder's stall watchdog, a device switch) resumes the file where a live device would be, not at 0."""
    p = os.environ.get("PN_AUDIO_EPOCH_FILE")
    if not p:
        return None
    path = Path(p)
    try:
        return float(path.read_text())
    except (OSError, ValueError):
        t = time.time()
        path.write_text(repr(t))
        return t


def run_file(path: Path, out) -> None:
    """Real-time pacing against the wall clock, so ASR lag is measured as in a live call."""
    a = read_wav(path)
    epoch = file_epoch()
    skip = int(max(0.0, time.time() - epoch) * SR) // CHUNK * CHUNK if epoch else 0
    log(f"file {path.name}: {len(a) / SR:.1f} s, starting at {skip / SR:.1f} s")
    t0, sent = time.perf_counter() - skip / SR, skip
    rng = np.random.default_rng(2)
    while True:
        # after the file: a quiet room (about -60 dBFS), not digital zeros, so the recorder's mic watchdog does not
        # restart the "device" at the end of the call
        silence = rng.normal(0, 0.001, CHUNK).astype(np.float32)
        chunk = a[sent:sent + CHUNK] if sent < len(a) else silence
        if len(chunk) < CHUNK:
            chunk = np.concatenate([chunk, silence[:CHUNK - len(chunk)]])
        emit(out, chunk)
        sent += CHUNK
        delay = t0 + sent / SR - time.perf_counter()
        if delay > 0:
            time.sleep(delay)


def _soundcard():
    import soundcard as sc  # WASAPI on Windows
    return sc


def pick_output(sc):
    """The output to capture: PN_LOOPBACK_DEVICE (part of the name) or the default one. Measured 04.12: a default
    Realtek "Speakers" endpoint with nothing in the jack is listed as active but its loopback is pure zeros, so the
    product must capture the device the call app plays to, not blindly the default."""
    want = os.environ.get("PN_LOOPBACK_DEVICE", "").lower()
    if want:
        for s in sc.all_speakers():
            if want in s.name.lower():
                return s
        log(f"no output matches {want!r}, using the default")
    return sc.default_speaker()


def pick_mic(sc, device: str):
    if device.startswith("uid:"):
        return sc.get_microphone(device[4:])
    return sc.default_microphone()


def run_device(source: str, device: str, out) -> None:
    sc = _soundcard()
    if source == "system":
        spk = pick_output(sc)
        dev = sc.get_microphone(spk.id, include_loopback=True)
        log(f"loopback of {spk.name}")
    else:
        dev = pick_mic(sc, device)
        log(f"mic {dev.name}")
    # Ask WASAPI for 16 kHz mono directly (shared mode converts); fall back to 48 kHz and decimate.
    for rate in (SR, 48000):
        try:
            with dev.recorder(samplerate=rate, channels=1, blocksize=rate // 10) as rec:
                log(f"capturing at {rate} Hz")
                while True:
                    data = rec.record(numframes=rate // 10)
                    a = data.reshape(-1).astype(np.float32) if data.ndim == 1 else data.mean(axis=1).astype(np.float32)
                    if rate != SR:
                        a = a[: len(a) - len(a) % 3].reshape(-1, 3).mean(axis=1)
                    emit(out, a)
        except (BrokenPipeError, OSError) as e:
            if isinstance(e, BrokenPipeError):
                return
            log(f"{rate} Hz failed: {e!r}")
        except Exception as e:  # noqa: BLE001
            log(f"{rate} Hz failed: {e!r}")
    raise SystemExit(2)


def list_inputs() -> int:
    sc = _soundcard()
    default = sc.default_microphone()
    for m in sc.all_microphones(include_loopback=False):
        print(json.dumps({"uid": m.id, "name": m.name, "default": m.id == default.id}, ensure_ascii=False))
    return 0


def output_running() -> int:
    """The Mac tool says whether the default output is running. WASAPI has no cheap equivalent here: a default output
    device that exists counts as running (the recorder only uses it to word a hint)."""
    try:
        print(1 if _soundcard().default_speaker() else 0)
    except Exception:  # noqa: BLE001
        print(0)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["mic", "system"])
    ap.add_argument("--device", default="default")
    ap.add_argument("--file", type=Path)
    ap.add_argument("--list-inputs", action="store_true")
    ap.add_argument("--output-running", action="store_true")
    a = ap.parse_args()
    if a.list_inputs:
        return list_inputs()
    if a.output_running:
        return output_running()
    if not a.source:
        ap.error("--source is required")
    out = sys.stdout.buffer
    f = a.file or os.environ.get("PN_AUDIO_FILE_" + a.source.upper())
    try:
        if f:
            run_file(Path(f), out)
        else:
            run_device(a.source, a.device, out)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
