"""PB-23, PB-278: the bundled user guides (PB-193, the source of Help > Ask about Pacenote) are written for the Prod
line and name its website, console and update feed. A build of another variant must not carry those hosts (bundle.sh
runs variant.py check right after and stops on any of them). This rewrites the copies inside the app only, the repo
docs stay as they are:
  - a URL of another variant whose key (console, appcast, api, ...) this variant also has becomes this variant's URL;
  - any other link to another variant's host keeps only its label;
  - a bare URL or host left becomes "the Pacenote website" (in the Ukrainian guide "сайт Pacenote").
Usage: python3 -I strip_foreign_hosts.py <variant id> <file> [<file> ...]   (prints what is left per file, exit 1 if any)
"""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import variant  # noqa: E402


def _label(path):
    return "сайт Pacenote" if "/uk/" in str(path).replace("\\", "/") else "the Pacenote website"


def url_map(vid, base=variant.DIR):
    """Other variants' URLs mapped to this variant's URL for the same key, longest first (only keys both have)."""
    mine = variant.load(vid, base)["urls"]
    out = {}
    for other in variant.ids(base):
        if other == vid:
            continue
        for k, u in variant.load(other, base)["urls"].items():
            if u and mine.get(k) and u.rstrip("/") != mine[k].rstrip("/"):
                out.setdefault(u.rstrip("/"), mine[k].rstrip("/"))
    return sorted(out.items(), key=lambda kv: -len(kv[0]))


def foreign_hosts(vid, base=variant.DIR):
    return sorted(val for k, val in variant.foreign(vid, base) if k == "host")


def strip(vid, text, path="", base=variant.DIR):
    label = _label(path)
    for old, new in url_map(vid, base):
        text = re.sub(re.escape(old) + r"(?![\w.-])", new, text)
    for h in foreign_hosts(vid, base):
        hp = re.escape(h)
        text = re.sub(r"\[([^\[\]\n]+)\]\(https?://" + hp + r"[^)]*\)", r"\1", text)
        text = re.sub(r"`?(?:github\.com/[\w-]+/)" + hp + r"`?", label, text)
        text = re.sub(r"`?https?://" + hp + r"[^\s)`]*`?", label, text)
        text = variant._pattern("host", h).sub(label, text)
    return text


def left(vid, text, base=variant.DIR):
    return sum(len(variant._pattern("host", h).findall(text)) for h in foreign_hosts(vid, base))


def main(argv):
    vid, files = argv[0], argv[1:]
    bad = 0
    for f in files:
        p = pathlib.Path(f)
        s = strip(vid, p.read_text(encoding="utf-8"), path=p)
        p.write_text(s, encoding="utf-8")
        n = left(vid, s)
        bad += n
        print("strip_foreign_hosts:", f, "left", n)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
