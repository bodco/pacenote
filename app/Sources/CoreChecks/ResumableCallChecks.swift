import Foundation
import LiveTipsCore

/// PB-130 (Calls > Continue an ended call with live tips): the test plan's CoreChecks (T1 to T5, T13, T13c, T19, T20,
/// T20b, T21, T24, T26), one group per acceptance line, against the pure rules in ResumableCallCore.
func continueCallPB130() {
    typealias R = ResumableCall
    let t0 = Date(timeIntervalSince1970: 1_795_000_000)          // a fixed clock
    func min(_ m: Double) -> Date { t0.addingTimeInterval(m * 60) }
    let file = "/w/northwind/live/2026-11-26-1400-weekly-sync.app.md"
    let req: [String: Any] = ["title": "Weekly sync with Northwind", "call_type": "sales", "audience": "client",
                              "slug": "northwind", "project_dir": "/w/northwind", "prep_file": "/w/northwind/live/prep.brief.md",
                              "sheet": ["preset": "discovery"], "langs": ["en"], "me_lang": "en",
                              "participants": ["Emily Carter", "Jacob Miller"], "context": "Renewal",
                              "sales": ["enabled": true, "method": "spiced"]]
    func state(_ reason: String = "end_call", ended: Date? = nil) -> R {
        R(file: file, endedAt: ended ?? min(20), endReason: reason, request: req, apiAllowed: true,
          projectConfig: "/w/northwind/northwind.md", projectRoot: "/w/northwind",
          parts: [R.Part(started: t0, ended: min(20), lines: 40)])
    }
    func offer(_ s: R, _ now: Date, live: Bool = false, switching: Bool = false, exists: Bool = true,
               engine: Bool = false, rebuild: Bool = false) -> R.Offer? {
        s.offer(now: now, isLive: live, switching: switching, transcriptExists: exists, enginePending: engine, rebuildPending: rebuild)
    }

    // T1 (AC1): after End call the panel and the call page of that call offer Continue; another call's page does not
    let s = state()
    expect(offer(s, min(25)) == .ready(until: min(80)), "PB-130 T1: offered 5 min after End call, until 60 min after the end")
    expect(s.offer(forPage: file, now: min(25), isLive: false, switching: false, transcriptExists: true, enginePending: false,
                   rebuildPending: false) != nil, "PB-130 T1: the call page of that call offers it")
    expect(s.offer(forPage: "/w/northwind/live/other.app.md", now: min(25), isLive: false, switching: false, transcriptExists: true,
                   enginePending: false, rebuildPending: false) == nil, "PB-130 T1: the page of another call does not")

    // T2 (AC2): after MeetingEndWatch the button is there; the offer type carries no notice for any reason (R6)
    expect(offer(state("meeting_end"), min(21)) == .ready(until: min(80)), "PB-130 T2: offered after an automatic stop")

    // T3 (AC3): during an Up next switch (or once the next call started) no button; a failed switch keeps it
    expect(offer(state("up_next"), min(21), switching: true) == nil, "PB-130 T3: hidden while the switch runs")
    expect(offer(state("up_next"), min(21), live: true) == nil, "PB-130 T3: hidden once the next call is live")
    expect(offer(state("up_next"), min(21)) != nil, "PB-130 T3: a failed or stuck switch keeps the offer")

    // T4 (AC4): 59:59 offered, 60:00 not; a live call hides it; another start removes the state (onRemove)
    expect(offer(s, min(20).addingTimeInterval(3599)) != nil, "PB-130 T4: offered at 59:59")
    expect(offer(s, min(80)) == nil, "PB-130 T4: gone at 60:00")
    expect(offer(s, min(30), live: true) == nil, "PB-130 T4: hidden while a call is live")
    expect(offer(s, min(21), engine: true) == .finishing, "PB-130 F4.2: the previous engine still finishing: disabled")
    expect(s.offer(now: min(21), isLive: false, switching: false, transcriptExists: true, enginePending: false,
                   rebuildPending: false, starting: true) == .starting, "PB-130 F4.2: Continuing… after the click")

    // T5 (AC5): restore at launch: a valid state comes back; missing transcript, too old, corrupt or no request does not
    let dir = NSTemporaryDirectory() + "pb130-\(UUID().uuidString)"
    try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(atPath: dir) }
    let path = dir + "/resumable-call.json"
    expect(s.save(path: path), "PB-130 T5: the state is written")
    let back = R.load(path: path)
    expect(back?.file == file && back?.endedAt == s.endedAt && back?.parts == s.parts && back?.endReason == "end_call",
           "PB-130 T5: decoded from what the encoder wrote")
    expect(R.restore(back, now: min(30), transcriptExists: { _ in true }, projectKnown: { _ in true }) != nil, "PB-130 T5: valid, restored")
    expect(R.restore(back, now: min(30), transcriptExists: { _ in false }, projectKnown: { _ in true }) == nil, "PB-130 T5: transcript gone, hidden")
    expect(R.restore(back, now: min(81), transcriptExists: { _ in true }, projectKnown: { _ in true }) == nil, "PB-130 T5: older than 60 min, hidden")
    expect(R.restore(back, now: min(30), transcriptExists: { _ in true }, projectKnown: { _ in false }) == nil, "PB-130 T5: project unknown, hidden")
    try? Data("{not json".utf8).write(to: URL(fileURLWithPath: path))
    expect(R.load(path: path) == nil, "PB-130 T5: a corrupt file restores nothing")
    var noReq = s.json(); noReq["request"] = nil
    expect(R(json: noReq) == nil, "PB-130 T5: a state without its request restores nothing")

    // T24 (AC17): the Continue request is the stored part 1 request with the renamed title, plus resume_file only
    let ended = R.atPartEnd(previous: nil, file: file, endedAt: min(20), reason: "end_call", request: req,
                            renamed: "Weekly sync with Northwind and Contoso", apiAllowed: true, projectConfig: "/w/northwind/northwind.md",
                            projectRoot: "/w/northwind", callID: nil, liveEventID: nil, partStarted: t0, partLines: 40,
                            partTipsUSD: 0.12, partTips: 3, resumed: 0)
    func checkRequest(_ c: R, _ what: String) {
        let r = c.startRequest()
        var want = req; want["title"] = "Weekly sync with Northwind and Contoso"; want["resume_file"] = file
        expect(NSDictionary(dictionary: r).isEqual(to: want), "PB-130 T24: \(what): stored request + renamed title + resume_file only (\(r.keys.sorted()))")
        expect(Set(r.keys).subtracting(req.keys) == ["resume_file"], "PB-130 T24: \(what): no other key added")
    }
    checkRequest(ended, "in memory")
    expect(ended.save(path: path), "PB-130 T24: written")
    if let restored = R.load(path: path) { checkRequest(restored, "after a restart") } else { expect(false, "PB-130 T24: restored") }

    // T28 (F4.2, review r4): "Continuing…" shows only on the page of the call being continued; the panel (no page) shows it
    expect(R.offerPage(page: "/w/northwind/live/other.app.md", file: file, startingFile: file) == .hide,
           "PB-130 T28: another call's page while Continue starts: no button (the page check comes first)")
    expect(R.offerPage(page: file, file: file, startingFile: file) == .starting, "PB-130 T28: that call's page: Continuing…")
    expect(R.offerPage(page: nil, file: file, startingFile: file) == .starting, "PB-130 T28: the menu bar panel: Continuing…")
    expect(R.offerPage(page: nil, file: file, startingFile: nil) == .goOn && R.offerPage(page: file, file: file, startingFile: nil) == .goOn,
           "PB-130 T28: nothing starting: the other rules decide")
    expect(R.offerPage(page: "/w/northwind/live/other.app.md", file: file, startingFile: nil) == .hide, "PB-130 T28: another call's page: no button")

    // T27 (AC12, review r4): an app restart during part 2 (orphan finish) writes the whole call's recorded time and
    // continue count into the call's history record, as a part 2 that ends in the app does
    let part1 = state()
    let orphan = R.atPartEnd(previous: part1, file: file, endedAt: min(45), reason: "orphan", request: ["slug": "northwind"],
                             renamed: nil, apiAllowed: true, projectConfig: "", projectRoot: "", callID: nil, liveEventID: nil,
                             partStarted: min(30), partLines: 25, partTipsUSD: 0, partTips: 0, resumed: 1)
    let h = R.historyAtPartEnd(orphan, continued: true)
    expect(h?.recordedSeconds == 2100 && h?.resumed == 1,
           "PB-130 T27: orphaned part 2: the record gets 20 + 15 min = 2100 s and resumed 1 (\(String(describing: h)))")
    expect(orphan.request["title"] as? String == "Weekly sync with Northwind" && orphan.projectRoot == "/w/northwind",
           "PB-130 T27: the orphan snapshot keeps part 1's request and project, not the status's slug only")
    expect(R.historyAtPartEnd(orphan, continued: false) == nil && R.historyAtPartEnd(nil, continued: true) == nil,
           "PB-130 T27: a call never continued (or no transcript) leaves the record as today")
    let lost = R.atPartEnd(previous: nil, file: file, endedAt: min(45), reason: "orphan", request: ["slug": "northwind"],
                           renamed: nil, apiAllowed: true, projectConfig: "", projectRoot: "", callID: nil, liveEventID: nil,
                           partStarted: min(30), partLines: 25, partTipsUSD: 0, partTips: 0, resumed: 1)
    expect(R.historyAtPartEnd(lost, continued: true) == nil,
           "PB-130 T27: part 1's state lost: part 2's 15 min are never written as the whole call's time")
    expect(R.orphanEnd(now: min(90), statusWritten: min(45)) == min(45) && R.orphanEnd(now: min(45), statusWritten: nil) == min(45)
           && R.orphanEnd(now: min(45), statusWritten: min(46)) == min(45),
           "PB-130 T27: a finish that runs late ends the part at the status file's last write, never later than now")

    // T30 (review r8): a continued part whose end is not written yet keeps the call's state. Part 2 can run past 60 min
    // from part 1's end; between the recorder's "stopped" and the part's end (in the app, or the orphan finish after a
    // restart) the expiry and launch cleanups removed the state, so the second end built a part 2 only snapshot (the
    // status's slug as the request, no recorded time) and the held part 1 add ran twice.
    var p1 = state(ended: min(20)); p1.heldAfterCall = true
    let late = min(20 + 61)
    expect(p1.expired(now: late), "PB-130 T30: setup, part 1's window has passed while part 2 runs")
    let open = R.partOpen(state: p1, statusFile: file, statusResumedN: 1, continuingFile: nil)
    expect(open, "PB-130 T30: the status shows continue 1 of this call and the state counts 0: the part is not finished")
    expect(R.partOpen(state: p1, statusFile: nil, statusResumedN: nil, continuingFile: file),
           "PB-130 T30: the app's own Continue of this call (before the recorder's first status) is an open part too")
    expect(!R.mayRemove(.expired, partOpen: open) && !R.mayRemove(.launchCleanup, partOpen: open),
           "PB-130 T30: no expiry or launch cleanup while the part is open (the state and its held add stay)")
    expect(R.mayRemove(.otherStart, partOpen: open) && R.mayRemove(.hiddenOrDeleted, partOpen: open),
           "PB-130 T30: another start and a hidden or deleted call still end the offer")
    let p2end = R.atPartEnd(previous: p1, file: file, endedAt: min(95), reason: "end_call", request: ["slug": "northwind"],
                            renamed: nil, apiAllowed: true, projectConfig: "", projectRoot: "", callID: nil, liveEventID: nil,
                            partStarted: min(30), partLines: 25, partTipsUSD: 0, partTips: 0, resumed: 1)
    let closed = R.partOpen(state: p2end, statusFile: file, statusResumedN: 1, continuingFile: nil)
    expect(!closed && R.mayRemove(.expired, partOpen: closed),
           "PB-130 T30: once the part's end is written (state counts 1), the expired offer is removed as before")
    expect(!R.partOpen(state: p1, statusFile: "/w/northwind/live/other.app.md", statusResumedN: 1, continuingFile: nil)
           && !R.partOpen(state: p1, statusFile: file, statusResumedN: nil, continuingFile: nil) && !R.partOpen(state: nil, statusFile: file, statusResumedN: 1, continuingFile: nil),
           "PB-130 T30: another call's status, a refused resume (no resumed_n) or no state: nothing is open")
    expect(p2end.parts.count == 2 && p2end.request["title"] as? String == "Weekly sync with Northwind" && p2end.recordedSeconds == 5100,
           "PB-130 T30: the kept state gives the whole call's snapshot (2 parts, part 1's request, 20 + 65 min)")
    // the orphan finish runs once per part: a second finish (End call after the launch finish) sees the written end
    expect(R.orphanFinishNeeded(state: p1, statusResumedN: 1) && !R.orphanFinishNeeded(state: p2end, statusResumedN: 1)
           && R.orphanFinishNeeded(state: nil, statusResumedN: 1),
           "PB-130 T30: the orphan finish runs for an open part (or a lost state, as today) and never twice")
    // at launch: an open part whose recorder is no longer live is finished there (nobody presses End call for it)
    expect(R.atLaunch(partOpen: true, statusLive: false) == .finishOpenPart && R.atLaunch(partOpen: true, statusLive: true) == .keep
           && R.atLaunch(partOpen: false, statusLive: true) == .keep && R.atLaunch(partOpen: false, statusLive: false) == .restoreCheck,
           "PB-130 T30: launch finishes an open part with a stopped recorder, keeps a live one, checks the rest as before")

    // T26 (F4.1): Continue passes the start gates of a normal start, in launch's order
    var asked = 0
    expect(R.startGate(liveTipsAllowed: false, signInRequired: { asked += 1; return true }) == "lock.callClosed" && asked == 0,
           "PB-130 T26: module closed: refused, the sign-in check (it opens a window) is not run")
    expect(R.startGate(liveTipsAllowed: true, signInRequired: { asked += 1; return true }) == "gate.title" && asked == 1,
           "PB-130 T26: signed out or two-factor setup required: refused with the sign-in reason")
    expect(R.startGate(liveTipsAllowed: true, signInRequired: { false }) == nil, "PB-130 T26: both open: Continue goes on")

    // T13 (AC9, AC10): the planner of a part's end
    expect(R.afterEndSteps(continued: false, refused: false, partLines: 40, held: false, page: nil) == [.normal],
           "PB-130 T13: a call never continued keeps today's chain (AC15)")
    expect(R.afterEndSteps(continued: true, refused: false, partLines: 12, held: true, page: "https://notion.so/p1")
           == [.notesRewrite, .pageFill(page: "https://notion.so/p1"), .autoAdd(delay: 0), .judge],
           "PB-130 T13: notes rewrite, the page in place, one auto-add (part 1 held + part 2), then the judge")
    expect(R.afterEndSteps(continued: true, refused: false, partLines: 12, held: false, page: nil)
           == [.notesRewrite, .pageWrite, .autoAdd(delay: 0), .judge], "PB-130 T13: no page from part 1: one normal page write")
    expect(R.page(notionURL: nil, recordedPageID: "abc123") == "abc123", "PB-130 T13: no notionURL, the recorded page id is the page")
    expect(R.page(notionURL: "https://notion.so/p1", recordedPageID: "abc123") == "https://notion.so/p1", "PB-130 T13: notionURL wins")
    expect(R.page(notionURL: "", recordedPageID: nil) == nil, "PB-130 T13: neither: the no-page write")
    expect(R.pageGoneSteps == [.pageWrite], "PB-130 T13: page_gone gives one normal page write")
    expect(R.afterEndSteps(continued: true, refused: false, partLines: 12, held: true, page: "p", apiAllowed: false).isEmpty,
           "PB-130: a project without the AI permission runs nothing after the call, continued or not")
    // T32 (merge with main's PB-92 judge and PB-91 quality facts): a call is judged once, the whole call's minutes count
    expect(R.judgeWholeCall(quality: [:]) && R.judgeWholeCall(quality: ["call": ["minutes": 12]]),
           "PB-130 T32: part 1 not judged yet (no judge section): the whole call is queued")
    expect(R.judgeWholeCall(quality: ["judge": ["state": "queued", "stops": 1]]), "PB-130 T32: a part 1 judge cut off by part 2 is queued again")
    expect(!R.judgeWholeCall(quality: ["judge": ["state": "done", "why": "judged"]])
           && !R.judgeWholeCall(quality: ["judge": ["state": "not_eligible", "why": "day_cap"]])
           && !R.judgeWholeCall(quality: ["judge": ["state": "failed"]]),
           "PB-130 T32: part 1 already judged, skipped or failed: not judged again (one slot, one budget, one call_quality)")
    expect(R.wholeCallMinutes(partSeconds: 5 * 60 + 30, priorSeconds: 20 * 60 + 40) == 26,
           "PB-130 T32: a 5.5 min part 2 after 20.7 min of part 1 is a 26 min call for the short-call rule")
    expect(R.wholeCallMinutes(partSeconds: 90, priorSeconds: nil) == 1 && R.wholeCallMinutes(partSeconds: 1e7, priorSeconds: 0) == 1440,
           "PB-130 T32: no earlier parts known: this part only; capped at 1440")

    // T13c (AC10, 1.7): the fallback page write takes its settings from the snapshot of call A, never from call B
    let snapA = ended
    var liveB = CallContext(request: ["title": "Pricing review with Emily Carter", "slug": "contoso", "project_dir": "/w/contoso"],
                            renamed: nil, projectConfig: "/w/contoso/contoso.md", projectRoot: "/w/contoso", apiAllowed: false)
    liveB.renamed = "Pricing review"
    let ctx = snapA.context
    expect(ctx.title == "Weekly sync with Northwind and Contoso" && ctx.slug == "northwind" && ctx.projectConfig == "/w/northwind/northwind.md"
           && ctx.projectRoot == "/w/northwind" && ctx.apiAllowed && ctx.projectDir == "/w/northwind",
           "PB-130 T13c: title, project, database config, root and AI permission come from snapshot A")
    expect(ctx.title != liveB.title && ctx.slug != liveB.slug, "PB-130 T13c: nothing from call B")

    // T19 (AC12): one server call: the same stored client id, the recorded duration without the gap
    let syncPath = dir + "/2026-11-26-1400-weekly-sync.app.sync.json"
    var st = CallSync.State(); st.clientCallID = "mac-1-2026-11-26-1400-weekly-sync.app"
    st.save(syncPath)
    expect(CallSync.State.load(syncPath)?.clientCallID == "mac-1-2026-11-26-1400-weekly-sync.app",
           "PB-130 T19: the part 2 sync loads the part 1 client id (PUT /v1/calls/<that id>)")
    let three = R(file: file, endedAt: min(45), endReason: "end_call", request: req, apiAllowed: true, projectConfig: "", projectRoot: "",
                  parts: [R.Part(started: t0, ended: min(20), lines: 40), R.Part(started: min(30), ended: min(45), lines: 25)])
    expect(three.recordedSeconds == 2100, "PB-130 T19: part 1 20 min + part 2 15 min, gap 10 min: 2100 s (\(three.recordedSeconds))")
    expect(three.lines == 65, "PB-130: lines of every part")
    let d1 = CallSync.durationS(recordedSeconds: 2100, minutes: 45, start: t0, end: min(45))
    expect(d1 == 2100, "PB-130 T19: a record with recordedSeconds sends it, not the 45 min span")
    expect(CallSync.durationS(recordedSeconds: nil, minutes: 45, start: t0, end: min(45)) == 2700, "PB-130 T19: a normal call keeps minutes * 60")
    let b1 = CallSync.callBody(projectID: "p", title: "Weekly sync with Northwind", start: t0, durationS: d1, meta: [:], appVersion: "1")
    let b2 = CallSync.callBody(projectID: "p", title: "Weekly sync with Northwind", start: t0,
                               durationS: CallSync.durationS(recordedSeconds: 2100, minutes: 46, start: t0, end: min(50)), meta: [:], appVersion: "1")
    expect((b1["duration_s"] as? Int) == 2100 && CallSync.hash(CallSync.json(b1)) == CallSync.hash(CallSync.json(b2)),
           "PB-130 T19: a later sync (state file gone) sends the same duration and the same hash")

    // T20 (AC13): call_resumed only for an accepted continue; call_ended of part 2 carries resumed
    expect(Analytics.callResumed(n: 1, gapMin: 7, reason: "meeting_end").map { ($0["n"] as? Int) == 1 && ($0["gap_min"] as? Int) == 7 } == true,
           "PB-130 T20: call_resumed with n from status.resumed_n")
    expect(Analytics.callResumed(n: nil, gapMin: 7, reason: "end_call") == nil, "PB-130 T20: a refused resume logs no call_resumed")
    expect(Analytics.callEndedResumed(["minutes": 3], resumed: 1)["resumed"] as? Int == 1, "PB-130 T20: part 2 call_ended has resumed")
    expect(Analytics.callEndedResumed(["minutes": 3], resumed: 0)["resumed"] == nil, "PB-130 T20: a normal call sends no resumed")
    expect(UsageLog.events["call_resumed"] == ["n"], "PB-130 T20: usage log knows call_resumed")

    // T20b (AC2, AC11, 1.7): the held part 1 auto-add runs exactly once, whatever the path
    expect(R.afterEndSteps(continued: true, refused: false, partLines: 0, held: true, page: "p") == [.autoAdd(delay: 40)],
           "PB-130 T20b: a 0-line part 2: no rebuild, the held add after 40 s")
    expect(R.afterEndSteps(continued: true, refused: true, partLines: 0, held: true, page: "p") == [.autoAdd(delay: 0)],
           "PB-130 T20b: a refused or failed Continue: the held add at once")
    expect(R.afterEndSteps(continued: true, refused: true, partLines: 0, held: false, page: "p").isEmpty
           && R.afterEndSteps(continued: true, refused: false, partLines: 0, held: false, page: "p").isEmpty,
           "PB-130 T20b: nothing held: nothing runs")
    expect(!R.afterEndSteps(continued: true, refused: false, partLines: 9, held: true, page: "p").contains(.normal),
           "PB-130 T20b: today's own 40 s timer is not in a continued part's steps")
    // Continue: the hold is in the state (written) before the timer is cancelled
    let hold = R.holdOnContinue(state(), timerPending: true, waitingForNotes: false)
    expect(hold.state.heldAfterCall && hold.cancelTimer && (hold.state.json()["held_after_call"] as? Bool) == true,
           "PB-130 T20b: the encoded state holds the add before the timer cancel")
    expect(!R.holdOnContinue(state(), timerPending: false, waitingForNotes: false).state.heldAfterCall,
           "PB-130 T20b: the timer already fired: nothing held")
    expect(R.holdOnContinue(state(), timerPending: false, waitingForNotes: true).state.heldAfterCall,
           "PB-130 T20b: decisions waiting for the part 1 notes are held too")
    // at the continued part's exit: the entry (with the flag) first, then the state without it
    var held = hold.state; held.resumed = 1
    let exit = ResumedRebuild.atExit(held, kind: .rebuild, now: min(45))
    expect(exit.entry.held && !exit.state.heldAfterCall, "PB-130 T20b: the hold moves into the entry; the state is rewritten without it")
    expect(ResumedRebuild.needsEntry(kind: .rebuild, held: false) && !ResumedRebuild.needsEntry(kind: .heldOnlyDelayed, held: false)
           && ResumedRebuild.needsEntry(kind: .heldOnlyNow, held: true), "PB-130 T20b: a held-only entry only when something is held")
    // onRemove while the hold is still in the state (part 2 live): it runs once, for each reason but hidden or deleted
    for why in [AutoAddRelease.RemoveReason.otherStart, .expired, .launchCleanup] {
        var e: [String: ResumedRebuild] = [:]; var sv: R? = hold.state
        expect(AutoAddRelease.onRemove(reason: why, entries: &e, state: &sv), "PB-130 T20b: onRemove (\(why)) runs the held add")
        expect(!AutoAddRelease.onRemove(reason: why, entries: &e, state: &sv), "PB-130 T20b: a second onRemove runs nothing")
    }
    do {
        var e: [String: ResumedRebuild] = [:]; var sv: R? = hold.state
        expect(!AutoAddRelease.onRemove(reason: .hiddenOrDeleted, entries: &e, state: &sv), "PB-130 T20b: a hidden or deleted call drops it")
        expect(!AutoAddRelease.take(file: file, by: .onRemove, entries: &e, state: &sv), "PB-130 T20b: and nothing runs it later")
    }
    // case U: part 2 with lines ended by an Up next switch, then launch removes the state: one run, the entry's step 3
    do {
        var e = [file: exit.entry]; var sv: R? = exit.state
        expect(!AutoAddRelease.onRemove(reason: .otherStart, entries: &e, state: &sv), "PB-130 T20b U: onRemove after the exit runs nothing")
        expect(AutoAddRelease.take(file: file, by: .entryStep, entries: &e, state: &sv), "PB-130 T20b U: the entry's step runs it")
        expect(!AutoAddRelease.take(file: file, by: .entryStep, entries: &e, state: &sv), "PB-130 T20b U: once")
    }
    // case U0: a 0-line part 2: the held_only_delayed entry runs it once after 40 s, onRemove none
    do {
        let x = ResumedRebuild.atExit(held, kind: .heldOnlyDelayed, now: min(45))
        var e = [file: x.entry]; var sv: R? = x.state
        expect(x.entry.remaining(now: min(45), page: nil) == [.autoAdd(delay: 40)], "PB-130 T20b U0: the entry's one step, 40 s later")
        expect(!AutoAddRelease.onRemove(reason: .otherStart, entries: &e, state: &sv), "PB-130 T20b U0: none from onRemove")
        expect(AutoAddRelease.take(file: file, by: .entryStep, entries: &e, state: &sv), "PB-130 T20b U0: one afterCall")
    }
    // case L: a crash between the two writes (the flag in both files); the launch cleanup runs first and gets false
    do {
        var e = [file: exit.entry]; var sv: R? = held
        expect(!AutoAddRelease.take(file: file, by: .launchCleanup, entries: &e, state: &sv), "PB-130 T20b L: the cleanup runs nothing")
        expect(sv?.heldAfterCall == false, "PB-130 T20b L: and clears the state's flag")
        let steps = e[file]!.remaining(now: min(50), page: "p")
        expect(steps == [.notesRewrite, .pageFill(page: "p"), .autoAdd(delay: 0), .judge], "PB-130 T20b L: steps 1 to 3 at launch")
        expect(AutoAddRelease.take(file: file, by: .entryStep, entries: &e, state: &sv), "PB-130 T20b L: the one run is the entry's step 3")
    }
    // case F: step 2 failed (offline): the entry still moves on; a quit at step 1 resumes from it; 24 h keeps only the add
    do {
        var x = exit.entry; x.step = 1
        expect(x.remaining(now: min(50), page: "p") == [.pageFill(page: "p"), .autoAdd(delay: 0), .judge], "PB-130 T20b F: resumes from its step")
        x.step = 2
        expect(x.remaining(now: min(50), page: "p") == [.autoAdd(delay: 0), .judge], "PB-130 T20b F: a failed page step still leaves the add")
        expect(exit.entry.remaining(now: min(45).addingTimeInterval(25 * 3600), page: "p") == [.autoAdd(delay: 0)],
               "PB-130 T20b: an entry older than 24 h keeps only its held add")
        let dir2 = dir + "/rebuilds.json"
        expect(ResumedRebuild.save([file: exit.entry], path: dir2), "PB-130 T20b: entries are written")
        let back = ResumedRebuild.load(path: dir2)[file]
        expect(back?.held == true && back?.kind == .rebuild && back?.call.file == file && back?.call.resumed == 1,
               "PB-130 T20b: an entry decodes with its stored snapshot")
        expect(offer(exit.state, min(46), rebuild: true) == .finishing, "PB-130 T20b: Finishing the call… while the entry is pending")
        expect(offer(exit.state, min(46)) != nil, "PB-130 T20b: offered again once the entry is gone")
    }

    // T21 (AC14): the Drive name follows the call part
    let fmt = DateFormatter(); fmt.dateFormat = "yyyy-MM-dd HH:mm"; fmt.locale = Locale(identifier: "en_US_POSIX")
    let at1430 = fmt.date(from: "2026-11-26 14:30")!, at1440 = fmt.date(from: "2026-11-26 14:40")!, at1452 = fmt.date(from: "2026-11-26 14:52")!
    func part(_ f: String, _ at: Date, _ cp: Int?) -> RecordingMeta.Part {
        var p = RecordingMeta.Part(file: f, kind: "video", started: at); p.callPart = cp; return p
    }
    let title = "Weekly sync with Northwind"
    func names(_ all: [RecordingMeta.Part]) -> [String] { all.map { RecordingNames.driveName(title: title, part: $0, all: all) } }
    expect(names([part("x.recording.mp4", at1430, nil), part("x.recording-2.mp4", at1452, 2)])
           == ["2026-11-26 14.30 \(title).mp4", "2026-11-26 14.52 \(title) (part 2).mp4"], "PB-130 T21 a: one file per call part")
    expect(names([part("x.recording.mp4", at1452, 2)]) == ["2026-11-26 14.52 \(title) (part 2).mp4"],
           "PB-130 T21 b: no part 1 recording: still (part 2)")
    expect(names([part("x.recording.mp4", at1430, nil), part("x.recording-2.mp4", at1440, nil), part("x.recording-3.mp4", at1452, 2)])
           == ["2026-11-26 14.30 \(title).mp4", "2026-11-26 14.40 \(title) (part 2).mp4", "2026-11-26 14.52 \(title) (part 2, file 2).mp4"],
           "PB-130 T21 c: part 1 names unchanged, the part 2 file does not take a used name")
    expect(names([part("x.recording.mp4", at1430, nil), part("x.recording-2.mp4", at1440, nil)])
           == ["2026-11-26 14.30 \(title).mp4", "2026-11-26 14.40 \(title) (part 2).mp4"], "PB-130 T21 d: a never continued call: today's names")
    let oldMeta = #"{"file":"x.recording.mp4","kind":"video","source":"","started":0}"#
    let dec = try? JSONDecoder().decode(RecordingMeta.Part.self, from: Data(oldMeta.utf8))
    expect(dec != nil && dec?.callPart == nil, "PB-130 T21 e: an old meta without callPart decodes")
}
