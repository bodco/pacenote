"""One line translated on the PM's AI route (PB-30, D56), for the recorder's background translation.

The recorder runs `python -m livetips_m0.translate_text` and sends {"text", "src", "dst"} on stdin; the answer is one
JSON line {"text": "..."} on stdout. Text only, never audio. The route, the auto-switch and the spend ledger are the
app's own (routing.provider_from_env, job "translate"; LT_AI_ROUTE etc. come from the environment the app sets).
The text may go only to the AIs the PM allowed for live tips: the same chain and exclusions (background=True), and
nothing runs unless the recorder was launched with LT_TRANSLATE_ROUTE=1 (the app's per-call permission).
Exit code 1: no route answered, the recorder keeps the marked line. PB-337: stdout then holds one line
{"error": "<code>"} from the fixed set CODES (never the text, a key or an error message), so the recorder log can name the
cause. A route that is only the model on this Mac (LT_AI_ROUTE=local) never reaches an API: the command stops at once,
before any provider is built.
"""
import json
import os
import sys

NAMES = {"uk": "Ukrainian", "en": "English", "ru": "Russian", "pl": "Polish", "de": "German", "fr": "French"}
CODES = ("not_allowed", "local_only", "route_not_usable", "request_failed", "empty_answer", "bad_input", "other")
MODEL = "claude-haiku-5-5"      # the cheapest of the Claude models; LT_TRANSLATE_MODEL overrides it


class Refused(RuntimeError):
    """A failure with a code from CODES (the code is the only thing that leaves this command)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def translate(text: str, src: str, dst: str, provider=None) -> str:
    from .routing import chain_allowed, provider_from_env
    if provider is None and os.environ.get("LT_TRANSLATE_ROUTE") != "1":
        raise Refused("not_allowed", "translation through the AI route is not allowed for this call")
    if provider is None and os.environ.get("LT_AI_ROUTE", "").strip() == "local":
        # a project that allows only the model on this Mac: nothing here may go to an API (PB-337)
        raise Refused("local_only", "the route is the model on this Mac only: not usable for text of a call")
    prov = provider or provider_from_env("translate", timeout=12.0, background=True)
    if getattr(prov, "preferred", None) and not chain_allowed(prov.preferred, "tips"):
        raise Refused("route_not_usable", "the live tips route is not usable for text of a call: " + str(prov.preferred))
    s = "the language it is in" if src == "und" else NAMES.get(src, src)
    system = (f"Translate the user's text from {s} to {NAMES.get(dst, dst)}. Keep names, numbers and "
              "product terms as they are. Answer with the translation only, no quotes, no comments. "
              f"If the text is already in {NAMES.get(dst, dst)}, answer exactly SAME.")
    c = prov.complete(model=os.environ.get("LT_TRANSLATE_MODEL") or MODEL, system=[{"text": system}], user=text,
                      max_tokens=400, cache_ttl=None)
    if c.error:
        raise Refused("request_failed", "translation request failed: " + str(c.error)[:200])
    return c.text.strip()


def main() -> int:
    try:
        try:
            req = json.loads(sys.stdin.read())
            text, src, dst = str(req["text"]), str(req.get("src") or "und"), str(req.get("dst") or "uk")
        except Exception as e:  # noqa: BLE001
            raise Refused("bad_input") from e
        out = translate(text, src, dst)
    except Exception as e:  # noqa: BLE001
        code = e.code if isinstance(e, Refused) else "other"
        print(repr(e)[:200], file=sys.stderr)
        print(json.dumps({"error": code}))
        return 1
    if not out:
        print(json.dumps({"error": "empty_answer"}))
        return 1
    print(json.dumps({"text": out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
