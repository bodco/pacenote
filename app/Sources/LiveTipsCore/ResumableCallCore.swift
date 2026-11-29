import Foundation

/// PB-130 (Calls > Continue an ended call with live tips): the last ended call can be continued for 60 minutes while no
/// other call has started. The state lives in <app root>/state/resumable-call.json (short-lived: removed at the next
/// start and after the window) and, from the continued part's end until its rebuild ran, in state/resumed-rebuilds.json.
/// Pure values and rules only, so CoreChecks test them; CallEngine and the UI read them.
public struct ResumableCall {
    public struct Part: Equatable {
        public var started: Date
        public var ended: Date
        public var lines: Int
        public init(started: Date, ended: Date, lines: Int) { self.started = started; self.ended = ended; self.lines = lines }
    }

    public static let window: TimeInterval = 60 * 60
    public static let fileName = "resumable-call.json"

    public var file: String
    public var endedAt: Date
    /// "end_call", "meeting_end", "up_next" or "orphan" (analytics only: this feature posts no notice after any end).
    public var endReason: String
    /// The part 1 start request (CallEngine.callRequest) with the renamed title applied.
    public var request: [String: Any]
    public var apiAllowed: Bool
    public var projectConfig: String
    public var projectRoot: String
    public var callID: String?
    public var liveEventID: String?
    public var parts: [Part]
    public var tipsUSD: Double
    public var tips: Int
    /// The continues the recorder accepted (its status resumed_n of the last continued part); 0 for a call never continued.
    public var resumed: Int
    /// The part 1 automatic add (tasks, HubSpot, risks, decisions) was held back by Continue and not run yet.
    public var heldAfterCall: Bool
    /// The title given during the call (tips window), kept so the second end writes the page under it.
    public var renamed: String?

    public init(file: String, endedAt: Date, endReason: String, request: [String: Any], apiAllowed: Bool, projectConfig: String,
                projectRoot: String, callID: String? = nil, liveEventID: String? = nil, parts: [Part], tipsUSD: Double = 0,
                tips: Int = 0, resumed: Int = 0, heldAfterCall: Bool = false, renamed: String? = nil) {
        self.file = file; self.endedAt = endedAt; self.endReason = endReason; self.request = request; self.apiAllowed = apiAllowed
        self.projectConfig = projectConfig; self.projectRoot = projectRoot; self.callID = callID; self.liveEventID = liveEventID
        self.parts = parts; self.tipsUSD = tipsUSD; self.tips = tips; self.resumed = resumed; self.heldAfterCall = heldAfterCall
        self.renamed = renamed
    }

    public var title: String { (request["title"] as? String) ?? "" }
    /// Lines of every part (NotionGate, Home, the nothing-recorded check).
    public var lines: Int { parts.reduce(0) { $0 + $1.lines } }
    /// The recorded time: each part from its start to its end, without the gaps between parts (the server's duration).
    public var recordedSeconds: Double { parts.reduce(0) { $0 + max(0, $1.ended.timeIntervalSince($1.started)) } }
    public func until() -> Date { endedAt.addingTimeInterval(Self.window) }
    public func expired(now: Date) -> Bool { now >= until() }

    /// AC17: the start request of Continue is the stored part 1 request, unchanged, plus resume_file.
    public func startRequest() -> [String: Any] {
        var r = request
        r["resume_file"] = file
        return r
    }

    /// The call as it is at a part's end (the snapshot the second end works on, and the state the offer reads). The
    /// request gets the renamed title, so a later part and the rebuild write under it; parts add up across continues.
    public static func atPartEnd(previous: ResumableCall?, file: String, endedAt: Date, reason: String, request: [String: Any],
                                 renamed: String?, apiAllowed: Bool, projectConfig: String, projectRoot: String,
                                 callID: String?, liveEventID: String?, partStarted: Date, partLines: Int,
                                 partTipsUSD: Double, partTips: Int, resumed: Int) -> ResumableCall {
        var req = previous?.request ?? request
        if let r = renamed, !r.isEmpty { req["title"] = r }
        let parts = (previous?.parts ?? []) + [Part(started: partStarted, ended: endedAt, lines: partLines)]
        return ResumableCall(file: file, endedAt: endedAt, endReason: reason, request: req, apiAllowed: previous?.apiAllowed ?? apiAllowed,
                             projectConfig: previous?.projectConfig ?? projectConfig, projectRoot: previous?.projectRoot ?? projectRoot,
                             callID: previous?.callID ?? callID, liveEventID: previous?.liveEventID ?? liveEventID, parts: parts,
                             tipsUSD: (previous?.tipsUSD ?? 0) + partTipsUSD, tips: (previous?.tips ?? 0) + partTips,
                             resumed: max(resumed, previous?.resumed ?? 0), heldAfterCall: previous?.heldAfterCall ?? false,
                             renamed: renamed ?? previous?.renamed)
    }

    /// F4.1: the start gates of a normal start (`launch`), in its order: the live tips module, then the account (sign-in
    /// or the required two-factor setup). Returns the i18n key of the first closed gate, or nil. The sign-in check opens
    /// the sign-in window, so it runs only when the module is open.
    public static func startGate(liveTipsAllowed: Bool, signInRequired: () -> Bool) -> String? {
        guard liveTipsAllowed else { return "lock.callClosed" }
        return signInRequired() ? "gate.title" : nil
    }

    /// F4.7: Continue holds the part 1 automatic add when its 40 s timer has not fired yet or its decisions still wait
    /// for the notes. The returned state (held) is written BEFORE the timer is cancelled, so the hold is never lost.
    public static func holdOnContinue(_ s: ResumableCall, timerPending: Bool, waitingForNotes: Bool) -> (state: ResumableCall, cancelTimer: Bool) {
        var out = s
        if timerPending || waitingForNotes { out.heldAfterCall = true }
        return (out, timerPending)
    }

    /// The settings every after-call run of this call reads (the page title, project, database, root, AI permission),
    /// taken from the snapshot and never from CallEngine's live fields (an Up next start replaces those 0.4 s later).
    public var context: CallContext {
        CallContext(request: request, renamed: renamed, projectConfig: projectConfig, projectRoot: projectRoot, apiAllowed: apiAllowed)
    }

    // MARK: JSON (state/resumable-call.json and the snapshot of state/resumed-rebuilds.json)
    static func iso(_ d: Date) -> String { ISO8601DateFormatter().string(from: d) }
    static func date(_ v: Any?) -> Date? { (v as? String).flatMap { ISO8601DateFormatter().date(from: $0) } }

    public func json() -> [String: Any] {
        var o: [String: Any] = ["file": file, "ended_at": Self.iso(endedAt), "end_reason": endReason, "request": request,
                                "api_allowed": apiAllowed, "project_config": projectConfig, "project_root": projectRoot,
                                "parts": parts.map { ["started": Self.iso($0.started), "ended": Self.iso($0.ended), "lines": $0.lines] },
                                "tips_usd": tipsUSD, "tips": tips, "resumed": resumed, "held_after_call": heldAfterCall]
        if let v = callID { o["call_id"] = v }
        if let v = liveEventID { o["live_event_id"] = v }
        if let v = renamed { o["renamed"] = v }
        return o
    }

    /// nil for anything that cannot be continued safely (no file, no request, no end time): such a state is removed.
    public init?(json o: [String: Any]) {
        guard let f = o["file"] as? String, !f.isEmpty, let end = Self.date(o["ended_at"]),
              let req = o["request"] as? [String: Any], !req.isEmpty else { return nil }
        file = f; endedAt = end; request = req
        endReason = (o["end_reason"] as? String) ?? "end_call"
        apiAllowed = (o["api_allowed"] as? Bool) ?? true
        projectConfig = (o["project_config"] as? String) ?? ""
        projectRoot = (o["project_root"] as? String) ?? ""
        callID = o["call_id"] as? String
        liveEventID = o["live_event_id"] as? String
        parts = ((o["parts"] as? [[String: Any]]) ?? []).compactMap { p in
            guard let s = Self.date(p["started"]), let e = Self.date(p["ended"]) else { return nil }
            return Part(started: s, ended: e, lines: (p["lines"] as? Int) ?? 0)
        }
        tipsUSD = (o["tips_usd"] as? Double) ?? 0
        tips = (o["tips"] as? Int) ?? 0
        resumed = (o["resumed"] as? Int) ?? 0
        heldAfterCall = (o["held_after_call"] as? Bool) ?? false
        renamed = o["renamed"] as? String
    }

    public static func load(path: String) -> ResumableCall? {
        guard let d = FileManager.default.contents(atPath: path),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return nil }
        return ResumableCall(json: o)
    }

    /// Atomic (a temp file and a rename), so a crash never leaves half a file.
    @discardableResult public func save(path: String) -> Bool {
        guard let d = try? JSONSerialization.data(withJSONObject: json(), options: [.sortedKeys]) else { return false }
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        return (try? d.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil
    }

    // MARK: the offer
    public enum Offer: Equatable {
        case ready(until: Date)     // Continue call, the tooltip says until when
        case finishing              // disabled: the previous part's engine is still finishing, or its rebuild is pending
        case starting               // disabled: Continue was pressed, the recorder has not answered yet
    }

    /// The button for this call, or nil (no button, no text). No notice for any reason (R6): the type has none.
    public func offer(now: Date, isLive: Bool, switching: Bool, transcriptExists: Bool, enginePending: Bool,
                      rebuildPending: Bool, starting: Bool = false) -> Offer? {
        if starting { return .starting }
        guard !isLive, !switching, transcriptExists, !expired(now: now) else { return nil }
        if enginePending || rebuildPending { return .finishing }
        return .ready(until: until())
    }

    /// The call page shows the button only on the page of this call.
    public func offer(forPage page: String, now: Date, isLive: Bool, switching: Bool, transcriptExists: Bool, enginePending: Bool,
                      rebuildPending: Bool, starting: Bool = false) -> Offer? {
        page == file ? offer(now: now, isLive: isLive, switching: switching, transcriptExists: transcriptExists,
                             enginePending: enginePending, rebuildPending: rebuildPending, starting: starting) : nil
    }

    /// The first check of the app's offer (menu bar panel: `page` nil; call page: its transcript): another call's page
    /// never shows the button, then a Continue the recorder has not answered yet shows "Continuing…" (it is live by then).
    public enum PageCheck: Equatable { case hide, starting, goOn }
    public static func offerPage(page: String?, file: String, startingFile: String?) -> PageCheck {
        if let p = page, p != file { return .hide }
        return startingFile == file ? .starting : .goOn
    }

    /// What the call's history record keeps at a part's end (the server's duration and the continue count): the
    /// whole call's recorded time for a continued part, whether it ended in the app or in the orphan finish after a
    /// restart; nil for a call never continued (the record stays as today).
    public static func historyAtPartEnd(_ snap: ResumableCall?, continued: Bool) -> (recordedSeconds: Double, resumed: Int)? {
        guard continued, let s = snap, s.parts.count > 1 else { return nil }     // no part 1 state: nothing to add up
        return (s.recordedSeconds, s.resumed)
    }

    /// The end of a part found in the orphan finish: the recorder's status file is its last write (a recorder that died
    /// long before the finish ran adds no hours to the recorded time), never later than now.
    public static func orphanEnd(now: Date, statusWritten: Date?) -> Date {
        statusWritten.map { Swift.min($0, now) } ?? now
    }

    /// A continued part of this call started and its end is not written into the state yet: the app's own Continue of
    /// this file (`continuingFile`, until partEnded), or the recorder's status of this file counts more continues than
    /// the state (the state's `resumed` rises only at a part's end). While it is open the state is the only copy of
    /// part 1 (its request, parts, held add): the expiry and launch cleanups never remove it.
    public static func partOpen(state: ResumableCall?, statusFile: String?, statusResumedN: Int?, continuingFile: String?) -> Bool {
        guard let s = state else { return false }
        if continuingFile == s.file { return true }
        guard statusFile == s.file, let n = statusResumedN else { return false }
        return n > s.resumed
    }

    /// Whether the offer may end now. Another start and a hidden or deleted call always end it; the window passing and
    /// the launch cleanup wait for an open part's end (the part's end rewrites the state, the next check removes it).
    public static func mayRemove(_ why: AutoAddRelease.RemoveReason, partOpen: Bool) -> Bool {
        switch why {
        case .expired, .launchCleanup: return !partOpen
        case .otherStart, .hiddenOrDeleted: return true
        }
    }

    /// The orphan finish of a continued part runs once: not when the state already holds that part's end.
    /// A lost state (nil) still runs it, as before (the history record is then left as it is).
    public static func orphanFinishNeeded(state: ResumableCall?, statusResumedN: Int?) -> Bool {
        guard let s = state else { return true }
        return (statusResumedN ?? 1) > s.resumed
    }

    /// What the launch does with the saved state.
    public enum LaunchStep: Equatable {
        case finishOpenPart     // a continued part whose recorder is no longer live: its second end runs now
        case keep               // a live recorder (an orphan): its End call finishes it
        case restoreCheck       // F6: kept only when still valid
    }
    public static func atLaunch(partOpen: Bool, statusLive: Bool) -> LaunchStep {
        if statusLive { return .keep }
        return partOpen ? .finishOpenPart : .restoreCheck
    }

    /// F6: at launch the saved state is kept only when it is in the window, its transcript is there and its project is known.
    public static func restore(_ s: ResumableCall?, now: Date, transcriptExists: (String) -> Bool, projectKnown: (ResumableCall) -> Bool) -> ResumableCall? {
        guard let s = s, !s.expired(now: now), transcriptExists(s.file), projectKnown(s) else { return nil }
        return s
    }

    // MARK: after a part ends
    /// One step of the after-call work of a part's end.
    public enum Step: Equatable {
        case normal                     // today's chain: notes, Notion page, judge, auto-add after 40 s (a call never continued)
        case notesRewrite               // the whole call's notes again (callnotes --rewrite)
        case pageFill(page: String)     // wrapup_notion --page <page> --fill --resumed
        case pageWrite                  // the page as for a normal call (find by date, else create), from the snapshot
        case autoAdd(delay: TimeInterval)   // NotionAutoAdd.afterCall through takeAutoAdd, once
        case judge
    }

    /// The kind of the state/resumed-rebuilds.json entry a continued part's end writes.
    public enum EntryKind: String {
        case rebuild
        case heldOnlyDelayed = "held_only_delayed"     // part 2 with 0 lines: its engine writes the register at its end
        case heldOnlyNow = "held_only_now"             // a refused resume or a failed Continue start: no engine ran
    }

    /// What a part's end runs. `continued`: this part was started by Continue (the app's own flag, not the status: a
    /// refused resume writes no resumed_n). `page`: the call's Notion page (CallHistory.notionURL, else the page_id of
    /// <stem>.notion-blocks.json), nil when part 1 wrote none.
    /// `apiAllowed` false (the project may not use the AI or send data out): nothing runs, as after a normal call of it.
    public static func afterEndSteps(continued: Bool, refused: Bool, partLines: Int, held: Bool, page: String?,
                                     apiAllowed: Bool = true) -> [Step] {
        guard apiAllowed else { return [] }
        guard continued else { return [.normal] }
        if refused { return held ? [.autoAdd(delay: 0)] : [] }
        if partLines == 0 { return held ? [.autoAdd(delay: 40)] : [] }
        return [.notesRewrite, page.map { .pageFill(page: $0) } ?? .pageWrite, .autoAdd(delay: 0), .judge]
    }

    /// Merge with main's PB-92 judge: the rebuild's judge step queues the whole call only while part 1 has no judge
    /// result yet (no `judge` section in <stem>.quality.json, or one still `queued`). A call is judged once: a part 1
    /// already judged, skipped or failed is not judged again (the cap slot, the budget and its one call_quality stay).
    public static func judgeWholeCall(quality: [String: Any]) -> Bool {
        guard let j = quality["judge"] as? [String: Any], let state = j["state"] as? String, !state.isEmpty else { return true }
        return state == "queued"
    }

    /// The whole call's minutes for the quality facts and the judge of a continued part (the short-call rule reads
    /// them); call_ended keeps this part's minutes.
    public static func wholeCallMinutes(partSeconds: Double, priorSeconds: Double?) -> Int {
        min(Int((max(partSeconds, 0) + max(priorSeconds ?? 0, 0)) / 60), 1440)
    }

    public static func entryKind(refused: Bool, partLines: Int) -> EntryKind {
        refused ? .heldOnlyNow : partLines == 0 ? .heldOnlyDelayed : .rebuild
    }

    /// A page_gone answer of the fill: one normal page write from the snapshot, and the fill queue entry goes.
    public static let pageGoneSteps: [Step] = [.pageWrite]

    /// The resume marker lines the recorder writes (EN and UK), the same form as every service line.
    public static let markerPrefixes = ["--- call continued ", "--- дзвінок продовжено "]

    /// The transcript text holds a resume marker: the call was continued (a Notion fill then runs in the resumed mode).
    public static func isContinued(text: String) -> Bool {
        text.split(separator: "\n", omittingEmptySubsequences: true).contains { l in markerPrefixes.contains { l.hasPrefix($0) } }
    }

    public static func isContinued(transcript path: String) -> Bool {
        (try? String(contentsOfFile: path, encoding: .utf8)).map(isContinued(text:)) ?? false
    }

    /// The page_id recorded with the call's Notion blocks (<stem>.notion-blocks.json), "" when none.
    public static func recordedPageID(transcript t: String) -> String {
        let stem = t.hasSuffix(".md") ? String(t.dropLast(3)) : t
        guard let d = FileManager.default.contents(atPath: CallLayout.sidecar(stem, ".notion-blocks.json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return "" }
        return (o["page_id"] as? String) ?? ""
    }

    /// The page of a resumed call: the URL CallHistory has, else the page id recorded with the call's Notion blocks.
    public static func page(notionURL: String?, recordedPageID: String?) -> String? {
        if let u = notionURL, !u.isEmpty { return u }
        if let p = recordedPageID, !p.isEmpty { return p }
        return nil
    }
}

/// PB-130: the settings of one call that an after-call run needs (Notion page write, notes, judge).
public struct CallContext {
    public var request: [String: Any]
    public var renamed: String?
    public var projectConfig: String
    public var projectRoot: String
    public var apiAllowed: Bool
    public init(request: [String: Any], renamed: String?, projectConfig: String, projectRoot: String, apiAllowed: Bool) {
        self.request = request; self.renamed = renamed; self.projectConfig = projectConfig; self.projectRoot = projectRoot
        self.apiAllowed = apiAllowed
    }
    public var slug: String { (request["slug"] as? String) ?? "" }
    public var projectDir: String? { request["project_dir"] as? String }
    public var scheduledAt: String? { request["scheduled_at"] as? String }
    public var callType: String { (request["call_type"] as? String) ?? "" }
    /// The page title: the title given during the call, else the request's.
    public var title: String? { renamed ?? (request["title"] as? String) }
}

/// PB-130: state/resumed-rebuilds.json, one entry per transcript: the call's snapshot, whether the part 1 add is held,
/// the kind and the next step. Written at the continued part's recorder exit BEFORE state/resumable-call.json is
/// rewritten with held_after_call false (the hold always has exactly one owner); removed when its auto-add ran.
public struct ResumedRebuild {
    public var call: ResumableCall
    public var held: Bool
    public var kind: ResumableCall.EntryKind
    /// Index into the planned steps of the next step to run.
    public var step: Int
    public var autoAddDone: Bool
    public var at: Date
    public static let maxAge: TimeInterval = 24 * 3600
    public static let fileName = "resumed-rebuilds.json"

    public init(call: ResumableCall, held: Bool, kind: ResumableCall.EntryKind, step: Int = 0, autoAddDone: Bool = false, at: Date) {
        self.call = call; self.held = held; self.kind = kind; self.step = step; self.autoAddDone = autoAddDone; self.at = at
    }

    public func json() -> [String: Any] {
        ["call": call.json(), "held": held, "kind": kind.rawValue, "step": step, "auto_add_done": autoAddDone,
         "at": ResumableCall.iso(at)]
    }

    public init?(json o: [String: Any]) {
        guard let c = (o["call"] as? [String: Any]).flatMap(ResumableCall.init(json:)),
              let k = (o["kind"] as? String).flatMap(ResumableCall.EntryKind.init(rawValue:)),
              let at = ResumableCall.date(o["at"]) else { return nil }
        call = c; kind = k; self.at = at
        held = (o["held"] as? Bool) ?? false
        step = (o["step"] as? Int) ?? 0
        autoAddDone = (o["auto_add_done"] as? Bool) ?? false
    }

    public static func load(path: String) -> [String: ResumedRebuild] {
        guard let d = FileManager.default.contents(atPath: path),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: [String: Any]] else { return [:] }
        var out: [String: ResumedRebuild] = [:]
        for (k, v) in o { if let e = ResumedRebuild(json: v) { out[k] = e } }
        return out
    }

    @discardableResult public static func save(_ all: [String: ResumedRebuild], path: String) -> Bool {
        if all.isEmpty { try? FileManager.default.removeItem(atPath: path); return true }
        guard let d = try? JSONSerialization.data(withJSONObject: all.mapValues { $0.json() }, options: [.sortedKeys]) else { return false }
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        return (try? d.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil
    }

    /// The steps this entry still has to run (from `step`). A rebuild entry older than 24 hours keeps only its auto-add
    /// (when held), so a hold is never lost by age.
    public func remaining(now: Date, page: String?) -> [ResumableCall.Step] {
        if now.timeIntervalSince(at) > Self.maxAge {
            return held && !autoAddDone ? [.autoAdd(delay: 0)] : []
        }
        let all: [ResumableCall.Step]
        switch kind {
        case .rebuild: all = ResumableCall.afterEndSteps(continued: true, refused: false, partLines: 1, held: held, page: page,
                                                          apiAllowed: call.apiAllowed)
        case .heldOnlyDelayed: all = held ? [.autoAdd(delay: 40)] : []
        case .heldOnlyNow: all = held ? [.autoAdd(delay: 0)] : []
        }
        return Array(all.dropFirst(min(step, all.count)))
    }

    /// The continued part ended: the entry (with the hold copied from the state) and the state rewritten without the
    /// hold. The caller writes the entry first, then the state.
    public static func atExit(_ state: ResumableCall, kind: ResumableCall.EntryKind, now: Date) -> (entry: ResumedRebuild, state: ResumableCall) {
        var s = state
        s.heldAfterCall = false
        return (ResumedRebuild(call: state, held: state.heldAfterCall, kind: kind, at: now), s)
    }

    /// Only a rebuild entry is written always; a held-only entry only when something is held.
    public static func needsEntry(kind: ResumableCall.EntryKind, held: Bool) -> Bool { kind == .rebuild || held }
}

/// PB-130: the one test-and-clear step every release of the held part 1 auto-add goes through (main queue only).
public enum AutoAddRelease {
    public enum Caller: Equatable { case entryStep, onRemove, launchCleanup }

    /// true only to the one caller that should run NotionAutoAdd.afterCall for `file`. While the call has an entry, only
    /// the entry's own step runs it (also when a crash left the hold in both files); the state's flag is cleared then.
    public static func take(file: String, by: Caller, entries: inout [String: ResumedRebuild], state: inout ResumableCall?) -> Bool {
        if var e = entries[file] {
            if state?.file == file { state?.heldAfterCall = false }
            guard by == .entryStep, !e.autoAddDone else { return false }
            e.autoAddDone = true
            entries[file] = e
            return true
        }
        guard by != .entryStep, var s = state, s.file == file, s.heldAfterCall else { return false }
        s.heldAfterCall = false
        state = s
        return true
    }

    /// Why the offer ends: another call started, the window passed, the launch cleanup, the call was hidden or deleted.
    public enum RemoveReason: Equatable { case otherStart, expired, launchCleanup, hiddenOrDeleted }

    /// The offer ends and the state file goes: true when the held part 1 add runs now (only while the hold is still in the
    /// state, before the continued part's exit moved it); a hidden or deleted call drops it, as afterCall does today.
    public static func onRemove(reason: RemoveReason, entries: inout [String: ResumedRebuild], state: inout ResumableCall?) -> Bool {
        guard let f = state?.file else { return false }
        if reason == .hiddenOrDeleted { state?.heldAfterCall = false; return false }
        return take(file: f, by: reason == .launchCleanup ? .launchCleanup : .onRemove, entries: &entries, state: &state)
    }
}

/// PB-130 (R5): the Drive name of a recording file follows the CALL part, not the file number. A call never continued
/// keeps today's names ("... (part n)" from the file number); a file of call part N >= 2 is "(part N)", or
/// "(part N, file m)" when that name is already taken in the call. The time is the start of that recording file.
public enum RecordingNames {
    public static func driveName(title: String, part p: RecordingMeta.Part, all: [RecordingMeta.Part]) -> String {
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd HH.mm"; f.locale = Locale(identifier: "en_US_POSIX")
        let clean = title.replacingOccurrences(of: "/", with: "-")
        let ext = p.kind == "audio" ? ".m4a" : ".mp4"
        return f.string(from: p.started) + " " + clean + suffix(p, all) + ext
    }

    static func fileNumber(_ file: String) -> Int? {
        file.range(of: "\\.recording-[0-9]+\\.", options: .regularExpression).flatMap { Int(String(file[$0].dropFirst(11).dropLast())) }
    }

    static func suffix(_ p: RecordingMeta.Part, _ all: [RecordingMeta.Part]) -> String {
        guard let cp = p.callPart, cp >= 2 else { return fileNumber(p.file).map { " (part \($0))" } ?? "" }
        let before = Array(all.prefix { $0.file != p.file })
        let used = Set(before.map { b in suffix(b, all) })
        if !used.contains(" (part \(cp))") { return " (part \(cp))" }
        var m = max(2, before.filter { $0.callPart == cp }.count + 1)
        while used.contains(" (part \(cp), file \(m))") { m += 1 }
        return " (part \(cp), file \(m))"
    }
}
