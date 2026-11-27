import json, sys
T = {"cold_ms", "index_build_ms", "label", "tag", "commit", "date", "seconds", "prep", "git", "ms"}


def strip(o):
    if isinstance(o, dict):
        return {k: strip(v) for k, v in o.items()
                if k not in T and not k.endswith("_ms") and "p50" not in k and "p95" not in k}
    if isinstance(o, list):
        return [strip(x) for x in o]
    return o


def diff(a, b, p=""):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k not in a or k not in b:
                out.append(p + "/" + k + " missing")
                continue
            out += diff(a[k], b[k], p + "/" + k)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(p + " len")
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, p + "[%d]" % i)
    elif a != b:
        out.append("%s: %s != %s" % (p, str(a)[:60], str(b)[:60]))
    return out


for v in "ABC":
    a = strip(json.load(open("bench/g0/results/%s-2026-11-25-s4r2.json" % v)))
    b = strip(json.load(open("bench/g0/results/%s-2026-11-26-pb53s2r5.json" % v)))
    d = diff(a, b)
    print(v, len(d))
    print("\n".join(d[:15]))
