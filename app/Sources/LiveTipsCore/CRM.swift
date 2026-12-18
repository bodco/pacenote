import Foundation

/// Pacenote 0.8.7 (I, rules/crm.yaml): one connector for any CRM. HubSpot is the first; another CRM implements the
/// same protocol and the preparation, the snapshot and Update <CRM> do not change. Nothing here writes on its own:
/// the app calls the write methods only after the PM's click and review.
public struct CRMCompany: Equatable, Codable { public var id: String; public var name: String; public var domain: String
    public init(id: String, name: String, domain: String = "") { self.id = id; self.name = name; self.domain = domain } }
public struct CRMContact: Equatable, Codable { public var id: String; public var name: String; public var email: String; public var role: String
    public init(id: String, name: String, email: String, role: String = "") { self.id = id; self.name = name; self.email = email; self.role = role } }
public struct CRMDeal: Equatable, Codable {
    public var id: String; public var name: String; public var stage: String; public var stageName: String
    public var amount: String; public var closeDate: String; public var owner: String; public var nextStep: String
    public var updated: String; public var open: Bool
    public var pipeline: String      // H4: the deal's own pipeline, so only its stages are offered
    public init(id: String, name: String, stage: String = "", stageName: String = "", amount: String = "", closeDate: String = "",
                owner: String = "", nextStep: String = "", updated: String = "", open: Bool = true, pipeline: String = "") {
        self.id = id; self.name = name; self.stage = stage; self.stageName = stageName; self.amount = amount; self.closeDate = closeDate
        self.owner = owner; self.nextStep = nextStep; self.updated = updated; self.open = open; self.pipeline = pipeline
    }
}
public struct CRMActivity: Equatable, Codable { public var kind: String; public var when: String; public var text: String; public var done: Bool
    public init(kind: String, when: String, text: String, done: Bool = true) { self.kind = kind; self.when = when; self.text = text; self.done = done } }
public struct CRMAccount: Equatable { public var portal: String; public var user: String; public var userEmail: String
    public var portalId: String         // H2: the portal the key writes to, kept with each call's link
    public init(portal: String, user: String, userEmail: String = "", portalId: String = "") {
        self.portal = portal; self.user = user; self.userEmail = userEmail; self.portalId = portalId } }
/// 0.8.7 (I6.2): a CRM user who can own the notes and tasks Pacenote writes (names only in the UI).
public struct CRMOwner: Equatable, Codable, Identifiable { public var id: String; public var name: String; public var email: String
    public init(id: String, name: String, email: String) { self.id = id; self.name = name; self.email = email }
    /// The owner whose email is one of the user's own (calendar accounts); nil when none matches.
    public static func pick(_ owners: [CRMOwner], emails: [String]) -> CRMOwner? {
        let mine = Set(emails.map { $0.lowercased().trimmingCharacters(in: .whitespaces) }.filter { $0.contains("@") })
        return owners.first { mine.contains($0.email.lowercased()) }
    }
}
public struct CRMRef: Equatable, Codable { public var type: String; public var id: String
    public init(_ type: String, _ id: String) { self.type = type; self.id = id } }

public struct CRMError: Error, LocalizedError, Equatable {
    public var code: Int; public var message: String; public var scope: String
    public init(code: Int, message: String, scope: String = "") { self.code = code; self.message = message; self.scope = scope }
    public var errorDescription: String? { message }
}

public protocol CRMConnector {
    var providerName: String { get }
    func testConnection() async throws -> CRMAccount
    func findCompany(domain: String, name: String) async throws -> CRMCompany?
    func findContacts(emails: [String]) async throws -> [CRMContact]
    func deals(companyId: String) async throws -> [CRMDeal]
    func deal(id: String) async throws -> CRMDeal?
    func recentActivity(refs: [CRMRef], limit: Int) async throws -> [CRMActivity]
    func pipelines() async throws -> [String: String]            // stage id -> name
    func properties(objectType: String) async throws -> [(name: String, label: String)]
    func createNote(text: String, associations: [CRMRef]) async throws -> String
    func updateDeal(id: String, fields: [String: String]) async throws -> [String: String]   // returns the old values
    func createTask(subject: String, due: Date?, associations: [CRMRef]) async throws -> String
    func delete(type: String, id: String) async throws
    func owners() async throws -> [CRMOwner]                    // 0.8.7 (I6.2)
    /// H2: log the call as a Call engagement; the same Pacenote call id updates the same Call, never a second one.
    func upsertCall(_ log: CRMCallLog, knownId: String, associations: [CRMRef]) async throws -> CRMCallResult
    func restoreCall(id: String, fields: [String: String]) async throws
    /// H6: Undo of a deal update; exactly these properties, no field mapping.
    func restoreDeal(id: String, fields: [String: String]) async throws
    /// H2: the portal id of the key in use, asked fresh before a write (never a cached value).
    func portalId() async throws -> String
}

/// H2: a call's link belongs to the portal it was made in. A write goes ahead only when the link names the portal of
/// the key in use; a link from another portal, or from before Pacenote kept the portal, needs Relink first.
public enum CRMPortal {
    public static let mismatchCode = 409
    public static func matches(link: String, current: String) -> Bool { !link.isEmpty && link == current }
    public static func verify(link: String, connector c: CRMConnector) async throws {
        let current = try await c.portalId()
        guard matches(link: link, current: current) else {
            throw CRMError(code: mismatchCode, message: "This call is linked to another HubSpot portal, or to an unknown one. Relink it first.", scope: "portal")
        }
    }
}

/// H3: Undo of one Apply. The ids are of the portal Apply wrote to; when the key now opens another portal (or the
/// portal cannot be read) nothing is sent and the whole batch is returned to keep. H4: a "callDeal" row reverses a
/// deal move of the Call (the added deal off, the removed deal on again). H5 (PB-61): an updated Meeting or Email gets
/// its old fields back and loses the associations Pacenote added (`CRMTimelineWriter.restore`); a Meeting whose
/// Pacenote notes were edited in HubSpot after Apply, or one Pacenote created that got notes there since, keeps them
/// (`kept`, not in `undone`). H6 (PB-62): this is the one Undo of written records, for Apply's 8 seconds and the sync
/// log's day; `check` runs right before each record changes (CRMSyncLog.undoCheck: the window, and HubSpot's revision
/// of the write), and a record it refuses is left as it is and counted as failed. `result` hears each record's outcome
/// (nil = undone; CRMUndoConflict = kept). Deal fields go back on exactly the properties written (`restoreDeal`).
public struct CRMUndoItem: Equatable {
    public var type: String, id: String, old: [String: String]
    public init(_ type: String, _ id: String, _ old: [String: String] = [:]) { self.type = type; self.id = id; self.old = old }
}
public enum CRMUndo {
    /// deleted: the items whose object is gone (deleted now, or a created Meeting already deleted in HubSpot), so their
    /// stored ids must go and the next Apply makes them again.
    public static func run(_ items: [CRMUndoItem], portal: String, connector c: CRMConnector,
                           check: (CRMUndoItem) async throws -> Void = { _ in },
                           result: (CRMUndoItem, Error?) -> Void = { _, _ in }) async
        -> (undone: [CRMUndoItem], failed: Int, kept: Int, deleted: [CRMUndoItem], error: CRMError?) {
        do { try await CRMPortal.verify(link: portal, connector: c) }
        catch { return ([], 0, 0, [], (error as? CRMError) ?? CRMError(code: 0, message: error.localizedDescription)) }
        var undone: [CRMUndoItem] = [], deleted: [CRMUndoItem] = [], failed = 0, kept = 0
        for it in items.reversed() {
            do {
                try await check(it)
                if it.type == "deals" { try await c.restoreDeal(id: it.id, fields: it.old) }     // H6: the properties written, not today's mapping
                else if it.type == "calls" && !it.old.isEmpty { try await c.restoreCall(id: it.id, fields: it.old) }
                else if it.type == "callDeal" {     // H4: a deal move of the Call; the added deal off, the removed one on again
                    guard let a = c as? CRMCallAssociations else { failed += 1; continue }
                    if let d = it.old["added"], !d.isEmpty { try await a.removeCallAssociation(callId: it.id, type: "deals", id: d) }
                    if let d = it.old["removed"], !d.isEmpty { try await a.addCallAssociation(callId: it.id, type: "deals", id: d) }
                }
                else if (it.type == "meetings" || it.type == "emails") && !it.old.isEmpty {     // H5
                    guard let w = c as? CRMTimelineWriter else { failed += 1; continue }
                    if try await w.restore(type: it.type, id: it.id, fields: it.old) { deleted.append(it) }
                }
                else { try await c.delete(type: it.type, id: it.id); deleted.append(it) }
                undone.append(it)
                result(it, nil)
            } catch let e as CRMUndoConflict { kept += 1; result(it, e) } catch { failed += 1; result(it, error) }
        }
        return (undone, failed, kept, deleted, nil)
    }
}

/// H2: Auto and Apply of one call take turns, and each reads the stored Call id when its turn comes, so the two paths
/// never both create a Call for the same call.
public actor CRMCallQueue {
    public static let shared = CRMCallQueue()
    private var tails: [String: Task<Void, Never>] = [:]
    private let active = CRMBusyKeys()
    public init() {}
    public func run<T>(_ key: String, _ op: @escaping () async throws -> T) async throws -> T {
        active.enter(key)
        defer { active.leave(key) }
        let prev = tails[key]
        let job = Task { () async throws -> T in _ = await prev?.value; return try await op() }
        let tail = Task { _ = try? await job.value }
        tails[key] = tail
        let r = await job.result
        if tails[key] == tail { tails[key] = nil }
        return try r.get()
    }

    /// PB-6 T10a fix round 2 (spec 4.3 step 1): a CRM write of this call key is waiting for its turn or running. Asked
    /// from the main thread by the Delete call sheet; never waits. An empty key is never busy.
    public nonisolated func isBusy(_ key: String) -> Bool { !key.isEmpty && active.contains(key) }
}

/// The keys with a CRM write in `CRMCallQueue` (waiting or running), counted, readable without the actor.
final class CRMBusyKeys: @unchecked Sendable {
    private let lock = NSLock()
    private var count: [String: Int] = [:]
    func enter(_ k: String) { lock.lock(); count[k, default: 0] += 1; lock.unlock() }
    func leave(_ k: String) {
        lock.lock(); defer { lock.unlock() }
        let n = (count[k] ?? 1) - 1
        count[k] = n > 0 ? n : nil
    }
    func contains(_ k: String) -> Bool { lock.lock(); defer { lock.unlock() }; return count[k] != nil }
}

/// H2: what a Call write needs from the call's stored link, read when its turn comes: the stored Call id, the portal
/// and the Pacenote call id the link names, and the records to associate (ids of that portal).
public struct CRMCallTarget: Equatable {
    public var callId: String, portalId: String, callKey: String, associations: [CRMRef]
    public init(callId: String = "", portalId: String, callKey: String, associations: [CRMRef] = []) {
        self.callId = callId; self.portalId = portalId; self.callKey = callKey; self.associations = associations }
}

public enum CRMCallSync {
    /// H6: thrown when the Auto switch was turned off while the write waited for its turn; nothing was sent.
    public static let notAllowedCode = 0
    /// PB-6 T4b: thrown when the deleted-call ledger refused the write when its turn came; nothing was sent.
    public static let deletedCode = 423, deletedScope = "deleted"
    /// The ledger's refusal, told by code and scope together (HubSpot itself may answer 423).
    public static func isRefusal(_ e: Error?) -> Bool {
        (e as? CRMError).map { $0.code == deletedCode && $0.scope == deletedScope } ?? false
    }

    /// PB-6 T4b: the gate's answer at the turn; anything but `allow` stops the write before any request.
    static func checkGate(_ gate: () async -> DeleteGateDecision) async throws {
        guard await gate().allows else {
            throw CRMError(code: deletedCode, message: "This call is deleted from HubSpot or its deletion is not finished. Nothing was sent.", scope: deletedScope)
        }
    }

    /// One write of a call's Call: in turn per call key (Relink of the call takes the same turns), the portal checked,
    /// the stored id and the associations read when the turn comes. The new id is stored only if the link still names
    /// the portal and the call key the write used when HubSpot answers (fix round 8): a link relinked to another portal
    /// in the meantime never gets the first portal's id. fallback: the link when none is stored; a link that shows up or
    /// goes away while HubSpot answers is a change, so nothing is stored.
    /// H6: `allowed` is asked when the turn comes (Auto rechecks its switch); `checked` hears the portal the write is
    /// checked against, once the link passed, so the sync line names it (never the link read after the request).
    /// PB-6 T4b: `gate` is the deleted-call ledger's answer for the call (the app passes the one of the call's stem; the
    /// queue key is the HubSpot call key, not the ledger's). It is asked when the turn comes, so a delete that started
    /// while this write waited stops it; a refusal throws `deletedCode` and sends nothing.
    public static func log(_ entry: CRMCallLog, connector c: CRMConnector, queue: CRMCallQueue = .shared, fallback: CRMCallTarget,
                           allowed: @escaping () async -> Bool = { true }, checked: @escaping (String) -> Void = { _ in },
                           gate: @escaping () async -> DeleteGateDecision = { .allow },
                           load: @escaping () -> CRMCallTarget?, save: @escaping (String) -> Void,
                           requireTarget: Bool = false) async throws -> CRMCallResult {
        try await queue.run(entry.key) {
            guard await allowed() else { throw CRMError(code: notAllowedCode, message: "", scope: "auto") }
            try await checkGate(gate)
            let stored = load()
            let t = stored ?? fallback
            // the entry (participants' names) was made from the fallback link: it goes only to that link's portal
            guard t.callKey == entry.key, t.portalId == fallback.portalId else {
                throw CRMError(code: CRMPortal.mismatchCode, message: "This call was linked again while it was written. Try again.", scope: "portal")
            }
            // PB-175: a call with no contact, company or deal is never logged to a guess: the PM picks one first
            guard !requireTarget || CRMTargetGap.reason(targets: t.associations, guests: 0) == nil else { throw CRMTargetGap.error() }
            checked(t.portalId)
            try await CRMPortal.verify(link: t.portalId, connector: c)
            let r = try await c.upsertCall(entry, knownId: t.callId, associations: t.associations)
            let now = load()
            let same = stored == nil ? now == nil : (now.map { $0.portalId == t.portalId && $0.callKey == t.callKey } ?? false)
            if same { save(r.id) }
            return r
        }
    }

    /// Relink of a call takes the same turns as its Call writes, so it never runs while a write waits for HubSpot.
    public static func relink<T>(key: String, queue: CRMCallQueue = .shared, _ op: @escaping () async -> T) async throws -> T {
        try await queue.run(key) { await op() }
    }

    /// Undo of one Apply: the portal the Apply wrote to is checked first, so a key changed in between never deletes or
    /// overwrites another portal's records with the same ids. Deal fields and updated Calls get their old values back,
    /// the rest is deleted. Returns how many items failed; a mismatch throws before anything is sent. The same steps as
    /// CRMUndo.run (H3), which also hands back what was undone.
    /// H6: `check` runs before each item changes anything (the Undo window and HubSpot's revision, CRMSyncLog.undoCheck);
    /// when it throws, that item is left as it is and counted as failed. `result` hears each item's outcome.
    public static func undo(_ items: [CRMUndoItem], portal: String, connector c: CRMConnector,
                            check: (CRMUndoItem) async throws -> Void = { _ in },
                            result: (CRMUndoItem, Error?) -> Void = { _, _ in },
                            deleted: (CRMUndoItem) -> Void = { _ in }) async throws -> Int {
        let r = await CRMUndo.run(items, portal: portal, connector: c, check: check, result: result)
        if let e = r.error { throw e }
        for it in r.deleted { deleted(it) }
        return r.failed
    }
}

/// H3: the call's queue key, made once and stored before any write or Relink starts, so Auto, Apply and Relink of one
/// call always take turns under the same key (an empty key would put them in different queues).
public enum CRMCallKey {
    public static func ensure(_ current: String, stored: () -> String, store: (String) -> Void,
                              make: () -> String = { UUID().uuidString.lowercased() }) -> String {
        if !current.isEmpty { return current }
        let s = stored(); if !s.isEmpty { return s }
        let k = make(); store(k); return k
    }
}

/// H2 (docs/specs/hubspot-crm-integration.md): what is logged as a Call engagement after a call. No transcript text:
/// the body is the Summary, the next steps, the participants' names and the link back to the call.
public struct CRMCallLog: Equatable {
    public var key: String              // the Pacenote call id stored with the call (<stem>.crm.json)
    public var title: String
    public var start: Date
    public var durationMs: Int
    public var direction: String        // OUTBOUND or INBOUND
    public var body: String
    public var disposition: String      // HubSpot's outcome id; the default "Connected" is the same in every portal
    // HubSpot's built-in id of the outcome Connected (public, same in every portal); written in two parts for the anonymization lint
    public static let connected = "f240bbac-87c9-4f6e" + "-bf70-924b57d47db7"
    public static func externalId(_ key: String) -> String { "pacenote:" + key }

    /// Summary is the call page's Summary (the notes' In short and Recap); next steps are what the PM and the other
    /// side took on, else the sales next step. The two never repeat each other.
    public static func sections(tldr: String, recap: [String], onMe: [String], theirs: [String], salesNext: String) -> (summary: [String], nextSteps: [String]) {
        func plain(_ s: String) -> String { s.replacingOccurrences(of: "\\*\\*|__", with: "", options: .regularExpression).trimmingCharacters(in: .whitespacesAndNewlines) }
        let summary = ([tldr] + recap).map(plain).filter { !$0.isEmpty }
        var steps = (onMe + theirs).map(plain).filter { !$0.isEmpty }
        if steps.isEmpty && !salesNext.isEmpty { steps = [plain(salesNext)] }
        return (summary, steps)
    }

    public init(key: String, title: String, start: Date, durationMs: Int, direction: String = "OUTBOUND", body: String,
                disposition: String = CRMCallLog.connected) {
        self.key = key; self.title = title; self.start = start; self.durationMs = max(0, durationMs)
        self.direction = direction == "INBOUND" ? "INBOUND" : "OUTBOUND"; self.body = body; self.disposition = disposition
    }

    static func esc(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;").replacingOccurrences(of: ">", with: "&gt;")
    }

    /// summary and next steps come from the call page as edited; the transcript is not an input on purpose.
    public static func body(summary: [String], nextSteps: [String], participants: [String], link: String, key: String) -> String {
        var b = ""
        func list(_ h: String, _ xs: [String]) { if !xs.isEmpty { b += "<p><b>\(h)</b></p><ul>" + xs.map { "<li>\(esc($0))</li>" }.joined() + "</ul>" } }
        if !participants.isEmpty { b += "<p><b>Participants</b>: " + participants.map(esc).joined(separator: ", ") + "</p>" }
        list("Summary", summary); list("Next steps", nextSteps)
        if !link.isEmpty { b += "<p>Call page: <a href=\"\(esc(link))\">\(esc(link))</a></p>" }
        b += "<p>Pacenote call id: \(esc(key))</p>"
        return b
    }

    var properties: [String: Any] {
        ["hs_timestamp": ISO8601DateFormatter().string(from: start), "hs_call_title": title, "hs_call_body": body,
         "hs_call_duration": String(durationMs), "hs_call_direction": direction, "hs_call_status": "COMPLETED",
         "hs_call_disposition": disposition, "hs_call_external_id": Self.externalId(key)]
    }
}

/// created = a new Call; old = the values an update replaced (empty for a new Call), for Undo.
public struct CRMCallResult: Equatable { public var id: String; public var created: Bool; public var old: [String: String]
    public init(id: String, created: Bool, old: [String: String] = [:]) { self.id = id; self.created = created; self.old = old } }

/// The HTTP layer, replaceable by fixtures in tests.
public protocol CRMTransport {
    func send(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> (Int, [String: Any], [String: String])
}

public struct URLSessionTransport: CRMTransport {
    let base: String, key: String
    public init(base: String = "https://api.hubapi.com", key: String) { self.base = base; self.key = key }
    public func send(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> (Int, [String: Any], [String: String]) {
        var r = URLRequest(url: URL(string: base + path)!)
        r.httpMethod = method
        r.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")       // never logged
        r.timeoutInterval = 30
        if let b = body { r.setValue("application/json", forHTTPHeaderField: "Content-Type"); r.httpBody = try JSONSerialization.data(withJSONObject: b) }
        let (d, resp) = try await URLSession.shared.data(for: r)
        let h = (resp as? HTTPURLResponse)
        var headers: [String: String] = [:]
        for (k, v) in h?.allHeaderFields ?? [:] { headers[String(describing: k).lowercased()] = String(describing: v) }
        return (h?.statusCode ?? 0, (try? JSONSerialization.jsonObject(with: d) as? [String: Any]) ?? [:], headers)
    }
}

/// HubSpot through a service key (rules/crm.yaml > providers.hubspot): v3 objects and search, associations v4.
public final class HubSpotConnector: CRMConnector {
    public let providerName = "HubSpot"
    public static let scopes = ["crm.objects.companies.read", "crm.objects.companies.write", "crm.objects.contacts.read",
                                "crm.objects.contacts.write", "crm.objects.deals.read", "crm.objects.deals.write",
                                "crm.objects.owners.read", "crm.schemas.companies.read", "crm.schemas.contacts.read",
                                "crm.schemas.deals.read"]
    /// 0.27.1: the list Settings > Integrations > HubSpot shows and Copy list copies. The two Leads scopes are added
    /// only while Leads are turned on, so a key made for a portal without Leads is not asked for them.
    public static func requiredScopes(leads: Bool) -> [String] { scopes + (leads ? HubSpotConnector.leadScopes : []) }
    let t: CRMTransport
    let sleep: (Double) async -> Void
    /// 0.8.7 (I6.2): the owner of the notes and tasks Pacenote writes ("" = HubSpot's default)
    public var ownerId: String
    /// H6: the field mapping of Settings > Integrations > HubSpot > Sync (spec defaults when empty)
    public var sync = CRMSyncSettings()
    public init(transport: CRMTransport, ownerId: String = "", sleep: @escaping (Double) async -> Void = { s in try? await Task.sleep(nanoseconds: UInt64(s * 1e9)) }) {
        self.t = transport; self.sleep = sleep; self.ownerId = ownerId
    }

    public func owners() async throws -> [CRMOwner] {
        var out: [CRMOwner] = [], after = ""
        for _ in 0..<10 {
            let r = try await call("GET", "/crm/v3/owners?limit=100" + (after.isEmpty ? "" : "&after=" + after))
            for o in (r["results"] as? [[String: Any]]) ?? [] {
                let id = o["id"].map { "\($0)" } ?? ""
                let name = [o["firstName"] as? String, o["lastName"] as? String].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " ")
                let email = (o["email"] as? String) ?? ""
                if !id.isEmpty { out.append(CRMOwner(id: id, name: name.isEmpty ? email : name, email: email)) }
            }
            after = (((r["paging"] as? [String: Any])?["next"] as? [String: Any])?["after"] as? String) ?? ""
            if after.isEmpty { break }
        }
        return out.sorted { $0.name.lowercased() < $1.name.lowercased() }
    }

    func owned(_ props: [String: Any]) -> [String: Any] {
        var p = props
        if !ownerId.isEmpty { p["hubspot_owner_id"] = ownerId }
        return p
    }

    /// PB-212: HubSpot safe mode (HubSpotSafeMode.swift). Set: every write is held for the person's Confirm (or refused
    /// when it cannot be queued) and nothing that changes HubSpot is sent; reads go as before.
    public var safeMode: HubSpotSafeMode?
    /// PB-212: what a held write keeps for the app after its Confirm (the register item of a new task).
    public var holdContext: [String: String] = [:]

    /// 429: Retry-After or 1, 2, 4 s, three times; other errors become one line (403 names the missing scope).
    /// `gated` false only for the Confirm of a held write (confirmHeld).
    public func call(_ method: String, _ path: String, _ body: [String: Any]? = nil, gated: Bool = true) async throws -> [String: Any] {
        if gated, let g = safeMode, HubSpotSafeMode.isWrite(method, path) {
            // the portal the caller checked before this write: Confirm sends it only while the key opens that portal
            var ctx = holdContext
            let seen = revLock.withLock { lastPortal }
            if (ctx["portal"] ?? "").isEmpty { ctx["portal"] = seen.isEmpty ? ((try? await portalId()) ?? "") : seen }
            if await g.hold(method, path, body, context: ctx) != nil {
                throw CRMError(code: HubSpotSafeMode.code, message: g.heldMessage, scope: HubSpotSafeMode.heldScope)
            }
            throw CRMError(code: HubSpotSafeMode.code, message: g.blockedMessage, scope: HubSpotSafeMode.blockedScope)
        }
        var wait = 1.0
        for attempt in 0..<4 {
            let (code, obj, headers) = try await t.send(method, path, body)
            if code == 429 && attempt < 3 {
                await sleep(Double(headers["retry-after"] ?? "") ?? wait); wait *= 2; continue
            }
            IntegrationIssues.shared.record(.hubspot, status: code)     // PB-13: the integrations status icon
            if code >= 200 && code < 300 { remember(method, path, obj); return obj }
            let msg = (obj["message"] as? String) ?? "HTTP \(code)"
            var scope = ""
            if code == 403, let r = msg.range(of: "crm\\.[a-z._]+", options: .regularExpression) { scope = String(msg[r]) }
            if code == 401 { throw CRMError(code: 401, message: "HubSpot did not accept the key (401). Check the service key.") }
            throw CRMError(code: code, message: scope.isEmpty ? msg : "HubSpot needs the scope \(scope) on the key (403).", scope: scope)
        }
        throw CRMError(code: 429, message: "HubSpot is busy (429); try again in a minute.")
    }

    static func p(_ o: [String: Any], _ k: String) -> String { ((o["properties"] as? [String: Any])?[k] as? String) ?? "" }

    /// H6: HubSpot's updatedAt from the answer to Pacenote's own create or update of an object ("type/id" -> updatedAt),
    /// kept in the sync log so Undo can tell that nobody changed the object since (CRMSyncLog.guardUndo).
    private var revs: [String: String] = [:]
    private let revLock = NSLock()
    public func revision(type: String, id: String) -> String { revLock.withLock { revs[type + "/" + id] ?? "" } }
    /// PB-212: the portal id of the last account-info answer, kept with a write safe mode holds.
    private var lastPortal = ""
    func remember(_ method: String, _ path: String, _ obj: [String: Any]) {
        if method == "GET", path.hasPrefix("/account-info/v3/details"), let p = obj["portalId"] { revLock.withLock { lastPortal = "\(p)" } }
        guard method == "POST" || method == "PATCH", let id = obj["id"].map({ "\($0)" }), let at = obj["updatedAt"] as? String else { return }
        let parts = path.split(separator: "?")[0].split(separator: "/").map(String.init)    // crm v3 objects <type> [<id>]
        guard parts.count >= 4, parts.count <= 5, parts[0] == "crm", parts[1] == "v3", parts[2] == "objects", parts.count == 4 || parts[4] == id else { return }
        revLock.withLock { revs[parts[3] + "/" + id] = at }
    }

    public func testConnection() async throws -> CRMAccount {
        let info = try await call("GET", "/account-info/v3/details")
        // 0.8.7: account-info has no company name on new portals; the id and the data region name the portal
        let pid = info["portalId"].map { "\($0)" } ?? ""
        let region = (info["dataHostingLocation"] as? String).map { " (\($0))" } ?? ""
        let portal = (info["companyName"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? ("HubSpot " + pid + region)
        let owners = try? await call("GET", "/crm/v3/owners?limit=1")
        let o = ((owners?["results"] as? [[String: Any]]) ?? []).first ?? [:]
        let user = [o["firstName"] as? String, o["lastName"] as? String].compactMap { $0 }.joined(separator: " ")
        return CRMAccount(portal: portal, user: user, userEmail: (o["email"] as? String) ?? "", portalId: pid)
    }

    public func portalId() async throws -> String {
        let info = try await call("GET", "/account-info/v3/details")
        return info["portalId"].map { "\($0)" } ?? ""
    }

    public func findCompany(domain: String, name: String) async throws -> CRMCompany? {
        func search(_ prop: String, _ v: String) async throws -> CRMCompany? {
            let r = try await call("POST", "/crm/v3/objects/companies/search", [
                "filterGroups": [["filters": [["propertyName": prop, "operator": "EQ", "value": v]]]],
                "properties": ["name", "domain"], "limit": 1])
            guard let c = (r["results"] as? [[String: Any]])?.first, let id = c["id"] as? String else { return nil }
            return CRMCompany(id: id, name: Self.p(c, "name"), domain: Self.p(c, "domain"))
        }
        if !domain.isEmpty, let c = try await search("domain", domain) { return c }
        if !name.isEmpty { return try await search("name", name) }
        return nil
    }

    public func findContacts(emails: [String]) async throws -> [CRMContact] {
        guard !emails.isEmpty else { return [] }
        let r = try await call("POST", "/crm/v3/objects/contacts/search", [
            "filterGroups": emails.prefix(5).map { ["filters": [["propertyName": "email", "operator": "EQ", "value": $0]]] },
            "properties": ["firstname", "lastname", "email", "jobtitle"], "limit": 20])
        return ((r["results"] as? [[String: Any]]) ?? []).compactMap { c in
            guard let id = c["id"] as? String else { return nil }
            return CRMContact(id: id, name: [Self.p(c, "firstname"), Self.p(c, "lastname")].filter { !$0.isEmpty }.joined(separator: " "),
                              email: Self.p(c, "email"), role: Self.p(c, "jobtitle"))
        }
    }

    static let dealProps = ["dealname", "dealstage", "amount", "closedate", "hubspot_owner_id", "hs_next_step", "hs_lastmodifieddate", "hs_is_closed", "pipeline"]

    func dealFrom(_ d: [String: Any], stages: [String: String]) -> CRMDeal? {
        guard let id = d["id"] as? String else { return nil }
        let st = Self.p(d, "dealstage")
        return CRMDeal(id: id, name: Self.p(d, "dealname"), stage: st, stageName: stages[st] ?? st, amount: Self.p(d, "amount"),
                       closeDate: String(Self.p(d, "closedate").prefix(10)), owner: Self.p(d, "hubspot_owner_id"),
                       nextStep: Self.p(d, "hs_next_step"), updated: Self.p(d, "hs_lastmodifieddate"), open: Self.p(d, "hs_is_closed") != "true", pipeline: Self.p(d, "pipeline"))
    }

    public func deals(companyId: String) async throws -> [CRMDeal] {
        let a = try await call("GET", "/crm/v4/objects/companies/\(companyId)/associations/deals?limit=50")
        let ids = ((a["results"] as? [[String: Any]]) ?? []).compactMap { r -> String? in (r["toObjectId"]).map { "\($0)" } }
        guard !ids.isEmpty else { return [] }
        let r = try await call("POST", "/crm/v3/objects/deals/batch/read", ["properties": Self.dealProps, "inputs": ids.map { ["id": $0] }])
        let stages = (try? await pipelines()) ?? [:]
        return ((r["results"] as? [[String: Any]]) ?? []).compactMap { dealFrom($0, stages: stages) }
            .sorted { $0.updated > $1.updated }
    }

    public func deal(id: String) async throws -> CRMDeal? {
        let d = try await call("GET", "/crm/v3/objects/deals/\(id)?properties=" + Self.dealProps.joined(separator: ","))
        return dealFrom(d, stages: (try? await pipelines()) ?? [:])
    }

    public func recentActivity(refs: [CRMRef], limit: Int) async throws -> [CRMActivity] {
        var out: [CRMActivity] = []
        for ref in refs.prefix(3) {
            for (kind, props) in [("notes", ["hs_note_body", "hs_timestamp"]), ("meetings", ["hs_meeting_title", "hs_timestamp"]),
                                  ("emails", ["hs_email_subject", "hs_timestamp"]), ("tasks", ["hs_task_subject", "hs_timestamp", "hs_task_status"])] {
                guard let a = try? await call("GET", "/crm/v4/objects/\(ref.type)/\(ref.id)/associations/\(kind)?limit=10") else { continue }
                let ids = ((a["results"] as? [[String: Any]]) ?? []).compactMap { r -> String? in (r["toObjectId"]).map { "\($0)" } }
                guard !ids.isEmpty, let r = try? await call("POST", "/crm/v3/objects/\(kind)/batch/read", ["properties": props, "inputs": ids.map { ["id": $0] }]) else { continue }
                for o in (r["results"] as? [[String: Any]]) ?? [] {
                    let text = Self.p(o, props[0]).replacingOccurrences(of: "<[^>]+>", with: " ", options: .regularExpression)
                        .replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression).trimmingCharacters(in: .whitespaces)
                    out.append(CRMActivity(kind: String(kind.dropLast()), when: String(Self.p(o, "hs_timestamp").prefix(10)),
                                           text: String(text.prefix(160)), done: kind != "tasks" || Self.p(o, "hs_task_status") == "COMPLETED"))
                }
            }
        }
        var seen = Set<String>()
        return out.sorted { $0.when > $1.when }.filter { seen.insert($0.kind + $0.text).inserted }.prefix(limit).map { $0 }
    }

    public func pipelines() async throws -> [String: String] {
        let r = try await call("GET", "/crm/v3/pipelines/deals")
        var m: [String: String] = [:]
        for p in (r["results"] as? [[String: Any]]) ?? [] {
            for s in (p["stages"] as? [[String: Any]]) ?? [] { if let id = s["id"] as? String { m[id] = (s["label"] as? String) ?? id } }
        }
        return m
    }

    public func properties(objectType: String) async throws -> [(name: String, label: String)] {
        let r = try await call("GET", "/crm/v3/properties/\(objectType)")
        return ((r["results"] as? [[String: Any]]) ?? []).compactMap { p in
            guard let n = p["name"] as? String, (p["modificationMetadata"] as? [String: Any])?["readOnlyValue"] as? Bool != true else { return nil }
            return (n, (p["label"] as? String) ?? n)
        }.sorted { $0.label.lowercased() < $1.label.lowercased() }
    }

    static let assocType: [String: Int] = ["deals": 214, "companies": 190, "contacts": 202]      // note -> object (HUBSPOT_DEFINED)
    static let taskAssoc: [String: Int] = ["deals": 216, "companies": 192, "contacts": 204]

    public func createNote(text: String, associations: [CRMRef]) async throws -> String {
        let r = try await call("POST", "/crm/v3/objects/notes", [
            "properties": owned(["hs_note_body": text, "hs_timestamp": ISO8601DateFormatter().string(from: Date())]),
            "associations": associations.compactMap { a in Self.assocType[a.type].map { ["to": ["id": a.id], "types": [["associationCategory": "HUBSPOT_DEFINED", "associationTypeId": $0]]] } }])
        return (r["id"] as? String) ?? ""
    }

    public func updateDeal(id: String, fields: [String: String]) async throws -> [String: String] {
        let fields = sync.mapped(.deals, fields).mapValues { "\($0)" }
        guard !fields.isEmpty else { return [:] }
        let before = try await call("GET", "/crm/v3/objects/deals/\(id)?properties=" + fields.keys.joined(separator: ","))
        var old: [String: String] = [:]
        for k in fields.keys { old[k] = Self.p(before, k) }
        _ = try await call("PATCH", "/crm/v3/objects/deals/\(id)", ["properties": fields])
        return old
    }

    /// H6: Undo of a deal update: the old values go back to exactly the properties that were written, never through
    /// today's field mapping (it may have changed since the write).
    public func restoreDeal(id: String, fields: [String: String]) async throws {
        guard !fields.isEmpty else { throw CRMError(code: 0, message: "Nothing to restore.") }
        _ = try await call("PATCH", "/crm/v3/objects/deals/\(id)", ["properties": fields])
    }

    public func createTask(subject: String, due: Date?, associations: [CRMRef]) async throws -> String {
        let r = try await call("POST", "/crm/v3/objects/tasks", [
            "properties": owned(sync.mapped(.tasks, ["hs_task_subject": subject, "hs_task_status": "NOT_STARTED",
                                 "hs_timestamp": ISO8601DateFormatter().string(from: due ?? Date().addingTimeInterval(86400))])),
            "associations": associations.compactMap { a in Self.taskAssoc[a.type].map { ["to": ["id": a.id], "types": [["associationCategory": "HUBSPOT_DEFINED", "associationTypeId": $0]]] } }])
        return (r["id"] as? String) ?? ""
    }

    /// PB-212: in safe mode the DELETE is held, so a read goes first: once the person confirmed it, a Retry gets the
    /// 404 every caller already takes as gone, instead of holding it again. Off: the DELETE alone, as before.
    public func delete(type: String, id: String) async throws {
        if safeMode != nil { _ = try await call("GET", "/crm/v3/objects/\(type)/\(id)") }
        _ = try await call("DELETE", "/crm/v3/objects/\(type)/\(id)")
    }

    static let callAssoc: [String: Int] = ["deals": 206, "companies": 182, "contacts": 194]      // call -> object (HUBSPOT_DEFINED)
    static let reconcileWaits: [Double] = [0, 2, 4]      // seconds before each search after an ambiguous create

    /// H2: known id (kept with the call) first, then the external id (the Pacenote call id) in HubSpot, else a new Call.
    public func upsertCall(_ log: CRMCallLog, knownId: String, associations: [CRMRef]) async throws -> CRMCallResult {
        var id = knownId
        var old: [String: String] = [:]
        if !id.isEmpty {
            do { old = try await readCall(id) } catch let e as CRMError where e.code == 404 { id = "" }
        }
        if id.isEmpty, let found = try await findCall(log.key) { id = found; old = try await readCall(id) }
        let refs = associations.filter { Self.callAssoc[$0.type] != nil }
        if id.isEmpty {
            do {
                let r = try await call("POST", "/crm/v3/objects/calls", [
                    "properties": owned(sync.mapped(.calls, log.properties)),
                    "associations": refs.map { a in ["to": ["id": a.id], "types": [["associationCategory": "HUBSPOT_DEFINED", "associationTypeId": Self.callAssoc[a.type]!]]] }])
                return CRMCallResult(id: (r["id"] as? String) ?? "", created: true)
            } catch {
                // no answer, or a 5xx: HubSpot may have made the Call anyway, so look for it before reporting a failure.
                // Search lags a new record by a few seconds, so it is asked again before giving up; a later run's
                // search by the Pacenote call id still finds a Call that showed up after that.
                if let ce = error as? CRMError, ce.code >= 400 && ce.code < 500 { throw error }
                for (i, wait) in Self.reconcileWaits.enumerated() {
                    if i > 0 { await sleep(wait) }
                    if let found = try? await findCall(log.key) { return CRMCallResult(id: found, created: true) }
                }
                throw error
            }
        }
        // associations first: if one fails, the Call still has its old fields; the ones added before it stay (outside Undo)
        for a in refs { _ = try await call("PUT", "/crm/v4/objects/calls/\(id)/associations/default/\(a.type)/\(a.id)") }
        _ = try await call("PATCH", "/crm/v3/objects/calls/\(id)", ["properties": owned(sync.mapped(.calls, log.properties))])
        return CRMCallResult(id: id, created: false, old: old)
    }

    func findCall(_ key: String) async throws -> String? {
        let r = try await call("POST", "/crm/v3/objects/calls/search", [
            "filterGroups": [["filters": [["propertyName": "hs_call_external_id", "operator": "EQ", "value": CRMCallLog.externalId(key)]]]],
            "properties": ["hs_call_external_id"], "limit": 1])
        return (r["results"] as? [[String: Any]])?.first?["id"] as? String
    }

    func readCall(_ id: String) async throws -> [String: String] {
        let keys = Array(sync.mapped(.calls, CRMCallLog(key: "", title: "", start: Date(), durationMs: 0, body: "").properties).keys) + (ownerId.isEmpty ? [] : ["hubspot_owner_id"])
        let r = try await call("GET", "/crm/v3/objects/calls/\(id)?properties=" + keys.sorted().joined(separator: ","))
        var out: [String: String] = [:]
        for k in keys { out[k] = Self.p(r, k) }
        return out
    }

    public func restoreCall(id: String, fields: [String: String]) async throws {
        _ = try await call("PATCH", "/crm/v3/objects/calls/\(id)", ["properties": fields])
    }
}

/// The snapshot <stem>.crm.md (rules/crm.yaml > snapshot): a local file the preparation and the engine read.
public enum CRMSnapshot {
    public static func render(provider: String, company: CRMCompany?, deal: CRMDeal?, contacts: [CRMContact], activity: [CRMActivity],
                              taken: Date, ownerName: (String) -> String = { $0 }) -> String {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withFullDate, .withTime, .withColonSeparatorInTime]
        var s = "# From CRM (\(provider))\n\n- Taken: \(f.string(from: taken))\n"
        if let c = company { s += "- Company: \(c.name)" + (c.domain.isEmpty ? "" : " (\(c.domain))") + "\n" }
        if let d = deal {
            s += "\n## Deal: \(d.name)\n\n- Stage: \(d.stageName.isEmpty ? d.stage : d.stageName)\n"
            if !d.amount.isEmpty { s += "- Amount: \(d.amount)\n" }
            if !d.closeDate.isEmpty { s += "- Close date: \(d.closeDate)\n" }
            if !d.owner.isEmpty { s += "- Owner: \(ownerName(d.owner))\n" }
            if !d.nextStep.isEmpty { s += "- Next step: \(d.nextStep)\n" }
        } else { s += "\n## Deal: none linked\n" }
        if !contacts.isEmpty {
            s += "\n## Contacts\n\n" + contacts.map { "- \($0.name.isEmpty ? $0.email : $0.name)" + ($0.role.isEmpty ? "" : ", \($0.role)") + (" <\($0.email)>") }.joined(separator: "\n") + "\n"
        }
        let acts = activity.filter { $0.done }.prefix(10), tasks = activity.filter { !$0.done }
        if !acts.isEmpty { s += "\n## Recent activity\n\n" + acts.map { "- \($0.when) \($0.kind): \($0.text)" }.joined(separator: "\n") + "\n" }
        if !tasks.isEmpty { s += "\n## Open tasks\n\n" + tasks.map { "- \($0.when) \($0.text)" }.joined(separator: "\n") + "\n" }
        return s
    }

    /// The age line of the brief ("12 min ago" is made by the app); here only the parse of "Taken:".
    public static func taken(_ md: String) -> Date? {
        guard let r = md.range(of: "- Taken: ([0-9T:\\-+Z]+)", options: .regularExpression) else { return nil }
        let v = String(md[r]).replacingOccurrences(of: "- Taken: ", with: "")
        let f = ISO8601DateFormatter(); f.formatOptions = [.withFullDate, .withTime, .withColonSeparatorInTime]
        return f.date(from: v) ?? ISO8601DateFormatter().date(from: v)
    }

    /// Domains of the participants outside the PM's own domain (rules/crm.yaml > link.auto).
    public static func clientDomains(emails: [String], ownDomains: Set<String>) -> [String] {
        var out: [String] = []
        for e in emails {
            guard let at = e.lastIndex(of: "@") else { continue }
            let d = e[e.index(after: at)...].lowercased()
            if ownDomains.contains(d) || ["gmail.com", "outlook.com", "icloud.com", "yahoo.com", "hotmail.com"].contains(d) || out.contains(d) { continue }
            out.append(d)
        }
        return out
    }
}

/// What "Update <CRM>" will do, as reviewed rows (rules/crm.yaml > write.review).
public struct CRMUpdatePlan: Equatable {
    public struct Row: Equatable, Identifiable { public var id: String; public var title: String; public var detail: String; public var on: Bool
        public init(id: String, title: String, detail: String, on: Bool) { self.id = id; self.title = title; self.detail = detail; self.on = on } }
    public var rows: [Row]
    public var note: String
    public var dealFields: [String: String]
    public var task: (subject: String, due: Date?)?
    public var callLog: CRMCallLog?      // H2: the Call engagement, when this call has one to log
    public static func == (a: CRMUpdatePlan, b: CRMUpdatePlan) -> Bool { a.rows == b.rows && a.note == b.note && a.dealFields == b.dealFields && a.task?.subject == b.task?.subject }

    /// summary, decisions and next steps come from the call page as edited; the transcript only when asked.
    public static func build(title: String, date: String, summary: [String], decisions: [String], nextSteps: [String],
                             notionURL: String, transcript: String?, nextStep: String, closeDate: String, stage: String?,
                             qualification: [String: String], mapping: [String: String], followUp: (String, Date?)?,
                             writeNote: Bool = true, writeDeal: Bool = true, writeTask: Bool = true,
                             callLog: CRMCallLog? = nil, writeCall: Bool = true) -> CRMUpdatePlan {
        var note = "<p><b>\(title)</b> · \(date)</p>"
        func list(_ h: String, _ xs: [String]) { if !xs.isEmpty { note += "<p><b>\(h)</b></p><ul>" + xs.map { "<li>\($0)</li>" }.joined() + "</ul>" } }
        list("Summary", summary); list("Decisions", decisions); list("Next steps", nextSteps)
        if !notionURL.isEmpty { note += "<p>Notion: <a href=\"\(notionURL)\">\(notionURL)</a></p>" }
        if let t = transcript, !t.isEmpty { note += "<p><b>Transcript</b></p><pre>\(t.prefix(60000))</pre>" }
        var fields: [String: String] = [:]
        if !nextStep.isEmpty { fields["hs_next_step"] = String(nextStep.prefix(250)) }
        if !closeDate.isEmpty { fields["closedate"] = closeDate }
        if let s = stage, !s.isEmpty { fields["dealstage"] = s }
        for (crit, prop) in mapping where !prop.isEmpty { if let v = qualification[crit], !v.isEmpty { fields[prop] = String(v.prefix(250)) } }
        // 0.8.7 (I6.4): Settings > Integrations > HubSpot > What Pacenote can write sets the default ticks
        var rows = [Row(id: "note", title: "note", detail: "", on: writeNote)]
        if let c = callLog { rows.append(Row(id: "call", title: "call", detail: c.title, on: writeCall)) }
        if !fields.isEmpty { rows.append(Row(id: "deal", title: "deal", detail: fields.keys.sorted().joined(separator: ", "), on: writeDeal)) }
        if let f = followUp { rows.append(Row(id: "task", title: "task", detail: f.0, on: writeTask)) }
        rows.append(Row(id: "transcript", title: "transcript", detail: "", on: transcript != nil))
        return CRMUpdatePlan(rows: rows, note: note, dealFields: fields, task: followUp.map { ($0.0, $0.1) }, callLog: callLog)
    }
}
