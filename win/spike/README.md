# W2 spike: audio and transcription on Windows without a microphone

Branch `win/w2-spike`, not for main. Plan: Drive `work/Bodco/Pacenote/research/plan-pacenote-crossplatform.md`, block W2.
Results: Drive `work/Bodco/Pacenote/research/spike-windows-audio-<date>.md`.

Goal: show that sound -> transcript -> core works on Windows, and measure speed on this hardware, with a synthetic call
and the unchanged recorder (`recorder/src/transcriber.py`) and engine (`spikes/m0/livetips_m0`).

## Pieces

| File | What |
|---|---|
| `calls/call_en.json`, `calls/call_uk.json` | invented call scripts (Mike = me, Emily, David, Sarah = the other side) |
| `synth_call.py` | Piper TTS -> `out/<lang>/me.wav`, `them.wav`, `mix.wav`, `reference.json` (exact text and timing) |
| `audiocap_win.py` | Windows stand-in for `recorder/bin/audiocap`: same CLI and stdout format (float32 mono 16 kHz); sources mic, system (WASAPI loopback), file |
| `win_whisper.py` | faster-whisper behind the recorder's `Whisper` class (same decode rules, language detector) |
| `run_live.py` | runs the recorder live: me.wav as the microphone, them.wav played to an output and captured by loopback (or fed as a file) |
| `score.py` | WER per channel, line latency and ASR real-time factor from the recorder's timing file, speaker purity |
| `bench_asr.py` | offline per-phrase benchmark: faster-whisper sizes, openvino-genai, whisper.cpp |
| `run_engine.py` | the tips engine on the Windows transcript and on the exact script, fake provider, no network |
| `compat/fcntl.py` | spike-only shim: the core imports `fcntl` (POSIX), see the results doc |

Nothing in `recorder/` or `spikes/m0/` is edited: the recorder is copied into `.run/lt` and three things are swapped in
process (Whisper, the audiocap binary, SIGHUP).

## Run (PowerShell, from this folder)

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install numpy faster-whisper soundcard piper-tts jiwer sherpa-onnx webrtcvad-wheels pyyaml jsonschema anthropic pytest
.venv\Scripts\python synth_call.py calls\call_en.json --out out\en
.venv\Scripts\python run_live.py out\en --mode loopback --output "Jabra" --model small
.venv\Scripts\python score.py out\en\run-loopback-small
.venv\Scripts\python run_engine.py out\en\run-loopback-small
.venv\Scripts\python bench_asr.py --calls out\en out\uk --backend fw --models tiny base small medium large-v3-turbo
```

`--output` picks the playback and loopback device by part of its name; the default output can be a dead endpoint
(see the results doc). `--mode file` needs no sound device at all (CI path).
