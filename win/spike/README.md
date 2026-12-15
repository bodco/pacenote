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
| `win_whisper.py` | faster-whisper behind the recorder's `Whisper` class (same decode rules, language detector); `run_live.py --asr fw` (default) |
| `win_whispercpp.py` | W3: whisper.cpp (pywhispercpp) behind the same class: adaptive encoder context per phrase (`audio_ctx` = phrase length + margin, 512..1500), temperature fallback, token cap, language detector; `run_live.py --asr wcpp`. pywhispercpp gives no `no_speech_prob`: a proxy from the silence markers, see the module docstring |
| `run_live.py` | runs the recorder live: me.wav as the microphone, them.wav played to an output and captured by loopback (or fed as a file); `--asr fw` or `--asr wcpp` picks the Whisper backend, a wcpp run goes to `run-<mode>-<model>-wcpp` |
| `score.py` | WER per channel, line latency and ASR real-time factor from the recorder's timing file, speaker purity |
| `bench_asr.py` | offline per-phrase benchmark: faster-whisper sizes, openvino-genai, whisper.cpp |
| `run_engine.py` | the tips engine on the Windows transcript and on the exact script, fake provider, no network |
| `compat/fcntl.py` | spike-only shim: the core imports `fcntl` (POSIX), see the results doc |

Nothing in `recorder/` or `spikes/m0/` is edited: the recorder is copied into `.run/lt` and three things are swapped in
process (Whisper, the audiocap binary, SIGHUP). `--asr` only changes which Whisper subclass is swapped in.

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

W3, whisper.cpp instead of faster-whisper:

```
.venv\Scripts\python -m pip install pywhispercpp
.venv\Scripts\python run_live.py out\en --mode file --asr wcpp --model small
.venv\Scripts\python run_live.py out\uk --mode loopback --output "Jabra" --asr wcpp --model small
.venv\Scripts\python score.py out\en\run-file-small-wcpp
```

The ggml model (`ggml-<model>.bin`) comes from `PN_WCPP_MODEL_DIR`, else `models\ggml` here, else the main checkout's
`~/code/Bodco/Pacenote/app/win/spike/models/ggml`; pywhispercpp downloads it only when none of them has the file.
`PN_WCPP_AUDIO_CTX` fixes the encoder context (1500 = the full window) instead of the adaptive one.

`--output` picks the playback and loopback device by part of its name; the default output can be a dead endpoint
(see the results doc). `--mode file` needs no sound device at all (CI path).
