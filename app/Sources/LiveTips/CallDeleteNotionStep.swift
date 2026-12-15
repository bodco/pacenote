import Foundation
import LiveTipsCore

/// PB-6 T7a: the Notion step of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Notion). The
/// executor of the sheet (T10a) calls it for `.notion`, on `DeleteStore.queue`, with the journal's ids. The logic is
/// `CallDeleteNotion.run` (LiveTipsCore, CoreChecks 6); this file gives it a fresh token and sends its requests through
/// `NotionAPI.call` (one 401 renewal there). After a deleted or already gone page the record's Notion link is cleared,
/// so the call page shows no Notion line; the ids stay in the ledger. The token is never logged.
enum CallDeleteNotionStep {
    /// One request waits at most this long (NotionAPI's own timeout is 30 s, a 401 renewal adds a second request).
    static let wait: TimeInterval = 90

    static func run(ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        if Thread.isMainThread { return .failed("main thread") }
        guard let token = freshToken() else { return .failed(CallDeleteNotion.notConnected) }
        let r = CallDeleteNotion.run(ids: ids, transport: NotionLiveTransport(token: token))
        if r.isDone {
            DispatchQueue.main.sync {
                MainActor.assumeIsolated { CallHistory.shared.clearNotion(key: callKey, pageID: ids.notionPageID) }
            }
        }
        return r
    }

    /// The token after `NotionAuth.ensureFresh` (its answer comes on the main queue, which this queue never blocks).
    static func freshToken() -> String? {
        let sem = DispatchSemaphore(value: 0)
        let box = Box()
        NotionAuth.ensureFresh { tok in box.set(tok); sem.signal() }
        guard sem.wait(timeout: .now() + wait) == .success, let t = box.get(), !t.isEmpty else { return nil }
        return t
    }

    final class Box: @unchecked Sendable {
        private let lock = NSLock()
        private var value: String?
        func set(_ v: String?) { lock.lock(); value = v; lock.unlock() }
        func get() -> String? { lock.lock(); defer { lock.unlock() }; return value }
    }
}

/// `NotionDeleteTransport` over `NotionAPI.call`, waiting for each answer on the delete queue.
final class NotionLiveTransport: NotionDeleteTransport {
    let token: String
    init(token: String) { self.token = token }

    func send(_ method: String, _ path: String, _ body: [String: Any]?) -> NotionReply {
        final class Slot: @unchecked Sendable { var reply: NotionReply? }
        let slot = Slot()
        let sem = DispatchSemaphore(value: 0)
        let tok = token
        let data = body.flatMap { try? JSONSerialization.data(withJSONObject: $0) }    // Sendable across the task
        Task.detached(priority: .userInitiated) {
            let b = data.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] }
            do {
                slot.reply = .ok(try await NotionAPI.call(tok, method, path, b))
            } catch let e as NSError where e.domain == "Notion" {
                slot.reply = .http(e.code, e.localizedDescription)
            } catch {
                slot.reply = .transport(error.localizedDescription)
            }
            sem.signal()
        }
        guard sem.wait(timeout: .now() + CallDeleteNotionStep.wait) == .success, let r = slot.reply else {
            return .transport("Notion did not answer")
        }
        return r
    }
}
