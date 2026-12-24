import AppKit
import LiveTipsCore
import PacenoteCallsCore

/// PB-130 (Calls > Continue an ended call with live tips). The rules are pure values in LiveTipsCore
/// (ResumableCallCore.swift); this file only reads and writes the two state files and runs the steps they plan:
/// - state/resumable-call.json: the last ended call while it can be continued (60 minutes, no other start since);
/// - state/resumed-rebuilds.json: the second end's rebuild of a continued call, until its auto-add ran.
/// This feature posts no notice after any end (R6); only the failure of a Continue the PM pressed is said.
extension CallEngine {
    // MARK: state files

    func loadResumable() -> ResumableCall? { ResumableCall.load(path: resumablePath) }
    func saveResumable(_ s: ResumableCall?) {
        if let s {
            if !s.save(path: resumablePath) { AppLog.app("continue: state not saved call=\(AppLog.stem(s.file))") }
        } else { try? FileManager.default.removeItem(atPath: resumablePath) }
        if Thread.isMainThread {
            MainActor.assumeIsolated { LiveStatusStore.shared.setResumable(s, fileExists: s != nil) }
        } else {
            DispatchQueue.main.async { MainActor.assumeIsolated { LiveStatusStore.shared.setResumable(s, fileExists: s != nil) } }
        }
    }
    func loadRebuilds() -> [String: ResumedRebuild] { ResumedRebuild.load(path: rebuildsPath) }
    func saveRebuilds(_ e: [String: ResumedRebuild]) {
        if !ResumedRebuild.save(e, path: rebuildsPath) { AppLog.app("continue: rebuild entries not saved (\(e.count))") }
        if Thread.isMainThread {
            MainActor.assumeIsolated { LiveStatusStore.shared.setRebuilds(e) }
        } else {
            DispatchQueue.main.async { MainActor.assumeIsolated { LiveStatusStore.shared.setRebuilds(e) } }
        }
    }

    /// The offer ends (another start, the window passed, the launch cleanup, the call hidden or deleted). A part 1 add
    /// still held in the state runs once now (never for a hidden or deleted call), through the one test-and-clear step.
    @MainActor func offerEnds(_ why: AutoAddRelease.RemoveReason) {
        guard FileManager.default.fileExists(atPath: resumablePath) else { return }
        var state = loadResumable()
        // review r8: a continued part whose end is not written yet keeps the state (the only copy of part 1 and its hold)
        guard ResumableCall.mayRemove(why, partOpen: continuedPartOpen(state)) else {
            AppLog.app("continue: offer kept (\(why)), a continued part has not ended" + (state.map { " call=\(AppLog.stem($0.file))" } ?? ""))
            return
        }
        var entries = loadRebuilds()
        let file = state?.file
        let run = AutoAddRelease.onRemove(reason: why, entries: &entries, state: &state)
        saveResumable(nil)
        AppLog.app("continue: offer ended (\(why))" + (file.map { " call=\(AppLog.stem($0))" } ?? ""))
        if run, let f = file { NotionAutoAdd.afterCall(file: f) }
    }

    /// PB-164 (fix round 8): `offerEnds` with its file steps off the main thread (a call start, the menu bar's and the
    /// call page's cleanup). What it decides from the main thread (the status, the part being continued) is taken here;
    /// the state files are read and changed on the save queue, in order with the other state saves. A part 1 add still
    /// held runs once, back on the main thread.
    @MainActor func offerEndsOffMain(_ why: AutoAddRelease.RemoveReason) {
        guard offerEnding.insert("\(why)").inserted else { return }     // the 1 s menu bar refresh asks again meanwhile
        let st = LiveStatusStore.shared.status, cont = continuing?.file
        let path = resumablePath
        BackgroundIO.saveQueue.async { [self] in
            var run = false, file: String?
            if FileManager.default.fileExists(atPath: path) {
                var state = loadResumable()
                let open = ResumableCall.partOpen(state: state, statusFile: st.file, statusResumedN: st.resumedN, continuingFile: cont)
                if !ResumableCall.mayRemove(why, partOpen: open) {
                    AppLog.app("continue: offer kept (\(why)), a continued part has not ended" + (state.map { " call=\(AppLog.stem($0.file))" } ?? ""))
                } else {
                    var entries = loadRebuilds()
                    file = state?.file
                    run = AutoAddRelease.onRemove(reason: why, entries: &entries, state: &state)
                    saveResumable(nil)
                    AppLog.app("continue: offer ended (\(why))" + (file.map { " call=\(AppLog.stem($0))" } ?? ""))
                }
            }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.offerEnding.remove("\(why)")
                    if run, let f = file { NotionAutoAdd.afterCall(file: f) }
                }
            }
        }
    }

    /// A continued part of the saved call has started and its end is not in the state yet (ResumableCall.partOpen).
    @MainActor func continuedPartOpen(_ s: ResumableCall?, status: EngineStatus? = nil) -> Bool {
        let st = status ?? LiveStatusStore.shared.status
        return ResumableCall.partOpen(state: s, statusFile: st.file, statusResumedN: st.resumedN, continuingFile: continuing?.file)
    }

    /// What the menu bar panel and the call page show (nil: no button, no text). `page`: the call page's transcript.
    /// `cleanup` false (the call page's view body): only reads cached state, never touches the file system on the main thread.
    @MainActor func continueOffer(page: String? = nil, cleanup: Bool = true, isLive liveOverride: Bool? = nil) -> ResumableCall.Offer? {
        let store = LiveStatusStore.shared
        guard let s = store.resumable else { return nil }
        let now = Date()
        switch ResumableCall.offerPage(page: page, file: s.file, startingFile: continueStarting) {
        case .hide: return nil
        case .starting: return .starting
        case .goOn: break
        }
        let live = liveOverride ?? CallLiveState.isLive(engineRunning: isRunning, statusState: store.status.state)
        if live { return nil }          // during a continued part the state holds its add: never removed from here
        if continuedPartOpen(s, status: store.status) { return nil }      // the recorder stopped, the part's end is not written yet (review r8)
        if s.expired(now: now) { if cleanup { offerEndsOffMain(.expired) }; return nil }     // PB-164: the files off main
        let rec = CallHistory.shared.records.first { $0.file == s.file }
        if !store.resumableFileExists || rec?.hidden == true {
            if cleanup { offerEndsOffMain(.hiddenOrDeleted) }
            return nil
        }
        return s.offer(now: now, isLive: false, switching: UpNext.shared.switchingTo != nil, transcriptExists: true,
                       enginePending: sidecar?.isRunning == true, rebuildPending: store.rebuilds[s.file] != nil,
                       starting: continueStarting == s.file)
    }

    /// "Continue "{title}" with live tips. Available until {time}."
    @MainActor func continueTooltip() -> String {
        guard let s = LiveStatusStore.shared.resumable else { return "" }
        let f = DateFormatter(); f.dateFormat = "HH:mm"
        return L("continue.tooltip", ["title": s.context.title ?? "", "time": f.string(from: s.until())])
    }

    // MARK: Continue

    /// Continue call was pressed. Returns an error line for the place that asked (nil: started, or nothing to do).
    /// `signInRequired` is the account gate of `launch` (AppDelegate.gatedToSignIn, it opens the sign-in window when closed).
    @MainActor func continueCall(signInRequired: () -> Bool, onReady: @escaping (EngineStatus) -> Void) -> String? {
        guard var s = loadResumable(), !s.expired(now: Date()) else { return nil }
        guard FileManager.default.fileExists(atPath: s.file) else {
            offerEnds(.hiddenOrDeleted)
            return L("continue.gone")
        }
        guard !isRunning, sidecar?.isRunning != true, loadRebuilds()[s.file] == nil, !continuedPartOpen(s) else { return nil }
        // PB-262: the recorder still writes this call's tail (same file, same row seqs): the next part waits for it
        if Self.tailsRunning.contains(s.file) { return L("eng.tailContinue") }
        if CallStartState.shared.starting != nil { return L("call.starting") }    // PB-99: a start from Home or Get ready is running
        // F4.1: the module and account gates of a normal start, before anything is held or changed
        if let key = ResumableCall.startGate(liveTipsAllowed: ModuleGate.allow("live_tips"), signInRequired: signInRequired) {
            AppLog.app("continue: not started, gate \(key)")
            return L(key)
        }
        // PB-131: the background update installs a part of Python: the continue waits, as a new call does
        if let hold = ComponentRefresher.shared.holdStart() { return hold }
        // the readiness check of a normal start; a transcript-only answer records the part without the tips engine
        var tips = s.apiAllowed
        tipsEngineBlocked = false
        switch readiness() {
        case .blocked(let missing):
            AppLog.app("continue: not started, missing " + missing.joined(separator: ","))
            AnalyticsTracker.shared.track("call_blocked", ["reason": "base_missing"])
            SetupWindow.show()
            return L("continue.failed", ["why": L("ready.blocked", ["parts": missing.compactMap { SetupWindow.model.step($0)?.title }.joined(separator: ", ")])])
        case .transcriptOnly(let why):
            AppLog.app("continue: transcript only (\(why))")
            AnalyticsTracker.shared.track("call_blocked", ["reason": why])
            startReady = false; tips = false
            if why == "tips_missing" { tipsEngineBlocked = true }
        case .ready: startReady = true
        }
        // PB-145: one call per meeting on this Mac, as launchChecked; a refusal holds and changes nothing
        var lock: MeetingCallLock?
        if !isRunning, let key = MeetingCallLock.key(calendarEventID: s.liveEventID) {
            meetingLock?.release(); meetingLock = nil          // no call runs here: a kept lock is stale
            switch MeetingCallLock.acquire(key: key, holder: L("app.name")) {
            case .success(let l): lock = l
            case .failure(let held):
                AppLog.app("continue: not started, the meeting's call runs in another app")
                return held.holder.map { L("call.heldElsewhere", ["app": $0]) } ?? L("call.heldElsewhere.unnamed")
            }
        }
        // F4.7: the part 1 add is held (written first), then its 40 s timer is cancelled and its decisions stop waiting
        let hold = ResumableCall.holdOnContinue(s, timerPending: autoAddWork?.file == s.file,
                                                waitingForNotes: NotionAutoAdd.isWaiting(file: s.file))
        s = hold.state
        saveResumable(s)
        if hold.cancelTimer { autoAddWork?.work.cancel(); autoAddWork = nil }
        NotionAutoAdd.cancelWaiting(file: s.file)
        let before = (currentCallID, liveEventID)
        currentCallID = s.callID.flatMap(UUID.init(uuidString:)); liveEventID = s.liveEventID
        continueStarting = s.file
        AppLog.app("continue: pressed call=\(AppLog.stem(s.file))" + (s.heldAfterCall ? " (after-call add held)" : ""))
        if let err = begin(request: s.request, apiAllowed: tips, preflighted: false, resume: s, onReady: onReady) {
            lock?.release()
            (currentCallID, liveEventID) = before
            continueFailed(s, why: err)
            return nil
        }
        if let lock { meetingLock?.release(); meetingLock = lock }     // released at the part's end (recorder exit)
        return nil
    }

    /// The recorder refused the resume, or the start failed: say why (it answers the click), run the held add now, once.
    /// The call stays resumable.
    @MainActor func continueFailed(_ r: ResumableCall, why: String) {
        continueStarting = nil; continuing = nil
        let state = loadResumable() ?? r
        if state.heldAfterCall, state.file == r.file {
            var entries = loadRebuilds()
            let x = ResumedRebuild.atExit(state, kind: .heldOnlyNow, now: Date())
            entries[r.file] = x.entry; saveRebuilds(entries)          // the entry first, then the state without the hold
            saveResumable(x.state)
            runRebuild(file: r.file)
        }
        AppLog.app("continue: failed call=\(AppLog.stem(r.file)) \(why.prefix(200))")
        // the recorder's refusal is an English service line (the log keeps it): the PM reads it in the window language
        let text = why.isEmpty ? L("continue.unknown") : why.hasPrefix("resume refused") ? L("continue.refused") : String(why.prefix(200))
        notify(L("continue.failed", ["why": text]), level: .error)
    }

    // MARK: a part's end

    /// The recorder of a part ended (called before callEnded is posted, the one writer of both files). Writes the state
    /// the offer reads and, for a continued part, its state/resumed-rebuilds.json entry first (the hold moves into it).
    /// Returns the call's snapshot (nil when there is no transcript: nothing to continue).
    @MainActor func partEnded(file: String?, resume: ResumableCall?, accepted: Int?, apiAllowed: Bool) -> ResumableCall? {
        continueStarting = nil
        continuing = nil        // the part's end is written below: the cleanups may remove the state again (review r8)
        guard let f = file else { saveResumable(nil); return nil }
        let prev = resume.map { r in loadResumable().flatMap { $0.file == f || $0.file == r.file ? $0 : nil } ?? r }
        let snap = ResumableCall.atPartEnd(previous: prev, file: f, endedAt: Date(), reason: endReason, request: callRequest,
                                           renamed: renamed, apiAllowed: apiAllowed, projectConfig: projectConfig,
                                           projectRoot: projectRoot, callID: currentCallID?.uuidString, liveEventID: liveEventID,
                                           partStarted: partStarted ?? Date(), partLines: lastLines, partTipsUSD: liveSpent,
                                           partTips: liveTips, resumed: accepted ?? prev?.resumed ?? 0)
        if resume != nil {
            let kind = ResumableCall.entryKind(refused: false, partLines: lastLines)
            let x = ResumedRebuild.atExit(snap, kind: kind, now: Date())
            if ResumedRebuild.needsEntry(kind: kind, held: x.entry.held) {
                var e = loadRebuilds(); e[f] = x.entry; saveRebuilds(e)
            }
            saveResumable(x.state)
            AppLog.app("continue: part \(snap.resumed + 1) ended (\(kind.rawValue)) call=\(AppLog.stem(f))")
        } else {
            var s = snap; s.heldAfterCall = false
            saveResumable(s)
        }
        return snap
    }

    /// The app was restarted during a continued part (finishOrphan): the second end from the saved state.
    /// `statusWritten`: the status file's last write by the recorder (read before finishOrphan marks a dead one stopped).
    /// `projectConfig` (PB-262): the orphan's own, taken at its saved moment, when a next call may be live by now.
    @MainActor func orphanPartEnded(file: String, status st: EngineStatus, apiAllowed: Bool, statusWritten: Date?,
                                    projectConfig orphanConfig: String? = nil) {
        let prev = loadResumable().flatMap { $0.file == file ? $0 : nil }
        // once per part: the launch finish and a later End call never both write the end (review r8)
        guard ResumableCall.orphanFinishNeeded(state: prev, statusResumedN: st.resumedN) else {
            AppLog.app("continue: orphaned part already ended call=\(AppLog.stem(file))")
            return
        }
        let started = (st.resumedAt).flatMap { ISO8601DateFormatter().date(from: $0) } ?? Date()
        let req: [String: Any] = prev?.request ?? ["slug": st.slug ?? ""]
        let ended = ResumableCall.orphanEnd(now: Date(), statusWritten: statusWritten)
        let snap = ResumableCall.atPartEnd(previous: prev, file: file, endedAt: ended, reason: "orphan", request: req,
                                           renamed: prev?.renamed, apiAllowed: prev?.apiAllowed ?? apiAllowed,
                                           projectConfig: prev?.projectConfig ?? orphanConfig ?? projectConfig, projectRoot: prev?.projectRoot ?? "",
                                           callID: nil, liveEventID: nil, partStarted: started, partLines: st.lines,
                                           partTipsUSD: 0, partTips: 0, resumed: st.resumedN ?? 1)
        let kind = ResumableCall.entryKind(refused: false, partLines: st.lines)
        let x = ResumedRebuild.atExit(snap, kind: kind, now: Date())
        if ResumedRebuild.needsEntry(kind: kind, held: x.entry.held) {
            var e = loadRebuilds(); e[file] = x.entry; saveRebuilds(e)
        }
        saveResumable(x.state)
        AppLog.app("continue: orphaned part ended (\(kind.rawValue)) call=\(AppLog.stem(file))")
        // no callEnded is posted here: the history record gets the whole call's recorded time (the server's duration,
        // AC12) as a part ended in the app does, and the server copy is sent again once the rebuild's notes are likely in
        if let h = ResumableCall.historyAtPartEnd(snap, continued: true) {
            CallHistory.shared.setRecorded(file: file, seconds: h.recordedSeconds, resumed: h.resumed)
        }
        runRebuild(file: file)
        DispatchQueue.main.asyncAfter(deadline: .now() + 120) { MainActor.assumeIsolated { CallSyncService.shared.sync(file) } }
    }

    /// The call's files moved to another project: the offer and a pending rebuild follow them.
    func continueMoved(from old: String, to new: String, root: String, config: String) {
        if var s = loadResumable(), s.file == old {
            s.file = new; s.projectConfig = config; s.projectRoot = root; s.request["project_dir"] = root
            saveResumable(s)
        }
        var e = loadRebuilds()
        if var x = e.removeValue(forKey: old) {
            x.call.file = new; x.call.projectConfig = config; x.call.projectRoot = root; x.call.request["project_dir"] = root
            e[new] = x; saveRebuilds(e)
        }
    }

    // MARK: the second end: one rebuild over the whole call (2.5)

    /// Runs the entry's remaining steps in order (notes, page, auto-add, judge), each from the snapshot. A step is done
    /// when its run returns, ok or not, so the entry (and "Finishing the call…") never outlasts the runs.
    @MainActor func runRebuild(file: String) {
        guard loadRebuilds()[file] != nil else { return }
        if Self.rebuildsRunning.contains(file) { return }
        Self.rebuildsRunning.insert(file)
        waitForPartOneWork(file: file, tries: 0) { [weak self] in
            guard let self, let e = self.loadRebuilds()[file] else { Self.rebuildsRunning.remove(file); return }
            let page = ResumableCall.page(notionURL: CallHistory.shared.records.first { $0.file == file }?.notionURL,
                                          recordedPageID: ResumableCall.recordedPageID(transcript: file))
            let steps = e.remaining(now: Date(), page: page)
            AppLog.app("continue: rebuild \(steps.count) step(s) call=\(AppLog.stem(file))")
            self.runSteps(file: file, steps: steps[...], call: e.call, entry: e)
        }
    }

    /// PB-130: the rebuilds running now (main thread only), so a launch resume never runs one twice.
    @MainActor private static var rebuildsRunning = Set<String>()

    /// Step 0: part 1's notes and page write must have returned first, so the page is never written twice.
    @MainActor private func waitForPartOneWork(file: String, tries: Int, then: @escaping @MainActor () -> Void) {
        let busy = Self.notesInWork.contains(CallNotes.path(file)) || Self.notionWrites.contains(file) || Self.notionFills.contains(file)
        guard busy, tries < 450 else { then(); return }        // at most 15 minutes
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
            MainActor.assumeIsolated { self.waitForPartOneWork(file: file, tries: tries + 1, then: then) }
        }
    }

    @MainActor private func stepDone(file: String) {
        var e = loadRebuilds()
        guard var x = e[file] else { return }
        x.step += 1; e[file] = x; saveRebuilds(e)
    }

    @MainActor private func runSteps(file: String, steps: ArraySlice<ResumableCall.Step>, call: ResumableCall, entry: ResumedRebuild) {
        guard let step = steps.first else {
            var e = loadRebuilds(); e[file] = nil; saveRebuilds(e)
            Self.rebuildsRunning.remove(file)
            AppLog.app("continue: rebuild done call=\(AppLog.stem(file))")
            // PB-15 A7: the whole continued call is analyzed again (its first part may have a run already)
            CallAnalysisService.shared.afterCall(file: file, apiAllowed: call.apiAllowed, wholeCall: true)
            return
        }
        let next: @MainActor () -> Void = { [weak self] in
            self?.stepDone(file: file)
            self?.runSteps(file: file, steps: steps.dropFirst(), call: call, entry: entry)
        }
        let ctx = call.context
        switch step {
        case .normal: next()
        case .notesRewrite:
            rewriteCallNotes(file: file, syncNotion: false, done: { err, _ in
                if let err { AppLog.app("continue: notes rewrite failed (part 1 notes stay) call=\(AppLog.stem(file)) \(err.prefix(120))") }
                next()
            }, busy: { [weak self] in
                // PB-377: part 1's notes run outlived an app restart: the same step again once it is done
                DispatchQueue.main.asyncAfter(deadline: .now() + 30) {
                    MainActor.assumeIsolated { self?.runSteps(file: file, steps: steps, call: call, entry: entry) }
                }
            })
        case .pageFill(let page):
            fillNotionNotes(file: file, page: page, resumed: true) { [weak self] r in
                guard let self else { return }
                if (r["code"] as? String) == "page_gone" {
                    // the part 1 page is deleted or in the trash: one page as for a normal call, from the snapshot
                    AppLog.app("continue: Notion page gone, writing it again call=\(AppLog.stem(file))")
                    CallHistory.shared.setNotion(file: file, url: "")
                    self.writeToNotion(file: file, lines: call.lines, ctx: ctx) { MainActor.assumeIsolated { next() } }
                } else { next() }
            }
        case .pageWrite:
            writeToNotion(file: file, lines: call.lines, ctx: ctx) { MainActor.assumeIsolated { next() } }
        case .autoAdd(let planned):
            // the part's tips engine writes the register when it exits (up to 25 s after the recorder): a rebuild's add
            // waits at least 40 s after the part's end, as today's add does, so part 2 items are in the register
            let floor = entry.kind == .rebuild ? 40 - Date().timeIntervalSince(entry.at) : 0
            let delay = max(planned, floor, 0)
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                MainActor.assumeIsolated {
                    guard let self else { return }
                    var entries = self.loadRebuilds()
                    var state = self.loadResumable()
                    if AutoAddRelease.take(file: file, by: .entryStep, entries: &entries, state: &state) {
                        self.saveRebuilds(entries)
                        if let s = state, s.file == file { self.saveResumable(s) }
                        NotionAutoAdd.afterCall(file: file)          // part 1 (held) and part 2 items, once
                    }
                    next()
                }
            }
        case .judge:
            let qPath = CallLayout.sidecar(of: file, ".quality.json")
            let q = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: qPath)))) as? [String: Any] ?? [:]
            if ResumableCall.judgeWholeCall(quality: q) {
                runJudge(file: file, request: ctx.request, tips: CallPageEdit.tipsFile(file))
            } else {
                AppLog.app("continue: part 1 already has a judge result, the call is judged once call=\(AppLog.stem(file))")
            }
            next()
        }
    }

    // MARK: launch

    /// F6: pending rebuilds resume first (they own any held add), then the saved offer is kept only when it is still
    /// valid; otherwise it is removed (its held add runs once through the same test-and-clear step).
    @MainActor func continueAtLaunch() {
        for f in loadRebuilds().keys { runRebuild(file: f) }
        guard FileManager.default.fileExists(atPath: resumablePath) else { return }
        let st = EngineStatus.load(path: statusPath)
        let saved = loadResumable()
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        let open = ResumableCall.partOpen(state: saved, statusFile: st.file, statusResumedN: st.resumedN, continuingFile: nil)
        switch ResumableCall.atLaunch(partOpen: open, statusLive: ["recording", "standby", "loading_model"].contains(st.state)) {
        case .keep: return                  // an orphaned live part: its End call finishes it
        case .finishOpenPart:
            // review r8: the recorder of a continued part stopped while the app was closed: its second end runs now,
            // from the kept state (nobody presses End call for it)
            guard let s = saved, FileManager.default.fileExists(atPath: s.file) else { offerEnds(.hiddenOrDeleted); return }
            let written = (try? FileManager.default.attributesOfItem(atPath: statusPath))?[.modificationDate] as? Date
            let api = reg.projects.first { $0.slug == st.slug }?.apiAllowed ?? s.apiAllowed
            AppLog.app("continue: launch finishes a continued part that ended while the app was closed call=\(AppLog.stem(s.file))")
            orphanPartEnded(file: s.file, status: st, apiAllowed: api, statusWritten: written)
            return
        case .restoreCheck: break
        }
        let ok = ResumableCall.restore(loadResumable(), now: Date(), transcriptExists: { FileManager.default.fileExists(atPath: $0) },
                                       projectKnown: { c in
                                           c.context.slug.isEmpty || reg.projects.contains { $0.slug == c.context.slug }
                                               || c.context.projectDir.map { FileManager.default.fileExists(atPath: $0) } == true
                                       })
        if ok == nil { offerEnds(.launchCleanup) }
    }
}
