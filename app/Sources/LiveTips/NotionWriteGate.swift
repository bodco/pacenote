import Foundation
import LiveTipsCore

/// PB-6 T4a: proof that the Notion write gate let this call's write go. Only `NotionWriteGate` makes one, so a writer
/// that takes a pass cannot be reached around the gate.
struct NotionGatePass: Sendable {
    let key: String
    fileprivate init(key: String) { self.key = key }
    /// The pass is for this call's transcript.
    func covers(_ file: String) -> Bool { key == CallReassign.key(file) }
}

/// PB-6 T4a (spec docs/specs/PB-6-delete-call-everywhere.md, 4.3): the one gate every Notion write of a call's page goes
/// through: the page write after a call, the notes fill and its queue drain at launch, Regenerate, the call page edit
/// sync, the page writes of a project move. It reads the deleted-call ledger on `DeleteStore.queue` (never on the main
/// thread) and answers on the main thread. A new writer is caught by the CoreCheck that lists every Notion writer.
enum NotionWriteGate {
    /// Automatic writers: a pass only when the ledger allows the write; any other answer is one log line and no pass.
    nonisolated static func auto(file: String, what: String,
                                 then: @escaping @MainActor (NotionGatePass?, DeleteGateDecision) -> Void) {
        check(file: file) { d in
            if !d.allows { AppLog.app("notion: not written (\(what): \(reason(d))) call=\(AppLog.stem(file))") }
            then(d.allows ? NotionGatePass(key: CallReassign.key(file)) : nil, d)
        }
    }

    /// The same for an async writer (Regenerate).
    @MainActor static func autoPass(file: String, what: String) async -> NotionGatePass? {
        await withCheckedContinuation { k in auto(file: file, what: what) { p, _ in k.resume(returning: p) } }
    }

    /// Manual writers (Send to Notion, a Retry the PM clicks): a page deleted from Notion asks "Send it again?" and only
    /// Yes lifts the Notion place from the ledger; a deletion still running or failed, or a call whose files were
    /// deleted, is not sent and says so.
    @MainActor static func manual(file: String, origin: AskOrigin, then: @escaping @MainActor () -> Void) {
        check(file: file) { d in
            switch d {
            case .allow:
                then()
            case .deleted(let at):
                AskCenter.shared.ask(kind: "send-again", origin: origin,
                                     title: L("call.delete.sendAgain", ["place": "Notion", "date": day(at)]),
                                     choices: [Ask.Choice(id: "send", title: L("call.delete.sendAgainYes"), role: .primary), .cancel()]) { _ in
                    lift(file: file) { ok in
                        if ok { AppLog.app("notion: sent again by the PM call=\(AppLog.stem(file))"); then() }
                        else { CallEngine.shared.notify(L("call.delete.notSent", ["place": "Notion"]), level: .error) }
                    }
                }
            case .pending, .callDeleted, .unreadable:
                AppLog.app("notion: not written (manual: \(reason(d))) call=\(AppLog.stem(file))")
                CallEngine.shared.notify(L("call.delete.notSent", ["place": "Notion"]), level: .error)
            }
        }
    }

    /// The ledger's answer for this call's Notion place, read off the main thread.
    nonisolated static func check(file: String, _ answer: @escaping @MainActor (DeleteGateDecision) -> Void) {
        let key = CallReassign.key(file)
        DeleteStore.queue.async {
            let d = CallDeleteGate.checkNow(key: key, place: .notion, dir: AppPaths.support)
            DispatchQueue.main.async { MainActor.assumeIsolated { answer(d) } }
        }
    }

    /// The "Send it again?" Yes: lifts the Notion place of this call (ledger and journal), off the main thread.
    nonisolated static func lift(file: String, _ done: @escaping @MainActor (Bool) -> Void) {
        let key = CallReassign.key(file)
        DeleteStore.queue.async {
            let ok = CallDeleteGate.liftNow(key: key, place: .notion, dir: AppPaths.support)
            DispatchQueue.main.async { MainActor.assumeIsolated { done(ok) } }
        }
    }

    /// For the app log only (no title, no ids).
    nonisolated static func reason(_ d: DeleteGateDecision) -> String {
        switch d {
        case .allow: return "allowed"
        case .deleted: return "deleted from Notion"
        case .pending: return "a deletion is running or failed"
        case .callDeleted: return "the call was deleted"
        case .unreadable: return "the deleted-calls ledger cannot be read"
        }
    }

    @MainActor static func day(_ d: Date) -> String {
        let f = DateFormatter(); f.dateStyle = .medium; f.timeStyle = .none
        f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        return f.string(from: d)
    }
}
