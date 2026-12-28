"""The person's app settings for a client without Swift (the Windows client, W15; parity H2, H3, B9, B13, H9).

One schema for every client: rules/settings.schema.json (the Mac's AppConfig names). The file is <support>/settings.json;
a missing file, a missing key or a wrong value reads as the schema's default, so an older or hand-edited file never
breaks a call. Writes go through `set_values`, which keeps only valid values and writes the whole file atomically.

  python -m livetips_m0.app_settings get                   -> {"ok": true, "settings": {...}}
  python -m livetips_m0.app_settings set   (stdin: patch)  -> {"ok": true, "settings": {...}, "rejected": [...]}
  python -m livetips_m0.app_settings sidecar               -> {"ok": true, "sidecar": {...}}  (the tips engine's part)
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "rules" / "settings.schema.json"


def support_dir() -> Path:
    if os.environ.get("LT_SUPPORT_DIR"):
        return Path(os.environ["LT_SUPPORT_DIR"]).expanduser()
    return Path.home() / "Library/Application Support/LiveTips"


def settings_path() -> Path:
    return support_dir() / "settings.json"


def schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _valid(v, s: dict) -> bool:
    t = s.get("type")
    if v is None and "default" in s and s["default"] is None:
        return True                     # a setting whose default is "not set yet" (analysisAuto) may stay unset
    if t == "boolean" and not isinstance(v, bool):
        return False
    if t == "string":
        if not isinstance(v, str):
            return False
        if "maxLength" in s and len(v) > s["maxLength"]:
            return False
        if "pattern" in s and not re.fullmatch(s["pattern"], v):
            return False
    if t == "number":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if "minimum" in s and v < s["minimum"]:
            return False
        if "maximum" in s and v > s["maximum"]:
            return False
    if t == "array":
        if not isinstance(v, list) or len(v) > s.get("maxItems", 1000):
            return False
        return all(_valid(x, s.get("items", {})) for x in v)
    if "enum" in s and v not in s["enum"]:
        return False
    return True


def defaults(s: dict | None = None) -> dict:
    s = s or schema()
    out = {}
    for k, p in s.get("properties", {}).items():
        out[k] = defaults(p) if p.get("type") == "object" else copy.deepcopy(p.get("default"))
    return out


def clean(raw, s: dict | None = None, path: str = "", rejected: list | None = None) -> dict:
    """Every key of the schema, the stored value where it is valid, else the default; unknown keys are kept as they are
    (a newer client may have written them)."""
    s = s or schema()
    raw = raw if isinstance(raw, dict) else {}
    out = {k: v for k, v in raw.items() if k not in s.get("properties", {})}
    for k, p in s.get("properties", {}).items():
        name = path + k
        if p.get("type") == "object":
            out[k] = clean(raw.get(k), p, name + ".", rejected)
        elif k in raw and _valid(raw[k], p):
            out[k] = copy.deepcopy(raw[k])
        else:
            if k in raw and rejected is not None:
                rejected.append(name)
            out[k] = copy.deepcopy(p.get("default"))
    return out


# PB-449: the styles a line may open in (AppConfig.buildStyles); the shell gives its line's one in PN_DEFAULT_STYLE
BUILD_STYLES = ("roadbook", "broadsheet", "volya", "daybook")


def build_default() -> str:
    """The line's default style (app/variants > defaultStyle, baked into the shell): Daybook for the Dev line."""
    v = os.environ.get("PN_DEFAULT_STYLE", "")
    return v if v in BUILD_STYLES else "broadsheet"


def resolved_style(stored, pass_done: bool, build_default: str, volya_pass_done: bool = True,
                   daybook_pass_done: bool = True) -> str:
    """AppConfig.resolvedStyle, line for line: no style and "classic" take the build default; once per config
    Roadbook moves to the build default; the Volya build moves its old defaults to Volya once; the Daybook build
    (owner 24.12, the Dev line) moves Volya, and the defaults before it when the Volya pass never ran, once."""
    if stored is None or stored == "classic":
        return build_default
    if not pass_done and stored == "roadbook":
        return build_default
    if not volya_pass_done and build_default == "volya" and stored in ("roadbook", "broadsheet"):
        return build_default
    if not daybook_pass_done and build_default == "daybook" and (
            stored == "volya" or (not volya_pass_done and stored in ("roadbook", "broadsheet"))):
        return build_default
    return stored


def style_pass(raw: dict, default: str | None = None) -> dict:
    """The style a stored file ends on, with both passes marked done. Windows never ran the Mac's PB-152 Roadbook
    pass (its default was always Broadsheet), so that one counts as done; a Windows file has no Volya pass, so on the
    Dev line its old default (Broadsheet) moves to Daybook once. Classic stays readable as before (not moved). A style
    that is not in the schema is the line's default."""
    out = dict(raw)
    default = default or build_default()
    st = raw.get("appearanceStyle")
    known = schema()["properties"]["appearanceStyle"]["enum"]
    if st != "classic":
        out["appearanceStyle"] = resolved_style(st if st in known else None, True, default,
                                                raw.get("appearanceStyleVolyaPass") is True,
                                                raw.get("appearanceStyleDaybookPass") is True)
    out["appearanceStyleVolyaPass"] = True
    out["appearanceStyleDaybookPass"] = True
    return out


def _raw(p) -> dict:
    try:
        raw = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return raw if isinstance(raw, dict) else {}


def load(path: Path | None = None) -> dict:
    return clean(style_pass(_raw(path or settings_path())))


def _write(p: Path, st: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def settle(path: Path | None = None) -> dict:
    """load, and the style pass written once (PB-449): the tips window reads the file itself, so it must say the style
    the main window shows."""
    p = Path(path or settings_path())
    raw = _raw(p)
    st = clean(style_pass(raw))
    if raw.get("appearanceStyleDaybookPass") is not True or raw.get("appearanceStyle") != st["appearanceStyle"]:
        try:
            _write(p, st)
        except OSError:
            pass                        # a read-only folder: the style is still right in this answer
    return st


def _merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        out[k] = _merge(base.get(k, {}) if isinstance(base.get(k), dict) else {}, v) if isinstance(v, dict) else v
    return out


def set_values(patch: dict, path: Path | None = None) -> tuple[dict, list]:
    """Applies a patch (nested objects merge); a wrong value is refused and named, the old value stays."""
    p = Path(path or settings_path())
    before = load(p)
    rejected: list = []
    after = clean(_merge(before, patch if isinstance(patch, dict) else {}), rejected=rejected)
    for name in rejected:  # a refused value keeps the old one, not the default
        node_a, node_b, keys = after, before, name.split(".")
        for key in keys[:-1]:
            node_a, node_b = node_a[key], node_b[key]
        node_a[keys[-1]] = copy.deepcopy(node_b[keys[-1]])
    _write(p, after)
    write_core_config(after, p.parent / "config.json")
    return after, rejected


def write_core_config(st: dict, path: Path) -> bool:
    """The recorder's own config.json gets the values it reads (LocalAI.writeCoreConfig on the Mac): speakers by voice,
    Local AI and the person's other names. Only an existing file is changed."""
    try:
        core = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(core, dict):
        return False
    core["semantic_enabled"] = st["localAI"]["enabled"]
    core["speakers_enabled"] = st["speakersEnabled"]
    if st["nameAliases"]:
        core["name_aliases"] = st["nameAliases"]
    else:
        core.pop("name_aliases", None)
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(core, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return True


def sidecar(st: dict | None = None) -> dict:
    """The tips engine's part of sidecar-config.json, as CallEngine.startSidecar builds it from AppConfig."""
    st = st or load()
    a, b = st["callAgent"], st["budget"]
    return {
        "tip_frequency": st["tipFrequency"],
        "agreement_check": st["agreementCheck"],
        "hedge": {"enabled": st["hedgeEnabled"]},
        "answer_any": st["answerAny"],
        "name_aliases": st["nameAliases"],
        "thread_web": st["threadWeb"],
        "local_ai": st["localAI"]["enabled"],
        "agent": {"enabled": a["enabled"], "tools": a["tools"], "model": a["model"], "max_usd_per_call": a["maxUSDPerCall"],
                  "proactive": a["proactive"], "proactive_usd_per_call": a["proactiveUSDPerCall"]},
        "budget_usd": {"call_soft_usd": b["callSoftUSD"], "call_hard_usd": b["callHardUSD"], "monthly_hard_usd": b["monthlyHardUSD"]},
        "edits_log": str(support_dir() / "edits.jsonl"),
        # F8 (ProviderLimits.caps): the monthly limits the engine enforces, the set ones only
        "provider_caps": provider_caps(st),
    }


def provider_caps(st: dict | None = None) -> dict:
    """{"claude": usd, ...} for the providers with a monthly limit above 0 (sidecar provider_caps, LT_PROVIDER_CAPS)."""
    st = st or load()
    pb = st.get("providerBudgets") or {}
    return {p: float(pb[p]["monthlyUSD"]) for p in ("claude", "openai", "gemini")
            if isinstance(pb.get(p), dict) and float(pb[p].get("monthlyUSD") or 0) > 0}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    op = argv[0] if argv else "get"
    try:
        if op == "get":
            print(json.dumps({"ok": True, "settings": settle()}, ensure_ascii=False))
        elif op == "set":
            st, rejected = set_values(json.loads(sys.stdin.read() or "{}"))
            print(json.dumps({"ok": True, "settings": st, "rejected": rejected}, ensure_ascii=False))
        elif op == "sidecar":
            print(json.dumps({"ok": True, "sidecar": sidecar()}, ensure_ascii=False))
        else:
            print(json.dumps({"ok": False, "error": f"unknown op {op}"}))
            return 2
        return 0
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
