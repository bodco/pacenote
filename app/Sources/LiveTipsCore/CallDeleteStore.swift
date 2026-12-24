import Foundation

// PB-6 "Delete a call everywhere", T2: the retry journal, the deleted-call ledger and the order runner
// (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3). Two files in the support folder, written atomically on one
// serial queue, never on the main thread:
// - `delete-journal.json`: one entry per running or failed deletion, with every id each step needs, written before the
//   first step runs. Retry reads only this, never the sidecars (Local may have trashed them).
// - `deleted-calls.json`: one row per call key with each place that is deleted (or pending), kept for good. The gates
//   that stop re-creation (T4a, T4b) read it. Only an explicit PM action lifts a place from it. The record place
//   says whether it was a hide (`pacenote` alone, reversible) or part of a full delete (`full`, with `local`).
// The real steps (Notion, HubSpot, server, local files, the record) come in T5 to T7c; here they are a protocol.
// The extras of D2: their ids are in the journal (`DeleteIDs.extras`, T8); T9 runs them before their parent place, keeps
// a result per item and the `notionExtras` / `hubspotExtras` marks in the ledger row.

/// How one step ended (4.3 step 4). Written as `{"status": ..., "reason": ...}` so later tasks can add fields.
public enum DeleteStepResult: Equatable, Sendable, Codable {
    case deleted, alreadyGone, failed(String), skipped

    /// Deleted or found already gone: the place is set in the ledger for good and never runs again.
    public var isDone: Bool { self == .deleted || self == .alreadyGone }
    public var isFailed: Bool { if case .failed = self { return true }; return false }

    enum Keys: String, CodingKey { case status, reason }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        let status = try c.decode(String.self, forKey: .status)
        switch status {
        case "deleted": self = .deleted
        case "alreadyGone": self = .alreadyGone
        case "skipped": self = .skipped
        case "failed": self = .failed((try? c.decodeIfPresent(String.self, forKey: .reason)) ?? "")
        default: self = .failed(status)     // a status this version does not know: shown as failed, left to Retry
        }
    }
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self)
        switch self {
        case .deleted: try c.encode("deleted", forKey: .status)
        case .alreadyGone: try c.encode("alreadyGone", forKey: .status)
        case .skipped: try c.encode("skipped", forKey: .status)
        case .failed(let why): try c.encode("failed", forKey: .status); try c.encode(why, forKey: .reason)
        }
    }
}

extension KeyedDecodingContainer {
    /// A missing or unreadable field takes its default, so an older or newer file still reads.
    func lenient<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        if let v = try? decodeIfPresent(T.self, forKey: key) { return v }
        return fallback
    }
    /// Places by raw value; one this version does not know is left out instead of failing the whole list.
    func places(_ key: Key) -> [DeletePlace] { lenient(key, [String]()).compactMap(DeletePlace.init(rawValue:)) }
}

/// Every id the steps need, copied at confirm time (4.3). Ids, paths and kinds only, never transcript text.
public struct DeleteIDs: Codable, Equatable, Sendable {
    public var notionPageID = ""
    public var notionKind: NotionKind?
    /// For a section on the PM's page: Pacenote's blocks and transcript sub-pages, copied from `.notion-blocks.json`.
    public var notionBlockIDs: [String] = []
    public var notionSubpageIDs: [String] = []
    public var hubspotCallID = ""
    public var hubspotPortalID = ""
    /// T7b: the HubSpot call key of `.crm.json` (`CRMLink.callKey`): the Call's `hs_call_external_id` and its
    /// `CRMCallQueue` turn. Not the ledger's call key.
    public var hubspotCallKey = ""
    public var serverCallID = ""
    public var serverOrgID = ""
    /// `me.userID` when the PM confirmed; the server step checks the account against it (4.4 Server).
    public var serverUserID = ""
    public var serverStatePath = ""
    /// PB-361: the project was kept on the server (M2, M3) when the PM confirmed, so the server step also deletes the
    /// call's files there. `serverProject` is the project's slug in the registry (its server id is asked when the step
    /// runs); `serverFilesKey` and `serverFilesFolder` are what the path match needs (`ServerCallFiles`), kept so a
    /// Retry after Local trashed the files still matches. An older journal has none of them (see `serverFiles`).
    public var serverFilesOn = false
    public var serverProject = ""
    public var serverFilesKey = ""
    public var serverFilesFolder = ""
    /// The call's files to move to the Trash (selected by key in T5).
    public var files: [String] = []
    /// T8: the extras of the ticked systems (`CallDelete.journalExtras`): type, id, name, url, portal and revision of
    /// each, copied from `.notion.json` and `.crm-log.json` when the PM confirmed. Never part of `remote(_:)`.
    public var extras: [DeleteExtra] = []

    public init() {}

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        notionPageID = c.lenient(.notionPageID, "")
        notionKind = (try? c.decodeIfPresent(NotionKind.self, forKey: .notionKind)) ?? nil
        notionBlockIDs = c.lenient(.notionBlockIDs, [])
        notionSubpageIDs = c.lenient(.notionSubpageIDs, [])
        hubspotCallID = c.lenient(.hubspotCallID, "")
        hubspotPortalID = c.lenient(.hubspotPortalID, "")
        hubspotCallKey = c.lenient(.hubspotCallKey, "")
        serverCallID = c.lenient(.serverCallID, "")
        serverOrgID = c.lenient(.serverOrgID, "")
        serverUserID = c.lenient(.serverUserID, "")
        serverStatePath = c.lenient(.serverStatePath, "")
        serverFilesOn = c.lenient(.serverFilesOn, false)
        serverProject = c.lenient(.serverProject, "")
        serverFilesKey = c.lenient(.serverFilesKey, "")
        serverFilesFolder = c.lenient(.serverFilesFolder, "")
        files = c.lenient(.files, [])
        extras = c.lenient(.extras, [Lossy<DeleteExtra>]()).compactMap(\.value)    // a damaged item drops only itself
    }

    /// One element of a list that never fails the list: an item that does not decode is nil (and the list goes on).
    private struct Lossy<T: Decodable>: Decodable {
        let value: T?
        init(from decoder: Decoder) throws { value = try? T(from: decoder) }
    }

    /// The remote ids of one place, as the ledger keeps them (no local paths, no file list). Empty values are left out.
    public func remote(_ p: DeletePlace) -> [String: String] {
        let all: [String: String]
        switch p {
        case .notion:
            all = ["notionPageID": notionPageID, "notionKind": notionKind?.rawValue ?? "",
                   "notionBlockIDs": notionBlockIDs.joined(separator: ","), "notionSubpageIDs": notionSubpageIDs.joined(separator: ",")]
        case .hubspot: all = ["hubspotCallID": hubspotCallID, "hubspotPortalID": hubspotPortalID, "hubspotCallKey": hubspotCallKey]
        case .server: all = ["serverCallID": serverCallID, "serverOrgID": serverOrgID, "serverUserID": serverUserID]
        case .local, .pacenote: all = [:]
        }
        return all.filter { !$0.value.isEmpty }
    }
}

/// One running or failed deletion.
public struct DeleteJournalEntry: Codable, Equatable, Sendable {
    public var id: String
    /// `CallReassign.key` of the call's transcript.
    public var callKey: String
    public var project: String
    public var title: String
    public var created: Date
    /// The chosen places, always in `CallDelete.order`.
    public var plan: [DeletePlace]
    public var ids: DeleteIDs
    /// Result per place raw value. A place of the plan with no result has not run yet (or a crash stopped the run).
    public var results: [String: DeleteStepResult]
    /// T9: the systems whose "Also delete what this call made" box was ticked, in `CallDelete.extrasOrder`. Their items
    /// are the journal's copy in `ids.extras`; a system with no item there is not kept.
    public var extras: [ExtraSystem]
    /// T9: result per extra item (`CallDelete.extraKey`). An item with no result has not run yet.
    public var extraResults: [String: DeleteStepResult]

    public init(callKey: String, project: String, title: String, plan: [DeletePlace], ids: DeleteIDs,
                extras: [ExtraSystem] = [], id: String = UUID().uuidString, created: Date = Date()) {
        self.id = id; self.callKey = callKey; self.project = project; self.title = title; self.created = created
        self.plan = CallDelete.order.filter(plan.contains); self.ids = ids; self.results = [:]
        self.extras = CallDelete.extrasOrder.filter { s in extras.contains(s) && ids.extras.contains { $0.system == s } }
        self.extraResults = [:]
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        callKey = try c.decode(String.self, forKey: .callKey)
        project = c.lenient(.project, "")
        title = c.lenient(.title, "")
        created = c.lenient(.created, Date.distantPast)
        let p = c.places(.plan)
        plan = CallDelete.order.filter(p.contains)
        ids = c.lenient(.ids, DeleteIDs())
        results = c.lenient(.results, [:])
        let x = c.lenient(.extras, [String]()).compactMap(ExtraSystem.init(rawValue:))
        extras = CallDelete.extrasOrder.filter(x.contains)
        extraResults = c.lenient(.extraResults, [:])
    }

    public func result(_ p: DeletePlace) -> DeleteStepResult? { results[p.rawValue] }

    /// What Retry runs: the failed steps and the ones that never ran, in order.
    public var toRun: [DeletePlace] {
        plan.filter { p in result(p).map(\.isFailed) ?? true }
    }

    /// T9: the items of one ticked system (none when its box was off).
    public func items(_ s: ExtraSystem) -> [DeleteExtra] { extras.contains(s) ? ids.extras.filter { $0.system == s } : [] }
    public func result(_ x: DeleteExtra) -> DeleteStepResult? { extraResults[CallDelete.extraKey(x)] }
    /// T9: the extra items Retry runs: failed or never run, in `extras` order.
    public var toRunExtras: [DeleteExtra] {
        extras.flatMap { items($0) }.filter { x in result(x).map(\.isFailed) ?? true }
    }
    /// Something is left to run or retry; the entry stays in the journal while this is true.
    public var hasWork: Bool { !toRun.isEmpty || !toRunExtras.isEmpty }
}

public struct DeleteJournal: Codable, Equatable, Sendable {
    public var entries: [DeleteJournalEntry] = []
    public init() {}
    public init(from decoder: Decoder) throws {
        entries = try decoder.container(keyedBy: CodingKeys.self).decode([DeleteJournalEntry].self, forKey: .entries)
    }
}

/// One place of a deleted call in the ledger.
public struct DeleteLedgerMark: Codable, Equatable, Sendable {
    /// `pending`: chosen and not deleted yet (running, failed, or a crash); it already blocks re-creation.
    /// `deleted`: deleted or found already gone; kept for good.
    public enum State: String, Codable, Sendable { case pending, deleted }
    public var state: State
    public var at: Date
    public var ids: [String: String]
    /// The record place only: true when the record step ran as part of a full delete (`local` in the plan or already
    /// deleted), false for a hide (`pacenote` alone), which the PM can undo. A missing value reads as a hide, so the
    /// step runs again.
    public var full: Bool

    public init(state: State, at: Date, ids: [String: String] = [:], full: Bool = false) {
        self.state = state; self.at = at; self.ids = ids; self.full = full
    }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.lenient(.state, State.pending)    // unknown state: keep blocking
        at = c.lenient(.at, Date.distantPast)
        ids = c.lenient(.ids, [:])
        full = c.lenient(.full, false)
    }
}

public struct DeletedCallRow: Codable, Equatable, Sendable {
    public var key: String
    /// Mark per place raw value.
    public var places: [String: DeleteLedgerMark]
    public init(key: String, places: [String: DeleteLedgerMark] = [:]) { self.key = key; self.places = places }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = try c.decode(String.self, forKey: .key)
        places = c.lenient(.places, [:])
    }
    public func mark(_ p: DeletePlace) -> DeleteLedgerMark? { places[p.rawValue] }
    /// T9: the mark of a system's extras (`notionExtras`, `hubspotExtras`), kept beside the places.
    public func extrasMark(_ s: ExtraSystem) -> DeleteLedgerMark? { places[s.ledgerKey] }
}

extension ExtraSystem {
    /// The extras mark's name in a ledger row (spec 4.3): `notionExtras`, `hubspotExtras`. Never a place's raw value.
    public var ledgerKey: String { rawValue + "Extras" }
}

/// The deleted-call ledger. It survives success, restart and a Put Back; the journal entry does not.
public struct DeletedCallLedger: Codable, Equatable, Sendable {
    public var rows: [DeletedCallRow] = []
    public init() {}
    public init(from decoder: Decoder) throws {
        rows = try decoder.container(keyedBy: CodingKeys.self).decode([DeletedCallRow].self, forKey: .rows)
    }

    public func row(_ key: String) -> DeletedCallRow? { rows.first { $0.key == key } }
    /// The place is chosen for deletion of this call, pending or deleted (what the gates of T4 check).
    public func isMarked(_ key: String, _ p: DeletePlace) -> Bool { row(key)?.mark(p) != nil }
    public func isDeleted(_ key: String, _ p: DeletePlace) -> Bool { row(key)?.mark(p)?.state == .deleted }
    /// PB-6 T6: the calls whose files are deleted (`local` deleted, never only pending: a forget cannot be undone, and
    /// a Cancel drops a pending mark). The full list goes to `evidence forget --calls`, like the hidden list.
    public var forgottenKeys: [String] { rows.filter { $0.mark(.local)?.state == .deleted }.map(\.key).sorted() }

    /// PB-6 T6: what the record step does, read after the local step of the same run (the runner writes the ledger
    /// after each step): `full` when the files are deleted (the deleted marker and the forget); `waitForLocal` when
    /// local was chosen and is still pending (it failed): the hide now, then a failed row, so Retry runs the record step
    /// again after local (the ledger would otherwise call the record step done); `hide` when local was not chosen.
    public enum RecordStep: Equatable, Sendable { case hide, full, waitForLocal }
    public func recordStep(_ key: String) -> RecordStep {
        switch row(key)?.mark(.local)?.state {
        case .deleted?: return .full
        case .pending?: return .waitForLocal
        case nil: return .hide
        }
    }
    /// A place a new run (or a Retry) does not repeat. A record mark set by a hide (`pacenote` alone) can be undone
    /// by an unhide, so the record step runs again until it has run as part of a full delete (its mark is `full`).
    public func isFinal(_ key: String, _ p: DeletePlace) -> Bool {
        guard let m = row(key)?.mark(p), m.state == .deleted else { return false }
        return p != .pacenote || m.full
    }

    mutating func change(_ key: String, _ f: (inout DeletedCallRow) -> Void) {
        if let i = rows.firstIndex(where: { $0.key == key }) {
            f(&rows[i])
            if rows[i].places.isEmpty { rows.remove(at: i) }
        } else {
            var r = DeletedCallRow(key: key)
            f(&r)
            if !r.places.isEmpty { rows.append(r) }
        }
    }

    /// Marks the places pending; a place already deleted stays deleted (an earlier hide stays a hide until the record
    /// step of the full delete succeeds, so a Cancel keeps it).
    mutating func markPending(_ key: String, _ places: [DeletePlace], at: Date) {
        markPending(key, raw: places.map(\.rawValue), at: at)
    }
    /// Sets the place deleted for good; the first deletion date stays. The one change of a deleted mark: a hide of the
    /// record becomes a full delete (never the other way).
    mutating func setDeleted(_ key: String, _ p: DeletePlace, ids: [String: String], at: Date, full: Bool = false) {
        setDeleted(key, raw: p.rawValue, ids: ids, at: at, full: full)
    }
    /// Drops a pending mark; a deleted place is never dropped here.
    mutating func dropPending(_ key: String, _ p: DeletePlace) { dropPending(key, raw: p.rawValue) }

    // The same by mark name, for the places and (T9) the extras marks (`ExtraSystem.ledgerKey`).
    mutating func markPending(_ key: String, raw: [String], at: Date) {
        change(key) { r in for k in raw where r.places[k] == nil { r.places[k] = DeleteLedgerMark(state: .pending, at: at) } }
    }
    mutating func setDeleted(_ key: String, raw k: String, ids: [String: String], at: Date, full: Bool = false) {
        change(key) { r in
            if let old = r.places[k], old.state == .deleted, old.full || !full { return }
            r.places[k] = DeleteLedgerMark(state: .deleted, at: at, ids: ids, full: full)
        }
    }
    mutating func dropPending(_ key: String, raw k: String) {
        change(key) { r in if r.places[k]?.state == .pending { r.places[k] = nil } }
    }

    /// T9: the ids the ledger keeps for a system's deleted extras ("type/id", comma separated); names stay in the journal.
    static func extrasIDs(_ items: [DeleteExtra]) -> [String: String] {
        let s = items.map { $0.type + "/" + $0.id }.joined(separator: ",")
        return s.isEmpty ? [:] : ["items": s]
    }
    /// Brings the row in line with the journal entry's results: a done place is set deleted, a skipped one loses its
    /// pending mark. It repairs a ledger write lost after a step, so Cancel and Retry never drop a deleted place.
    /// The plan is in `CallDelete.order`, so `local` is settled before the record.
    mutating func reconcile(_ e: DeleteJournalEntry, at: Date) {
        for p in e.plan {
            guard let r = e.result(p) else { continue }
            if r.isDone {
                // the record step is a full delete when local is in the plan or its files are already deleted
                // (then the sheet has no local row and the plan is `pacenote` alone, but no unhide is left, D1)
                let full = p == .pacenote && (e.plan.contains(.local) || isDeleted(e.callKey, .local))
                setDeleted(e.callKey, p, ids: e.ids.remote(p), at: at, full: full)
            } else if r == .skipped {
                dropPending(e.callKey, p)   // nothing deleted and nothing to retry
            }
        }
        // T9: a system's extras are deleted for good when every item is deleted or already gone; while one failed or
        // has not run, the mark stays pending (it blocks re-creation and waits for Retry or Cancel)
        for s in e.extras {
            let items = e.items(s)
            let rs = items.map { e.result($0) }
            guard !rs.isEmpty else { continue }
            if rs.allSatisfy({ $0?.isDone == true }) {
                setDeleted(e.callKey, raw: s.ledgerKey, ids: Self.extrasIDs(items), at: at)
            } else if rs.allSatisfy({ $0 == .skipped }) {
                dropPending(e.callKey, raw: s.ledgerKey)
            }
        }
    }

    /// T9, Cancel: a system with at least one item gone stays marked deleted (the next automatic run would make that
    /// item again); a system with none gone loses its pending mark.
    mutating func settleExtras(_ e: DeleteJournalEntry, at: Date) {
        for s in e.extras {
            let gone = e.items(s).filter { e.result($0)?.isDone == true }
            if gone.isEmpty { dropPending(e.callKey, raw: s.ledgerKey) }
            else { setDeleted(e.callKey, raw: s.ledgerKey, ids: Self.extrasIDs(gone), at: at) }
        }
    }
}

/// The two files. `read*` returns an empty value for a missing file and nil for one that cannot be read or decoded:
/// a damaged file is never treated as empty and never written over (a blank ledger would allow re-creation).
/// Call off the main thread, on `queue` (the runner does).
public enum DeleteStore {
    public static let journalName = "delete-journal.json"
    public static let ledgerName = "deleted-calls.json"
    /// Every journal and ledger read-change-write and every step of a run happens on this one serial queue.
    public static let queue = DispatchQueue(label: "pacenote.calldelete", qos: .userInitiated)

    public static func readJournal(dir: URL) -> DeleteJournal? { load(DeleteJournal.self, dir.appendingPathComponent(journalName), empty: DeleteJournal()) }
    public static func writeJournal(_ j: DeleteJournal, dir: URL) -> Bool { save(j, dir.appendingPathComponent(journalName)) }
    public static func readLedger(dir: URL) -> DeletedCallLedger? { load(DeletedCallLedger.self, dir.appendingPathComponent(ledgerName), empty: DeletedCallLedger()) }
    public static func writeLedger(_ l: DeletedCallLedger, dir: URL) -> Bool { save(l, dir.appendingPathComponent(ledgerName)) }

    static func load<T: Decodable>(_ type: T.Type, _ url: URL, empty: T) -> T? {
        let data: Data
        do {
            data = try Data(contentsOf: url)
        } catch let e as NSError where e.domain == NSCocoaErrorDomain && e.code == NSFileReadNoSuchFileError {
            return empty
        } catch let e as NSError where e.domain == NSPOSIXErrorDomain && e.code == Int(ENOENT) {
            return empty
        } catch {
            return nil
        }
        let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
        return try? dec.decode(T.self, from: data)
    }

    static func save<T: Encodable>(_ value: T, _ url: URL) -> Bool {
        let enc = JSONEncoder(); enc.outputFormatting = [.prettyPrinted, .sortedKeys]; enc.dateEncodingStrategy = .iso8601
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try enc.encode(value).write(to: url, options: .atomic)
            return true
        } catch {
            return false
        }
    }
}

/// One step of a deletion. Real executors (T5 to T7c) talk to Notion, HubSpot, the server and the file system; the
/// CoreChecks use a fake. Called on `DeleteStore.queue`, never on the main thread; it may wait for the network.
public protocol DeleteStepExecutor: AnyObject {
    func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult
    /// T9: the extras of one system, from the journal's copy only; one result per item, in the items' order.
    func runExtras(_ system: ExtraSystem, items: [DeleteExtra], callKey: String) -> [DeleteStepResult]
}

extension DeleteStepExecutor {
    /// An executor that does not run extras deletes none: every item is failed and left to Retry.
    public func runExtras(_ system: ExtraSystem, items: [DeleteExtra], callKey: String) -> [DeleteStepResult] {
        items.map { _ in .failed("not supported") }
    }
}

/// Why a run did not start. Nothing was deleted in any of these cases.
public enum DeleteRefusal: String, Equatable, Sendable {
    case mainThread, journalUnreadable, ledgerUnreadable, writeFailed, alreadyPending, notFound, emptyPlan
}

public enum DeleteRunOutcome: Equatable, Sendable {
    /// The entry with a result per place it ran (or found already deleted in the ledger).
    case ran(DeleteJournalEntry)
    case refused(DeleteRefusal)
}

/// The order runner (4.3 steps 2 to 5): the journal entry and the pending marks first, then remote steps, then local,
/// then the record; every step on its own; the journal and the ledger updated after each step.
public enum CallDeleteRunner {
    /// After the confirm button. `done` is called on `DeleteStore.queue`; hop to the main thread to show the result.
    public static func start(_ entry: DeleteJournalEntry, dir: URL, executor: DeleteStepExecutor,
                             done: @escaping (DeleteRunOutcome) -> Void) {
        DeleteStore.queue.async { done(runNow(entry, dir: dir, executor: executor)) }
    }

    /// Retry: runs only the failed steps (and any a crash left unrun) of a journal entry, with the journal's ids.
    public static func retry(entryID: String, dir: URL, executor: DeleteStepExecutor, done: @escaping (DeleteRunOutcome) -> Void) {
        DeleteStore.queue.async { done(retryNow(entryID: entryID, dir: dir, executor: executor)) }
    }

    /// Cancel the retry: the journal entry goes; the ledger keeps the deleted places and drops the pending marks of
    /// the rest, so the automatic writers work again only for what still exists. `done(false)` when it could not save.
    public static func cancel(entryID: String, dir: URL, done: @escaping (Bool) -> Void) {
        DeleteStore.queue.async { done(cancelNow(entryID: entryID, dir: dir)) }
    }

    /// The run itself. Refused on the main thread; call it on `DeleteStore.queue`.
    public static func runNow(_ entry: DeleteJournalEntry, dir: URL, executor: DeleteStepExecutor) -> DeleteRunOutcome {
        if Thread.isMainThread { return .refused(.mainThread) }
        guard !entry.plan.isEmpty || !entry.extras.isEmpty else { return .refused(.emptyPlan) }
        guard var journal = DeleteStore.readJournal(dir: dir) else { return .refused(.journalUnreadable) }
        guard var ledger = DeleteStore.readLedger(dir: dir) else { return .refused(.ledgerUnreadable) }
        guard !journal.entries.contains(where: { $0.callKey == entry.callKey }) else { return .refused(.alreadyPending) }
        var e = entry
        e.results = [:]; e.extraResults = [:]
        // a place already deleted for this key never runs again (a second run after full success sends nothing).
        // Extras always run: an item that is gone reads as gone, and after a Cancel the failed ones still exist.
        for p in e.plan where ledger.isFinal(e.callKey, p) { e.results[p.rawValue] = .alreadyGone }
        let todo = e.toRun
        guard e.hasWork else { return .ran(e) }
        // the journal entry and the pending marks are on disk before the first step
        journal.entries.append(e)
        ledger.markPending(e.callKey, todo, at: Date())
        ledger.markPending(e.callKey, raw: pendingExtras(e), at: Date())
        guard DeleteStore.writeJournal(journal, dir: dir) else { return .refused(.writeFailed) }
        guard DeleteStore.writeLedger(ledger, dir: dir) else {
            journal.entries.removeAll { $0.id == e.id }
            _ = DeleteStore.writeJournal(journal, dir: dir)
            return .refused(.writeFailed)
        }
        return .ran(execute(e, todo, dir: dir, executor: executor))
    }

    public static func retryNow(entryID: String, dir: URL, executor: DeleteStepExecutor) -> DeleteRunOutcome {
        if Thread.isMainThread { return .refused(.mainThread) }
        guard let journal = DeleteStore.readJournal(dir: dir) else { return .refused(.journalUnreadable) }
        guard var ledger = DeleteStore.readLedger(dir: dir) else { return .refused(.ledgerUnreadable) }
        guard var e = journal.entries.first(where: { $0.id == entryID }) else { return .refused(.notFound) }
        ledger.reconcile(e, at: Date())   // a ledger write lost after an earlier step is repaired first
        for p in e.toRun where ledger.isFinal(e.callKey, p) { e.results[p.rawValue] = .alreadyGone }
        let todo = e.toRun
        ledger.markPending(e.callKey, todo, at: Date())
        ledger.markPending(e.callKey, raw: pendingExtras(e), at: Date())
        guard DeleteStore.writeLedger(ledger, dir: dir) else { return .refused(.writeFailed) }
        return .ran(execute(e, todo, dir: dir, executor: executor))
    }

    /// T9: the extras marks a run sets pending: the systems with an item left to run.
    static func pendingExtras(_ e: DeleteJournalEntry) -> [String] {
        let left = Set(e.toRunExtras.map(\.system))
        return e.extras.filter(left.contains).map(\.ledgerKey)
    }

    public static func cancelNow(entryID: String, dir: URL) -> Bool {
        if Thread.isMainThread { return false }
        guard var journal = DeleteStore.readJournal(dir: dir), var ledger = DeleteStore.readLedger(dir: dir),
              let e = journal.entries.first(where: { $0.id == entryID }) else { return false }
        // the places the journal says were deleted are set first, so a ledger write lost after a step does not let
        // the next line drop the mark of a place that is really gone
        ledger.reconcile(e, at: Date())
        for p in e.plan { ledger.dropPending(e.callKey, p) }
        ledger.settleExtras(e, at: Date())
        journal.entries.removeAll { $0.id == entryID }
        // the ledger first: if the journal write then fails, the entry is still there to cancel again
        return DeleteStore.writeLedger(ledger, dir: dir) && DeleteStore.writeJournal(journal, dir: dir)
    }

    /// Runs `todo` in `CallDelete.order`; one failure does not stop the rest. After each step the journal entry and
    /// the ledger row are written (a damaged file is left as it is). The entry leaves the journal when nothing is left
    /// to retry; its ledger row stays.
    /// T9: each system's extras run right before their parent place (4.3 step 3: HubSpot extras, the Call, Notion extras,
    /// the call page, ...), whether or not that place is in the plan, and only the items still to run.
    static func execute(_ entry: DeleteJournalEntry, _ todo: [DeletePlace], dir: URL, executor: DeleteStepExecutor) -> DeleteJournalEntry {
        var e = entry
        let todoX = e.toRunExtras
        func persist() {
            if var l = DeleteStore.readLedger(dir: dir) {
                // every result so far, not only this step's: a later write repairs an earlier one that was lost
                l.reconcile(e, at: Date())
                _ = DeleteStore.writeLedger(l, dir: dir)
            }
            saveEntry(e, keep: true, dir: dir)
        }
        let parent: [DeletePlace: ExtraSystem] = [.hubspot: .hubspot, .notion: .notion]
        for p in CallDelete.order {
            if let s = parent[p] {
                let items = todoX.filter { $0.system == s }
                if !items.isEmpty {
                    let rs = executor.runExtras(s, items: items, callKey: e.callKey)
                    for (i, x) in items.enumerated() { e.extraResults[CallDelete.extraKey(x)] = i < rs.count ? rs[i] : .failed("no result") }
                    persist()
                }
            }
            guard todo.contains(p) else { continue }
            e.results[p.rawValue] = executor.run(p, ids: e.ids, callKey: e.callKey)
            persist()
        }
        saveEntry(e, keep: e.hasWork, dir: dir)
        return e
    }

    static func saveEntry(_ e: DeleteJournalEntry, keep: Bool, dir: URL) {
        guard var j = DeleteStore.readJournal(dir: dir) else { return }
        if let i = j.entries.firstIndex(where: { $0.id == e.id }) {
            if keep { j.entries[i] = e } else { j.entries.remove(at: i) }
        } else if keep {
            j.entries.append(e)
        }
        _ = DeleteStore.writeJournal(j, dir: dir)
    }
}
