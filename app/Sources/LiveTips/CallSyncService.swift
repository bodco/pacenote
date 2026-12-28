import AppKit
import Combine
import Foundation
import LiveTipsCore

/// 0.12.0 (B8b, server ADR 9): sends a call's notes, decisions, tasks, Meeting Sheet and Drive links to the Pacenote
/// server, for projects with "Sync to Pacenote server" on (off by default) and only while signed in. A call goes
/// after it ends (once the notes are likely written), when its page opens, and at launch for the last 30 days; each
/// time only the parts that changed. No network or a server error just waits for the next time. A call deleted on
/// another device (410) is marked and never sent again by itself. Rules and payloads: LiveTipsCore/CallSyncCore.swift.
@MainActor
final class CallSyncService: ObservableObject {
    static let shared = CallSyncService()

    @Published private(set) var running: Set<String> = []      // 0.12.1: the call page shows "Syncing"
    @Published private(set) var stateVersion = 0
    private var stateCache: [String: (checkedAt: Date, state: CallSync.State?)] = [:]
    private var stateLoading = Set<String>()
    /// PB-164 (fix round 2): a toggle bumps the call's generation, so a background read started before it cannot
    /// overwrite the toggled state; the toggles read, change and write the file on one serial queue.
    private var stateGen: [String: Int] = [:]
    private static var stateQueue: DispatchQueue { CallSync.stateQueue }
    /// PB-164 (fix round 3): a sync asked for while the call was busy (a toggle during a sync) runs once it ends.
    private var syncAgain = Set<String>()
    private var started = false

    /// Runs `work` on the state queue and returns its result to the caller (the main actor).
    private func onStateQueue<T>(_ work: @escaping () -> T) async -> T {
        await withCheckedContinuation { c in Self.stateQueue.async { c.resume(returning: work()) } }
    }

    func cachedState(for transcript: String) -> CallSync.State? {
        if let entry = stateCache[transcript] {
            if Date().timeIntervalSince(entry.checkedAt) >= 15 { loadStateInBackground(transcript) }
            return entry.state
        }
        loadStateInBackground(transcript)
        return nil
    }

    private func loadStateInBackground(_ transcript: String, force: Bool = false) {
        guard !transcript.isEmpty else { return }
        if !force, stateLoading.contains(transcript) { return }
        stateLoading.insert(transcript)
        let path = CallSync.statePath(transcript: transcript)
        let prev = stateCache[transcript]?.state
        let gen = stateGen[transcript, default: 0]
        Self.stateQueue.async {
            let result = CallSync.State.read(path)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.stateLoading.remove(transcript)
                    guard self.stateGen[transcript, default: 0] == gen else { return }     // a toggle came after this read
                    // PB-164 (fix round 4): not readable now: the last known state stays on screen, read again later
                    let loaded: CallSync.State?
                    switch result {
                    case .failed: self.stateCache[transcript] = (Date(), self.stateCache[transcript]?.state); return
                    case .missing: loaded = nil
                    case .state(let s): loaded = s
                    }
                    let changed = self.stateCache[transcript] == nil
                        || prev?.callID != loaded?.callID
                        || prev?.orgID != loaded?.orgID
                        || prev?.isPrivate != loaded?.isPrivate
                        || prev?.skip != loaded?.skip
                        || prev?.removed != loaded?.removed
                        || prev?.deletedElsewhere != loaded?.deletedElsewhere
                        || prev?.error != loaded?.error
                        || prev?.syncedAt != loaded?.syncedAt
                    self.stateCache[transcript] = (Date(), loaded)
                    if changed { self.stateVersion += 1 }
                }
            }
        }
    }

    private func cacheState(_ state: CallSync.State, for transcript: String) {
        stateCache[transcript] = (Date(), state)
        stateVersion += 1
    }
    private var sessionWait: AnyCancellable?             // 0.13.1: the launch sweep waits for the saved session
    private var projectIDs: [String: String] = [:]          // "<account email>|<local slug>" -> server project id
    private var projectsPath: URL { AppPaths.support.appendingPathComponent("server-projects.json") }

    private init() {
        if let d = try? Data(contentsOf: projectsPath), let m = try? JSONDecoder().decode([String: String].self, from: d) { projectIDs = m }
        // PB-122-int-G: the manifest copy starts empty; a call counts as wiped only after the first real answer from the core
        manifestWatch = WorkspacePending.shared.$entries.dropFirst().first().sink { [weak self] _ in self?.manifestSeen = true }
    }

    @Published private(set) var manifestSeen = false
    private var manifestWatch: AnyCancellable?

    /// This Mac's part of every client call id (stable, not the hardware id).
    static var deviceKey: String {
        let k = "pacenoteSyncDevice"
        if let v = UserDefaults.standard.string(forKey: k), !v.isEmpty { return v }
        let v = String(UUID().uuidString.lowercased().prefix(8))
        UserDefaults.standard.set(v, forKey: k)
        return v
    }

    func start() {
        guard !started, !SheetShots.active else { return }
        started = true
        NotificationCenter.default.addObserver(forName: CallEngine.callEnded, object: nil, queue: .main) { n in
            let file = n.userInfo?["file"] as? String ?? ""
            guard !file.isEmpty else { return }
            var meta: [String: String] = [:]
            for k in ["call_type", "audience", "language"] + CallSync.eventMetaKeys { if let v = n.userInfo?[k] as? String, !v.isEmpty { meta[k] = v } }
            MainActor.assumeIsolated { CallSyncService.shared.remember(meta: meta, transcript: file) }
            // the notes are written in the background after the call; the call page and the next launch send later changes
            DispatchQueue.main.asyncAfter(deadline: .now() + 120) { MainActor.assumeIsolated { CallSyncService.shared.sync(file) } }
        }
        // 0.13.1: the account reads its saved session from the Keychain in the background, so right after launch it is
        // not signed in yet and the sweep skipped every call. Sweep once the session is there (now or when it loads).
        sessionWait = PacenoteAccount.shared.$session.compactMap { $0 }.first().receive(on: DispatchQueue.main).sink { _ in
            MainActor.assumeIsolated { CallSyncService.shared.sweep() }
        }
        // 0.17.0 (B6b): joined or left an organization: a call of an organization left goes home (the server moved it)
        NotificationCenter.default.addObserver(forName: PacenoteAccount.orgsChanged, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { CallSyncService.shared.sweep() }
        }
        // PB-15 A15 (6.5): the lead-view policy or its epoch changed: the calls send, lower or remove their analysis part
        NotificationCenter.default.addObserver(forName: PacenoteAccount.analysisPolicyChanged, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { CallSyncService.shared.sweep() }
        }
        // PB-15 A16 (6.1): the evidence notice confirmed (on disk): qualifying calls now send their evidence
        NotificationCenter.default.addObserver(forName: CallAnalysisNoticeStore.confirmed, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { CallSyncService.shared.sweep() }
        }
        // PB-15 A15 (7.3): a new run or the analysis deleted on this Mac: the call's part follows (a DELETE after a delete)
        NotificationCenter.default.addObserver(forName: CallAnalysisService.finished, object: nil, queue: .main) { n in
            guard let file = n.object as? String, !file.isEmpty else { return }
            MainActor.assumeIsolated { CallSyncService.shared.sync(file) }
        }
        // 0.17.0 (contract 9, block 2): colleagues' changes in the project registers come back. PB-321 (PWA writes W1):
        // every 120 s while the app is in front, every 600 s in the background, and when the app becomes active
        armPullTimer()
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { CallSyncService.shared.armPullTimer(); CallSyncService.shared.pull() }
        }
        NotificationCenter.default.addObserver(forName: NSApplication.didResignActiveNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { CallSyncService.shared.armPullTimer() }
        }
        NotificationCenter.default.addObserver(forName: Self.pullRequested, object: nil, queue: .main) { n in
            let manual = n.userInfo?["manual"] as? Bool ?? false
            MainActor.assumeIsolated { CallSyncService.shared.pull(manual: manual) }
        }
    }

    /// PB-321: a window that opens (the Registers, a Meeting Sheet) or the Refresh control asks for a pull. Posted, never
    /// called, so no view body reaches the pull's register work (the main-thread call-graph guard).
    static let pullRequested = Notification.Name("PacenoteCallSyncPullRequested")
    nonisolated static func requestPull(manual: Bool = false) {
        NotificationCenter.default.post(name: pullRequested, object: nil, userInfo: ["manual": manual])
    }

    /// PB-321: one timer, re-armed when the app comes to the front or goes to the background (CallSync.PullPolicy).
    private func armPullTimer() {
        pullTimer?.invalidate()
        let every = CallSync.PullPolicy.interval(inFront: NSApp?.isActive ?? true)
        let t = Timer.scheduledTimer(withTimeInterval: every, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("call_sync_pull")); defer { span.end() }
            MainActor.assumeIsolated { CallSyncService.shared.pull() }
        }
        t.tolerance = UITimerPolicy.tolerance(every)
        pullTimer = t
    }

    /// The calls of the last 30 days, once the account is signed in; then what colleagues changed.
    private func sweep() {
        sessionWait = nil
        let since = Date().addingTimeInterval(-30 * 86400)
        for r in CallHistory.shared.records where r.start > since && !r.hidden { sync(r.file) }
        pull()
    }

    // MARK: 0.17.0 (server 0.7.0, D40, contract 9 block 2): a colleague's change comes back

    private var pulling = false
    private var pullTimer: Timer?
    private var cursorsPath: URL { AppPaths.support.appendingPathComponent("server-sync-cursors.json") }

    /// Reads `/v1/sync` of every organization the person is in (the personal workspace too), from where it stopped last
    /// time. My calls in it are read again and a newer status, owner or due date, from a colleague or from the phone, is
    /// taken (CallPullCore). The cursor moves on only when every call of the page was read, so a call missed for no
    /// network comes again next time. PB-321: `manual` is the Refresh control; the other triggers (the app coming to the
    /// front, the Registers or a Meeting Sheet window opening) never run closer than `PullPolicy.minGap` to each other.
    func pull(manual: Bool = false) {
        guard PacenoteAccount.shared.signedIn, !SheetShots.active else { return }
        if pulling { if manual { pullAgain = true }; return }      // Refresh while a pull runs: once more when it ends
        guard CallSync.PullPolicy.mayStart(lastStart: lastPullStart, now: Date(), manual: manual) else { return }
        pulling = true
        lastPullStart = Date()
        Task {
            await runPull(); pulling = false
            if pullAgain { pullAgain = false; pull(manual: true) }
        }
    }

    private var lastPullStart: Date?
    private var pullAgain = false
    /// PB-321 (fix round 1): calls whose last PUT answered a rev ahead of the rev sent, with the org query to read them by
    /// and what the tasks PUT sent (CallSync.sentTasks)
    private var rereadAfterPush: [String: (org: String, sent: [String: String])] = [:]

    private func runPull() async {
        guard PacenoteAccount.shared.signedIn, let me = await PacenoteAccount.shared.meNow(), !me.userID.isEmpty else { return }
        let targets = CallSync.pullTargets(me.orgs)
        let email = PacenoteAccount.shared.session?.email ?? ""
        // PB-164 (fix round 5): the cursors and every call state are read off the main thread. A state that cannot be
        // read now hides its call id, so no cursor moves this pull (a colleague's change to that call comes next time).
        let files = CallHistory.shared.records.map(\.file), cursorsURL = cursorsPath, pendingURL = phonePendingPath
        let (loaded, byID, unreadable, pendingLoaded) = await Task.detached(priority: .utility) { () -> ([String: String], [String: String], Bool, [String: String]) in
            let cur = ((try? Data(contentsOf: cursorsURL)).flatMap { try? JSONDecoder().decode([String: String].self, from: $0) }) ?? [:]
            let wait = ((try? Data(contentsOf: pendingURL)).flatMap { try? JSONDecoder().decode([String: String].self, from: $0) }) ?? [:]
            var ids: [String: String] = [:], bad = false   // the server's call id -> the transcript on this Mac
            for f in files {
                let sp = CallSync.statePath(transcript: f)
                let read = CallSync.State.readTelling(sp)
                switch read.result {
                case .failed:
                    // not readable now (a cloud folder syncing it): hold the cursors. A file that reads but never
                    // decodes is damaged and would hold them forever, so it does not. PB-164 (fix round 6): one read
                    // decides, so a file readable a moment later cannot let the cursor pass its call.
                    if !read.damaged { bad = true }
                case .missing: break
                case .state(let st):
                    guard !st.callID.isEmpty, !st.removed, !st.deletedElsewhere else { continue }
                    ids[st.callID.lowercased()] = f
                }
            }
            return (cur, ids, bad, wait)
        }.value
        var cursors = loaded
        var pending = pendingLoaded      // PB-323: my calls that changed while not on this Mac, or whose notes were not there yet
        var merged = 0, allOK = !unreadable
        let t0 = Date()
        defer {   // S5: perf sync_pull, every organization read
            AnalyticsTracker.shared.perf("sync_pull", ms: Int(Date().timeIntervalSince(t0) * 1000), provider: "pacenote", ok: allOK)
        }
        for o in targets {
            let key = email + "|" + o.id
            var cursor = cursors[key] ?? "", ok = true, ids: [String] = []
            for _ in 0..<20 {
                guard let r = try? await PacenoteAccount.shared.api("GET", CallSync.syncPath(orgID: o.queryOrgID, cursor: cursor)),
                      r.1 == 200, let page = CallSync.syncPage(r.0) else { ok = false; break }
                ids += CallSync.toRead(page, me: me.userID, known: Set(byID.keys))
                pending = PhoneNotes.remember(pending, page: page, me: me.userID, known: Set(byID.keys), orgQuery: o.queryOrgID)
                cursor = page.cursor
                if !page.more { break }
            }
            guard ok else { allOK = false; continue }
            // PB-323 (criterion 5): a call remembered above that is on this Mac now is read again, whatever page it was on
            let again = PhoneNotes.due(pending, known: Set(byID.keys)).filter { $0.org == o.queryOrgID }.map(\.id)
            for id in Set(ids).union(again) {
                guard let t = byID[id] else { continue }
                switch await merge(t, orgID: o.queryOrgID, me: me) {
                case .some(let n): merged += n
                case .none: ok = false
                }
                // PB-323 (W2): the notes added on the phone after the call. A step that fails holds the cursor, as a merge does.
                switch await takePhoneNotes(t, orgID: o.queryOrgID) {
                case .done(let n): merged += n; pending[id] = nil
                case .wait: pending[id] = o.queryOrgID      // the notes of the call are not written yet: read again next pull
                case .retry: ok = false
                }
            }
            if CallSync.PullPolicy.cursorMoves(pagesRead: true, allMerged: ok, unreadable: unreadable) { cursors[key] = cursor }
        }
        // PB-323: the calls to read again are saved before the cursors move past them (a crash between the two forgets none)
        pending = PhoneNotes.trimmed(pending)
        if pending != pendingLoaded {      // written only when the set changed
            let toWrite = pending
            await Task.detached(priority: .utility) {
                if let d = try? JSONEncoder().encode(toWrite) { try? d.write(to: pendingURL, options: .atomic) }
            }.value
        }
        if cursors != loaded {      // PB-321: a pull every 120 s writes the file only when a cursor moved
            let toWrite = cursors
            await Task.detached(priority: .utility) {
                if let d = try? JSONEncoder().encode(toWrite) { try? d.write(to: cursorsURL, options: .atomic) }
            }.value
        }
        if merged > 0 { UsageLog.log("sync_pull", ["items": merged]) }
    }

    private var phonePendingPath: URL { AppPaths.support.appendingPathComponent("server-sync-phone-pending.json") }

    private enum PhoneOutcome { case done(Int), wait, retry }

    /// PB-323 (PWA writes W2, spec 2.4): the notes added on the phone after the call. Reads the call's unconfirmed phone
    /// notes, claims them (two Macs: the first claim wins), appends each once to the call's notes with its id marker and
    /// records it in the ledger, then confirms. A server without the route (404), with the step off (503) or without the
    /// call (410) has none. The notes file is never created here and never written while its notes are being written.
    private func takePhoneNotes(_ t: String, orgID: String) async -> PhoneOutcome {
        let path = CallSync.statePath(transcript: t)
        guard case .state(let st) = await onStateQueue({ CallSync.State.read(path) }), !st.callID.isEmpty, !st.removed, !st.deletedElsewhere else { return .done(0) }
        let notesPath = CallNotes.path(t), ledgerPath = PhoneNotes.ledgerPath(transcript: t)
        do {
            let (d, c) = try await PacenoteAccount.shared.api("GET", PhoneNotes.listPath(callID: st.callID, orgID: orgID, device: Self.deviceKey))
            // the step switched off answers 503 pwa_write_not_enabled; any other 503 is a server hiccup: try again
            if [403, 404, 410].contains(c) || (c == 503 && (String(data: d, encoding: .utf8) ?? "").contains("pwa_write_not_enabled")) { return .done(0) }
            guard c == 200, let list = PhoneNotes.parse(d) else { return .retry }
            if list.isEmpty { return .done(0) }
            let (ledger, text) = await Task.detached(priority: .utility) { (PhoneNotes.readLedger(ledgerPath), try? String(contentsOfFile: notesPath, encoding: .utf8)) }.value
            let plan = PhoneNotes.plan(list, ledger: ledger, notesText: text, inWork: CallEngine.notesInWork.contains(notesPath))
            if plan.wait { return .wait }
            var mine: [PhoneNotes.Note] = []
            if !plan.claim.isEmpty {
                let (cd, cc) = try await PacenoteAccount.shared.api("POST", PhoneNotes.claimPath(callID: st.callID, orgID: orgID),
                                                                   body: PhoneNotes.body(ids: plan.claim.map(\.id), device: Self.deviceKey))
                guard cc == 200, let got = PhoneNotes.claimed(cd) else { return .retry }
                mine = plan.claim.filter { got.contains($0.id) }
            }
            if !mine.isEmpty {
                let withTime = L("call.fromPhone"), plain = L("call.fromPhoneNoTime"), taking = mine
                let wrote = await Task.detached(priority: .utility) { () -> Bool in
                    // read again right before the write: the markers decide, so a second write of the same note is a no-op
                    guard let now = try? String(contentsOfFile: notesPath, encoding: .utf8) else { return false }
                    let fresh = taking.filter { !now.contains(PhoneNotes.marker($0.id)) }
                    if !fresh.isEmpty {
                        let out = PhoneNotes.appended(now, blocks: fresh.map { PhoneNotes.block($0, withTime: withTime, plain: plain) })
                        do { try out.write(toFile: notesPath, atomically: true, encoding: .utf8) } catch { return false }
                    }
                    guard let l = try? JSONEncoder().encode(PhoneNotes.add(taking, to: PhoneNotes.readLedger(ledgerPath))) else { return false }
                    return (try? l.write(to: URL(fileURLWithPath: ledgerPath), options: .atomic)) != nil
                }.value
                guard wrote else { return .retry }
            }
            let ids = plan.confirmOnly + mine.map(\.id)
            if !ids.isEmpty {
                let (_, fc) = try await PacenoteAccount.shared.api("POST", PhoneNotes.confirmPath(callID: st.callID, orgID: orgID),
                                                                  body: PhoneNotes.body(ids: ids, device: Self.deviceKey))
                guard (200..<300).contains(fc) || fc == 404 else { return .retry }
            }
            if !mine.isEmpty {
                AppLog.app("sync: phone notes taken n=\(mine.count) call=\(AppLog.stem(t))")
                NotificationCenter.default.post(name: NotesRewrite.finished, object: t)     // the open call page reads its notes again
                sync(t)                                                                       // M2 and M3: the next upload carries them
            }
            return .done(mine.count)
        } catch {
            if !(error is PacenoteAccountError) { AnalyticsTracker.shared.error("sync", Analytics.errorCode(error), provider: "pacenote") }
            return .retry
        }
    }

    /// PB-323: a rewrite of the notes writes the file again; the phone notes this Mac took are put back from the ledger.
    /// Only the notes that were in the file when the rewrite started come back (`snapshotPhoneNotes`): one the person
    /// deleted by hand stays deleted.
    func restorePhoneNotes(_ t: String) async {
        guard let only = phoneSnapshots.removeValue(forKey: t) else { return }
        let notesPath = CallNotes.path(t), ledgerPath = PhoneNotes.ledgerPath(transcript: t)
        let withTime = L("call.fromPhone"), plain = L("call.fromPhoneNoTime")
        await Task.detached(priority: .utility) {
            let ledger = PhoneNotes.readLedger(ledgerPath)
            guard !only.isEmpty, let now = try? String(contentsOfFile: notesPath, encoding: .utf8),
                  let out = PhoneNotes.restored(now, ledger: ledger, only: only, withTime: withTime, plain: plain) else { return }
            try? out.write(toFile: notesPath, atomically: true, encoding: .utf8)
        }.value
    }

    private var phoneSnapshots: [String: Set<String>] = [:]

    /// Called when a rewrite of the notes starts: which taken phone notes are in the file now.
    func snapshotPhoneNotes(_ t: String) {
        let notesPath = CallNotes.path(t), ledgerPath = PhoneNotes.ledgerPath(transcript: t)
        Task {
            let ids = await Task.detached(priority: .utility) { () -> Set<String> in
                let ledger = PhoneNotes.readLedger(ledgerPath)
                guard !ledger.taken.isEmpty, let now = try? String(contentsOfFile: notesPath, encoding: .utf8) else { return [] }
                return PhoneNotes.present(in: now, ledger: ledger)
            }.value
            phoneSnapshots[t] = ids
        }
    }

    /// Reads one of my calls again and takes the newer items. Returns how many changed, nil to try again later.
    /// PB-321 (fix round 1): `sent` is what the tasks PUT just sent, for the reread after a push: a task the server holds
    /// as sent only takes its rev (CallSync.confirmedBySend).
    private func merge(_ t: String, orgID: String, me: PacenoteServer.Me, sent: [String: String] = [:]) async -> Int? {
        guard !running.contains(t) else { return nil }
        let path = CallSync.statePath(transcript: t)
        // PB-164 (fix round 4): not readable now: try again next pull (the cursor does not move past this call)
        switch await onStateQueue({ CallSync.State.read(path) }) {
        case .failed: return nil
        case .missing: return 0
        case .state(let s): if s.callID.isEmpty { return 0 }
        }
        guard !running.contains(t) else { return nil }   // a sync may have started while the state was read
        running.insert(t)
        defer { running.remove(t); if syncAgain.remove(t) != nil { sync(t) } }
        do {
            guard var st = await onStateQueue({ CallSync.State.load(path) }) else { return nil }
            let started = st
            let (d, c) = try await PacenoteAccount.shared.api("GET", "/v1/calls/" + st.callID + CallSync.orgQuery(orgID))
            if c == 404 || c == 410 { return 0 }          // gone: the next PUT says so
            guard c == 200, let call = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return nil }
            var changes: [CallSync.ItemChange] = []
            for part in ["decisions", "tasks", "risks"] {
                changes += CallSync.newer(CallSync.remoteItems(call, part: part), part: part, state: st)
            }
            guard !changes.isEmpty else { return 0 }
            let cfg = AppConfig.load(from: AppPaths.config)
            let names = [me.name] + cfg.nameAliases
            let split = CallSync.confirmedBySend(changes, sent: sent)
            let tasks = split.foreign.filter { $0.part == "tasks" }
            var landed = split.foreign
            var cids: [String: String] = [:]
            if !tasks.isEmpty {
                let known = applyTasks(tasks, transcript: t, me: me.userID, myNames: names, alias: cfg.nameAliases.first ?? "")
                landed = CallSync.landed(split.foreign, taskKeys: known.keys, knownItems: known.items)
                cids = known.keys
            }
            // PB-325 (W3): a decision or risk edited on the phone is written into the call's lists; one that was not found
            // there (edited here meanwhile) keeps its old rev: the Mac's next push of it names the old rev, the server keeps
            // the newer text and answers ahead, and the reread after that push takes it
            landed = CallSync.landing(landed, applied: applyListTexts(landed, transcript: t))
            landed += split.confirmed
            guard !landed.isEmpty else { return 0 }
            CallSync.adopt(landed, me: me.userID, myNames: names, cids: cids, state: &st)
            // PB-164 (fix round 3): written with the PM's latest Private and Don't sync, on the state queue
            let final = st
            let r = await onStateQueue { CallSync.commit(final, path: path, started: started) }
            guard let saved = r.saved else { return nil }
            cacheState(saved, for: t)
            return landed.count
        } catch {
            if !(error is PacenoteAccountError) { AnalyticsTracker.shared.error("sync", Analytics.errorCode(error), provider: "pacenote") }   // 0.19.0 (S4)
            return nil
        }
    }

    /// PB-325 (W3, spec 2.1): the phone's newer text of a decision or risk goes into the call's lists as a call-page edit
    /// (the PM's level of CallLists), with the decision owners kept by position and the open questions kept as they are.
    /// Returns "part|key" of what was written.
    private func applyListTexts(_ changes: [CallSync.ItemChange], transcript t: String) -> Set<String> {
        let withText = changes.filter { $0.part != "tasks" && CallSync.newText($0) != nil }
        guard !withText.isEmpty else { return [] }
        let lists = CallLists.read(transcript: t)
        let asks = (CallPageEdit.lastSituation(CallPageEdit.tipsFile(t))["asks"] as? [[String: Any]]) ?? []
        let open = OpenAsks.questions(asks), owners = lists.decisionItems.map(\.by)
        var decisions = lists.decisions, applied = Set<String>()
        let risks = lists.risks
        let d = CallSync.applyListText(decisions, changes: withText.filter { $0.part == "decisions" })
        if !d.applied.isEmpty,
           CallPageEdit.save(file: t, decisions: d.texts, open: open, risks: risks, lists: ["decisions"], owners: owners) {
            decisions = d.texts; applied.formUnion(d.applied)
        }
        let r = CallSync.applyListText(risks, changes: withText.filter { $0.part == "risks" })
        if !r.applied.isEmpty,
           CallPageEdit.save(file: t, decisions: decisions, open: open, risks: r.texts, lists: ["risks"], owners: owners) {
            applied.formUnion(r.applied)
        }
        if !applied.isEmpty {      // the call page reads the lists once per load: tell it (object: the call's transcript)
            NotificationCenter.default.post(name: Self.listsChanged, object: t)
        }
        return applied
    }

    /// PB-325: the phone's text of a decision or risk was written into a call's lists.
    static let listsChanged = Notification.Name("PacenoteCallListsPulled")

    /// A colleague's task change lands in the commitments register (op done, drop, reopen, edit; source "server").
    /// A call whose tasks still come from its notes takes them into the register first.
    /// PB-321: returns the task keys and register ids it could match, so a change with no register item keeps its old rev.
    private func applyTasks(_ changes: [CallSync.ItemChange], transcript t: String, me: String, myNames: [String],
                            alias: String) -> (keys: [String: String], items: Set<String>) {
        let folder = (t as NSString).deletingLastPathComponent
        let at = CommitmentRegister.nowISO()
        func items() -> [Commitment] {
            CommitmentRegister.load(folder: folder).filter { CommitmentRegister.callKey($0.call) == CommitmentRegister.callKey(t) }
        }
        let lists = CallLists.read(transcript: t)
        var reg = items()
        if reg.isEmpty {
            let title = CallHistory.shared.records.first { $0.file == t }?.title ?? ((CallSync.stem(t) as NSString).lastPathComponent)
            CommitmentRegister.append(folder: folder, CommitmentRegister.adoptAllEvents(
                lists.tasks, project: PyTool.project(of: t).project?.slug ?? "", title: title, call: t, them: L("callEdit.them"), at: at))
            reg = items()
        }
        let keys = CallSync.taskKeys(CallSync.tasks(register: reg, lists: lists, me: alias))
        let byID = Dictionary(reg.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        var events: [[String: Any]] = []
        for ch in changes {
            guard let cid = keys[ch.key], let c = byID[cid] else { continue }
            events += CallSync.taskEvents(c, server: ch.item, me: me, myNames: myNames, at: at)
        }
        CommitmentRegister.append(folder: folder, events)
        Register.shared.touch(folder)
        return (keys, Set(byID.keys))
    }

    /// PB-388: the calendar event a call started from (its uid and start in the start request), kept in the call's state
    /// as soon as its transcript is named, so a quit or a failed sync after the call never loses it. Nothing is sent; an
    /// unreadable state is kept as it is; the first event kept wins (CallSync.mergeMeta).
    func keepEvent(request: [String: Any], transcript t: String) {
        var ev: [String: String] = [:]
        for k in CallSync.eventMetaKeys { if let v = request[k] as? String, !v.isEmpty { ev[k] = v } }
        guard ev.count == CallSync.eventMetaKeys.count, !t.isEmpty else { return }
        let p = CallSync.statePath(transcript: t)
        Self.stateQueue.async {
            let r = CallSync.update(p) { $0.meta = CallSync.mergeMeta($0.meta, ev) }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if let saved = r.saved { self.cacheState(saved, for: t) } else { AppLog.app("sync: the call's event not kept") }
                }
            }
        }
    }

    private func remember(meta: [String: String], transcript t: String) {
        let p = CallSync.statePath(transcript: t)
        let me = PacenoteAccount.shared.me
        let owner = Self.myID            // 0.34.2: who is signed in when the call ends owns it
        let proj = PyTool.project(of: t).project
        // PB-164 (fix round 3): read, changed and written on the state queue, in order with the toggles and the syncs
        Self.stateQueue.async {
            var st: CallSync.State
            switch CallSync.State.read(p) {      // PB-164 (fix round 4): an unreadable state is kept as it is
            case .failed: AppLog.app("sync: call state not readable, call details not saved"); return
            case .missing: st = CallSync.State()
            case .state(let s): st = s
            }
            st.meta = CallSync.mergeMeta(st.meta, meta)      // PB-388: the event kept first stays
            if st.ownerID.isEmpty, st.callID.isEmpty { st.ownerID = owner }
            // 0.17.0 (B6b, D36): the call's organization is where new calls go when it ends (or where its project is
            // linked), and stays so; a project's "private by default" marks it private when the organization allows that
            if let me, st.orgID.isEmpty, st.callID.isEmpty {
                st.orgID = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: proj?.homeOrg ?? "", me: me)
                if proj?.privateByDefault == true, PacenoteServer.privateAllowed(me.org(st.orgID), alreadyPrivate: false) { st.isPrivate = true }
            }
            guard !meta.isEmpty || !st.orgID.isEmpty || !st.ownerID.isEmpty else { return }
            let saved = st.save(p) ? st : nil
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let saved else { AppLog.app("sync: call state not saved"); return }
                    self.cacheState(saved, for: t)       // the queue's results reach main in its order
                }
            }
        }
    }

    /// 0.17.0 (B6b): the organization of a call as the Mac knows it ("" for a call that never went to the server:
    /// it is in the personal space).
    func orgID(of t: String) -> String { cachedState(for: t)?.orgID ?? "" }

    /// S5: the organization the call belongs to by the D36 rule (stored, else the project's, else the default), the same
    /// as call_started, so a call page's `o` matches its call also before the call is synced.
    func callOrg(of t: String) -> String {
        let st = cachedState(for: t) ?? CallSync.State()
        return PacenoteServer.orgForCall(stored: st.orgID, onServer: !st.callID.isEmpty,
                                         linkedOrg: PyTool.project(of: t).project?.homeOrg ?? "", me: PacenoteAccount.shared.me)
    }

    /// 0.17.0 (D36): the call's private mark and what the organization allows (the call page's switch).
    func privacy(_ t: String) -> (isPrivate: Bool, allowed: Bool, org: PacenoteServer.Org?) {
        let st = cachedState(for: t) ?? CallSync.State()
        let me = PacenoteAccount.shared.me
        let proj = PyTool.project(of: t).project
        let oid = PacenoteServer.orgForCall(stored: st.orgID, onServer: !st.callID.isEmpty, linkedOrg: proj?.homeOrg ?? "", me: me)
        let org = me?.org(oid)
        return (st.isPrivate, PacenoteServer.privateAllowed(org, alreadyPrivate: st.serverPrivate), org)
    }

    func isSkipped(_ t: String) -> Bool { cachedState(for: t).map { CallSync.effective($0, mode: mode(for: t)).skip } ?? false }

    func setPrivate(_ on: Bool, transcript t: String) {
        let change: (inout CallSync.State) -> Void = { st in
            st.isPrivate = on
            if !on, st.error.lowercased().contains("private") { st.error = "" }
        }
        updateState(t, change) { self.sync(t) }
    }

    /// PB-164 (fix round 2): a change to the call's sync state made against the file, never against a blank state
    /// (a toggle before the first read would drop the call id, the organization and the server's private mark). The
    /// switch shows the change at once when the state is known; the saved state replaces it.
    private func updateState(_ t: String, _ change: @escaping (inout CallSync.State) -> Void, then: @escaping @MainActor () -> Void) {
        stateGen[t, default: 0] += 1
        let gen = stateGen[t, default: 0]
        let before = stateCache[t]?.state
        if var st = before { change(&st); cacheState(st, for: t) }
        let p = CallSync.statePath(transcript: t)
        Self.stateQueue.async {
            let r = CallSync.update(p, change)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let saved = r.saved else {
                        // PB-164 (fix round 3): not written: the switch goes back to what is on disk, nothing is sent
                        AppLog.app("sync: call state not saved")
                        if self.stateGen[t, default: 0] == gen {
                            // PB-164 (fix round 4): an unreadable file gives no onDisk; the switch shows what it showed
                            var shown = r.onDisk ?? before ?? CallSync.State()
                            shown.error = L("sync.saveFailed")
                            self.cacheState(shown, for: t)
                        }
                        return
                    }
                    if self.stateGen[t, default: 0] == gen { self.cacheState(saved, for: t) }
                    then()
                }
            }
        }
    }

    /// The project of a call when it may go to the server now.
    /// 0.20.0 (B9): the call's series key. The salt is made once and kept in the Keychain (one combined item, so no
    /// new prompt); nil when it cannot be read or written, then the call goes without a series.
    static func seriesKey(project: String, title: String) -> String? {
        guard let uid = PacenoteAccount.shared.session?.userID, !uid.isEmpty, !title.isEmpty else { return nil }
        let store = SecretStore(service: BuildVariant.appBundleID)
        var salt = TeamCalls.salt(store.get(.seriesSalt))
        if salt == nil {
            let s = TeamCalls.newSalt()
            if store.set(.seriesSalt, s) { salt = TeamCalls.salt(s) }
        }
        guard let salt else { return nil }
        return TeamCalls.seriesKey(salt: salt, userID: uid, project: project, title: title)
    }

    func project(for t: String) -> Project? {
        guard PacenoteAccount.shared.signedIn, let p = PyTool.project(of: t).project, CallSync.syncs(p, flagOn: sx3On),
              !SampleProject.blocksSync(p) else { return nil }          // 0.17.0 (5.1): an untouched sample stays local
        return p
    }

    /// PB-29 P1: does this project's data go to the server (signed in, Sync on or a server mode, not an untouched sample)?
    /// The phone upload sends an event's project and its sheet only for such a project.
    func syncsForPhone(_ p: Project) -> Bool {
        PacenoteAccount.shared.signedIn && CallSync.syncs(p, flagOn: sx3On) && !SampleProject.blocksSync(p)
    }

    /// PB-29 P1: the server id of a project that syncs, registered the way a call sync registers it. Nil when the server
    /// refuses or is not reachable (the event then goes without project_id and without a sheet).
    func projectIDForPhone(_ p: Project) async -> String? {
        let me = await PacenoteAccount.shared.meNow()
        let orgID = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: me)
        let bodyOrg = (me?.org(orgID)?.isPersonal ?? true) ? "" : orgID
        return try? await projectID(p, orgID: bodyOrg, personal: bodyOrg.isEmpty)
    }

    /// PB-122 app-T6: the flag `sx3` (config.json features); off = every project acts as M1.
    private var sx3On: Bool { SX3Flag.on(AppConfig.load(from: AppPaths.config)) }

    /// PB-122 app-T6: the mode a project acts in (M1 while the flag is off).
    func mode(of p: Project) -> StorageMode { CallSync.mode(of: p, flagOn: sx3On) }

    /// The mode of the call's project; M1 for a call with no project.
    private func mode(for t: String) -> StorageMode { PyTool.project(of: t).project.map { mode(of: $0) } ?? .local }

    /// PB-122 app-T6: "Don't sync this call" is offered in M1 only (the call page menu).
    func offersSkip(_ t: String) -> Bool { CallSync.offersSyncChoices(mode(for: t)) }

    /// PB-122 app-T6: the call page's "where the call is" key; nil while the flag is off or for a call with no project.
    func whereKey(_ t: String) -> String? {
        guard sx3On, let p = PyTool.project(of: t).project else { return nil }
        return CallSync.whereKey(mode(of: p))
    }

    /// PB-122-int-G: the call's project keeps its files on the server (M2, M3).
    func onServer(_ t: String) -> Bool { mode(for: t).onServer }

    /// PB-122-int-G (BUG E): a call of an M2 or M3 project in the workspace whose files are all gone from this Mac: the
    /// server confirmed them and the wipe took them (the manifest keeps no entry of the call; a page opened from the
    /// server keeps its temporary copy under another key). Its sync record went with the files. Reads the mode and
    /// the manifest copy in memory only, no disk.
    func filesWiped(_ t: String) -> Bool {
        guard manifestSeen, mode(for: t).onServer,
              let key = WorkspaceService.callKey(transcript: t, root: WorkspaceService.root(support: AppPaths.support.path)) else { return false }
        return !WorkspacePending.shared.entries.values.contains { $0.call == key }
    }

    /// Don't sync this call (or allow it again). PB-122 app-T6: in M2 and M3 sync is always on, so skipping is refused.
    func setSkip(_ skip: Bool, transcript t: String) {
        guard CallSync.skipAllowed(mode(for: t), skip: skip) else { return }
        updateState(t, { $0.skip = skip }) { if !skip { self.sync(t) } }
    }

    // MARK: 0.34.2: a call is synced only by the account it belongs to (CallOwner)

    /// Calls the server did not show to this account and no owner is kept for: held until "Sync now". Per account.
    private var unclaimed = Set<String>()
    private var claims = Set<String>()

    /// The signed-in account's id, lowercase; "" while it is not known.
    static var myID: String {
        let id = PacenoteAccount.shared.session?.userID ?? ""      // "" in a session saved before the id was kept
        return (id.isEmpty ? PacenoteAccount.shared.me?.userID ?? "" : id).lowercased()
    }

    private var soleAccount: Bool {
        CallOwner.sole(me: Self.myID, email: PacenoteAccount.shared.session?.email ?? "",
                       accounts: KeyScope.candidates(SecretStore.scopeState), projectKeys: Array(projectIDs.keys))
    }

    /// "Sync now" on the call's page: the person's own word that a call with no known owner is theirs. A call known to
    /// be another account's stays that account's.
    func syncNow(_ t: String) { claims.insert(t); sync(t) }

    /// Why the call is held for its owner; nil when it is this account's (or that is not known yet).
    private func ownerHold(_ t: String, _ st: CallSync.State?) -> String? {
        guard let st, CallSync.sends(st), !running.contains(t) else { return nil }
        switch CallOwner.verdict(ownerID: st.ownerID, callID: st.callID, me: Self.myID, soleAccount: soleAccount) {
        case .other: return L("sync.owner.other")
        case .unknown: return L("sync.owner.unknown")
        case .ask: return unclaimed.contains(Self.myID + "|" + t) ? L("sync.owner.unknown") : nil
        case .mine, .signedOut: return nil
        }
    }

    /// True when this account may sync the call; then the state says so. Writes a learned owner to the state file.
    private func settleOwner(_ t: String, path: String, state st: inout CallSync.State) async -> Bool {
        if Self.myID.isEmpty { _ = await PacenoteAccount.shared.meNow() }      // the id is not known yet: asked, not skipped quietly
        let me = Self.myID, claimed = claims.remove(t) != nil, holdKey = me + "|" + t
        var owner = ""
        switch CallOwner.verdict(ownerID: st.ownerID, callID: st.callID, me: me, soleAccount: soleAccount) {
        case .signedOut: return false
        case .other: owner = st.ownerID
        case .mine: owner = me
        case .unknown: if claimed { owner = me }
        case .ask:
            guard let r = try? await PacenoteAccount.shared.api("GET", "/v1/calls/" + st.callID + CallSync.orgQuery(st.orgID)) else { return false }
            switch CallOwner.answer(status: r.1, body: r.0) {
            case .owner(let id): owner = id
            case .notVisible: if claimed { owner = me }
            case .tryLater: return false
            }
        }
        guard Self.myID == me else { return false }          // the account changed while the server answered
        guard !owner.isEmpty else { unclaimed.insert(holdKey); stateVersion += 1; return false }
        unclaimed.remove(holdKey)
        CallHistory.shared.setOwner(file: t, owner)
        if st.ownerID.isEmpty {
            st.ownerID = owner
            // a new call has no state file yet: the end of this sync writes it
            if !st.callID.isEmpty || !CallOwner.same(owner, me) {
                let r = await onStateQueue { CallSync.update(path) { if $0.ownerID.isEmpty { $0.ownerID = owner } } }
                guard let saved = r.saved else { AppLog.app("sync: call owner not saved"); return false }
                cacheState(saved, for: t)
            }
        }
        return CallOwner.same(st.ownerID, me)
    }

    /// The owner of a call whose state keeps none, for Delete and a project's move: this account's id on a computer with
    /// one account, else what the server says; "" when it is not visible to this account, nil when that can not be told now.
    private func ownerNow(_ st: CallSync.State, orgID: String) async -> String? {
        switch CallOwner.verdict(ownerID: st.ownerID, callID: st.callID, me: Self.myID, soleAccount: soleAccount) {
        case .mine: return Self.myID
        case .other: return st.ownerID
        case .unknown: return ""
        case .signedOut: return nil
        case .ask:
            guard let r = try? await PacenoteAccount.shared.api("GET", "/v1/calls/" + st.callID + CallSync.orgQuery(orgID)) else { return nil }
            switch CallOwner.answer(status: r.1, body: r.0) {
            case .owner(let id): return id
            case .notVisible: return ""
            case .tryLater: return nil
            }
        }
    }

    func sync(_ t: String) {
        if running.contains(t) { syncAgain.insert(t); return }     // PB-164 (fix round 3): runs once this one ends
        guard let p = project(for: t) else { return }
        guard !filesWiped(t) else { return }        // PB-122-int-G: nothing to send, the files are on the server
        running.insert(t)
        Task {
            let exists = await Task.detached(priority: .utility) { FileManager.default.fileExists(atPath: t) }.value
            guard exists else { running.remove(t); syncAgain.remove(t); return }
            // PB-335: a call stopped before it recorded anything is never sent (its files stay on disk)
            let empty = await Task.detached(priority: .utility) { DeadCall.leavesNoTrace(transcript: t) }.value
            guard !empty else { running.remove(t); syncAgain.remove(t); return }
            // PB-6 T4b: a call deleted from the server, or whose files were deleted, is never sent again by itself
            // (its state file may be in the Trash and never got `removed`); Retry asks "Send it again?" first
            guard await CallWriteGate.auto(file: t, place: .server, what: "sync") else { running.remove(t); syncAgain.remove(t); return }
            let path = CallSync.statePath(transcript: t)
            let before = await Task.detached(priority: .utility) { CallSync.State.load(path) }.value
            let t0 = Date()
            let again = await run(t, project: p); running.remove(t)
            // PB-321 (fix round 1): a PUT answer ahead of the rev sent: the call is read again now (GET + the pull's merge),
            // so the server's values come over with their rev and the next push cannot undo a change made on the phone.
            // Not read now (no network, a sync started): a pull is asked for; the rev sent stays, so it is still newer.
            if let r = rereadAfterPush.removeValue(forKey: t) {
                var read = false
                if let m = await PacenoteAccount.shared.meNow(), !m.userID.isEmpty { read = await merge(t, orgID: r.org, me: m, sent: r.sent) != nil }
                if !read { pull() }
            }
            if syncAgain.remove(t) != nil || again { sync(t) }
            let after = await Task.detached(priority: .utility) { CallSync.State.load(path) }.value
            if let a = after {
                cacheState(a, for: t)
                if a.error.isEmpty, a.syncedAt != nil, mode(for: t).onServer {     // PB-122-int-G: kept for the wipe
                    ServerCallFacts.shared.learnFromDisk(t, syncedAt: a.syncedAt)
                }
            }
            guard let a = after, a.hashes != before?.hashes || (!a.error.isEmpty && a.error != before?.error) else { return }
            let ok = a.error.isEmpty, o = a.orgID.isEmpty ? nil : a.orgID
            AnalyticsTracker.shared.perf("sync_push", ms: Int(Date().timeIntervalSince(t0) * 1000), provider: "pacenote", ok: ok, o: o)
            if !ok { AnalyticsTracker.shared.error("sync", Analytics.errorCode(message: a.error), provider: "pacenote", o: o) }
        }
    }

    /// 0.12.1 (B8): the call page's sync line; nil when the call's project does not sync (or signed out). A call
    /// deleted from the server keeps its line while signed in, even after its project stops syncing.
    func status(_ t: String) -> CallSync.Status? {
        let st = cachedState(for: t).map { CallSync.effective($0, mode: mode(for: t)) }     // PB-122 app-T6: no "not synced" in M2, M3
        guard project(for: t) != nil || (PacenoteAccount.shared.signedIn && st?.removed == true) else { return nil }
        if let why = ownerHold(t, st) { return .failed(why) }          // 0.34.2
        let base = CallSync.status(st, syncing: running.contains(t))
        // PB-122-int-G (BUG E): no sync record because the files were wiped: the call is on the server, never "not synced"
        if base == .waiting, filesWiped(t) { return .synced(ServerCallFacts.shared.syncedAt(t) ?? .distantPast) }
        return base
    }

    /// 0.12.1 (B8): "Delete from server" is offered while signed in and the server has a copy (also when the project
    /// stopped syncing since). PB-122 app-T10: in M1 only (M1 while the flag is off); in M2 and M3 the server copy goes
    /// through "Delete call…", which asks Export first or Delete everywhere.
    func canDelete(_ t: String) -> Bool {
        PacenoteAccount.shared.signedIn && CallSync.canQuickDelete(cachedState(for: t), mode: mode(for: t))
    }

    /// 0.12.1 (B8): removes the server's copy of one call (DELETE /v1/calls/{id}); the files on this Mac stay. The call
    /// is never sent again by itself. Returns the error to show, nil when done.
    /// PB-6 T7c: a thin wrapper over `deleteServerCopy`: the ids come from the state file and the signed-in user is
    /// trusted (the state does not record who sent the call). A running sync is said, never a quiet "done".
    func deleteFromServer(_ t: String) async -> String? {
        let path = CallSync.statePath(transcript: t)
        // PB-164 (fix round 5): read off the main thread; an unreadable state is an error to show, never a quiet "done"
        let st: CallSync.State
        switch await onStateQueue({ CallSync.State.read(path) }) {
        case .failed, .missing: return L("sync.readFailed")
        case .state(let s): st = s
        }
        guard CallSync.canDelete(st) else { return nil }     // already removed: nothing on the server to delete
        // 0.34.2: a call this account can not see may be another account's: its 404 is no "already deleted"
        let owner = await ownerNow(st, orgID: st.orgID)
        if owner == "" { return L("call.delete.serverOtherAccount") }
        let out = await deleteServerCopy(callID: st.callID, orgID: st.orgID, statePath: path,
                                         files: serverFiles(for: t), userID: owner, transcript: t)
        switch out.result {
        case .busy: return L("call.delete.serverBusy")
        case .failed(let why):
            if why == CallDeleteServer.otherAccount { return L("call.delete.serverOtherAccount") }
            if why == CallDeleteServer.signedOut { return L("call.delete.serverSignIn") }
            return why
        case .deleted, .alreadyGone:
            // the server copy is gone; a state not written means the call page would still offer the delete
            if out.state == .failed { return L("sync.saveFailed") }
            return nil
        }
    }

    /// PB-361: the call's files in a project kept on the server (M2, M3): the project's slug in the registry and the
    /// path match. `files` nil: the key could not be told, so nothing is said deleted.
    struct ServerFiles: Sendable {
        var project: String
        var files: ServerCallFiles?
    }

    /// PB-361 (6): "Delete from server…" deletes the call's files too where the project is kept on the server.
    private func serverFiles(for t: String) -> ServerFiles? {
        guard let p = PyTool.project(of: t).project, mode(of: p).onServer else { return nil }
        return ServerFiles(project: p.slug, files: ServerCallFiles.of(transcript: t))
    }

    /// PB-6 T7c: the one server delete (spec PB-6 4.4 Server) for the sheet's step (ids from the journal, `userID` the
    /// user snapshotted when the PM confirmed) and for "Delete from server…" (`userID` nil). The logic is
    /// `CallDeleteServer.run` (LiveTipsCore, CoreChecks 5); this hands it the account, the server and the sync's
    /// `running` set: a call that is syncing is `busy` at once (no wait: the sync may wait for the delete queue), and a
    /// sync asked for meanwhile runs after it, where the ledger gate stops it. `transcript`: the call's transcript when
    /// the caller knows it (the key of `running`); else it is found by the state path among the records.
    /// PB-361: `files` (M2, M3) also deletes every revision of the call's files on the server, with the upload pass held.
    func deleteServerCopy(callID: String, orgID: String, statePath: String, files: ServerFiles? = nil, userID: String?,
                          transcript: String? = nil, abandoned: @escaping () -> Bool = { false }) async -> ServerDeleteOutcome {
        let t = transcript ?? CallHistory.shared.records.first { CallSync.statePath(transcript: $0.file) == statePath }?.file ?? statePath
        // PB-361: a project on the server whose call cannot be matched to its files is never reported deleted
        if let sf = files, sf.files == nil { return ServerDeleteOutcome(result: .failed(CallDeleteServer.filesLeft)) }
        let filesIO = files.flatMap { sf in sf.files.map { match in
            CallDeleteServer.FilesIO(
                files: match,
                serverProject: { @MainActor in
                    if let id = SX3ProjectIDs.shared.id(slug: sf.project) { return id }
                    guard let p = ProjectRegistryStore.shared.registry.projects.first(where: { $0.slug == sf.project }) else { return "" }
                    return try await SX3Service.shared.serverProjectID(for: p)
                },
                readObjects: { path in
                    let (d, c) = try await PacenoteAccount.shared.api("GET", path)
                    return (c, d)
                },
                holdUploadPass: { @MainActor in await CallDeleteUploadHold.holdWaiting(seconds: 30, abandoned: abandoned) },
                freeUploadPass: { @MainActor in CallDeleteUploadHold.unhold() })
        } }
        let io = CallDeleteServer.IO(
            claimCall: { await self.claimDelete(t) },
            release: { await self.releaseDelete(t) },
            me: { await PacenoteAccount.shared.meNow() },
            send: { path in
                let (d, c) = try await PacenoteAccount.shared.api("DELETE", path)
                return (c, await CallSyncService.problemText(d, c))
            },
            abandoned: abandoned, files: filesIO)
        let out = await CallDeleteServer.run(callID: callID, orgID: orgID, userID: userID, statePath: statePath, io: io)
        if case .written(let saved)? = out.state { cacheState(saved, for: t) }
        if out.state == .failed { AppLog.app("sync: call state not saved after the server delete") }
        return out
    }

    private func claimDelete(_ t: String) -> Bool {
        guard !running.contains(t) else { return false }
        running.insert(t)
        return true
    }

    private func releaseDelete(_ t: String) {
        running.remove(t)
        if syncAgain.remove(t) != nil { sync(t) }
    }

    /// PB-164 (fix round 3): the end of a sync is written on the state queue with the PM's latest Private and Don't
    /// sync (CallSync.commit), so a toggle made during the network waits is kept. Returns true when such a toggle
    /// came, so the call is sent again with it.
    private func run(_ t: String, project p: Project) async -> Bool {
        // PB-6 T4b: asked again here, right before the push (a deletion may have started while `sync` waited)
        guard await CallWriteGate.auto(file: t, place: .server, what: "sync") else { return false }
        let path = CallSync.statePath(transcript: t)
        // PB-164 (fix round 4): a state there but not readable now is never replaced by a blank one: nothing is sent
        var st: CallSync.State
        switch await onStateQueue({ CallSync.State.read(path) }) {
        case .failed: AppLog.app("sync: call state not readable, not sent"); return false
        case .missing: st = CallSync.State()
        case .state(let s): st = s
        }
        // PB-122 app-T6: a Don't sync left from M1 does not apply in M2 and M3; cleared on disk too, so push's own check agrees
        if mode(of: p).onServer, st.skip {
            st.skip = false
            let cleared = await onStateQueue({ CallSync.update(path) { $0.skip = false } })
            if let saved = cleared.saved { cacheState(saved, for: t) }
        }
        guard CallSync.sends(st) else { return false }
        // 0.34.2: another account's call is never sent as this one's (the server would make a second call of it)
        guard await settleOwner(t, path: path, state: &st) else { return false }
        if st.clientCallID.isEmpty { st.clientCallID = CallSync.clientCallID(device: Self.deviceKey, transcript: t) }
        let started = st
        await push(t, project: p, state: &st)
        let final = st
        let r = await onStateQueue { CallSync.commit(final, path: path, started: started) }
        if let saved = r.saved { cacheState(saved, for: t) } else { AppLog.app("sync: call state not saved") }
        return r.choicesChanged && !(r.saved?.skip ?? true)
    }

    private func push(_ t: String, project p: Project, state st: inout CallSync.State) async {
        // PB-164 (fix round 4): before every request, the PM's Private and Don't sync on disk still match this sync
        let path = CallSync.statePath(transcript: t), sentPrivate = st.isPrivate, owner = st.ownerID
        // a toggle made while this read waits (Drive) is written after it: its generation moved, so read again behind it
        let allowed: @MainActor () async -> Bool = {
            while true {
                guard CallOwner.same(owner, Self.myID) else { return false }     // 0.34.2: the account changed during the sync
                let gen = self.stateGen[t, default: 0]
                let ok = await self.onStateQueue { CallSync.mayKeepSending(path, isPrivate: sentPrivate) }
                if !ok { return false }
                if self.stateGen[t, default: 0] == gen { return true }
            }
        }
        do {
            // 0.17.0 (B6b, D36): the call's organization and privacy
            let me = await PacenoteAccount.shared.meNow()
            st.orgID = PacenoteServer.orgForCall(stored: st.orgID, onServer: !st.callID.isEmpty, linkedOrg: p.homeOrg, me: me)
            let org = me?.org(st.orgID)
            let bodyOrg = (org?.isPersonal ?? true) ? "" : st.orgID       // the personal one: the server's default, as before
            if st.isPrivate && !PacenoteServer.privateAllowed(org, alreadyPrivate: st.serverPrivate) {
                st.error = L("sync.private.off", ["org": org?.name ?? ""]); return      // never sent visible by itself
            }
            let pid = try await projectID(p, orgID: bodyOrg, personal: bodyOrg.isEmpty)
            let rec = CallHistory.shared.records.first { $0.file == t }
            let start = rec?.start ?? CallHistory.startFromName(t) ?? Date()
            let dur = CallSync.durationS(recordedSeconds: rec?.recordedSeconds, minutes: rec?.minutes, start: start, end: rec?.end)
            let title = (rec?.title).flatMap { $0.isEmpty ? nil : $0 } ?? ((CallSync.stem(t) as NSString).lastPathComponent)
            // 0.13.0 (B8 part 2): the consent record and the call's numbers (never a text)
            // PB-164 (fix round 7): the call's files are read off the main thread, at the same moment as before
            let talkShare = CallMetrics.shared.of(t).talkShare
            let callFiles = await Task.detached(priority: .utility) { Self.readCallFiles(t) }.value
            let analysis = CallSync.analysis(tips: callFiles.tips, inbox: callFiles.inbox, talkShare: talkShare,
                                             sheetCheck: callFiles.sheetCheck)
            let call = CallSync.json(CallSync.callBody(projectID: pid, title: title, start: start, durationS: dur, meta: st.meta,
                                                       appVersion: PacenoteAccount.appVersion,
                                                       consent: CallSync.consent(callFiles.consent), analysis: analysis,
                                                       orgID: bodyOrg, isPrivate: st.isPrivate,
                                                       seriesKey: Self.seriesKey(project: p.slug, title: rec?.title ?? ""),
                                                       // PB-388: the account id the phone calendar upload keys its events with
                                                       eventKey: CallSync.eventKey(meta: st.meta, userID: PacenoteAccount.shared.session?.userID ?? "",
                                                                                   privateProject: p.privateByDefault, privateCall: st.isPrivate)))
            if st.callID.isEmpty || st.hashes["call"] != CallSync.hash(call) {
                // PB-164 (fix round 6): checked after the token and again before a retry after 401
                let (d, c) = try await PacenoteAccount.shared.api("PUT", "/v1/calls/" + st.clientCallID, body: call, allowed: allowed)
                switch CallSync.outcome(status: c, problem: Self.problemText(d, c)) {
                case .ok:
                    let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:]
                    st.callID = o["id"] as? String ?? st.callID
                    st.version = o["version"] as? String ?? st.version
                    st.hashes["call"] = CallSync.hash(call)
                    st.serverPrivate = st.isPrivate
                    // PB-15 A15 (6.5): the server removes a private call's analysis part itself, so the part is sent
                    // anew once the call is not private, also when this sync never reaches the analysis step
                    if st.isPrivate { st.analysisPrivate = true }
                case .deletedElsewhere:
                    st.deletedElsewhere = true; st.error = ""; return
                case .stop(let e), .retryLater(let e):
                    if CallSync.privateRefused(status: c, problem: e) {
                        st.error = L("sync.private.off", ["org": org?.name ?? ""]); return
                    }
                    // 0.17.0: the call is in another organization on the server (left one, it went home): try home
                    if c == 409, e.contains("another organization"), let home = me?.personal?.id, st.orgID != home {
                        st.orgID = home; st.hashes = [:]; st.items = [:]; st.forgetAnalysisServer(); st.error = ""; return
                    }
                    // the server no longer knows the project (server data deleted, another account): register again
                    if c == 422 { forgetProject(p, orgID: bodyOrg) }
                    st.error = e; return
                }
            }
            guard !st.callID.isEmpty else { return }
            // PB-164 (fix round 7): the parts' files, read off the main thread after the call is on the server, as before
            let myName = AppConfigStore.shared.config.nameAliases.first ?? ""
            let noticePath = ((PacenoteAccount.analysisCachePath as NSString).deletingLastPathComponent as NSString)
                .appendingPathComponent(CallAnalysisNotice.file)
            // PB-15 A14, A15 (6.1, 6.5): what the call analysis part needs, built off the main thread with the files
            let analysisInput = AnalysisCall(me: me != nil, personal: org?.isPersonal == true,
                                             block: (org?.isPersonal ?? true) ? nil : org?.analysis, isPrivate: st.isPrivate,
                                             apiAllowed: p.apiAllowed, start: rec?.start ?? CallHistory.startFromName(t),
                                             orgID: st.orgID, userID: PacenoteAccount.shared.session?.userID ?? "")
            let (pf, analysisCall) = await Task.detached(priority: .utility) { () -> (PartFiles, CallAnalysisRevoke.Call) in
                let f = Self.readPartFiles(t, noticePath: noticePath)
                return (f, Self.analysisCall(f, analysisInput))
            }.value
            let notes = pf.notes
            var parts: [(String, Data)] = []
            // 0.17.0 (server 0.7.0, D40): decisions, tasks and risks go with stable ids and the last rev
            var itemRows: [String: [[String: Any]]] = [:]
            func items(_ name: String, _ rows: [[String: Any]]) {
                let r = CallSync.withIDs(rows, part: name, state: st)
                itemRows[name] = r
                parts.append((name, CallSync.json(CallSync.stripKeys(r))))
            }
            if let s = CallSync.summaryBody(notes: notes) { parts.append(("summary", CallSync.json(s))) }
            // 0.12.2 (L2): decisions by the one rule (the PM's edit, notes, live picture, older notes); sent also when the
            // PM removed them all, so the server copy follows. Tasks still from the notes until L4.
            let lists = pf.lists
            if lists.decisionsFrom != .none || st.hashes["decisions"] != nil {
                items("decisions", CallSync.decisions(lists))
            }
            // 0.12.2 (L4): tasks from the commitments register (status, owner, due), else by the one rule
            let tasks = CallSync.tasks(register: pf.register, lists: lists, me: myName)
            if !tasks.isEmpty || st.hashes["tasks"] != nil { items("tasks", tasks) }
            // 0.12.2 (L3): risks by the same rule, also when the PM removed them all
            if lists.risksFrom != .none || st.hashes["risks"] != nil {
                items("risks", CallSync.risks(lists))
            }
            if let s = CallSync.sheetBody(pf.sheet) {
                parts.append(("sheet", CallSync.json(s)))
            }
            let assets = CallSync.assets(recording: pf.recording, transcript: pf.driveTranscript)
            if !assets.isEmpty || st.hashes["assets"] != nil { parts.append(("assets", CallSync.json(assets))) }
            // PB-113 (SX6): the sales scorecard for the Team tab, last: a server without the part skips it (partMissing),
            // and one that answers otherwise cannot hold back the recording and transcript links
            if let s = CallSync.salesBody(pf.sales, isPrivate: st.isPrivate) {
                parts.append(("sales", CallSync.json(s)))
            }
            let changedParts = CallSync.changed(parts, state: st)
            let bodies = Dictionary(changedParts.map { ($0.0, $0.1) }, uniquingKeysWith: { a, _ in a })
            var stopped = false, revAhead = false, sentTasks: [String: String] = [:]
            // PB-321 r1: read once this sync is written (sync); also when a later part throws, the held rev is committed
            defer { if revAhead { rereadAfterPush[t] = (bodyOrg, sentTasks) } }
            let names = changedParts.map { $0.0 }
            let sent = try await CallSync.sendInOrder(names, allowed: allowed) { name in
                let body = bodies[name] ?? Data()
                let rows = itemRows[name]
                let out = rows.map { CallSync.withRevs($0, part: name, state: st) }
                let send = out.map { CallSync.json($0) } ?? body
                let (d, c) = try await PacenoteAccount.shared.api("PUT", "/v1/calls/\(st.callID)/\(name)" + CallSync.orgQuery(bodyOrg),
                                                                  body: send, allowed: allowed)
                if CallSync.partMissing(name, status: c) { return true }   // server before 0.4.0
                switch CallSync.outcome(status: c, problem: Self.problemText(d, c)) {
                case .ok:
                    st.hashes[name] = CallSync.hash(body)
                    // PB-321 (fix round 1): an answer ahead of the rev sent does not say whose values are on the server
                    if let rows, CallSync.rememberItems(rows, part: name, response: d, state: &st) {
                        revAhead = true
                        if name == "tasks", let out { sentTasks = CallSync.sentTasks(out) }
                    }
                    return true
                case .deletedElsewhere: st.deletedElsewhere = true; stopped = true; return false
                case .stop(let e), .retryLater(let e):
                    // 404: the server copy is gone (server data deleted, signed in with another account): send it anew
                    if c == 404 { st.callID = ""; st.version = ""; st.hashes = [:]; st.items = [:]; st.forgetAnalysisServer() }
                    st.error = e; stopped = true; return false
                }
            }
            // a part held back by a changed choice: the sync ends here, CallSync.commit sends the call again with it.
            // PB-15 A15: a part the server refused does not hold back the removal of the analysis (after "Delete analysis"
            // nothing on the server removes it by itself); the first error stays the one shown.
            let removeOnly = stopped && !st.deletedElsewhere && !st.callID.isEmpty
                && CallAnalysisRevoke.intent(analysisCall, scoresOnly: st.analysisScoresOnly) == .remove
            if (stopped || sent.count < names.count) && !removeOnly { return }
            let earlierError = st.error
            // PB-15 A14, A15 (6.1, 6.5): the call analysis part, last, after sales (a server before S3 answers 404 or 405
            // and the rest is synced). The organization's lead-view level decides the body (text only for a qualifying
            // call); off, a private call, a personal space, a deleted analysis or only "For me only" runs remove the copy
            // sent before (DELETE with the server's rev); 409s are handled once, never in a loop (CallAnalysisRevoke).
            let analysisOrg = bodyOrg, analysisCallID = st.callID, analysisOrgID = st.orgID
            let analysisSend: @MainActor (String, String, Data?) async throws -> (Data, Int, [String: String]) = { m, path, b in
                try await PacenoteAccount.shared.apiWithHeaders(m, path, body: b, allowed: allowed)
            }
            // 409 analysis_text_off: /v1/me read again (not the cached one), the call's part rebuilt at scores
            let analysisRefresh: @MainActor () async -> CallAnalysisRevoke.Call? = {
                await PacenoteAccount.shared.refreshInfo()
                guard let m = PacenoteAccount.shared.me else { return nil }
                let o = m.org(analysisOrgID)
                var again = analysisCall
                again.meKnown = true; again.personal = o?.isPersonal == true
                again.block = (o?.isPersonal ?? true) ? nil : o?.analysis
                return again
            }
            let analysisResult = try await CallAnalysisRevoke.run(analysisCall, state: &st, callID: analysisCallID, orgID: analysisOrg,
                                                                   send: analysisSend, refresh: analysisRefresh)
            switch analysisResult {
            case .done: if removeOnly { st.error = earlierError; return }
            case .deletedElsewhere: st.deletedElsewhere = true; return
            case .failed(let e): st.error = removeOnly ? earlierError : e; return
            }
            st.error = ""
            st.syncedAt = Date()
        } catch PacenoteAccountError.notSignedIn {
            st.error = ""
        } catch PacenoteAccountError.held {
            return      // PB-164 (fix round 6): a changed choice held the request; CallSync.commit sends it again with it
        } catch {
            st.error = error.localizedDescription
        }
    }

    /// 0.17.0 (B6b contract 3, Bohdan 16.11): moves a project with its calls on the server to another organization
    /// (POST /v1/projects/{id}/move for its copy in every other organization; the target merges a project with the same
    /// local slug). The calls on this Mac follow, so their next sync goes there; private calls stay private on the
    /// server. Returns the error to show, nil when done. The project's new calls go there too (Project.orgID; a link to
    /// an organization project of another organization is dropped).
    func move(_ p: Project, to target: String) async -> (Project, String?) {
        var q = p
        guard let me = await PacenoteAccount.shared.meNow(), me.org(target) != nil else { return (q, L("proj.org.move.err", ["code": "404"])) }
        let slug = CallSync.localSlug(p.slug)
        do {
            for o in me.orgs where o.id != target {
                let (d, c) = try await PacenoteAccount.shared.api("GET", "/v1/projects" + CallSync.orgQuery(o.id))
                guard c == 200 else { continue }
                let rows = ((try? JSONSerialization.jsonObject(with: d)) as? [[String: Any]]) ?? []
                for r in rows where (r["local_slug"] as? String) == slug {
                    guard let id = r["id"] as? String else { continue }
                    let (md, mc) = try await PacenoteAccount.shared.api("POST", "/v1/projects/\(id)/move", body: CallSync.json(["org_id": target]))
                    guard mc == 200 else { return (q, L("proj.org.move.err", ["code": "\(mc)"]) + " " + Self.problemText(md, mc)) }
                }
                forgetProject(p, orgID: o.isPersonal ? "" : o.id)
            }
        } catch { return (q, error.localizedDescription) }
        // the Mac follows: the project's calls on the server now belong to the target
        // PB-164 (fix round 5): read and written on the state queue, off the main thread
        let paths = CallHistory.shared.records.filter { (CallLayout.liveFolder(of: $0.file) as NSString).deletingLastPathComponent == p.root }
            .map { CallSync.statePath(transcript: $0.file) }
        // 0.34.2: my calls only; a state with no owner kept is asked for (its call is in the target by now)
        let states = await onStateQueue { paths.compactMap { path in CallSync.State.load(path).map { (path, $0) } } }
        var mine = Set<String>()
        for (path, st) in states where !st.callID.isEmpty || !st.orgID.isEmpty {
            if let owner = await ownerNow(st, orgID: target), CallOwner.same(owner, me.userID) { mine.insert(path) }
        }
        let own = mine
        await onStateQueue {
            for path in paths where own.contains(path) {
                guard var st = CallSync.State.load(path), !st.callID.isEmpty || !st.orgID.isEmpty else { continue }
                st.orgID = target; st.error = ""
                st.save(path)
            }
        }
        q.orgID = target
        if q.linkedToOrgProject && q.orgProjectOrg != target { q.orgProjectID = ""; q.orgProjectOrg = ""; q.orgProjectName = "" }
        return (q, nil)
    }

    /// PB-438: the move to the server (the person confirmed it) first registers the project's calls that have no server
    /// row, oldest first and whatever their age, one after the other through the usual push (`run`): the organization,
    /// the private-calls policy, the owner and the deletion gate hold as in every sync. Only the project's Sync switch is
    /// not asked (it is not changed either). A call the person keeps here (Don't sync, removed, deleted elsewhere), a
    /// hidden one (kept here, the core's rule), an empty one or one whose state cannot be read is never sent. The calls
    /// come from the project's folder on disk (`MoveCallRegistration.projectCalls`, as the migration's inventory), not
    /// from this Mac's history. `progress(done, total)` follows the pass; `stillRunning` false ends it (Stop). Returns
    /// each call that did not get its id with its reason, in order (the move names them; Continue tries them again).
    func registerForMove(_ p: Project, progress: @escaping @MainActor (Int, Int) -> Void,
                         stillRunning: @escaping @MainActor () -> Bool = { true }) async -> [MoveCallRegistration.Left] {
        guard PacenoteAccount.shared.signedIn, !SampleProject.blocksSync(p) else { return [] }
        let hidden = Set(CallHistory.shared.records.filter(\.hidden).map { ($0.file as NSString).standardizingPath })
        let root = p.root, list = AppPaths.support.appendingPathComponent("state", isDirectory: true)
        let ordered = await Task.detached(priority: .utility) { () -> [String] in
            // the worker (support = AppPaths.support) counts these as kept here, as the pass never sends them
            try? FileManager.default.createDirectory(at: list, withIntermediateDirectories: true)
            try? MoveCallRegistration.hiddenList(Array(hidden)).write(to: list.appendingPathComponent("hidden-calls.json"), options: .atomic)
            return MoveCallRegistration.projectCalls(root: root)
        }.value.map { ($0 as NSString).standardizingPath }
        let plan = await onStateQueue {
            MoveCallRegistration.plan(ordered, hidden: hidden) { CallSync.State.read(CallSync.statePath(transcript: $0)) }
        }
        let todo = plan.send
        var left = plan.waiting
        progress(0, todo.count)
        var done = 0
        for t in todo {
            let name = MoveCallRegistration.callName(t)
            guard stillRunning() else { left.append(.init(call: name, why: "stopped")); continue }
            let engine = CallEngine.shared
            guard !MoveCallRegistration.isLive(t, callOn: engine.isRunning || engine.isFinalizing, lastFile: engine.lastFile) else {
                left.append(.init(call: name, why: "active")); continue          // review: never a call that is still being written
            }
            let (there, empty) = await Task.detached(priority: .utility) {
                (FileManager.default.fileExists(atPath: t), DeadCall.leavesNoTrace(transcript: t))
            }.value
            guard there, !filesWiped(t) else { left.append(.init(call: name, why: "no_file")); continue }
            guard !empty else { left.append(.init(call: name, why: "empty")); continue }
            guard await CallWriteGate.auto(file: t, place: .server, what: "sync") else {
                left.append(.init(call: name, why: "not_allowed")); continue
            }
            var waited = 0
            while running.contains(t), waited < 600 { try? await Task.sleep(nanoseconds: 100_000_000); waited += 1 }
            if !running.contains(t) {
                running.insert(t)
                _ = await run(t, project: p)
                running.remove(t)
            }
            let path = CallSync.statePath(transcript: t)
            let after = await onStateQueue { CallSync.State.load(path) }
            if let a = after { cacheState(a, for: t) }
            if let a = after, !a.callID.isEmpty { done += 1; progress(done, todo.count) }
            else { left.append(.init(call: name, why: "not_registered", text: after?.error ?? "")) }   // the sync's own words
        }
        AppLog.app("sync: move registered \(done) of \(todo.count) calls, \(left.count) wait")    // counts only, no names
        return left
    }

    /// After a move: send the project's calls again (each only when its body changed, as always).
    func resync(root: String) {
        for r in CallHistory.shared.records where (CallLayout.liveFolder(of: r.file) as NSString).deletingLastPathComponent == root && !r.hidden {
            sync(r.file)
        }
    }

    /// The server's reason in words; a full storage quota (402) says so with the plan's limit.
    private static func problemText(_ d: Data, _ c: Int) -> String {
        if let q = PacenoteServer.quota(d, status: c), q.name == "storage_mb" { return L("sync.quota.storage", ["limit": "\(q.limit)"]) }
        let p = PacenoteServer.problem(d, status: c)
        return CallSync.notOnOrgProject(status: c, problem: p) ? L("sync.notOnOrgProject") : p
    }

    /// PB-164 (fix round 7): the files the call's own request needs, read off the main thread.
    struct CallFiles { let tips: String, inbox: String, sheetCheck: Data?, consent: CallConsent.State }
    nonisolated static func readCallFiles(_ t: String) -> CallFiles {
        CallFiles(tips: CallLists.tipsPaths(transcript: t).compactMap { try? String(contentsOfFile: $0, encoding: .utf8) }.joined(separator: "\n"),
                  inbox: (try? String(contentsOfFile: CallSync.inboxPath(transcript: t), encoding: .utf8)) ?? "",
                  sheetCheck: FileManager.default.contents(atPath: CallSync.sheetCheckPath(transcript: t)),
                  consent: CallConsent.read(transcript: t))
    }

    /// PB-164 (fix round 7): the files the call's parts are built from, read off the main thread.
    struct PartFiles {
        let notes: String?, lists: CallLists.Lists, register: [Commitment], sheet: Data?, sales: Data?
        let recording: RecordingMeta?, driveTranscript: DriveTranscriptMeta?
        /// PB-15 A14: the call's analysis runs, the person's evidence notice confirmations and the presets file.
        let analysisRuns: CallAnalysisRuns.Load, notice: Data?, analysisRules: CallAnalysisPresets.File
    }
    /// PB-15 A14, A15: what the call analysis part depends on besides the files, taken on the main thread. `me`: `/v1/me`
    /// is known; `personal`: the call's organization is the personal space.
    struct AnalysisCall: @unchecked Sendable {
        let me: Bool, personal: Bool
        let block: CallAnalysisTeamType.Block?, isPrivate: Bool, apiAllowed: Bool, start: Date?, orgID: String, userID: String
    }
    /// PB-15 A14, A15: the input of the call analysis part's step (CallAnalysisRevoke); off the main thread.
    nonisolated static func analysisCall(_ f: PartFiles, _ c: AnalysisCall) -> CallAnalysisRevoke.Call {
        let notice = CallAnalysisNotice.confirmed(f.notice, userID: c.userID, orgID: c.orgID, since: c.block?.evidenceSince)
        return CallAnalysisRevoke.Call(runs: f.analysisRuns, block: c.block, meKnown: c.me, personal: c.personal, isPrivate: c.isPrivate,
                                       apiAllowed: c.apiAllowed, start: c.start, noticeConfirmed: notice, rules: f.analysisRules)
    }
    nonisolated static func readPartFiles(_ t: String, noticePath: String) -> PartFiles {
        PartFiles(notes: try? String(contentsOfFile: CallNotes.path(t), encoding: .utf8),
                  lists: CallLists.read(transcript: t),
                  register: CommitmentRegister.load(folder: (t as NSString).deletingLastPathComponent)
                    .filter { CommitmentRegister.callKey($0.call) == CommitmentRegister.callKey(t) },
                  sheet: FileManager.default.contents(atPath: CallSync.sheetPath(transcript: t)),
                  sales: FileManager.default.contents(atPath: CallSync.salesPath(transcript: t)),
                  recording: RecordingMeta.load(RecordingFiles.metaPath(transcript: t)),
                  driveTranscript: DriveTranscriptMeta.load(DriveTranscript.metaPath(transcript: t)),
                  analysisRuns: CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: t)),
                  notice: FileManager.default.contents(atPath: noticePath),
                  analysisRules: CallAnalysisPresets.parse(CallAnalysisService.rulesText()))
    }

    /// PB-164 (fix round 7): the project ids are written in order on the state queue, never on the main thread.
    private func saveProjectIDs() {
        guard let data = try? JSONEncoder().encode(projectIDs) else { return }
        let url = projectsPath
        Self.stateQueue.async { try? data.write(to: url, options: .atomic) }
    }

    private func forgetProject(_ p: Project, orgID: String) {
        let email = PacenoteAccount.shared.session?.email ?? "", slug = CallSync.localSlug(p.slug)
        let prefix = CallSync.projectKey(email: email, orgID: orgID, personal: orgID.isEmpty, slug: slug, link: "")
        for k in projectIDs.keys where k == prefix || k.hasPrefix(prefix + "|") { projectIDs[k] = nil }
        saveProjectIDs()
    }

    /// The server id of a project: registered once per account, organization and link (POST /v1/projects is keyed by
    /// the organization and the local slug, a repeat changes nothing). 0.17.0 (D38): in a team organization the link
    /// to an organization project is always sent (the Mac is the source of truth); in the personal one never.
    /// PB-122-int D5: internal so `SX3Service.serverProjectID(for:)` uses this one registration.
    func projectID(_ p: Project, orgID: String, personal: Bool) async throws -> String {
        let slug = CallSync.localSlug(p.slug)
        let link: String? = personal ? nil : (p.linkedToOrgProject && p.orgProjectOrg == orgID ? p.orgProjectID : "")
        let key = CallSync.projectKey(email: PacenoteAccount.shared.session?.email ?? "", orgID: orgID, personal: personal, slug: slug,
                                      link: link ?? "")
        if let id = projectIDs[key] { return id }
        let body = CallSync.json(CallSync.projectBody(name: p.name, slug: slug, orgID: orgID, orgProjectID: link))
        let (d, c) = try await PacenoteAccount.shared.api("POST", "/v1/projects", body: body)
        guard c == 200 || c == 201, let id = ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any])?["id"] as? String else {
            throw PacenoteAccountError.server(c, Self.problemText(d, c))
        }
        projectIDs[key] = id
        saveProjectIDs()
        return id
    }
}

/// PB-122-int-G (BUG D, E): what Home rows and the call page keep about a call of an M2 or M3 project after its files were
/// wiped: whether it has notes, how many decisions and tasks, and when it last synced. Written only while the files can be
/// read (after a sync, and whenever the call page has the files open from the server), never from a view body, and never
/// downgraded by a read of files that are gone. Read and saved off the main thread; a restart keeps it. A row never asks
/// the server: this is the page's own data, kept.
@MainActor
final class ServerCallFacts: ObservableObject {
    static let shared = ServerCallFacts()

    struct Facts: Codable, Equatable {
        var notes = false        // the call has notes (a sentence for Home, MeetingNotes.homeLine); only the flag is kept
        var decisions = 0
        var tasks = 0
        var syncedAt: Date?
        var at = Date()
    }

    @Published private(set) var version = 0
    private var map: [String: Facts] = [:]
    private var url: URL { AppPaths.support.appendingPathComponent("server-call-facts.json") }

    private init() {
        let u = url
        BackgroundIO.workQueue.async {
            let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
            guard let d = try? Data(contentsOf: u), let m = try? dec.decode([String: Facts].self, from: d) else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let learnedMeanwhile = !self.map.isEmpty
                    for (k, v) in m where self.map[k] == nil { self.map[k] = v }      // what was learned meanwhile wins
                    self.version += 1
                    if learnedMeanwhile { self.save() }      // the file holds the merge, not only what was learned before the read
                }
            }
        }
    }

    /// What was kept for a call (whether it has notes, and the counts); nil when nothing was learned.
    func known(_ file: String) -> Facts? { map[file] }

    func syncedAt(_ file: String) -> Date? { map[file]?.syncedAt }

    /// What the files say now. A call that had notes keeps them; a later read that finds none changes nothing.
    func learn(_ file: String, notes: Bool, decisions: Int, tasks: Int, syncedAt: Date? = nil) {
        guard !file.isEmpty else { return }
        let had = map[file]
        var f = had ?? Facts()
        if notes || !f.notes { f.notes = notes; f.decisions = decisions; f.tasks = tasks }
        if let d = syncedAt { f.syncedAt = d }
        if let h = had, h.notes == f.notes, h.decisions == f.decisions, h.tasks == f.tasks, h.syncedAt == f.syncedAt { return }
        f.at = Date()
        map[file] = f
        version += 1
        save()
    }

    /// After a sync: read the call's notes and outcome (off the main thread) and keep them with the sync time.
    func learnFromDisk(_ file: String, syncedAt: Date?) {
        BackgroundIO.workQueue.async {
            guard FileManager.default.fileExists(atPath: file) else { return }
            let o = CallOutcome.read(transcript: file)
            let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
            let notes = (try? String(contentsOfFile: CallLayout.sidecar(stem, ".notes.md"), encoding: .utf8)).flatMap { MeetingNotes.homeLine($0) } != nil
            let (d, t) = (o?.decisions.count ?? 0, o?.onMe.count ?? 0)
            DispatchQueue.main.async {
                MainActor.assumeIsolated { self.learn(file, notes: notes, decisions: d, tasks: t, syncedAt: syncedAt) }
            }
        }
    }

    private func save() {
        if map.count > 800 {
            let drop = map.sorted { $0.value.at < $1.value.at }.prefix(map.count - 800).map(\.key)
            for k in drop { map.removeValue(forKey: k) }
        }
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601
        guard let d = try? enc.encode(map) else { return }
        let u = url
        BackgroundIO.saveQueue.async { try? d.write(to: u, options: .atomic) }
    }
}
// ServerCallFacts end
