"""PB-130 T31 (fix round 9): Continue call passes every start gate a normal start passes.

Continue call does not go through AppDelegate.launch: it starts the recorder through CallEngine.continueCall and
begin(resume:). A gate added to the normal start (main has PB-99 "a start is running", PB-131 "the update holds the
start" and PB-145 "the meeting's call runs in another app" on top of the module, sign-in and base set checks) is then
silently skipped by Continue. This check reads the Swift sources: every known gate the start path of MenuBar.swift
uses (launch and the helpers main split it into) must also be used on the Continue path (AppDelegate.continueCall,
CallEngine.continueCall). It fails on a merged tree until Continue is wired to the new gates (spec, merge note of
fix round 9)."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "app/Sources/LiveTips"

# the gate tokens of a normal start and what each one refuses
GATES = {
    'ModuleGate.allow("live_tips")': "the live tips module is closed",
    "gatedToSignIn()": "no account or the required two-factor setup",
    "readiness()": "the base set is missing (or transcript only)",
    "CallStartState.shared.starting": "PB-99: a start from Home or Get ready is running",
    "holdStart()": "PB-131: the background update holds the start",
    "MeetingCallLock.acquire": "PB-145: the meeting's call runs in another app",
}
START_FUNCS = ("launch", "launchRefusal", "launchChecked")


def body(text: str, name: str) -> str:
    """The text of every `func name(` body in the file ('' when none), by brace counting outside string literals."""
    out = []
    for m in re.finditer(rf'\bfunc {re.escape(name)}\(', text):
        i = text.index("{", m.end())
        depth, j, in_str = 0, i, False
        while j < len(text):
            c = text[j]
            if in_str:
                if c == "\\":
                    j += 1
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(text[i:j + 1])
    return "\n".join(out)


def missing_on_continue(menu_bar: str, engine_continue: str) -> list:
    start = "\n".join(body(menu_bar, f) for f in START_FUNCS)
    cont = body(menu_bar, "continueCall") + "\n" + body(engine_continue, "continueCall")
    assert "func launch(" in menu_bar and cont.strip(), "the start or the Continue path was not found"
    return [f"{g} ({why})" for g, why in GATES.items() if g in start and g not in cont]


def test_continue_passes_every_gate_of_a_normal_start():
    menu = (SRC / "MenuBar.swift").read_text()
    start = "\n".join(body(menu, f) for f in START_FUNCS)
    for g in ('ModuleGate.allow("live_tips")', "gatedToSignIn()", "readiness()"):
        assert g in start, f"the start path was not read in full ({g} not found): the check would pass on nothing"
    miss = missing_on_continue(menu, (SRC / "CallEngineContinue.swift").read_text())
    assert not miss, "Continue call skips start gates of a normal start: " + "; ".join(miss)


# T30 glue (fix round 9): the app uses the open part rule at every place that can remove the state or end a part
GLUE = {
    "offerEnds": ["mayRemove(", "continuedPartOpen("],
    "continueOffer": ["continuedPartOpen("],
    "continueCall": ["continuedPartOpen("],
    "orphanPartEnded": ["orphanFinishNeeded("],
    "continueAtLaunch": ["atLaunch(", "partOpen("],
    "partEnded": ["continuing = nil"],
}


def glue_missing(text: str) -> list:
    out = [f"{f}: {t}" for f, toks in GLUE.items() for t in toks if t not in body(text, f)]
    b = body(text, "continueOffer")
    if "continuedPartOpen(" in b and "expired(" in b and b.index("continuedPartOpen(") > b.index("expired("):
        out.append("continueOffer: the open part check comes after the expiry cleanup")
    return out


def test_open_part_rule_is_used_by_the_glue():
    miss = glue_missing((SRC / "CallEngineContinue.swift").read_text())
    assert not miss, "the open part rule is not applied: " + "; ".join(miss)


def test_the_glue_check_fails_on_the_round_8_code():
    """The round 8 glue (expiry and launch cleanups with no open part check) fails the check."""
    old = '''
    @MainActor func offerEnds(_ why: AutoAddRelease.RemoveReason) {
        var state = loadResumable()
        let run = AutoAddRelease.onRemove(reason: why, entries: &entries, state: &state)
        saveResumable(nil)
    }
    @MainActor func continueOffer(page: String? = nil, cleanup: Bool = true) -> ResumableCall.Offer? {
        if live { return nil }
        if s.expired(now: now) { if cleanup { offerEnds(.expired) }; return nil }
    }
    @MainActor func continueCall(signInRequired: () -> Bool, onReady: @escaping (EngineStatus) -> Void) -> String? {
        guard !isRunning, sidecar?.isRunning != true, loadRebuilds()[s.file] == nil else { return nil }
    }
    @MainActor func partEnded(file: String?, resume: ResumableCall?, accepted: Int?, apiAllowed: Bool) -> ResumableCall? {
        continueStarting = nil
    }
    @MainActor func orphanPartEnded(file: String, status st: EngineStatus, apiAllowed: Bool, statusWritten: Date?) {
        let prev = loadResumable()
    }
    @MainActor func continueAtLaunch() {
        let ok = ResumableCall.restore(loadResumable(), now: Date(), transcriptExists: { _ in true }, projectKnown: { _ in true })
        if ok == nil { offerEnds(.launchCleanup) }
    }
    '''
    miss = glue_missing(old)
    assert {m.split(":")[0] for m in miss} == set(GLUE), miss


def test_the_check_catches_main_gates_missing_on_continue():
    """main's split of launch (PB-99, PB-131, PB-145) with this branch's Continue path: the three new gates are named."""
    main_like = '''
    func launch(_ model: StartCallModel, openMeeting: Bool = true) -> String? {
        if CallStartState.shared.starting != nil { return L("call.starting") }
        if let e = launchRefusal(model) { return e }
        return launchChecked(model, openMeeting: openMeeting, preflighted: false)
    }
    private func launchRefusal(_ model: StartCallModel) -> String? {
        guard ModuleGate.allow("live_tips") else { return L("lock.callClosed") }
        if gatedToSignIn() { return L("gate.title") }
        if let hold = ComponentRefresher.shared.holdStart() { return hold }
        let verdict = CallEngine.shared.readiness()
        return nil
    }
    private func launchChecked(_ model: StartCallModel, openMeeting: Bool, preflighted: Bool) -> String? {
        switch MeetingCallLock.acquire(key: key, holder: L("app.name")) { case .success: break; case .failure: return "x" }
        return nil
    }
    func continueCall() {
        if let e = CallEngine.shared.continueCall(signInRequired: { self.gatedToSignIn() }, onReady: { _ in }) { _ = e }
    }
    '''
    # this branch's Continue path before main was merged (fix round 9): only the module, sign-in and readiness gates
    continue_before_merge = '''
    @MainActor func continueCall(signInRequired: () -> Bool, onReady: @escaping (EngineStatus) -> Void) -> String? {
        if let key = ResumableCall.startGate(liveTipsAllowed: ModuleGate.allow("live_tips"), signInRequired: signInRequired) {
            return L(key)
        }
        switch readiness() { default: break }
        return nil
    }
    '''
    miss = missing_on_continue(main_like, continue_before_merge)
    assert [m.split(" (")[0] for m in miss] == ["CallStartState.shared.starting", "holdStart()", "MeetingCallLock.acquire"], miss


def test_body_reads_braces_inside_strings():
    text = 'func continueCall() {\n    let s = "{not a brace"\n    gatedToSignIn()\n}\nfunc other() { readiness() }\n'
    b = body(text, "continueCall")
    assert "gatedToSignIn()" in b and "readiness()" not in b
