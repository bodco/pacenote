import Foundation

/// One HubSpot write that safe mode held back (PB-212, rules/hubspot-tasks.yaml > safe_mode). The request is kept as it
/// would have gone out, on this Mac only (state/hubspot-safe-mode.json), until the person confirms or skips it.
public struct HubSpotHeldWrite: Codable, Equatable, Identifiable {
    public var id: String
    public var method: String
    public var path: String
    public var body: String                 // the request body as JSON ("" for none); never logged
    public var kind: String                 // task.create, task.update, task.delete, note, call.delete, delete
    public var object: String               // the HubSpot object type (tasks, notes, calls, ...)
    public var objectId: String             // the id an update or a delete goes to ("" for a create)
    public var subject: String              // a new task's subject, or an update's status; never a note's text
    public var context: [String: String]    // what the app needs after the write (the register item of a new task)
    public var at: Date
    public var error: String                // what HubSpot answered to the last confirm that did not go through
    public init(id: String = UUID().uuidString, method: String, path: String, body: String, kind: String, object: String,
                objectId: String, subject: String, context: [String: String] = [:], at: Date = Date(), error: String = "") {
        self.id = id; self.method = method; self.path = path; self.body = body; self.kind = kind; self.object = object
        self.objectId = objectId; self.subject = subject; self.context = context; self.at = at; self.error = error
    }
}

/// HubSpot safe mode: Pacenote reads HubSpot as before, and every write waits for the person. The gate sits in
/// `HubSpotConnector.call`, the one place every HubSpot request goes through, so no write can pass around it. A task
/// create, a task update or delete, a note and a delete (the HubSpot step of "Delete call...") are queued here for
/// Confirm or Skip; any other write (a deal, a Call log, contacts, a Meeting) is refused with a line saying so, because
/// it takes several requests that only make sense together. Confirm takes the write out of the file before it is sent,
/// so it goes out at most once, also after a restart.
public final class HubSpotSafeMode: @unchecked Sendable {
    /// The code of a held or refused write: a 4xx, so callers treat it as HubSpot's "no" and do not retry it by themselves.
    public static let code = 428
    public static let heldScope = "safe-mode-held"
    public static let blockedScope = "safe-mode-blocked"

    /// The lines the person sees; the app sets them in its language.
    public var heldMessage = "Safe mode: this write waits for your confirmation in Settings > Integrations > HubSpot > Tasks."
    public var blockedMessage = "Safe mode: Pacenote only reads HubSpot. Turn safe mode off in Settings > Integrations > HubSpot > Tasks to write this."
    public var goneMessage = "This write is no longer waiting; nothing was sent."
    public var noAnswerMessage = "HubSpot did not answer. Check in HubSpot whether it arrived before you add it again."
    public var portalMessage = "The HubSpot key now opens another account; nothing was sent."
    public var linkedMessage = "This commitment is already linked to a task; nothing was sent."
    public var offlineMessage = "HubSpot did not answer; it still waits here. Try Confirm again later."
    public var callGoneMessage = "The call of this write was deleted; nothing was sent."
    /// Called after the queue changed (held, confirmed, skipped), on a background thread.
    public var onChange: (() -> Void)?

    let path: String?
    private let lock = NSLock()
    private var cache: [HubSpotHeldWrite]?          // the file as last read or written on ioQueue
    /// PB-164: every read and write of the file runs on this queue, never on the main thread; one at a time, in order.
    private let io = IO()
    struct IO {
        let queue = DispatchQueue(label: "pacenote.hubspot-safe-mode")
        /// Runs `body` on the queue and gives its result back.
        func async<T>(_ body: @escaping () -> T) async -> T {
            await withCheckedContinuation { (k: CheckedContinuation<T, Never>) in queue.async { k.resume(returning: body()) } }
        }
    }

    /// `path` nil keeps the queue in memory (checks). The file is read on first use, in the background (`current()`).
    public init(path: String?) { self.path = path }

    /// A request that changes HubSpot: anything but GET, and a POST that is not a search or a batch read.
    public static func isWrite(_ method: String, _ path: String) -> Bool {
        let m = method.uppercased(), p = String(path.split(separator: "?", maxSplits: 1).first ?? "")
        if m == "GET" || m == "HEAD" { return false }
        if m == "POST" && (p.hasSuffix("/search") || p.hasSuffix("/batch/read")) { return false }
        return true
    }

    /// What a queueable write is (kind, object type, id); nil for a write safe mode refuses instead of queueing.
    public static func kind(_ method: String, _ path: String) -> (kind: String, object: String, id: String)? {
        let parts = String(path.split(separator: "?", maxSplits: 1).first ?? "").split(separator: "/").map(String.init)
        guard parts.count == 4 || parts.count == 5, parts[0] == "crm", parts[1] == "v3", parts[2] == "objects" else { return nil }
        let type = parts[3], id = parts.count == 5 ? parts[4] : ""
        switch method.uppercased() {
        case "POST" where id.isEmpty && type == "tasks": return ("task.create", type, "")
        case "POST" where id.isEmpty && type == "notes": return ("note", type, "")
        case "PATCH" where !id.isEmpty && type == "tasks": return ("task.update", type, id)
        case "DELETE" where !id.isEmpty:
            return (type == "tasks" ? "task.delete" : type == "calls" ? "call.delete" : "delete", type, id)
        default: return nil
        }
    }

    /// The writes waiting, oldest first, as last read (no file access: safe on the main thread).
    public var pending: [HubSpotHeldWrite] { lock.withLock { cache ?? [] } }

    /// The writes waiting, read from the file when this queue has not read it yet.
    public func current() async -> [HubSpotHeldWrite] { await io.async { self.list() } }

    /// Holds one write. The same request held twice stays one entry; a newer status of a task replaces the older one,
    /// and a register item gets one new task. Nil when the write is not queueable or the queue could not be saved
    /// (then nothing is held and nothing is sent).
    @discardableResult
    public func hold(_ method: String, _ path: String, _ body: [String: Any]?, context: [String: String] = [:]) async -> HubSpotHeldWrite? {
        guard let k = Self.kind(method, path) else { return nil }
        let text = body.flatMap { try? JSONSerialization.data(withJSONObject: $0, options: [.sortedKeys]) }
            .flatMap { String(data: $0, encoding: .utf8) } ?? ""
        let props = (body?["properties"] as? [String: Any]) ?? [:]
        let subject = k.kind == "task.create" ? ((props["hs_task_subject"] as? String) ?? "")
            : k.kind == "task.update" ? ((props["hs_task_status"] as? String) ?? "") : ""
        let w = HubSpotHeldWrite(method: method.uppercased(), path: path, body: text, kind: k.kind, object: k.object,
                                 objectId: k.id, subject: subject, context: context)
        let held: HubSpotHeldWrite? = await io.async {
            var list = self.list()
            // the same request again (a second Apply, a Retry): one entry, whatever time it was stamped with
            if let same = list.first(where: { $0.method == w.method && $0.path == w.path && Self.sameBody($0, w) }) { return same }
            // one new task per register item, whatever its due date or settings were at the second try
            if w.kind == "task.create", let item = Self.item(w),
               let same = list.first(where: { $0.kind == "task.create" && Self.item($0) == item }) { return same }
            if w.kind == "task.update" { list.removeAll { $0.kind == "task.update" && $0.objectId == w.objectId } }
            list.append(w)
            return self.save(list) ? w : nil
        }
        if held != nil { onChange?() }
        return held
    }

    /// Two held bodies say the same, leaving out hs_timestamp (a note or a task without a due date is stamped "now").
    static func sameBody(_ a: HubSpotHeldWrite, _ b: HubSpotHeldWrite) -> Bool {
        func stripped(_ s: String) -> String {
            guard var o = (try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any] else { return s }
            if var p = o["properties"] as? [String: Any] { p["hs_timestamp"] = nil; o["properties"] = p }
            return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])).flatMap { String(data: $0, encoding: .utf8) } ?? s
        }
        return a.body == b.body || stripped(a.body) == stripped(b.body)
    }

    /// "folder|item" of the register item a held task create is for, nil without one.
    static func item(_ w: HubSpotHeldWrite) -> String? {
        guard let f = w.context["folder"], let i = w.context["item"], !f.isEmpty, !i.isEmpty else { return nil }
        return f + "|" + i
    }

    /// Takes one write out of the queue for sending; nil when it is not there (skipped, sent already) or the queue
    /// could not be saved without it (then it is not sent, so it can never go out twice).
    func take(_ id: String) async -> HubSpotHeldWrite? {
        await io.async {
            var list = self.list()
            guard let i = list.firstIndex(where: { $0.id == id }) else { return nil }
            let w = list.remove(at: i)
            return self.save(list) ? w : nil
        }
    }

    /// A confirmed write HubSpot did not take goes back, with its answer, for another Confirm or Skip.
    func putBack(_ w: HubSpotHeldWrite) async {
        _ = await io.async { () -> Bool in
            var list = self.list()
            list.removeAll { $0.id == w.id }
            list.append(w)
            return self.save(list)
        }
        onChange?()
    }

    /// Skip: the write is dropped and not sent.
    @discardableResult
    public func skip(_ id: String) async -> Bool {
        let ok: Bool = await io.async {
            var list = self.list()
            guard list.contains(where: { $0.id == id }) else { return false }
            list.removeAll { $0.id == id }
            return self.save(list)
        }
        if ok { onChange?() }
        return ok
    }

    /// Read on ioQueue (confirmHeld): the register item of a held task create is linked already.
    func itemLinked(_ w: HubSpotHeldWrite) async -> Bool {
        guard w.kind == "task.create", let f = w.context["folder"], let i = w.context["item"] else { return false }
        return await io.async {
            guard let c = CommitmentRegister.load(folder: f).first(where: { $0.id == i }) else { return false }
            return !c.crmTask.isEmpty || !c.notionPage.isEmpty
        }
    }

    /// On ioQueue only: the cached list, else the file's.
    private func list() -> [HubSpotHeldWrite] {
        if let c = lock.withLock({ cache }) { return c }
        var out: [HubSpotHeldWrite] = []
        if let p = path, let d = FileManager.default.contents(atPath: p) {
            let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
            out = (try? dec.decode([HubSpotHeldWrite].self, from: d)) ?? []
        }
        lock.withLock { cache = out }
        return out
    }

    /// On ioQueue only: writes the list; the cache follows only a write that was saved.
    private func save(_ list: [HubSpotHeldWrite]) -> Bool {
        if let p = path {
            let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.sortedKeys]
            guard let d = try? enc.encode(list) else { return false }
            try? FileManager.default.createDirectory(atPath: (p as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            do { try d.write(to: URL(fileURLWithPath: p), options: .atomic) } catch { return false }
        }
        lock.withLock { cache = list }
        return true
    }
}

/// PB-212 fix round 1: what a write held while `context` is set keeps for its Confirm: "stem" (the call whose sync log
/// gets the line once it is sent, so Delete call and Undo find it), "portal", "source" ("click", "retry", "auto") and,
/// for a task from the commitment list, "folder" and "item". Task-local, so it never rides along on another write.
public enum HubSpotHold {
    @TaskLocal public static var context: [String: String] = [:]
}

extension HubSpotSafeMode {
    /// The call's sync log line of a confirmed create (a note or a task), as Apply and the after-call tasks write it;
    /// nil for any other write or one held without a call. A note's line never holds its text.
    public static func logLine(_ w: HubSpotHeldWrite, id: String, revision: String, at: Date = Date()) -> CRMSyncEntry? {
        guard w.kind == "note" || w.kind == "task.create", let stem = w.context["stem"], !stem.isEmpty, !id.isEmpty else { return nil }
        let source = w.context["source"].flatMap { $0.isEmpty ? nil : $0 } ?? "click"
        return CRMSyncEntry(at: at, object: w.object, action: "create", source: source, hubspotId: id,
                            fields: w.kind == "note" ? ["hs_note_body"] : ["hs_task_subject"], revision: revision,
                            portal: w.context["portal"] ?? "", label: w.kind == "note" ? "" : w.subject)
    }

    /// The call a held create was made for is gone (Delete call took its transcript and its sync log): its Confirm
    /// sends nothing, so a deleted call's summary or task never reaches HubSpot afterwards.
    static func callGone(_ w: HubSpotHeldWrite) -> Bool {
        guard w.kind == "note" || w.kind == "task.create", let stem = w.context["stem"], !stem.isEmpty else { return false }
        let fm = FileManager.default
        return !fm.fileExists(atPath: stem + ".md") && !fm.fileExists(atPath: CRMSyncLog.path(stem: stem))
    }
}

extension HubSpotConnector {
    /// Confirm of one held write: it leaves the queue first, then goes out once, past the gate. HubSpot's "no" puts it
    /// back with the answer; no answer at all puts back an update or a delete (safe to send again), not a create (it
    /// may have arrived), and says to check in HubSpot. A sent create of a call gets its line in that call's sync log
    /// (`logged` false: the write was made, the line could not be saved).
    public func confirmHeld(_ id: String, queue q: HubSpotSafeMode) async throws -> (write: HubSpotHeldWrite, answer: [String: Any], logged: Bool) {
        guard let w = await q.take(id) else { throw CRMError(code: 0, message: q.goneMessage) }
        defer { q.onChange?() }
        let body = w.body.isEmpty ? nil : (try? JSONSerialization.jsonObject(with: Data(w.body.utf8))) as? [String: Any]
        // a task for an item that got linked meanwhile (to a twin, or to Notion) would be a second task: dropped
        if await q.itemLinked(w) { throw CRMError(code: 0, message: q.linkedMessage) }
        // the call was deleted while this waited: dropped, nothing sent
        if HubSpotSafeMode.callGone(w) { throw CRMError(code: 0, message: q.callGoneMessage) }
        // the ids belong to the portal the write was held for: another portal (or none that answers) sends nothing
        if let at = w.context["portal"], !at.isEmpty {
            let now: String
            do { now = try await portalId() } catch { await q.putBack(w); throw error }
            guard now == at else {
                var back = w; back.error = q.portalMessage
                await q.putBack(back)
                throw CRMError(code: CRMPortal.mismatchCode, message: q.portalMessage, scope: "portal")
            }
        }
        do {
            let answer = try await call(w.method, w.path, body, gated: false)
            let made = (answer["id"].map { "\($0)" }) ?? ""
            guard let line = HubSpotSafeMode.logLine(w, id: made, revision: revision(type: w.object, id: made)) else { return (w, answer, true) }
            return (w, answer, CRMSyncLog.append([line], stem: w.context["stem"] ?? ""))
        } catch let e as CRMError where e.code == 404 && w.method == "DELETE" {
            return (w, [:], true)                                    // gone already: what the delete wanted
        } catch let e as CRMError where e.code > 0 {
            var back = w; back.error = e.message
            await q.putBack(back)
            throw e
        } catch {
            guard w.method != "POST" else { throw CRMError(code: 0, message: q.noAnswerMessage) }
            var back = w; back.error = q.offlineMessage
            await q.putBack(back)
            throw CRMError(code: 0, message: q.offlineMessage)
        }
    }
}
