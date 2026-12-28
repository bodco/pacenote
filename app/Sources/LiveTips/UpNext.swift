import AppKit
import LiveTipsCore

/// 2026-10-27 (owner): "Up next", upcoming calls. Any number of calls can be set up and prepared ahead,
/// also while a call is live; only one call records at a time. Switching ends the live call properly
/// (transcript saved, Notion summary in the background) and starts the chosen one.
/// Preparations run one after another (Claude Code, one at a time); each is tied to its call by id, so
/// a preparation for an upcoming call never joins the live one. The list is kept in upnext.json and
/// survives a restart of the app.
@MainActor
final class UpNext: ObservableObject {
    static let shared = UpNext()

    @Published private(set) var items: [StartCallModel] = []
    /// Calls waiting for their preparation (the runner is busy with another one).
    @Published private(set) var queue: [StartCallModel] = []
    /// The call to start once the live one has stopped (End current call and start this).
    var switchingTo: StartCallModel?

    private var path: URL { AppPaths.support.appendingPathComponent("upnext.json") }

    private var benchTimer: Timer?
    private init() {
        load(); pruneHeld()
        // 0.8.5: a comparison of preparations asked for in control/prep-bench.json (PrepBench)
        benchTimer = Timer.scheduledTimer(withTimeInterval: 20, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("prep_bench")); defer { span.end() }; MainActor.assumeIsolated { PrepBench.tick() } }
    }

    // MARK: list

    func contains(_ m: StartCallModel) -> Bool { items.contains { $0 === m } }
    /// 0.8.5: a saved call changed in place (its deck was read): write the list again.
    func touch(_ m: StartCallModel) { if contains(m) { persist() } }
    func item(_ id: String) -> StartCallModel? { items.first { $0.id.uuidString == id } }
    /// 2026-10-28 (owner): "no duplicate meetings". The call being recorded is not shown as the next one.
    var first: StartCallModel? { visible.first }
    var visible: [StartCallModel] { visible(callLive: LiveStatusStore.shared.isLive) }

    /// Filters out the currently live call using a precomputed `callLive` flag (computed once per tick)
    /// and, PB-163, every missed call (its window is over; Home shows it in Recent calls).
    func visible(callLive: Bool) -> [StartCallModel] {
        let now = ShotDemo.now
        return items.filter { !isLive($0, callLive: callLive) && !isMissed($0, now: now) }
    }

    /// PB-163: a call never started whose time window is over. It is no longer Up next or Now; Home shows it in Recent calls.
    /// The end is the calendar event's, else the stored one, else a fallback length (UpNextWindow). In-memory data only.
    func isMissed(_ m: StartCallModel, now: Date = ShotDemo.now) -> Bool {
        UpNextWindow.isMissed(start: m.callDate, calendarEnd: endOf(m), now: now)
    }
    private func endOf(_ m: StartCallModel) -> Date? {
        if let id = m.calEventID, let e = CalendarService.shared.events.first(where: { $0.id == id }) { return e.end }
        return m.callEnd
    }
    /// Missed calls, newest first (not the one being recorded). PB-197: the same rule as pruneHeld, so a held call or
    /// one past the grace window leaves Home while Home stays open, before the next prune.
    var missed: [StartCallModel] {
        let callLive = LiveStatusStore.shared.isLive
        let held = CallHistory.shared.records, now = ShotDemo.now
        return items.filter { isMissed($0, now: now) && !isLive($0, callLive: callLive) && place($0, held: held, now: now) == .missed }
            .sorted { $0.callDate > $1.callDate }
    }

    /// The same call as the live one: its own setup, the same calendar event, or the same title within 2 hours.
    func isLive(_ m: StartCallModel, callLive: Bool? = nil) -> Bool {
        let live = callLive ?? LiveStatusStore.shared.isLive
        guard live else { return false }
        let ce = CallEngine.shared
        let liveKey = EditLog.seriesKey(ce.renamed ?? (ce.callRequest["title"] as? String) ?? "")
        return CallLiveState.matchesLive(
            callLive: true,
            engineCallID: ce.currentCallID, engineEventID: ce.liveEventID, engineTitleKey: liveKey,
            itemID: m.id, itemEventID: m.calEventID, itemTitleKey: EditLog.seriesKey(m.effectiveTitle),
            itemDate: m.callDate, now: ShotDemo.now
        )
    }

    /// A call has started: every Up next entry for it goes (set up twice, from the calendar and from Up next).
    func removeMatching(_ s: StartCallModel) {
        let key = EditLog.seriesKey(s.effectiveTitle)
        let before = items.count
        items.removeAll { m in
            m === s || m.id == s.id
                || (m.calEventID != nil && m.calEventID == s.calEventID)
                || (!key.isEmpty && EditLog.seriesKey(m.effectiveTitle) == key && abs(m.callDate.timeIntervalSince(ShotDemo.now)) < 2 * 3600)
        }
        if items.count != before { persist() }
    }

    private var adoptingPrepared = false

    /// Calendar calls of the next 36 hours with a preparation not used yet join Up next as prepared.
    /// All folder and file-attribute checks run off the main thread.
    func adoptPreparedEvents() {
        guard !adoptingPrepared else { return }
        adoptingPrepared = true

        let callLive = LiveStatusStore.shared.isLive
        let upcomingEvents = CalendarService.shared.upcoming()
        let heldRecords = CallHistory.shared.records
        let currentItems = items

        struct ExistingCheck {
            var id: UUID
            var hasCalEvent: Bool
            var prepBase: String?
            var root: String?
            var effectiveTitle: String
            var callDate: Date
            var calEventID: String?
            var seriesKey: String?
        }

        let existingChecks: [ExistingCheck] = currentItems.map {
            ExistingCheck(id: $0.id, hasCalEvent: $0.calEventID != nil, prepBase: $0.prepBase, root: $0.root,
                          effectiveTitle: $0.effectiveTitle, callDate: $0.callDate, calEventID: $0.calEventID, seriesKey: $0.seriesKey)
        }

        let newEvents = upcomingEvents.filter { e in !currentItems.contains(where: { e.has($0.calEventID) }) }
        var candidateModels: [(event: CalendarService.CalEvent, model: StartCallModel, root: String)] = []
        for e in newEvents {
            let m = StartCallModel()
            m.applyEvent(e, scanDisk: false)
            if !m.target.isEmpty, let root = m.root, !isLive(m, callLive: callLive) {
                candidateModels.append((e, m, root))
            }
        }
        let candidateSpecs = candidateModels.map { (id: $0.model.id, root: $0.root, title: $0.model.effectiveTitle, date: $0.model.callDate, calEventID: $0.model.calEventID, seriesKey: $0.model.seriesKey) }

        BackgroundIO.workQueue.async {
            let now = ShotDemo.now      // PB-2: the frozen clock in a shot mode (prep freshness), the real one otherwise
            var wrongIDs = Set<UUID>()
            var adoptedExisting: [UUID: String] = [:]
            var briefMap: [String: Bool] = [:]

            for item in existingChecks {
                if item.hasCalEvent, let b = item.prepBase {
                    if !StartCallModel.prepFitsOnDisk(base: b, effectiveTitle: item.effectiveTitle, callDate: item.callDate,
                                                      calEventID: item.calEventID, seriesKey: item.seriesKey,
                                                      heldRecords: heldRecords, upcomingEvents: upcomingEvents) {
                        wrongIDs.insert(item.id)
                    } else {
                        briefMap[b] = FileManager.default.fileExists(atPath: CallLayout.sidecar(b, ".brief.md"))
                    }
                }
                if item.prepBase == nil, let root = item.root,
                   let found = StartCallModel.findExistingPrepOnDisk(currentBase: nil, root: root, effectiveTitle: item.effectiveTitle,
                                                                     callDate: item.callDate, calEventID: item.calEventID,
                                                                     seriesKey: item.seriesKey, heldRecords: heldRecords,
                                                                     upcomingEvents: upcomingEvents, now: now) {
                    adoptedExisting[item.id] = found
                    briefMap[found] = true
                }
            }

            var candidateFound: [UUID: String] = [:]
            for c in candidateSpecs {
                if let found = StartCallModel.findExistingPrepOnDisk(currentBase: nil, root: c.root, effectiveTitle: c.title,
                                                                     callDate: c.date, calEventID: c.calEventID,
                                                                     seriesKey: c.seriesKey, heldRecords: heldRecords,
                                                                     upcomingEvents: upcomingEvents, now: now) {
                    candidateFound[c.id] = found
                    briefMap[found] = true
                }
            }

            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.adoptingPrepared = false
                    for (b, ok) in briefMap { LiveStatusStore.shared.markBriefExists(b, exists: ok) }
                    var changed = false
                    if !wrongIDs.isEmpty {
                        let before = self.items.count
                        self.items.removeAll { wrongIDs.contains($0.id) }
                        if self.items.count != before { changed = true }
                    }
                    for item in self.items {
                        if item.prepBase == nil, let found = adoptedExisting[item.id] {
                            item.prepBase = found
                            item.prepFailed = false
                            changed = true
                        }
                    }
                    let liveNow = LiveStatusStore.shared.isLive
                    for (ev, m, _) in candidateModels {
                        guard let found = candidateFound[m.id] else { continue }
                        guard !self.items.contains(where: { ev.has($0.calEventID) }), !self.isLive(m, callLive: liveNow) else { continue }
                        m.prepBase = found
                        m.prepFailed = false
                        self.items.append(m)
                        changed = true
                    }
                    if changed { self.items.sort { $0.callDate < $1.callDate }; self.persist() }
                }
            }
        }
    }

    /// Calls already held (a transcript of the same meeting that day) are not "up next" any more.
    func pruneHeld() {
        let held = CallHistory.shared.records
        let before = items.count
        items.removeAll { m in      // PB-197: held (its recording lives in Recent calls) or missed past the grace window
            let p = place(m, held: held, now: ShotDemo.now)
            return p == .recentCalls || p == .gone
        }
        if items.count != before { persist() }
    }

    /// PB-197: where the call shows on Home (UpNextWindow.place). A recording is a transcript of the same meeting
    /// within 3 hours of the call time.
    private func place(_ m: StartCallModel, held: [CallHistory.Record], now: Date) -> UpNextWindow.Place {
        let key = EditLog.seriesKey(m.effectiveTitle)
        let recorded = held.contains { EditLog.seriesKey($0.title) == key && abs($0.start.timeIntervalSince(m.callDate)) < 3 * 3600 }
        return UpNextWindow.place(start: m.callDate, calendarEnd: endOf(m), hasRecording: recorded, now: now)
    }

    /// Adds or updates a call; the list is ordered by the call time. False: upnext.json could not be written (PB-134).
    @discardableResult func save(_ m: StartCallModel) -> Bool {
        if !contains(m) { items.append(m) }
        items.sort { $0.callDate < $1.callDate }
        return persistNow()
    }

    /// Takes a call off the list. `keepPrep`: the call is being started, so its preparation goes on
    /// (and joins the call when done); otherwise a running or queued preparation for it is dropped.
    func remove(_ m: StartCallModel, keepPrep: Bool = false) {
        if keepPrep { removeStarted(m); return }
        items.removeAll { $0 === m }
        queue.removeAll { $0 === m }
        if PrepRunner.shared.running && PrepRunner.shared.callID == m.id { PrepRunner.shared.cancel() }
        persist()
    }

    /// The call is being started: off the list, its preparation goes on (PB-164: the start's own step, no file here).
    func removeStarted(_ m: StartCallModel) {
        items.removeAll { $0 === m }
        persist()
    }

    // MARK: preparation queue

    enum PrepState: String { case none, queued, running, ready, failed }

    func prepState(_ m: StartCallModel) -> PrepState {
        if PrepRunner.shared.running && PrepRunner.shared.callID == m.id { return .running }
        if queue.contains(where: { $0 === m }) { return .queued }
        if let b = m.prepBase, LiveStatusStore.shared.briefExists[b] == true { return .ready }
        return m.prepFailed ? .failed : .none
    }

    /// Prepare now: starts at once, or waits in line behind the preparation that is running.
    /// Returns an error line, or nil.
    /// PB-363: `unattended` (a preparation asked for on the phone) starts it as a queued run: nobody is there to ask, so a
    /// route that cannot run is switched and reported, never asked about.
    func prepare(_ m: StartCallModel, unattended: Bool = false) -> String? {
        guard let r = m.prepRequest() else { return L("call.chooseProjectFirst") }
        m.prepFailed = false; m.prepFailReason = nil
        AIRoute.checkCredit("preparation")      // PB-132 fix round 5: a queued preparation checks now (PrepRunner.start too)
        let runner = PrepRunner.shared
        if runner.running {
            if runner.callID == m.id || queue.contains(where: { $0 === m }) { return nil }
            queue.append(m)
            return nil
        }
        runner.startQueued = unattended
        let err = runner.start(r)
        if err != nil { runner.startQueued = false }      // started (nil): the runner takes the flag when it starts the sheet
        return err
    }

    /// PB-163: why a preparation failed, for the call's card (one line from PrepRunner, no secret values).
    func noteFailReason(id: UUID?, _ why: String?) {
        guard let id = id, let why = Self.safeReason(why) else { return }
        let owners = items.filter { $0.id == id } + queue.filter { $0.id == id }
        for m in owners where m.prepFailed { m.prepFailReason = why }
        if !owners.isEmpty { persist() }
    }

    /// One line, at most 160 characters, long token-like runs (a key or a fragment of one) replaced by "...".
    nonisolated static func safeReason(_ s: String?) -> String? { UpNextWindow.safeReason(s) }     // checked in CoreChecks

    func unqueue(_ m: StartCallModel) { queue.removeAll { $0 === m } }

    /// PB-363: how the latest preparation of each call ended, numbered, so a phone request waits for the end of its own
    /// run, not an older `prepBase` or another call's run (PhonePrep.Finishes). In memory only.
    private(set) var finishes = PhonePrep.Finishes()

    /// Called by PrepRunner when a preparation ends (done, failed or stopped): remember the result on its
    /// call and start the next one in line.
    func prepFinished(id: UUID?, base: String?, ok: Bool, stopped: Bool = false) {
        LivePrep.prepFinished(id: id, ok: ok)         // 0.9.x: a correction's prep that failed restores the agenda
        if let id = id {
            finishes.note(id, ok: ok, stopped: stopped)
            let owners = items.filter { $0.id == id } + queue.filter { $0.id == id }
            for m in owners {
                if ok, let b = base {
                    m.prepBase = b
                    m.prepFailed = false
                    m.prepFailReason = nil
                    LiveStatusStore.shared.markBriefExists(b, exists: true)
                } else if !stopped { m.prepFailed = true }
            }
            if !owners.isEmpty { persist() }
        }
        DispatchQueue.main.async { MainActor.assumeIsolated { self.pump() } }
    }

    private func pump() {
        while !PrepRunner.shared.running, !queue.isEmpty {
            let m = queue.removeFirst()
            PrepRunner.shared.startQueued = true      // 0.10.0 (Meeting Sheet): nobody to ask about a route switch
            let req = m.prepRequest()
            let err = req.flatMap { PrepRunner.shared.start($0) }
            if req != nil, err == nil { break }
            m.prepFailed = true; m.prepFailReason = Self.safeReason(err)      // PB-163
        }
    }

    // MARK: what the tips window shows

    /// JSON for window.setUpNext in the tips window.
    func json() -> String {
        let f = DateFormatter(); f.dateFormat = "HH:mm"
        let d = DateFormatter(); d.dateFormat = "d MMM HH:mm"
        let runner = PrepRunner.shared
        let list: [[String: Any]] = visible.map { m in
            let st = prepState(m)
            let when = ShotDemo.isToday(m.callDate) ? f.string(from: m.callDate) : d.string(from: m.callDate)
            return ["id": m.id.uuidString, "title": m.effectiveTitle, "project": m.targetName, "when": when,
                    "prep": st.rawValue, "progress": st == .running ? runner.progress : 0,
                    "stage": st == .running ? runner.stage : "",
                    "starts_in_min": m.callDate.timeIntervalSince(ShotDemo.now) / 60]      // Pacenote 0.8: "Team retro in 8 min" 
        }
        let data = (try? JSONSerialization.data(withJSONObject: list)) ?? Data("[]".utf8)
        return String(data: data, encoding: .utf8) ?? "[]"
    }

    // MARK: storage

    struct Saved: Codable {
        var id: String; var target: String; var title: String; var audience: String; var callType: String
        var publicCall: Bool; var hiringRole: String; var tipModel: String; var language: String
        var context: String; var folders: [String]; var useProjectFolder: Bool; var callDate: Date
        var chosenPrep: String?; var prepBase: String?; var prepFailed: Bool
        var pickedPrep: String?           // PB-58: picked by hand; older files have none (automatic)
        var calEventID: String?; var seriesKey: String?
        var deck: DeckSetup?              // 0.8.5; older files have none
        var callEnd: Date?                // PB-163; older files have none (a fallback length is used)
        var prepFailReason: String?       // PB-163
        var languageAt: Date?             // PB-266; older files have none (a later tips window pick wins)
        var briefLanguage: String?        // PB-381: picked by hand; older files have none (the call's first language)
    }

    /// False when the list could not be encoded or written (PB-134, review 1: the page's Save must not close then).
    /// PB-164 (fix round 7): housekeeping (pruning, a finished preparation, a removed call) writes on the save queue
    /// without blocking the main thread.
    private func persist() {
        guard let d = encoded() else { return }
        let url = path
        BackgroundIO.saveQueue.async { _ = Self.writeFile(d, to: url) }
    }

    /// Save (PB-134) waits for its own write, queued after any earlier one, to know it landed.
    private func persistNow() -> Bool {
        guard let d = encoded() else { return false }
        let url = path
        return BackgroundIO.saveQueue.sync { Self.writeFile(d, to: url) }
    }

    nonisolated private static func writeFile(_ d: Data, to url: URL) -> Bool {
        do {
            try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try d.write(to: url, options: .atomic)
            return true
        } catch {
            AppLog.app("upnext: save failed: \(error.localizedDescription)")
            return false
        }
    }

    private func encoded() -> Data? {
        let list = items.map { m in
            Saved(id: m.id.uuidString, target: m.target, title: m.title, audience: m.audience, callType: m.callType,
                  publicCall: m.publicCall, hiringRole: m.hiringRole, tipModel: m.tipModel, language: m.language,
                  context: m.context, folders: m.folders, useProjectFolder: m.useProjectFolder, callDate: m.callDate,
                  chosenPrep: m.chosenPrep, prepBase: m.prepBase, prepFailed: m.prepFailed, pickedPrep: m.pickedPrep,
                  calEventID: m.calEventID, seriesKey: m.seriesKey, deck: m.deck.phase == .none ? nil : m.deck,
                  callEnd: m.callEnd, prepFailReason: m.prepFailReason, languageAt: m.languageAt, briefLanguage: m.briefLanguage)
        }
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.prettyPrinted]
        do { return try enc.encode(list) } catch {
            AppLog.app("upnext: save failed: \(error.localizedDescription)")
            return nil
        }
    }

    private func load() {
        let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
        guard let d = try? Data(contentsOf: path), let list = try? dec.decode([Saved].self, from: d) else { return }
        items = list.map { s in
            let m = StartCallModel()
            if let u = UUID(uuidString: s.id) { m.id = u }
            m.target = s.target; m.title = s.title; m.audience = s.audience; m.callType = s.callType
            m.publicCall = s.publicCall; m.hiringRole = s.hiringRole; m.tipModel = s.tipModel
            m.language = s.language; m.languageTouched = true; m.context = s.context; m.folders = s.folders
            m.useProjectFolder = s.useProjectFolder; m.callDate = s.callDate; m.chosenPrep = s.chosenPrep; m.pickedPrep = s.pickedPrep
            m.prepBase = s.prepBase; m.prepFailed = s.prepFailed; m.calEventID = s.calEventID; m.seriesKey = s.seriesKey
            m.callEnd = s.callEnd; m.prepFailReason = s.prepFailReason
            m.languageAt = s.languageAt ?? .distantPast
            m.briefLanguage = CallLanguage.normalize(s.briefLanguage)
            if var dk = s.deck { if case .reading = dk.phase { dk.phase = dk.info == nil ? .none : .ready }; m.deck = dk }
            return m
        }
    }
}
