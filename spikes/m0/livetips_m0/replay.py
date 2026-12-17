"""Replay a recorded call (transcript + timing) through the engine in real time.

Each line becomes available at the moment the recorder wrote it (`written` from
<stem>.md.timing.jsonl), so the ASR lag of the real call is part of the measurement.
The engine clock runs on the call's own timeline.

  python -m livetips_m0.replay --config my.json --md /path/<stem>.md --out runs/<run> [--minutes 30]
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from . import call_layout

from .cost import BudgetGuard
from .engine import Engine
from .prompt import PromptBuilder
from .providers import make_provider, FakeProvider
from .rules import Rules
from .secret_store import load_secret
from .transcript import load_call


def call_meta_from_md(md: Path, cfg: dict) -> dict:
    head = md.read_text(encoding="utf-8", errors="replace")[:1500]
    title = re.search(r"^# Live transcript:\s*(.+)$", head, re.M)
    proj = re.search(r"^- \S+:\s*([a-z0-9-]+)\s*$", head, re.M)
    meta = {"title": title.group(1).strip() if title else md.stem, "project": proj.group(1) if proj else "",
            "audience": cfg.get("audience", "auto"), "call_type": cfg.get("call_type", "auto"),
            "langs": cfg.get("langs", ["uk", "en"]), "me_label": cfg["me_label"], "them_label": cfg["them_label"],
            "name_aliases": cfg.get("name_aliases", []), "tips_lang": cfg.get("tips_lang", "uk"),
            "hiring_role": cfg.get("hiring_role", "") if cfg.get("call_type") == "interview" else "",
            "answer_any": cfg.get("answer_any", True), "codriver": cfg.get("codriver", True), "turn_tips": cfg.get("turn_tips", False),
            "proactive": cfg.get("proactive", False), "pm_projects": cfg.get("pm_projects", []),
            "participants": cfg.get("participants", [])}
    return meta


def call_context(cfg) -> str:
    """The call context block: the PM's note, the project's current state, `lt search` and `lt digest` for it. Two lt
    runs (timeouts 25 s and 10 s), and nothing of it needs the transcript: PB-174 builds it while the engine waits for
    the transcript file (live.run), not after the first line is there."""
    if not (cfg.get("call_context") or cfg.get("project_root")):
        return ""
    from .context import build as build_context
    return build_context(cfg.get("call_context", ""), cfg.get("project_root"), cfg.get("lt_cmd"))


def build_engine(cfg, md: Path, out: Path, clock, provider=None, context=None):
    """`context`: the call context block built already (live.run); None builds it here."""
    rules = Rules(Path(cfg["rules_dir"])) if cfg.get("rules_dir") else Rules()
    stem = md.name[:-3]
    base = md.parent / stem
    extra = call_context(cfg) if context is None else context
    if extra:
        (call_layout.sidecar(out / stem, ".app.context.md")).parent.mkdir(parents=True, exist_ok=True)
        (call_layout.sidecar(out / stem, ".app.context.md")).write_text(extra, encoding="utf-8")
    if cfg.get("edits_log"):
        # 0.9.4 (rules/learning.yaml > tip_rating): tips the PM rated down on two or more calls, as standing lessons
        from . import learning
        lessons = learning.tip_lessons(learning.load(Path(cfg["edits_log"])))
        if lessons:
            extra = (extra + "\n\n" + lessons).strip()
    prompt = PromptBuilder(rules, call_meta_from_md(md, cfg), brief_path=call_layout.sidecar(base, ".brief.md"),
                           facts_path=call_layout.sidecar(base, ".facts.json"), cards_path=call_layout.sidecar(base, ".cards.json"),
                           extra_context=extra)
    if provider is None:
        provider = make_provider(cfg, lambda name: load_secret(name, cfg.get("secrets_file")))
    b = cfg.get("budget", {})
    budget = BudgetGuard(b.get("ledger", "~/.livetips/spend.json"), b.get("call_soft_usd", 2.0),
                         b.get("call_hard_usd", 5.0), b.get("monthly_hard_usd", 100.0))
    cfg.setdefault("speakers_file", str(call_layout.sidecar(base, ".speakers.json")))
    # Pacenote 0.8: the commitments register (rules/commitments.yaml); live mode sets register_dir, a replay
    # writes nothing there unless its config asks for it.
    cfg.setdefault("call_file", str(md))
    eng = Engine(cfg=cfg, rules=rules, provider=provider, prompt=prompt, out_dir=out, stem=stem,
                 clock=clock, budget=budget)
    if cfg.get("call_kind"):
        seed_call_mode(eng)               # PB-250: the window shows the call type and its mode
    if cfg.get("speech_card", True):
        eng.speech_card(_brief_text(base))
    eng.set_agenda_items(_brief_text(base))
    if cfg.get("lookup_prewarm", True):
        eng.prewarm_lookup()          # 0.10.0 (Meeting Sheet, hardening): read the folders in the background now
    return eng, stem


def seed_call_mode(eng) -> None:
    """PB-250: an engine that joins a running call (a restart) keeps the call type of the call's last call_mode row (a
    pick in the window it never saw); a fresh call writes its first row."""
    last = None
    try:
        for ln in Path(eng.out_tips.path).read_text(encoding="utf-8", errors="replace").splitlines():
            if '"call_mode"' in ln:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("kind") == "call_mode":
                    last = r
    except OSError:
        pass
    if last is None:
        eng.emit_call_mode()
        return
    from . import call_mode
    kind = last.get("call_kind") if last.get("source") == "series" else ""
    eng.call_kind, eng.tips_mode, eng.mode_source = call_mode.resolve(kind, eng._mode_meta())


def planned_models(provider, models: dict) -> dict:
    """0.9.2 (audit 04.11: run.json said claude-haiku while every request went to gpt-6-luna): per role, the route
    and the model the provider sends a request to, not the Claude ids in the config."""
    out = {}
    for role, mid in (models or {}).items():
        if not mid:
            continue
        try:
            out[role] = provider.describe(mid)
        except Exception:  # noqa: BLE001  a test double without describe()
            out[role] = {"route": getattr(provider, "name", None), "model": mid}
    return out


def observed_models(llm_path: Path) -> dict:
    """Per role, {"<route> <model>": requests} from <stem>.app.llm.jsonl."""
    out: dict = {}
    try:
        rows = [json.loads(x) for x in llm_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return out
    for r in rows:
        role = r.get("role")
        if not role or role == "hedge_extra":
            continue
        k = ((r.get("route") or "") + " " + str(r.get("model") or "")).strip()
        out.setdefault(role, {})
        out[role][k] = out[role].get(k, 0) + 1
    return out


def run_info(provider, cfg: dict, **extra) -> dict:
    planned = planned_models(provider, cfg.get("models") or {})
    return dict(extra, models={r: d["model"] for r, d in planned.items()}, routes={r: d["route"] for r, d in planned.items()},
                config_models=cfg.get("models"))


def finish_run_info(out: Path, stem: str) -> dict:
    """Adds what really ran (from llm.jsonl) to run.json, and whether it matches the plan."""
    p = call_layout.sidecar(out / stem, ".app.run.json")
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    seen = observed_models(call_layout.sidecar(out / stem, ".app.llm.jsonl"))
    info["observed"] = seen
    planned = info.get("models") or {}
    info["models_match"] = all(set(k.split(" ")[-1] for k in seen.get(role, {})) <= {m}
                               for role, m in planned.items())
    p.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


def _brief_text(base: Path) -> str:
    p = call_layout.sidecar(base, ".brief.md")
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def select_lines(lines, minutes=None, start_min=0.0):
    """(the lines to replay sorted by when they were written, the replay start), or (None, None) for no lines.
    Older calls without timing get an estimated availability."""
    for ln in lines:
        if ln.written is None:
            ln.seg_end = ln.t_s + (ln.dur or 3.0)
            ln.written = ln.seg_end + 1.0
    lines.sort(key=lambda x: x.written)
    if not lines:
        return None, None
    t0 = lines[0].written + start_min * 60
    t_end = t0 + minutes * 60 if minutes else float("inf")
    return [ln for ln in lines if t0 <= ln.written <= t_end], t0


def set_path(cfg: dict, kv: str) -> None:
    """--set a.b=<json>: override one config value."""
    k, v = kv.split("=", 1)
    cur = cfg
    parts = k.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = json.loads(v)


def replay(cfg: dict, md: Path, out: Path, minutes=None, start_min=0.0, speed=1.0, provider=None, verbose=True,
           moved_on=False):
    sel, t0 = select_lines(load_call(md, cfg["me_label"]), minutes, start_min)
    if sel is None:
        raise SystemExit("no transcript lines in " + str(md))
    mono0 = time.monotonic()

    def clock():
        return t0 + (time.monotonic() - mono0) * speed

    out.mkdir(parents=True, exist_ok=True)
    # 0.9.2: a replay into a folder used before starts clean (the writers append; a rerun mixed with the old records)
    for kind in ("tips", "llm", "timing"):
        p = call_layout.sidecar(out / md.name[:-3], ".app." + kind + ".jsonl")
        if p.exists():
            p.write_text("", encoding="utf-8")
    eng, stem = build_engine(cfg, md, out, clock, provider)
    if moved_on:
        # PB-139 fix r1: --moved-on turns the late-tip "moved on" rule on for this replay only (off in rules/diet.yaml),
        # so its meaning checks land in the timing rows for python -m livetips_m0.moved_on_bench --timing
        eng.moved_on = dict(eng.moved_on, enabled=True)
    (call_layout.sidecar(out / stem, ".app.run.json")).write_text(json.dumps(run_info(
        eng.provider, cfg, md=md.name, variant=cfg.get("variant"), cache_ttl=cfg.get("cache_ttl"),
        direct_route=cfg.get("direct_route", True), speed=speed, start_min=start_min,
        minutes=minutes, lines=len(sel), moved_on=bool(eng.moved_on.get("enabled")), started=time.strftime("%Y-%m-%d %H:%M:%S")), ensure_ascii=False, indent=1), encoding="utf-8")
    step = 0.15 / speed                       # PB-174: the engine's tick, as the live loop's poll (0.15 s of call time)
    for ln in sel:
        while True:
            wait = (ln.written - t0) / speed - (time.monotonic() - mono0)
            if wait <= 0:
                break
            time.sleep(min(wait, step))
            eng.tick()
        eng.on_line(ln)
    eng.drain(90)
    span_s = (sel[-1].written - sel[0].written) if len(sel) > 1 else 0
    summary = {"lines": len(sel), "call_span_s": round(span_s, 1), "tips": len(eng.tips),
               "spent_usd": round(eng.budget.call_spent, 4) if eng.budget else None}
    (call_layout.sidecar(out / stem, ".app.summary.json")).write_text(json.dumps(summary, indent=1), encoding="utf-8")
    finish_run_info(out, stem)
    if verbose:
        print(json.dumps(summary))
    return eng


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--md", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--minutes", type=float)
    ap.add_argument("--start-min", type=float, default=0.0)
    ap.add_argument("--speed", type=float, default=1.0, help="1 = real time (required for latency numbers)")
    ap.add_argument("--set", action="append", default=[], help="override config: key=json, e.g. cache_ttl=\"5m\"")
    ap.add_argument("--moved-on", action="store_true",
                    help="PB-139: turn the late-tip moved-on rule on for this replay (measure it with moved_on_bench)")
    a = ap.parse_args(argv)
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    for kv in a.set:
        set_path(cfg, kv)
    replay(cfg, a.md, a.out, a.minutes, a.start_min, a.speed, moved_on=a.moved_on)
    return 0


if __name__ == "__main__":
    sys.exit(main())
