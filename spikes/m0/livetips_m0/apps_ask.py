"""PB-162 T7 (docs/specs/PB-162-ai-routes-v1.md 5.1, 5.2, 5.5): the engine entry of `ask`, a question a client app
sends through /v1. Parse and dump of the request (the plaintext inside the seal), the outer envelope and the result;
the provider of an ask (the `prep` route and models, job name `ask`, a per-request recorder, no background probe); a
pure mapper from one completion and its recorder to the result. Library functions only: no CLI and no server link
until the call gate (T9) stands in front of every call, so no ask reaches a plan route before it (11.2).
Shared fixtures: Fixtures/pb162_ask_fixtures.json (CoreChecks aiRoutesPB162 reads the same file)."""
import copy
from typing import Callable, Optional

from . import routing as R

FALLBACK_MODES = ("chosen_only", "free_only", "chain")
ROLES = ("system", "user", "assistant")
KINDS = ("answer", "probe", "quota_pass")
RESULTS = ("answered", "out", "error", "refused")
REQUEST_FIELDS = ("token_id", "executor_id", "client_request_id", "issued_at", "reply_key", "job", "messages",
                  "max_output_tokens", "fallback", "routes", "proof")
# 5.6: the fields an ask is hashed on and the body its proof covers; never issued_at, reply_key or proof
ASK_FIELDS = ("job", "messages", "max_output_tokens", "fallback", "routes")
ENVELOPE_FIELDS = ("token_id", "executor_id", "sealed", "stream")
RESULT_FIELDS = ("ask_id", "status", "answer", "route", "attempts", "usage", "limits", "executor")
ATTEMPT_FIELDS = ("route", "kind", "result", "reason", "at", "paid")
# 6.2: the spend problems of 6.4 (T10), by the refused attempt's reason
SPEND_PROBLEMS = {"monthly_cap_reached": "Monthly cap reached", "app_ceiling_reached": "App ceiling reached"}


class AskInvalid(ValueError):
    """The JSON is not an ask of 5.1 or a result of 5.5; the message names the field, never its content."""


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise AskInvalid(what)


def _str(d: dict, k: str) -> str:
    _need(isinstance(d.get(k), str) and d[k] != "", k)
    return d[k]


def _keys(d, allowed, what: str) -> None:
    _need(isinstance(d, dict), what)
    extra = set(d) - set(allowed)
    _need(not extra, what + ": unknown field " + ",".join(sorted(extra)))


def parse_request(d) -> dict:
    """The plaintext of 5.1, checked; `fallback` defaults to free_only and `routes` to null (no narrowing)."""
    _keys(d, REQUEST_FIELDS, "request")
    out = {k: _str(d, k) for k in ("token_id", "executor_id", "client_request_id", "issued_at", "reply_key", "proof")}
    _need(d.get("job") == "ask", "job")
    msgs = d.get("messages")
    _need(isinstance(msgs, list) and msgs, "messages")
    for m in msgs:
        _keys(m, ("role", "content"), "messages")
        _need(m.get("role") in ROLES and isinstance(m.get("content"), str), "messages")
    n = d.get("max_output_tokens")
    _need(isinstance(n, int) and not isinstance(n, bool) and n > 0, "max_output_tokens")
    fb = d.get("fallback", {"mode": "free_only"})
    _keys(fb, ("mode",), "fallback")
    _need(fb.get("mode") in FALLBACK_MODES, "fallback.mode")
    routes = d.get("routes")
    _need(routes is None or (isinstance(routes, list) and all(r in R.ROUTES for r in routes)), "routes")
    out.update(job="ask", messages=copy.deepcopy(msgs), max_output_tokens=n, fallback={"mode": fb["mode"]},
               routes=list(routes) if routes is not None else None)
    return out


def dump_request(r: dict) -> dict:
    return {k: copy.deepcopy(r[k]) for k in REQUEST_FIELDS}


def ask_fields(r: dict) -> dict:
    return {k: copy.deepcopy(r[k]) for k in ASK_FIELDS}


def parse_envelope(d) -> dict:
    """The outer body of POST /v1/ai/asks, the part the server sees."""
    _keys(d, ENVELOPE_FIELDS, "envelope")
    out = {k: _str(d, k) for k in ("token_id", "executor_id", "sealed")}
    _need(isinstance(d.get("stream", False), bool), "stream")
    out["stream"] = d.get("stream", False)
    return out


def dump_envelope(e: dict) -> dict:
    return {k: e[k] for k in ENVELOPE_FIELDS}


def _num_or_null(v) -> bool:
    return v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))


def parse_result(d) -> dict:
    """The result of 5.5, checked. `limits.routes` is the object of GET /v1/ai/routes (6.1, T12) and passes through."""
    _keys(d, RESULT_FIELDS, "result")
    _str(d, "ask_id")
    _str(d, "status")
    a = d.get("answer")
    _need(a is None or (isinstance(a, dict) and set(a) == {"text", "finish"} and isinstance(a["text"], str)
                        and isinstance(a["finish"], str)), "answer")
    _need(a is not None or d["status"] != "answered", "answer")
    rt = d.get("route")
    _keys(rt, ("used", "model", "chosen"), "route")
    _need(all(rt.get(k) is None or isinstance(rt.get(k), str) for k in ("used", "model", "chosen")), "route")
    _need(isinstance(d.get("attempts"), list), "attempts")
    for e in d["attempts"]:
        _keys(e, ATTEMPT_FIELDS, "attempts")
        _need(set(e) == set(ATTEMPT_FIELDS) and e["route"] in R.ROUTES and e["kind"] in KINDS
              and e["result"] in RESULTS and (e["reason"] is None or isinstance(e["reason"], str))
              and isinstance(e["at"], str) and isinstance(e["paid"], bool), "attempts")
    u = d.get("usage")
    _keys(u, ("input_tokens", "output_tokens", "cost_usd", "billed"), "usage")
    _need(isinstance(u.get("input_tokens"), int) and isinstance(u.get("output_tokens"), int)
          and _num_or_null(u.get("cost_usd")) and isinstance(u.get("billed"), bool), "usage")
    lim = d.get("limits")
    _need(isinstance(lim, dict) and isinstance(lim.get("as_of"), str) and isinstance(lim.get("routes"), list), "limits")
    ex = d.get("executor")
    _keys(ex, ("id", "platform", "app_version"), "executor")
    return copy.deepcopy({k: d[k] for k in RESULT_FIELDS})


def dump_result(r: dict) -> dict:
    return {k: copy.deepcopy(r[k]) for k in RESULT_FIELDS}


def ask_provider(cfg: dict, secret_loader: Callable[[str], str], recorder: "R.CallRecorder", gate) -> "R.RoutedProvider":
    """5.2, 5.3: the provider of one ask. Job name `ask` (ledger rows, chain_allowed), the person's `prep` route and the
    `prep` OpenAI and Gemini models (job_model("ask") would give the general defaults); LT_AI_ROUTE is ignored (it
    names another job's way); no background probe and no hedged leg. T9: `gate` (ask_gate.AskGate, 6.3) is required and
    stands in front of every leg.complete."""
    if gate is None:
        raise ValueError("an ask needs its call gate (6.3)")
    ai = cfg.get("ai") or {}
    route = (ai.get("routes") or {}).get("prep")
    key = R._secret(secret_loader, cfg.get("api_key_env", "CLAUDE_API"))
    ws = cfg.get("workspace_id") or R._secret(secret_loader, cfg.get("workspace_id_env", ""))
    from .openai_provider import job_model
    from .gemini_provider import job_model as gemini_job_model
    from .cost import ProviderCaps
    legs = R.make_legs(key, ws, R.find_claude_cli(ai.get("claude_cli") or cfg.get("claude_cli")), 30.0,
                       R.CODE_TIMEOUT[False],
                       openai_model=job_model("prep", (ai.get("openai_models") or {}).get("prep")),
                       gemini_model=gemini_job_model("prep", (ai.get("gemini_models") or {}).get("prep")))
    import os
    return R.RoutedProvider("ask", route, legs, auto=bool(ai.get("auto", True)), state=R.RouteState(ai.get("state")),
                            background=False, caps=ProviderCaps.from_cfg(cfg),
                            gemini_fallback=bool(ai.get("gemini_fallback", False)) or os.environ.get("LT_GEMINI_FALLBACK") == "1",
                            chain=R.chain_from(ai.get("chain")) if "chain" in ai else R.chain_from(os.environ.get("LT_AI_CHAIN")),
                            recorder=recorder, gate=gate)


def _prompt(messages: list) -> tuple:
    system = [{"text": m["content"]} for m in messages if m["role"] == "system"]
    rest = [m for m in messages if m["role"] != "system"]
    if len(rest) == 1 and rest[0]["role"] == "user":
        return system, rest[0]["content"]
    return system, "\n\n".join(("User: " if m["role"] == "user" else "Assistant: ") + m["content"] for m in rest)


def run(req: dict, provider: "R.RoutedProvider", recorder: "R.CallRecorder", *, model: str, ask_id: str,
        limits: dict, executor: dict, cost_usd: Optional[float]) -> dict:
    """One ask through `provider` (built with `recorder`), mapped to the result of 5.5. The caller gives the ids, the
    limits (6.1, T12), the executor and the cost from the ledger (6.4, T10); the gate, the record, the queue and the
    seal are later tasks (T10, T11). T9: a provider without its call gate is refused; when the allowed routes are used
    up and the next route the app would use is a paid route the gate refused, the answer is the 6.2 problem
    paid_fallback_not_allowed (a dict with `type`) instead of a result."""
    if getattr(provider, "gate", None) is None:
        raise ValueError("an ask needs its call gate (6.3)")
    system, user = _prompt(req["messages"])
    c = provider.complete(model=model, system=system, user=user, max_tokens=req["max_output_tokens"], cache_ttl=None)
    ok = not c.error and bool(c.text)
    attempts = [dict(a) for a in recorder.attempts]
    book = getattr(provider.gate, "spend", None)

    def figures(route):
        try:
            return book.figures(route)
        except Exception:  # noqa: BLE001  an unreadable book leaves the numbers out, the problem stands
            return {"cap": None, "app_ceiling": None}

    if not ok and any(a["result"] == "refused" and a["reason"] == "executor_busy" for a in attempts):
        # T15 (4.4, 6.2): nothing answered and the local model was held by a call, a preparation or a Meeting Sheet
        # build; it answers once they end, so this comes before the problems that last longer (cap, paid fallback)
        return {"type": "executor_busy", "title": "Executor busy", "status": 503,
                "retry_after": getattr(provider.gate, "busy_retry_after", None), "attempts": attempts}
    if not ok:
        # T10 (6.2, 6.4): a key route refused for its cap or the app's ceiling is its own 429 problem
        spend = next(((a["reason"], a["route"]) for a in attempts if a["result"] == "refused"
                      and a["reason"] in SPEND_PROBLEMS), None)
        if spend is not None:
            why, route = spend
            fig = figures(route) if book is not None else {"cap": None, "app_ceiling": None}
            out = {"type": why, "title": SPEND_PROBLEMS[why], "status": 429, "attempts": attempts}
            out.update({"cap": fig["cap"]} if why == "monthly_cap_reached" else {"app_ceiling": fig["app_ceiling"]})
            return out
    if not ok and getattr(provider, "would_use", None):
        cap = figures(provider.would_use)["cap"] if book is not None else None
        # T12 (6.2): retry_at of the free routes, the earliest, from the routes object the caller gave as `limits`
        from .apps_routes import free_retry_at
        return {"type": "paid_fallback_not_allowed", "title": "Paid fallback not allowed", "status": 409,
                "would_use": provider.would_use, "cap": cap, "retry_at": free_retry_at(limits), "attempts": attempts}
    cut = (c.stop_reason or "") in ("max_tokens", "length") or bool(c.incomplete)
    return {"ask_id": ask_id,
            "status": "answered" if ok else "error",
            "answer": {"text": c.text, "finish": "length" if cut else "stop"} if ok else None,
            # route.used names the route that answered; with no answer it is null and attempts[] tells what was tried
            "route": {"used": (getattr(c, "route", None) or None) if ok else None, "model": (c.model or None) if ok else None,
                      "chosen": provider.preferred},
            "attempts": attempts,
            "usage": {"input_tokens": int(c.input_tokens or 0), "output_tokens": int(c.output_tokens or 0),
                      "cost_usd": cost_usd, "billed": any(a["paid"] and a["result"] != "refused" for a in attempts)},
            "limits": copy.deepcopy(limits), "executor": copy.deepcopy(executor)}
