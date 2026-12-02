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
        benchTimer = Timer.scheduledTimer(withTimeInterval: 20, repeats: true) { _ in MainActor.assumeIsolated { PrepBench.tick() } }
    }

    // MARK: list

    func contains(_ m: StartCallModel) -> Bool { items.contains { $0 === m } }
    /// 0.8.5: a saved call changed in place (its deck was read): write the list again.
    func touch(_ m: StartCallModel) { if contains(m) { persist() } }
    func item(_ id: String) -> StartCallModel? { items.first { $0.id.uuidString == id } }
    /// 2026-10-28 (owner): "no duplicate meetings". The call being recorded is not shown as the next one.
    var first: StartCallModel? { visible.first }
    var visible: [StartCallModel] { items.filter { !isLive($0) && !isMissed($0) } }

    /// PB-163: a call never started whose time window is over. It is no longer Up next or Now; Home shows it in Recent calls.
    /// The end is the calendar event's, else the stored one, else a fallback length (UpNextWindow). In-memory data only.
    func isMissed(_ m: StartCallModel, now: Date = Date()) -> Bool {
        UpNextWindow.isMissed(start: m.callDate, calendarEnd: endOf(m), now: now)
    }
    private func endOf(_ m: StartCallModel) -> Date? {
        if let id = m.calEventID, let e = CalendarService.shared.events.first(where: { $0.id == id }) { return e.end }
        return m.callEnd
    }
    /// Missed calls, newest first (not the one being recorded; a held one is taken off by pruneHeld).
    var missed: [StartCallModel] {
        items.filter { !isLive($0) && isMissed($0) }.sorted { $0.callDate > $1.callDate }
    }

    /// The same call as the live one: its own setup, the same calendar event, or the same title within 2 hours.
    func isLive(_ m: StartCallModel) -> Bool {
        let ce = CallEngine.shared
        guard (NSApp.delegate as? AppDelegate)?.callIsLive ?? ce.isRunning else { return false }
        if ce.currentCallID == m.id { return true }
        if let a = m.calEventID, let b = ce.liveEventID { return a == b }      // both from the calendar: exact
        let t = EditLog.seriesKey(ce.renamed ?? (ce.callRequest["title"] as? String) ?? "")
        return !t.isEmpty && t == EditLog.seriesKey(m.effectiveTitle) && abs(m.callDate.timeIntervalSinceNow) < 2 * 3600
    }

    /// A call has started: every Up next entry for it goes (set up twice, from the calendar and from Up next).
    func removeMatching(_ s: StartCallModel) {
        let key = EditLog.seriesKey(s.effectiveTitle)
        let before = items.count
        items.removeAll { m in
            m === s || m.id == s.id
                || (m.calEventID != nil && m.calEventID == s.calEventID)
                || (!key.isEmpty && EditLog.seriesKey(m.effectiveTitle) == key && abs(m.callDate.timeIntervalSince(Date())) < 2 * 3600)
        }
        if items.count != before { persist() }
    }

    /// Calendar calls of the next 36 hours with a preparation not used yet join Up next as prepared.
    func adoptPreparedEvents() {
        var changed = false
        // 0.7.4 gave a regular meeting's preparation to every occurrence; it belongs to one (prepFits).
        let wrong = items.filter { m in m.calEventID != nil && m.prepBase.map { !m.prepFits($0) } == true }
        if !wrong.isEmpty { items.removeAll { m in wrong.contains { $0 === m } }; changed = true }
        for e in CalendarService.shared.upcoming() where !items.contains(where: { e.has($0.calEventID) }) {
            let m = StartCallModel()
            m.applyEvent(e)
            guard !m.target.isEmpty, m.prepBase != nil, !isLive(m) else { continue }
            items.append(m); changed = true
        }
        for m in items where m.prepBase == nil { if m.adoptExistingPrep() { changed = true } }
        if changed { items.sort { $0.callDate < $1.callDate }; persist() }
    }

    /// Calls already held (a transcript of the same meeting that day) are not "up next" any more.
    func pruneHeld() {
        let held = CallHistory.shared.records
        let before = items.count
        items.removeAll { m in
            if UpNextWindow.isStale(start: m.callDate, calendarEnd: m.callEnd, now: Date()) { return true }      // PB-163
            guard m.callDate < Date().addingTimeInterval(-30 * 60) else { return false }
            let key = EditLog.seriesKey(m.effectiveTitle)
            return held.contains { EditLog.seriesKey($0.title) == key && abs($0.start.timeIntervalSince(m.callDate)) < 3 * 3600 }
        }
        if items.count != before { persist() }
    }

    /// Adds or updates a call; the list is ordered by the call time. False: upnext.json could not be written (PB-134).
    @discardableResult func save(_ m: StartCallModel) -> Bool {
        if !contains(m) { items.append(m) }
        items.sort { $0.callDate < $1.callDate }
        return persist()
    }

    /// Takes a call off the list. `keepPrep`: the call is being started, so its preparation goes on
    /// (and joins the call when done); otherwise a running or queued preparation for it is dropped.
    func remove(_ m: StartCallModel, keepPrep: Bool = false) {
        items.removeAll { $0 === m }
        if !keepPrep {
            queue.removeAll { $0 === m }
            if PrepRunner.shared.running && PrepRunner.shared.callID == m.id { PrepRunner.shared.cancel() }
        }
        persist()
    }

    // MARK: preparation queue

    enum PrepState: String { case none, queued, running, ready, failed }

    func prepState(_ m: StartCallModel) -> PrepState {
        if PrepRunner.shared.running && PrepRunner.shared.callID == m.id { return .running }
        if queue.contains(where: { $0 === m }) { return .queued }
        if let b = m.prepBase, FileManager.default.fileExists(atPath: CallLayout.sidecar(b, ".brief.md")) { return .ready }
        return m.prepFailed ? .failed : .none
    }

    /// Prepare now: starts at once, or waits in line behind the preparation that is running.
    /// Returns an error line, or nil.
    func prepare(_ m: StartCallModel) -> String? {
        guard let r = m.prepRequest() else { return L("call.chooseProjectFirst") }
        m.prepFailed = false; m.prepFailReason = nil
        AIRoute.checkCredit("preparation")      // PB-132 fix round 5: a queued preparation checks now (PrepRunner.start too)
        let runner = PrepRunner.shared
        if runner.running {
            if runner.callID == m.id || queue.contains(where: { $0 === m }) { return nil }
            queue.append(m)
            return nil
        }
        return runner.start(r)
    }

    /// PB-163: why a preparation failed, for the call's card (one line from PrepRunner, no secret values).
    func noteFailReason(id: UUID?, _ why: String?) {
        guard let id = id, let why = Self.safeReason(why) else { return }
        let owners = items.filter { $0.id == id } + queue.filter { $0.id == id }
        for m in owners where m.prepFailed { m.prepFailReason = why }
        if !owners.isEmpty { persist() }
    }

    /// One line, at most 160 characters, long token-like runs (a key or a fragment of one) replaced by "...".
    nonisolated static func safeReason(_ s: String?) -> String? {
        guard var t = s?.split(whereSeparator: \.isNewline).joined(separator: " ").trimmingCharacters(in: .whitespaces), !t.isEmpty else { return nil }
        t = t.replacingOccurrences(of: "[A-Za-z0-9_\\-]{20,}", with: "...", options: .regularExpression)
        t = String(t.prefix(160)).trimmingCharacters(in: CharacterSet(charactersIn: ". ").union(.whitespaces))
        return t.isEmpty ? nil : t
    }

    func unqueue(_ m: StartCallModel) { queue.removeAll { $0 === m } }

    /// Called by PrepRunner when a preparation ends (done, failed or stopped): remember the result on its
    /// call and start the next one in line.
    func prepFinished(id: UUID?, base: String?, ok: Bool, stopped: Bool = false) {
        LivePrep.prepFinished(id: id, ok: ok)         // 0.9.x: a correction's prep that failed restores the agenda
        if let id = id {
            let owners = items.filter { $0.id == id } + queue.filter { $0.id == id }
            for m in owners {
                if ok, let b = base { m.prepBase = b; m.prepFailed = false; m.prepFailReason = nil } else if !stopped { m.prepFailed = true }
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
            let when = Calendar.current.isDateInToday(m.callDate) ? f.string(from: m.callDate) : d.string(from: m.callDate)
            return ["id": m.id.uuidString, "title": m.effectiveTitle, "project": m.targetName, "when": when,
                    "prep": st.rawValue, "progress": st == .running ? runner.progress : 0,
                    "stage": st == .running ? runner.stage : "",
                    "starts_in_min": m.callDate.timeIntervalSinceNow / 60]      // Pacenote 0.8: "Team retro in 8 min" 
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
    }

    /// False when the list could not be encoded or written (PB-134, review 1: the page's Save must not close then).
    @discardableResult private func persist() -> Bool {
        let list = items.map { m in
            Saved(id: m.id.uuidString, target: m.target, title: m.title, audience: m.audience, callType: m.callType,
                  publicCall: m.publicCall, hiringRole: m.hiringRole, tipModel: m.tipModel, language: m.language,
                  context: m.context, folders: m.folders, useProjectFolder: m.useProjectFolder, callDate: m.callDate,
                  chosenPrep: m.chosenPrep, prepBase: m.prepBase, prepFailed: m.prepFailed, pickedPrep: m.pickedPrep,
                  calEventID: m.calEventID, seriesKey: m.seriesKey, deck: m.deck.phase == .none ? nil : m.deck,
                  callEnd: m.callEnd, prepFailReason: m.prepFailReason)
        }
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.prettyPrinted]
        do {
            let d = try enc.encode(list)
            try? FileManager.default.createDirectory(at: path.deletingLastPathComponent(), withIntermediateDirectories: true)
            try d.write(to: path, options: .atomic)
            return true
        } catch {
            AppLog.app("upnext: save failed: \(error.localizedDescription)")
            return false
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
            if var dk = s.deck { if case .reading = dk.phase { dk.phase = dk.info == nil ? .none : .ready }; m.deck = dk }
            return m
        }
    }
}
