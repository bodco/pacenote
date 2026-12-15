"""Pretty-print bench_asr.py JSON lines: python fmt_bench.py < out/bench.jsonl"""
import sys, json
for l in sys.stdin:
    if not l.startswith("{"): continue
    r = json.loads(l)
    print(f"{r['backend']:4s} {r['model']:15s} {r['compute']:5s} chunk={r.get('chunk')} actx={r.get('audio_ctx')} {r['lang']} rtf={r['rtf']:.3f} p50={r['phrase_s_p50']}s p90={r['phrase_s_p90']}s wer={r['wer']:.3f}")
