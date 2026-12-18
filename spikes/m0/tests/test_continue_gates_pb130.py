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

# the gates of a normal start and what each one refuses: (patterns on the start path, patterns on the Continue path).
# PB-164 fix round 8 split the start into launchAsync (PB-99 begin, base set and lock off the main thread), launchGate,
# launchReadiness (readiness(missing:)) and launchCommit, so a gate is matched by the call it makes, not by one spelling
GATES = {
    'ModuleGate.allow("live_tips")': (('ModuleGate.allow("live_tips")',), ('ModuleGate.allow("live_tips")',),
                                      "the live tips module is closed"),
    "gatedToSignIn()": (("gatedToSignIn()",), ("gatedToSignIn()",),
                        "no account or the required two-factor setup"),
    "readiness()": (("readiness(",), ("readiness(",), "the base set is missing (or transcript only)"),
    "CallStartState.shared.starting": (("CallStartState.shared.starting", "CallStartState.shared"),
                                       ("CallStartState.shared.starting",),
                                       "PB-99: a start from Home or Get ready is running"),
    "holdStart()": (("holdStart()",), ("holdStart()",), "PB-131: the background update holds the start"),
    "MeetingCallLock.acquire": (("MeetingCallLock.acquire",), ("MeetingCallLock.acquire",),
                                "PB-145: the meeting's call runs in another app"),
}
# the names before PB-164 fix round 8 and after it (body() gives '' for a name the file does not have)
START_FUNCS = ("launch", "launchRefusal", "launchChecked", "launchAsync", "launchGate", "launchReadiness", "launchCommit")


def _has(text: str, pats) -> bool:
    return any(p in text for p in pats)


def start_text(menu_bar: str) -> str:
    return "\n".join(body(menu_bar, f) for f in START_FUNCS)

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
    start = start_text(menu_bar)
    cont = body(menu_bar, "continueCall") + "\n" + body(engine_continue, "continueCall")
    assert start.strip() and cont.strip(), "the start or the Continue path was not found"
    return [f"{g} ({why})" for g, (sp, cp, why) in GATES.items() if _has(start, sp) and not _has(cont, cp)]


def test_continue_passes_every_gate_of_a_normal_start():
    menu = (SRC / "MenuBar.swift").read_text(encoding="utf-8")
    start = start_text(menu)
    # every gate must be found on the real start path, else a renamed helper makes the check pass on nothing
    unread = [g for g, (sp, _, _) in GATES.items() if not _has(start, sp)]
    assert not unread, f"the start path was not read in full ({unread} not found): the check would pass on nothing"
    miss = missing_on_continue(menu, (SRC / "CallEngineContinue.swift").read_text(encoding="utf-8"))
    assert not miss, "Continue call skips start gates of a normal start: " + "; ".join(miss)


ROUND_8_START = '''
    func launchAsync(_ model: StartCallModel, openMeeting: Bool = true, busyAnswer: Bool = false, done: @escaping (String?) -> Void) {
        let state = CallStartState.shared
        guard state.begin(model.id) else { return }
        if let e = launchGate() { done(e); return }
        BackgroundIO.workQueue.async {
            let missing = engine.baseMissing
            DispatchQueue.main.async {
                if let e = self.launchReadiness(model, missing: missing) { done(e); return }
                BackgroundIO.workQueue.async {
                    switch MeetingCallLock.acquire(key: key, holder: L("app.name")) { case .success: break; case .failure: break }
                }
            }
        }
    }
    private func launchGate() -> String? {
        guard ModuleGate.allow("live_tips") else { return L("lock.callClosed") }
        if gatedToSignIn() { return L("gate.title") }
        if let hold = ComponentRefresher.shared.holdStart() { return hold }
        return nil
    }
    private func launchReadiness(_ model: StartCallModel, missing: [String]) -> String? {
        switch CallEngine.shared.readiness(missing: missing) { default: return nil }
    }
    func continueCall() {
        if let e = CallEngine.shared.continueCall(signInRequired: { self.gatedToSignIn() }, onReady: { _ in }) { _ = e }
    }
'''


def test_the_check_reads_the_round_8_start_path():
    """PB-164 fix round 9: the start split of fix round 8 is read in full (every gate found, nested closures included)
    and a Continue path missing gates is named; with the old helper names only, the same text read nothing."""
    start = start_text(ROUND_8_START)
    assert all(_has(start, sp) for sp, _, _ in GATES.values())
    old_names = "\n".join(body(ROUND_8_START, f) for f in ("launch", "launchRefusal", "launchChecked"))
    assert not old_names.strip()
    cont = '''
    @MainActor func continueCall(signInRequired: () -> Bool, onReady: @escaping (EngineStatus) -> Void) -> String? {
        if let key = ResumableCall.startGate(liveTipsAllowed: ModuleGate.allow("live_tips"), signInRequired: signInRequired) {
            return L(key)
        }
        switch readiness() { default: break }
        return nil
    }
    '''
    miss = missing_on_continue(ROUND_8_START, cont)
    assert [m.split(" (")[0] for m in miss] == ["CallStartState.shared.starting", "holdStart()", "MeetingCallLock.acquire"], miss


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
    miss = glue_missing((SRC / "CallEngineContinue.swift").read_text(encoding="utf-8"))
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


# Fix round 12: Continue must open a fresh tips window. Part 1's window stays open after End call (or a MeetingEndWatch
# stop) in the ended state: feed.ending is set ("Ending the call..." for all of part 2), callEnded refuses the window's
# own Start recording and the title bar offers "New call". openTips brings a visible window of the same tips file
# forward unchanged, so the Continue path has to ask for a fresh one.
OPEN_TIPS_REUSE = re.compile(r'if\s+!fresh\s*,\s*let t = tips, t\.args\.tips == call\.tips')


def continue_opens_fresh_window(menu_bar: str) -> bool:
    cont = body(menu_bar, "continueCall")
    opens = body(menu_bar, "openTips")
    return ("openTips(" in cont and re.search(r'fresh:\s*true', cont) is not None
            and OPEN_TIPS_REUSE.search(opens) is not None)


def test_continue_opens_a_fresh_tips_window():
    menu_bar = (SRC / "MenuBar.swift").read_text(encoding="utf-8")
    assert continue_opens_fresh_window(menu_bar), \
        "Continue call reuses part 1's ended tips window: pass fresh: true and skip the reuse branch when fresh"


def test_the_fresh_window_check_fails_on_the_round_11_code():
    round_11 = '''
    func openTips(for call: CallFiles) {
        MainActor.assumeIsolated {
            if let t = tips, t.args.tips == call.tips, let w = t.window, w.isVisible {
                w.makeKeyAndOrderFront(nil); return
            }
        }
    }
    func continueCall() {
        if let e = CallEngine.shared.continueCall(signInRequired: { self.gatedToSignIn() }, onReady: { [weak self] st in
            self?.openTips(for: CallFiles(tips: st.tipsFile ?? "", inbox: st.inboxFile ?? ""))
        }) { post(e) }
    }
    '''
    assert not continue_opens_fresh_window(round_11)
