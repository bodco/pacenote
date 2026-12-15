import Foundation

// PB-6 "Delete a call everywhere", T4a: the gate every automatic or manual writer asks before it writes a call's copy
// to a place (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3 "Where the check sits" and "Lifting").
// The decision is pure and the same for every place; the app's Notion writers ask it through `NotionWriteGate`
// (T4a), the HubSpot, server and Drive writers through `CallWriteGate` at their choke points (T4b): the Call write
// inside its `CRMCallQueue` turn, `CallSyncService.sync` and `run`, the Drive recording and transcript uploads.

/// What a writer may do with a call's copy in a place.
public enum DeleteGateDecision: Equatable, Sendable {
    /// Nothing in the ledger stops the write.
    case allow
    /// The place was deleted (or found gone) on that date. Automatic writers skip; a manual write asks
    /// "Send it again?" and only Yes lifts the place (`CallDeleteGate.liftNow`).
    case deleted(Date)
    /// A deletion of this place is running or failed and waits for Retry: every writer skips, no lift is offered.
    case pending
    /// The call's files were chosen for deletion (`local` in the ledger, pending or done): no writer sends this call
    /// anywhere again, also for places the PM did not tick, and no lift is offered (owner decision D1).
    case callDeleted
    /// The ledger cannot be read: every writer skips (a blank ledger would allow re-creation).
    case unreadable

    public var allows: Bool { self == .allow }
}

/// PB-6 T4b: what a manual writer (a click of the PM) does with the gate's answer.
public enum DeleteManualStep: Equatable, Sendable {
    case go
    /// Ask "This call was deleted from {place} on {date}. Send it again?"; only Yes lifts the place.
    case ask(Date)
    /// Not sent, and the PM is told so.
    case refuse
}

public enum CallDeleteGate {
    /// The one decision. `ledger` nil means it could not be read. `place` nil is a copy that has no place of its own in
    /// the ledger (the Google Drive upload, D3): only a `local` row blocks it. The extras have their own marks (T9,
    /// `decide(_:key:extras:)`).
    public static func decide(_ ledger: DeletedCallLedger?, key: String, place: DeletePlace?) -> DeleteGateDecision {
        guard let ledger else { return .unreadable }
        guard let row = ledger.row(key) else { return .allow }
        if place != .local, row.mark(.local) != nil { return .callDeleted }
        guard let place, let m = row.mark(place) else { return .allow }
        return m.state == .deleted ? .deleted(m.at) : .pending
    }

    /// PB-6 T4b: a manual write. `writesPlace` false is a write that does not touch the place's own copy (Apply in
    /// Update HubSpot without the Call row): a deleted or pending place does not stop it, a deleted call does.
    public static func manualStep(_ d: DeleteGateDecision, writesPlace: Bool) -> DeleteManualStep {
        switch d {
        case .allow: return .go
        case .deleted(let at): return writesPlace ? .ask(at) : .go
        case .pending: return writesPlace ? .refuse : .go
        case .callDeleted, .unreadable: return .refuse
        }
    }

    /// PB-6 T4b (fix round 1): a refused automatic copy (the Drive upload queue) is tried again later only when the
    /// ledger could not be read; a deleted call leaves the queue for good. Spec 4.3: block, never drop.
    public static func retriesLater(_ d: DeleteGateDecision) -> Bool { d == .unreadable }

    /// Reads the ledger and decides. Off the main thread only (it reads a file): on the main thread it answers
    /// `unreadable`, so a caller that breaks the rule blocks instead of writing. The app calls it on `DeleteStore.queue`.
    public static func checkNow(key: String, place: DeletePlace?, dir: URL) -> DeleteGateDecision {
        if Thread.isMainThread { return .unreadable }
        return decide(DeleteStore.readLedger(dir: dir), key: key, place: place)
    }

    /// The "Send it again?" Yes: lifts this one place of this call from the ledger, and from the call's journal entry,
    /// so a later Retry or Cancel of that entry does not set the place deleted again. Only a place that is deleted for
    /// good is lifted (a pending one waits for its Retry; a call whose files were deleted is never lifted here).
    /// Off the main thread only; false when nothing was lifted or a file could not be read or written.
    public static func liftNow(key: String, place: DeletePlace, dir: URL) -> Bool {
        if Thread.isMainThread { return false }
        guard var ledger = DeleteStore.readLedger(dir: dir), var journal = DeleteStore.readJournal(dir: dir) else { return false }
        guard case .deleted = decide(ledger, key: key, place: place) else { return false }
        journal.lift(key, place)
        ledger.lift(key, place)
        // the journal first: if the ledger write then fails, the mark stays and the write stays blocked (fail closed)
        return DeleteStore.writeJournal(journal, dir: dir) && DeleteStore.writeLedger(ledger, dir: dir)
    }

    /// PB-6 T9: the same decision for the pages and activities made from the call (D2): the `notionExtras` mark stops
    /// the decision and risk add, the `hubspotExtras` mark the tasks, notes, Meeting and contacts. A call whose files
    /// were chosen for deletion makes none of them again.
    public static func decide(_ ledger: DeletedCallLedger?, key: String, extras s: ExtraSystem) -> DeleteGateDecision {
        guard let ledger else { return .unreadable }
        guard let row = ledger.row(key) else { return .allow }
        if row.mark(.local) != nil { return .callDeleted }
        guard let m = row.extrasMark(s) else { return .allow }
        return m.state == .deleted ? .deleted(m.at) : .pending
    }

    /// Off the main thread only, like `checkNow(key:place:dir:)`.
    public static func checkNow(key: String, extras s: ExtraSystem, dir: URL) -> DeleteGateDecision {
        if Thread.isMainThread { return .unreadable }
        return decide(DeleteStore.readLedger(dir: dir), key: key, extras: s)
    }

    /// PB-6 T9: the "Send it again?" Yes for a system's extras: lifts that mark of this call from the ledger and the
    /// system from the call's journal entry; the places and the other system stay. Only a mark deleted for good is
    /// lifted. Off the main thread only; false when nothing was lifted or a file could not be read or written.
    public static func liftExtrasNow(key: String, extras s: ExtraSystem, dir: URL) -> Bool {
        if Thread.isMainThread { return false }
        guard var ledger = DeleteStore.readLedger(dir: dir), var journal = DeleteStore.readJournal(dir: dir) else { return false }
        guard case .deleted = decide(ledger, key: key, extras: s) else { return false }
        journal.lift(key, extras: s)
        ledger.change(key) { r in r.places[s.ledgerKey] = nil }
        return DeleteStore.writeJournal(journal, dir: dir) && DeleteStore.writeLedger(ledger, dir: dir)
    }
}

extension DeletedCallLedger {
    /// Removes the place's mark of this call; the other places stay. The row goes when it has no place left.
    mutating func lift(_ key: String, _ p: DeletePlace) {
        change(key) { r in r.places[p.rawValue] = nil }
    }
}

extension DeleteJournal {
    /// Takes the place out of this call's entries (plan and result); an entry with nothing left goes.
    mutating func lift(_ key: String, _ p: DeletePlace) {
        for i in entries.indices where entries[i].callKey == key {
            entries[i].plan.removeAll { $0 == p }
            entries[i].results[p.rawValue] = nil
        }
        entries.removeAll { $0.callKey == key && $0.plan.isEmpty && $0.extras.isEmpty }
    }

    /// T9: takes a system's extras out of this call's entries (the system and its items' results).
    mutating func lift(_ key: String, extras s: ExtraSystem) {
        for i in entries.indices where entries[i].callKey == key {
            for x in entries[i].items(s) { entries[i].extraResults[CallDelete.extraKey(x)] = nil }
            entries[i].extras.removeAll { $0 == s }
        }
        entries.removeAll { $0.callKey == key && $0.plan.isEmpty && $0.extras.isEmpty }
    }
}
