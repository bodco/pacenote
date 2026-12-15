import json, subprocess, sys, tempfile, os, jsonschema
from livetips_m0.rules import Rules
v = jsonschema.Draft202012Validator(Rules().tip_schema)
d = tempfile.mkdtemp(); md = os.path.join(d, "call.md"); open(md, "w").write("")
tips = os.path.join(d, "call.app.tips.jsonl")
emit = "\n".join(json.dumps(x) for x in [
    {"kind": "thread_ref", "thread": "q1", "q": "Was Stripe in Phase 2?", "t": "10:00:01"},
    {"kind": "thread", "thread": "q1", "step": "q1", "event": "status", "status": "searching", "q": "Was Stripe in Phase 2?"},
    {"kind": "thread", "thread": "q1", "step": "q1", "event": "final", "answered": True, "short": "Yes", "say": "Yes.",
     "facts": ["f"], "sources": [{"ref": "a.md", "quote": "x"}]},
    {"kind": "thread", "thread": "q1", "step": "q2", "event": "clarify", "options": ["a", "b"]},
    {"kind": "thread", "thread": "q1", "step": "q3", "event": "final", "answered": False, "details": "looked in a"}]) + "\n"
r = subprocess.run([sys.executable, "../../recorder/bin/read_delta.py", md, "0", "--wait", "1", "--settle", "0",
                    "--tips", tips, "--emit-stdin"], input=emit, capture_output=True, text=True)
print(r.stdout.strip().splitlines()[-3:])
for p in (tips, tips.replace(".tips.", ".threads.")):
    for ln in open(p, encoding="utf-8"):
        o = json.loads(ln); errs = [e.message for e in v.iter_errors(o)]
        print(o.get("kind"), o.get("event"), o.get("status"), "OK" if not errs else errs)
