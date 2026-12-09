import re, subprocess, sys
HDR = "func handleAction(_ d: [String: Any]) {"
def run(swift, js):
    i = swift.find(HDR); assert i >= 0
    s = i + len(HDR); e = swift.find("\n    }\n", s); body = swift[s:e]
    labels = []
    for m in re.finditer(r'^        case ((?:"[^"]*"\s*,\s*)*"[^"]*")\s*:', body, re.M):
        labels += re.findall(r'"([^"]*)"', m.group(1))
    dups = sorted(set(l for l in labels if labels.count(l) > 1))
    posted = set(re.findall(r"\bpost\('([^']+)'", js))
    orph = sorted(posted - set(labels) - set(["ready", "pref", "usage"]))
    return len(labels), dups, orph, sorted(posted)
def show(ref, p): return subprocess.check_output(["git", "show", ref + ":" + p]).decode("utf8")
sw = open("app/Sources/LiveTips/Prompter.swift", encoding="utf8").read()
js = open("app/Resources/tips/tips.js", encoding="utf8").read()
print("real", run(sw, js))
print("dup", run(sw.replace('case "ask-answer":', 'case "ask":'), js.replace("post('ask-answer'", "post('ask'"))[:3])
print("orphan", run(sw, js.replace("post('ask-answer'", "post('zz-new'"))[:3])
print("main", run(show("main", "app/Sources/LiveTips/Prompter.swift"), show("main", "app/Resources/tips/tips.js"))[:3])
