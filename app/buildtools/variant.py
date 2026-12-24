#!/usr/bin/env python3
"""PB-23 (White-label W6): build variants for bundle.sh. One file per variant in app/variants/<id>.json.

  variant.py env <id>             shell assignments for bundle.sh (name, bundle id, default style, appcast, mark)
  variant.py plist <id>           the Info.plist PNVariant entry (the app reads it, BuildVariant.swift)
  variant.py check <id> <file>... exit 1 when a file holds another variant's host, key id, key or bundle id, or an
                                  Info.plist or InfoPlist.strings names the app with another variant's name
                                  (fields the variant lists in "shared" are allowed)
  variant.py validate             every variant file is complete and well formed
  variant.py name <strings> <name> set CFBundleName and CFBundleDisplayName in an InfoPlist.strings file
"""
import json
import plistlib
import pathlib
import re
import shlex
import sys
from urllib.parse import urlparse
from xml.sax.saxutils import escape

DIR = pathlib.Path(__file__).resolve().parent.parent / "variants"
URL_FIELDS = ["api", "console", "site", "website", "privacy", "terms", "appcast", "telemetry", "source"]
NOT_TOKENS = {"source"}          # a public repository on a shared host (github.com): a link, not an identity
REQUIRED_URLS = ["api", "console"]
STYLES = {"roadbook", "broadsheet", "volya", "daybook"}
SHAPES = {"route-p"}            # make_icon.swift draws these
SHAREABLE = {"name", "bundleID", "defaultStyle", "mark"}
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class VariantError(Exception):
    pass


def ids(base=DIR):
    return sorted(p.stem for p in pathlib.Path(base).glob("*.json"))


def load(vid, base=DIR):
    p = pathlib.Path(base) / f"{vid}.json"
    if not re.fullmatch(r"[a-z][a-z0-9-]*", vid or "") or not p.is_file():
        raise VariantError(f"unknown variant '{vid}' (known: {', '.join(ids(base))})")
    v = json.loads(p.read_text(encoding="utf-8"))
    validate(v, vid)
    return v


def validate(v, vid):
    def need(ok, what):
        if not ok:
            raise VariantError(f"{vid}: {what}")
    need(v.get("id") == vid, "id must match the file name")
    need(isinstance(v.get("name"), str) and v["name"].strip(), "name is empty")
    need(re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", v.get("bundleID", "")), "bundleID is not a reverse-DNS id")
    need(v.get("defaultStyle") in STYLES, f"defaultStyle must be one of {sorted(STYLES)}")
    m = v.get("mark") or {}
    need(m.get("shape") in SHAPES, f"mark.shape must be one of {sorted(SHAPES)}")
    for k in ("ink", "dot", "tileTop", "tileBottom"):
        need(HEX.match(m.get(k, "")), f"mark.{k} must be #RRGGBB")
    urls = v.get("urls") or {}
    need(set(urls) == set(URL_FIELDS), f"urls must have exactly {URL_FIELDS}")
    for k in URL_FIELDS:
        u = urls[k]
        need(isinstance(u, str), f"urls.{k} must be a string")
        if u:
            p = urlparse(u)
            need(p.scheme == "https" and p.hostname, f"urls.{k} must be an https URL or empty")
    for k in REQUIRED_URLS:
        need(urls[k], f"urls.{k} is required")
    need(isinstance(v.get("support", ""), str) and re.fullmatch(r"([^@\s?&,]+@[^@\s?&,]+\.[^@\s?&,]+)?", v.get("support", "")),
         "support must be an email address or empty")
    keys = v.get("entitlementKeys")
    need(isinstance(keys, dict) and keys and all(isinstance(a, str) and isinstance(b, str) and a and b for a, b in keys.items()),
         "entitlementKeys needs at least one kid and key")
    # PB-278: the small label on Home ("Dev"); empty for Prod. One short line, no control characters.
    badge = v.get("badge", "")
    need(isinstance(badge, str) and len(badge) <= 12 and badge == badge.strip() and badge.isprintable(),
         "badge must be a short single-line string (up to 12 characters) or empty")
    # PB-278: the bundle id of the old app whose settings a first launch of this variant may copy (the Dev line takes
    # over from the old Volya install that shared Prod's bundle id). Optional; never this variant's own id.
    if "carryFrom" in v:
        cf = v["carryFrom"]
        need(isinstance(cf, dict) and set(cf) == {"bundleID"}
             and re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", str(cf.get("bundleID", ""))) and cf["bundleID"] != v["bundleID"],
             "carryFrom must be a bundleID (reverse-DNS) other than this variant's own")
    # PB-278 (review round 1): with a work folder the data root was <work folder>/Tools/LiveTips for every build.
    # ownDataFolder true gives this variant <work folder>/Tools/<its support folder name> (Dev: LiveTips-dev); absent or
    # false keeps "LiveTips" (Prod and the own build, as before).
    if "ownDataFolder" in v:
        need(isinstance(v["ownDataFolder"], bool), "ownDataFolder must be true or false")
    # a carry-over copies the old data into this variant's own data folder, so it needs one
    need("carryFrom" not in v or v.get("ownDataFolder") is True, "carryFrom needs ownDataFolder true (the copied data needs its own folder)")
    shared = v.get("shared")
    need(isinstance(shared, list) and set(shared) <= SHAREABLE, f"shared may list only {sorted(SHAREABLE)}")


def tokens(v, skip=()):
    """What identifies a variant anywhere in the app: its hosts, entitlement key ids and keys, and (unless skipped) its
    bundle id. The name is checked only where it names the app (identity_names): "Pacenote" in a permission text or
    a comment is not an identity."""
    out = set()
    for k, u in v["urls"].items():
        if u and k not in NOT_TOKENS:
            out.add(("host", urlparse(u).hostname.lower()))
    for kid, key in v["entitlementKeys"].items():
        out.add(("kid", kid)); out.add(("key", key))
    if "bundleID" not in skip:
        out.add(("bundleID", v["bundleID"]))
    return out


def _pattern(kind, value):
    if kind == "host":   # a whole host: pacenote-api.x is not inside pacenote-volya-api.x or pacenote-api.x.evil.example
        return re.compile(r"(?<![\w.-])" + re.escape(value) + r"(?![\w-]|\.\w)", re.I)
    return re.compile(r"(?<![\w-])" + re.escape(value) + r"(?![\w-])")


def foreign(vid, base=DIR):
    """The tokens of every other variant this one must not contain (its own values and its shared fields excluded)."""
    v = load(vid, base)
    mine = tokens(v)
    out = set()
    for other in ids(base):
        if other != vid:
            out |= tokens(load(other, base), skip=set(v["shared"]))
    return out - mine


def foreign_names(vid, base=DIR):
    """Other variants' names this one must not carry in CFBundleName or CFBundleDisplayName."""
    v = load(vid, base)
    if "name" in v["shared"]:
        return set()
    return {load(o, base)["name"] for o in ids(base) if o != vid} - {v["name"]}


IDENTITY_KEYS = ("CFBundleName", "CFBundleDisplayName")


def identity_names(path, text):
    """The app names an Info.plist or InfoPlist.strings file sets (empty for any other file)."""
    name = pathlib.Path(path).name
    if name == "Info.plist":
        try:
            d = plistlib.loads(text.encode("utf-8"))
        except Exception:
            return [m.group(1) for k in IDENTITY_KEYS
                    for m in re.finditer(r"<key>" + k + r"</key>\s*<string>([^<]*)</string>", text)]
        return [d[k] for k in IDENTITY_KEYS if isinstance(d.get(k), str)]
    if name == "InfoPlist.strings":
        return re.findall(r'^"CFBundle(?:Display)?Name"\s*=\s*"([^"\n]*)";', text, flags=re.M)
    return []


def leaks(vid, text, base=DIR, path=""):
    # PB-278: the one place a variant may name another variant's bundle id is its own carryFromBundleID plist entry
    # (the carry-over source); the same id anywhere else, CFBundleIdentifier included, is still a leak.
    carry = load(vid, base).get("carryFrom", {}).get("bundleID")
    if carry:
        text = text.replace(f"<key>carryFromBundleID</key><string>{escape(carry)}</string>", "")
    out = sorted(f"{k} {val}" for k, val in foreign(vid, base) if _pattern(k, val).search(text))
    bad = foreign_names(vid, base)
    return out + sorted(f"name {n}" for n in identity_names(path, text) if n.strip() in bad)


def folder(bundle_id):
    """The Application Support folder of a bundle id (SupportFolder.name in LiveTipsCore)."""
    last = bundle_id.split(".")[-1]
    return "LiveTips" if last == "livetips" else "LiveTips-" + last


def validate_all(base=DIR):
    """Every file loads; variants with their own bundle id never share an Application Support folder, and two variants
    share a bundle id only when one of them lists it in shared (PB-278: Prod and Dev have separate ids)."""
    seen = {}
    owners = {}
    for vid in ids(base):
        v = load(vid, base)
        first = owners.setdefault(v["bundleID"], vid)
        if first != vid and "bundleID" not in v["shared"] and "bundleID" not in load(first, base)["shared"]:
            raise VariantError(f"{vid}: same bundle id {v['bundleID']} as {first}, and it is not listed in shared")
        f = folder(v["bundleID"])
        if f in seen and load(seen[f], base)["bundleID"] != v["bundleID"]:
            raise VariantError(f"{vid}: bundle id {v['bundleID']} lands in {seen[f]}'s folder {f}")
        seen.setdefault(f, vid)


def env(vid, base=DIR):
    v = load(vid, base)
    m = v["mark"]
    pairs = [("VARIANT_ID", vid), ("VARIANT_NAME", v["name"]), ("VARIANT_BUNDLE_ID", v["bundleID"]),
             ("VARIANT_STYLE", v["defaultStyle"]), ("VARIANT_APPCAST", v["urls"]["appcast"]),
             ("VARIANT_MARK", " ".join([m["shape"], m["ink"], m["dot"], m["tileTop"], m["tileBottom"]]))]
    return "\n".join(f"{k}={shlex.quote(val)}" for k, val in pairs) + "\n"


def plist(vid, base=DIR):
    v = load(vid, base)
    rows = [f"<key>id</key><string>{escape(vid)}</string>"]
    rows += [f"<key>{k}</key><string>{escape(v['urls'][k])}</string>" for k in URL_FIELDS if k != "appcast"]
    keys = "".join(f"<key>{escape(a)}</key><string>{escape(b)}</string>" for a, b in sorted(v["entitlementKeys"].items()))
    if v.get("badge"):          # PB-278: absent for Prod, so its Info.plist stays byte for byte as before
        rows.append(f"<key>badge</key><string>{escape(v['badge'])}</string>")
    if v.get("ownDataFolder"):  # absent for Prod: its Info.plist stays byte for byte as before
        rows.append(f"<key>dataFolder</key><string>{escape(folder(v['bundleID']))}</string>")
    if v.get("carryFrom"):
        rows.append(f"<key>carryFromBundleID</key><string>{escape(v['carryFrom']['bundleID'])}</string>")
    rows.append(f"<key>support</key><string>{escape(v.get('support', ''))}</string>")   # PB-178: not a URL, not an identity token
    rows.append(f"<key>entitlementKeys</key><dict>{keys}</dict>")
    return "<key>PNVariant</key><dict>" + "".join(rows) + "</dict>\n"


def rename(strings_text, name):
    """An InfoPlist.strings text with CFBundleName and CFBundleDisplayName set to the variant's name."""
    clean = name.replace("\\", "").replace('"', "").strip()
    if not clean:
        raise VariantError("the app name is empty")
    return re.sub(r'^("CFBundle(?:Display)?Name" = )"[^"\n]*";', lambda m: m.group(1) + '"' + clean + '";', strings_text, flags=re.M)


def main(argv):
    if len(argv) >= 3 and argv[0] == "name":
        p = pathlib.Path(argv[1])
        p.write_text(rename(p.read_text(encoding="utf-8"), argv[2]), encoding="utf-8")
    elif len(argv) >= 2 and argv[0] == "env":
        sys.stdout.write(env(argv[1]))
    elif len(argv) >= 2 and argv[0] == "plist":
        sys.stdout.write(plist(argv[1]))
    elif len(argv) >= 3 and argv[0] == "check":
        bad = 0
        for f in argv[2:]:
            for hit in leaks(argv[1], pathlib.Path(f).read_text(encoding="utf-8", errors="replace"), path=f):
                print(f"variant {argv[1]}: {f} holds {hit}", file=sys.stderr); bad += 1
        return 1 if bad else 0
    elif argv[:1] == ["validate"]:
        validate_all()
        for vid in ids():
            print(f"{vid}: ok")
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except VariantError as e:
        print(f"variant: {e}", file=sys.stderr)
        sys.exit(1)
