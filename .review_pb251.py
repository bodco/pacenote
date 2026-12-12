import sys, json, subprocess, difflib


def load(rev, v):
    out = subprocess.run(["git", "show", rev + ":spikes/m0/tests/golden/" + v + ".json"], capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)


a, b = load("main", "observer"), load("HEAD", "observer")
print(json.dumps(a["requests"][0], ensure_ascii=False)[:600])
for i, (x, y) in enumerate(zip(a["requests"], b["requests"])):
    sx, sy = json.dumps(x, ensure_ascii=False, sort_keys=True), json.dumps(y, ensure_ascii=False, sort_keys=True)
    if sx != sy:
        print("first differing request", i)
        for l in list(difflib.unified_diff(sx.split("\\n"), sy.split("\\n"), lineterm="", n=0))[:30]:
            print(l[:300])
        break
