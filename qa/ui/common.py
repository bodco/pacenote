"""Shared parts of the UI runs: the work folder, the local server's address, one line per case, page checks.

Work folder: PN_QA_DIR (default ~/.cache/pacenote-ui). It holds the database, made-up accounts, screenshots and
results; nothing of it belongs in git. The scripts refuse any server that is not on this computer.
"""
import base64, hashlib, hmac, json, os, pathlib, re, struct, sys, time, urllib.error, urllib.request

WORK = pathlib.Path(os.environ.get("PN_QA_DIR", pathlib.Path.home() / ".cache/pacenote-ui"))
API = os.environ.get("PN_QA_API", "http://127.0.0.1:8791")
CONSOLE = os.environ.get("PN_QA_CONSOLE", "http://localhost:8791")
for u in (API, CONSOLE):
    if not re.match(r"http://(127\.0\.0\.1|localhost):\d+$", u):
        raise SystemExit(f"{u}: the UI runs work only against a server on this computer")

# text a person must never see: a missing value, an unfilled template, a raw text key, a stack trace
BAD = re.compile(r"\bnull\b|\bundefined\b|\bNaN\b|\[object|\{\{|\{%|\*\*\w|Traceback|Internal Server Error|\bpwa\.[a-z]+\.[a-z]")
CHECK = """()=>{const w=document.documentElement,o=[];if(w.scrollWidth>w.clientWidth+1)o.push('page overflows sideways: '+w.scrollWidth+' > '+w.clientWidth);
for(const e of document.querySelectorAll('button,a,input,select,textarea')){const r=e.getBoundingClientRect();if(!r.width||e.type==='hidden'||!e.checkVisibility())continue;
 const n=(e.innerText||e.value||e.getAttribute('aria-label')||e.title||e.placeholder||(e.labels&&e.labels[0]&&e.labels[0].innerText)||(e.querySelector('img[alt],svg[aria-label],[aria-label]')?'x':'')||'').trim();
 if(!n)o.push('control without a name: '+e.outerHTML.slice(0,110));}
const h=[...document.querySelectorAll('h1')];if(h.length!==1)o.push('h1 count '+h.length+': '+h.map(e=>e.innerText).join(' | '));
const ids={};for(const e of document.querySelectorAll('[id]')){if(ids[e.id])o.push('duplicate id '+e.id);ids[e.id]=1}return o}"""


def chrome(pw):
    """Headless Chrome with an empty profile: the file in PN_QA_CHROME, else the installed Google Chrome."""
    exe = os.environ.get("PN_QA_CHROME")
    return pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch(channel="chrome")


def seed() -> dict:
    return json.loads((WORK / "seed.json").read_text())


def save_seed(d: dict) -> None:
    f = WORK / "seed.json"
    f.write_text(json.dumps(d)); f.chmod(0o600)


def mails() -> list[dict]:
    return [json.loads(x) for x in (WORK / "mails.jsonl").read_text().splitlines()]


def api(method: str, path: str, body=None, token: str | None = None):
    r = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(),
                               headers={"content-type": "application/json", **({"authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(r, timeout=15) as x:
            return x.status, json.loads(x.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:600]


def totp(secret: str) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    h = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    o = h[-1] & 15
    return "%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10**6)


def flat(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class Run:
    """Collects PASS / FAIL per case id. A failed case never stops the next one."""

    def __init__(self, name: str):
        self.name, self.rows, self.page, self.errors = name, [], None, []
        self.out = WORK / "out" / name
        self.out.mkdir(parents=True, exist_ok=True)

    def watch(self, page):
        self.page = page
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: self.errors.append("script error: " + str(e)[:200]))

    def look(self) -> list[str]:
        """What is visibly wrong on the open page."""
        text = self.page.inner_text("body")
        found = self.page.evaluate(CHECK) + ["text: " + flat(text[max(0, m.start() - 30):m.end() + 30]) for m in BAD.finditer(text)][:4] + self.errors
        self.errors = []
        return found

    def case(self, cid: str, title: str):
        def wrap(f):
            t = time.time()
            try:
                f(); result, note = "PASS", ""
            except Exception as e:  # noqa: BLE001 - a run reports every failure and goes on
                result, note = "FAIL", (str(e).split("\n")[0] or type(e).__name__)[:300]
            self.page.screenshot(path=str(self.out / f"{cid}.png"), full_page=True)
            self.rows.append({"id": cid, "title": title, "result": result, "note": note, "s": round(time.time() - t, 1)})
            print(f"{result}  {cid}  {title}" + (f"\n      {note}" if note else ""), flush=True)
            return f
        return wrap

    def finish(self) -> None:
        (self.out / "result.json").write_text(json.dumps(self.rows, indent=1))
        bad = [r for r in self.rows if r["result"] == "FAIL"]
        print(f"{self.name}: {len(self.rows)} cases, {len(bad)} failed. Screenshots: {self.out}")
        sys.exit(1 if bad else 0)


def again(press, page, pause=0):
    """Signs in; the server allows 10 sign-ins a minute from one address, so after a 429 it waits and tries once more."""
    seen = []
    note = lambda r: seen.append(r.status)  # noqa: E731
    page.on("response", note)
    press(); page.wait_for_timeout(pause or 300)
    page.remove_listener("response", note)
    if 429 in seen:
        page.wait_for_timeout(61000)
        press(); page.wait_for_timeout(pause or 300)
