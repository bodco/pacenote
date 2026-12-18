import json, re, glob
base = "win/app/"
en = json.load(open(base + "src/i18n/en.json", encoding="utf-8"))
uk = json.load(open(base + "src/i18n/uk.json", encoding="utf-8"))
print(len(en), len(uk), set(en) ^ set(uk))
ph = lambda s: sorted(re.findall(r"\{(\w+)\}", s))
print("placeholder mismatch", [k for k in en if ph(en[k]) != ph(uk[k])])
for f in glob.glob(base + "src/**/*", recursive=True) + glob.glob(base + "tests/*") + [base + "src-tauri/src/calls.rs"]:
    try:
        if "\u2014" in open(f, encoding="utf-8").read():
            print("EMDASH", f)
    except Exception:
        pass
used = set()
for f in glob.glob(base + "src/*.ts*"):
    used |= set(re.findall(r'\bt\(\s*"([\w.]+)"', open(f, encoding="utf-8").read()))
shared = set(json.load(open(base + "src/i18n/shared.json", encoding="utf-8")))
print("missing", [k for k in used if k not in en and k not in shared])
print("unused", [k for k in en if k not in used and not k.startswith(("call.state", "lang."))])
